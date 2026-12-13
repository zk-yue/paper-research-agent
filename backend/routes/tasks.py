from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from backend.executor import execute_task
from backend.schemas import (
    CreateTask,
)
from backend.task_manager import task_manager

router = APIRouter(tags=["tasks"])


@router.post("/api/tasks")
async def create_task(req: CreateTask):
    fields = req.model_dump()
    if req.search_mode == "deep" and not req.keywords:
        fields["keywords"] = [req.topic]
    task = task_manager.create_task(**fields)
    task_manager.start_task(task.id, execute_task(task.id))
    return {"task_id": task.id}


@router.get("/api/tasks")
async def list_tasks(summary: bool = False):
    return task_manager.list_summaries() if summary else task_manager.list_tasks()


@router.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    task = task_manager.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    task_manager.cancel_task(task_id)
    return task


@router.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.search_mode == "conference":
        return task
    # Populate paper_id from URL if missing
    import re as _re

    for p in task.papers:
        pd = p.model_dump() if hasattr(p, "model_dump") else dict(p)
        if not pd.get("paper_id") and pd.get("url"):
            m = _re.search(r"arxiv\.org/abs/([^/?]+)", pd.get("url", ""))
            if m:
                p.paper_id = m.group(1)
    return task


def _conference_with_trends(task_id: str):
    task = task_manager.get_task(task_id)
    if not task or task.search_mode != "conference":
        raise HTTPException(404, detail="未找到会议研究任务")
    if not (task.results or {}).get("conference_trends"):
        raise HTTPException(409, detail=task.error or "会议趋势报告尚未生成")
    return task


@router.get("/api/tasks/{task_id}/conference/trends")
def get_conference_trends(task_id: str):
    task = _conference_with_trends(task_id)
    return {
        "proceedings": task.results["proceedings"],
        "conference_trends": task.results["conference_trends"],
    }


@router.get("/api/tasks/{task_id}/conference/export")
def export_conference_trends(task_id: str):
    from backend.conference_runner import export_trends

    task = _conference_with_trends(task_id)
    return Response(
        export_trends(task),
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{task.conference_venue}-{task.conference_year}.md"'
        },
    )


def _benchmark_ready(task_id: str):
    task = task_manager.get_task(task_id)
    if not task or task.search_mode != "benchmark":
        raise HTTPException(404, detail="未找到基准追踪任务")
    if not (task.results or {}).get("benchmark_report"):
        raise HTTPException(409, detail=task.error or "对照结果尚未生成")
    return task


@router.get("/api/tasks/{task_id}/benchmark/export")
def export_benchmark(task_id: str):
    from backend.benchmark_runner import export_filename

    task = _benchmark_ready(task_id)
    report = task.results["benchmark_report"]
    return Response(
        report["markdown"],
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{export_filename(report)}"'},
    )


@router.delete("/api/tasks/{task_id}")
async def delete_task(task_id: str):
    from backend.idea_service import idea_is_active
    from backend.review_service import review_is_active

    if idea_is_active(task_id):
        raise HTTPException(409, detail="请先停止此任务正在运行的 Idea 作业")

    if review_is_active(task_id):
        raise HTTPException(409, detail="请先停止此任务正在生成的综述")
    task = task_manager.get_task(task_id)
    year_from = task.year_from if task else None
    keywords = task.keywords if task else []
    # delete_task handles running tasks by cancelling them first
    deleted = task_manager.delete_task(task_id)
    if deleted and year_from is not None and task.search_mode not in {"conference", "benchmark"}:
        from history import delete_history_by_task

        deleted_history = delete_history_by_task(keywords, year_from)
        return {"deleted": True, "history_cleaned": deleted_history}
    return {"deleted": deleted}


@router.post("/api/tasks/{task_id}/retry")
async def retry_task(task_id: str):
    """Create a new run while preserving the previous run and its artifacts."""
    task = task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status in {"pending", "running"}:
        raise HTTPException(status_code=409, detail="任务正在运行，请先停止或等待完成")
    new_task = task_manager.create_task(**task.model_dump(include=set(CreateTask.model_fields)))
    task_manager.start_task(new_task.id, execute_task(new_task.id))
    return {"task_id": new_task.id}
