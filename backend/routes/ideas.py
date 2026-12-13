from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel

from backend import idea_service as service
from backend.task_manager import task_manager

router = APIRouter(prefix="/api/tasks/{task_id}/ideas", tags=["ideas"])


class CreateIdea(BaseModel):
    paper_indices: list[int] | None = None
    focus: str = ""


class SelectCandidate(BaseModel):
    candidate_id: str


@router.post("")
async def create_idea(task_id: str, req: CreateIdea):
    task = task_manager.get_task(task_id)
    if task and task.search_mode == "conference":
        from backend.conference_runner import submit_focus

        return {"idea_id": submit_focus(task, req.focus, req.paper_indices)}
    return {"idea_id": service.start(task_id, req.paper_indices, req.focus)}


@router.get("")
def list_ideas(task_id: str):
    return service.list_ideas(task_id)


@router.get("/{idea_id}")
def get_idea(task_id: str, idea_id: str):
    return service.get_idea(task_id, idea_id)


@router.post("/{idea_id}/deepen")
async def deepen(task_id: str, idea_id: str, req: SelectCandidate):
    return {"idea_id": service.continue_idea(task_id, idea_id, "deepen", req.candidate_id)}


@router.post("/{idea_id}/extend")
async def extend(task_id: str, idea_id: str, req: SelectCandidate):
    return {"idea_id": service.continue_idea(task_id, idea_id, "extend", req.candidate_id)}


@router.post("/{idea_id}/resume")
async def resume(task_id: str, idea_id: str):
    return {"idea_id": service.continue_idea(task_id, idea_id, "resume")}


@router.post("/{idea_id}/cancel")
async def cancel(task_id: str, idea_id: str):
    return service.cancel(task_id, idea_id)


@router.get("/{idea_id}/export")
def export(task_id: str, idea_id: str):
    markdown = service.render_markdown(service.get_idea(task_id, idea_id))
    return Response(
        markdown,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="idea-{idea_id}.md"'},
    )
