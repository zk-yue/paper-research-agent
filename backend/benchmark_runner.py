"""Run benchmark follow-up as a task and publish its comparison report."""

import asyncio
import re
from datetime import datetime

from backend.benchmark_follow import follow_benchmark
from backend.schemas import PaperInfo, StepInfo
from backend.task_manager import task_manager

STAGES = ["resolve", "search", "evidence", "report"]
LABELS = ["解析 benchmark 论文", "检索名称与施引", "核对实验数字", "生成对照表"]
REASONS = {
    "evaluated": "报告了该 benchmark 的结果",
    "mentions": "提到名称，可用文本里没有可核对的结果数字",
    "cites_only": "引用了原文，可用文本没有出现 benchmark 名称",
}


def _papers(rows):
    papers = []
    for row in rows:
        quote = next((block.get("quote") for block in row.get("evidence") or [] if block.get("quote")), "")
        papers.append(
            PaperInfo.model_validate(
                {
                    "title": row.get("title") or "",
                    "authors": row.get("authors") or "",
                    "url": row.get("url") or None,
                    "paper_id": row.get("paper_id") or None,
                    "year": row.get("year") or None,
                    "source": "benchmark",
                    "relevance_reason": REASONS.get(row["relation"], row["relation"]),
                    "relevance_evidence": quote,
                    "matched_queries": [
                        {"name": "名称检索", "citation": "施引检索"}[channel]
                        for channel in row.get("channels") or []
                        if channel in {"name", "citation"}
                    ],
                }
            )
        )
    return papers


async def run_benchmark(task):
    steps = [StepInfo(label=label, status="pending") for label in LABELS]
    task_manager.update_task(task.id, status="running", steps=steps)
    current = 0

    def progress(stage, message):
        nonlocal current
        if task_manager.is_cancelled(task.id):
            raise InterruptedError("基准追踪已停止")
        index = STAGES.index(stage)
        if index != current:
            task_manager.set_step(task.id, current, "done", "")
            current = index
        task_manager.set_step(task.id, index, "running", message)

    try:
        report = await asyncio.to_thread(
            follow_benchmark, task.benchmark_source, task.year_from, progress
        )
        if task_manager.is_cancelled(task.id):
            return
        task_manager.set_step(task.id, current, "done", "")
        evaluated = sum(row["relation"] == "evaluated" for row in report["rows"])
        task_manager.set_step(task.id, 3, "done", f"{evaluated} 篇报告了可核对的结果")
        task_manager.update_task(
            task.id,
            topic=report["name"] or task.topic,
            papers=_papers(report["rows"]),
            results={**(task.results or {}), "benchmark_report": report},
            status="completed",
            completed_at=datetime.now().isoformat(),
        )
    except Exception as exc:
        if task_manager.is_cancelled(task.id):
            return
        task_manager.set_step(task.id, current, "error", str(exc))
        task_manager.update_task(
            task.id, status="failed", error=str(exc), completed_at=datetime.now().isoformat()
        )


def export_filename(report: dict) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", report.get("name") or "benchmark").strip("-")
    return f"{name or 'benchmark'}.md"
