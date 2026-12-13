"""Run a single edition and publish its directory before scheduling focus research."""

import asyncio
from datetime import datetime

from backend import idea_service
from backend.conference_analysis import analyze_conference
from backend.conference_sources import fetch_proceedings
from backend.schemas import PaperInfo, StepInfo
from backend.task_manager import task_manager


def submit_focus(task, focus, paper_indices=None):
    focus = " ".join(focus.split())
    if not focus:
        raise idea_service.IdeaError(400, "请输入会议研究的专题方向")
    if paper_indices is None:
        for job in idea_service.list_ideas(task.id):
            if job["focus"].casefold() == focus.casefold():
                return job["id"]
    idea_id = idea_service.start(task.id, paper_indices, focus)
    if focus.casefold() not in {item.casefold() for item in task.conference_focuses}:
        task_manager.update_task(task.id, conference_focuses=[*task.conference_focuses, focus])
    return idea_id


async def run_conference(task):
    stages = ["获取主会论文目录", "分析本届热点与缺口", "创建独立研究专题"]
    steps = [StepInfo(label=label, status="pending") for label in stages]
    task_manager.update_task(task.id, status="running", steps=steps)
    stage = 0

    def progress(message):
        if task_manager.is_cancelled(task.id):
            raise InterruptedError("会议研究已停止")
        task_manager.set_step(task.id, stage, "running", message)

    try:
        progress(f"查找 {task.conference_venue} {task.conference_year} 的主会目录")
        directory = await asyncio.to_thread(
            fetch_proceedings, task.conference_venue, task.conference_year, progress
        )
        rows = directory["papers"]
        if not rows:
            raise ValueError("未能取得该届主会论文目录。请核对举办年份和来源发布情况。")
        papers = [
            PaperInfo.model_validate(
                {
                    **row,
                    "source": row.get("source") or task.conference_venue,
                    "year": str(row.get("year") or task.conference_year),
                }
            )
            for row in rows
        ]
        metadata = {key: value for key, value in directory.items() if key != "papers"}
        metadata.update(
            paper_count=len(papers), abstract_count=sum(bool(p.abstract) for p in papers)
        )
        task_manager.update_task(
            task.id, papers=papers, results={**(task.results or {}), "proceedings": metadata}
        )
        task_manager.set_step(task.id, stage, "done", f"收录 {len(papers)} 篇主会论文")

        stage = 1
        progress("按本届目录统计热点并核对相关工作")
        trends = await asyncio.to_thread(
            analyze_conference, rows, task.conference_venue, task.conference_year, progress
        )
        enriched = {row["conference_paper_id"]: row for row in trends.pop("enriched_papers", [])}
        if enriched:
            for index, paper in enumerate(papers):
                new = enriched.get(paper.conference_paper_id)
                if new and new.get("abstract") and not paper.abstract:
                    fields = {
                        key: new[key]
                        for key in (
                            "abstract",
                            "abstract_source",
                            "abstract_url",
                            "authors",
                            "doi",
                            "openalex_id",
                            "referenced_works",
                            "pdf_url",
                        )
                        if new.get(key) and not getattr(paper, key)
                    }
                    papers[index] = PaperInfo.model_validate({**paper.model_dump(), **fields})
            metadata["abstract_count"] = sum(bool(p.abstract) for p in papers)
        task_manager.update_task(
            task.id,
            papers=papers,
            results={
                **(task.results or {}),
                "proceedings": metadata,
                "conference_trends": trends,
            },
        )
        task_manager.set_step(task.id, stage, "done", "本届趋势报告已保存")

        stage = 2
        progress("核对已提交的研究选题")
        for focus in task.conference_focuses:
            submit_focus(task, focus)
        detail = (
            f"已提交 {len(task.conference_focuses)} 个选题"
            if task.conference_focuses
            else "可随时追加选题"
        )
        task_manager.set_step(task.id, stage, "done", detail)
        task_manager.update_task(
            task.id, status="completed", completed_at=datetime.now().isoformat()
        )
    except Exception as exc:
        if not task_manager.is_cancelled(task.id):
            task_manager.set_step(task.id, stage, "error", str(exc))
            task_manager.update_task(
                task.id, status="failed", error=str(exc), completed_at=datetime.now().isoformat()
            )


def export_trends(task):
    results = task.results or {}
    trends = results["conference_trends"]
    source = results["proceedings"]
    expected = source.get("expected_count")
    source_label = {
        "official_proceedings": "正式论文集",
        "official_accepted": "官方录用名单",
        "bibliographic_index": "DBLP 主会目录",
    }.get(source["source_kind"], source["source_kind"])
    lines = [
        f"目录来源：[{source_label}]({source['source_url']})",
        f"本届收录 {source['paper_count']} 篇，其中 {source['abstract_count']} 篇有摘要。",
        f"目录覆盖：{'完整' if source.get('coverage') == 'complete' else '部分'}"
        + (f"；来源列有 {expected} 篇。" if expected is not None else "。"),
    ]
    lines.extend(f"- {warning}" for warning in source.get("warnings", []))
    return "\n".join([trends["markdown"].rstrip(), "", "## 目录来源与覆盖", "", *lines, ""])
