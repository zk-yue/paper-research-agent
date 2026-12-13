"""Durable, single-worker idea jobs scoped to a literature search task."""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from threading import Event, RLock

from backend.schemas import TaskInfo
from backend.task_manager import task_manager
from backend.task_paths import get_task_root
from storage import atomic_write_json, contained_path, validate_identifier

logger = logging.getLogger(__name__)
_active = {"queued", "waiting", "running"}
_jobs: dict[tuple[str, str], tuple[asyncio.Task, Event]] = {}
_lock = RLock()
_reserved = {
    "id",
    "task_id",
    "created_at",
    "updated_at",
    "status",
    "action",
    "operation_id",
    "selected_id",
    "focus",
    "paper_indices",
    "frozen",
    "work_dir",
}


class IdeaError(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code


def _now():
    return datetime.now(timezone.utc).isoformat()


def _task(task_id):
    validate_identifier(task_id)
    task = task_manager.get_task(task_id)
    if task is None:
        raise IdeaError(404, "未找到研究任务")
    return task


def _dir(task_id, idea_id):
    return contained_path(get_task_root(task_id), "ideas", validate_identifier(idea_id))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def get_idea(task_id, idea_id):
    _task(task_id)
    path = _dir(task_id, idea_id) / "state.json"
    try:
        state = _read(path)
    except FileNotFoundError as exc:
        raise IdeaError(404, "未找到 Idea 作业") from exc
    except (OSError, ValueError) as exc:
        raise IdeaError(500, "无法读取该 Idea 作业的状态文件") from exc
    if state.get("conference_report") and state.get("candidates"):
        from backend.idea_pipeline import ground_conference_rationale

        for candidate in state["candidates"]:
            ground_conference_rationale(candidate)
    return state


def _save(root, state):
    state["updated_at"] = _now()
    atomic_write_json(root / "state.json", state)


def _update(root, **patch):
    with _lock:
        state = _read(root / "state.json")
        state.update(patch)
        _save(root, state)


def list_ideas(task_id):
    _task(task_id)
    root = contained_path(get_task_root(task_id), "ideas")
    items = []
    for path in root.glob("*/state.json"):
        try:
            state = _read(contained_path(root, path.parent.name, "state.json"))
            if (
                state["id"] != validate_identifier(path.parent.name)
                or state["task_id"] != task_id
                or not isinstance(state["created_at"], str)
            ):
                raise ValueError("Idea 状态与作业目录不匹配")
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Skipping unreadable idea job %s", path, exc_info=True)
            continue
        fields = (
            "id",
            "task_id",
            "status",
            "stage",
            "action",
            "focus",
            "frozen",
            "message",
            "created_at",
            "updated_at",
        )
        items.append({key: state.get(key) for key in fields})
    return sorted(items, key=lambda row: row["created_at"], reverse=True)


def idea_is_active(task_id):
    return any(key[0] == task_id and not job.done() for key, (job, _) in _jobs.items())


def _freeze(task, state, root):
    indices = state["paper_indices"]
    if indices is None:
        indices = list(range(len(task.papers)))
    if any(i < 0 or i >= len(task.papers) for i in indices):
        raise IdeaError(400, "论文编号超出研究任务中的论文范围")
    source = task.model_dump(exclude={"results"})
    source["results"] = {
        key: task.results[key]
        for key in (
            "screening",
            "topic_plan",
            "coverage_status",
            "proceedings",
            "conference_trends",
        )
        if key in (task.results or {})
    }
    atomic_write_json(root / "input.json", source)
    state.update(frozen=True, paper_indices=indices)


def start(task_id, paper_indices=None, focus=""):
    task = _task(task_id)
    if task.status not in {"pending", "running", "completed"}:
        raise IdeaError(409, "原检索任务未成功完成")
    paper_indices = paper_indices or None
    if paper_indices and len(set(paper_indices)) != len(paper_indices):
        raise IdeaError(400, "请提供不重复的论文编号")
    if task.status != "completed" and paper_indices is not None:
        raise IdeaError(409, "检索结果仍可能变化，请在完成后选择论文")
    idea_id = uuid.uuid4().hex[:12]
    root = _dir(task_id, idea_id)
    state = {
        "id": idea_id,
        "task_id": task_id,
        "created_at": _now(),
        "action": "generate",
        "operation_id": uuid.uuid4().hex,
        "focus": focus,
        "paper_indices": paper_indices,
        "frozen": False,
        "selected_id": None,
        "stage": "queued",
        "status": "queued",
        "message": "Idea 作业已创建",
        "candidates": [],
        "evidence": [],
        "proposal": None,
    }
    if task.status == "completed":
        _freeze(task, state, root)
    else:
        state.update(status="waiting", stage="search", message="等待文献检索完成")
    _save(root, state)
    _launch(task_id, idea_id)
    return idea_id


def _launch(task_id, idea_id):
    key = task_id, idea_id
    if key in _jobs and not _jobs[key][0].done():
        raise IdeaError(409, "该 Idea 作业仍在运行")
    event = Event()
    job = asyncio.create_task(_execute(task_id, idea_id, event), name=f"idea-{idea_id}")
    _jobs[key] = job, event

    def finished(done):
        if _jobs.get(key, (None,))[0] is done:
            _jobs.pop(key)
        if not done.cancelled() and done.exception() is not None:
            logger.error("Idea job %s failed: %s", idea_id, done.exception())

    job.add_done_callback(finished)


def _run_stage(action, state, task, publish, cancelled):
    from backend.idea_pipeline import run_stage

    return run_stage(action, state, task, publish, cancelled)


async def _execute(task_id, idea_id, event):
    root = _dir(task_id, idea_id)

    def publish(patch):
        if event.is_set():
            raise InterruptedError("Idea 作业已停止")
        _update(root, **{key: value for key, value in patch.items() if key not in _reserved})

    try:
        state = get_idea(task_id, idea_id)
        if not state["frozen"]:
            while (task := _task(task_id)).status in {"pending", "running"}:
                if event.is_set():
                    raise InterruptedError
                await asyncio.sleep(0.25)
            if task.status != "completed":
                raise ValueError(f"原检索任务未完成：{task.error or task.status}")
            _freeze(task, state, root)
            _save(root, state)
        if event.is_set():
            raise InterruptedError
        task = TaskInfo.model_validate(_read(root / "input.json"))
        if task.id != task_id:
            raise ValueError("Idea 输入快照与所属研究任务不一致")
        _update(
            root, status="running", stage=state["action"], error=None, message="正在执行 Idea 作业"
        )
        state["work_dir"] = str(root)
        patch = await asyncio.to_thread(
            _run_stage, state["action"], state, task, publish, event.is_set
        )
        if event.is_set():
            raise InterruptedError
        final = {key: value for key, value in patch.items() if key not in _reserved}
        final.setdefault("stage", "complete")
        final.setdefault("message", "本轮 Idea 研究已完成")
        _update(root, **final, status="done")
    except Exception as exc:
        if event.is_set():
            _update(root, status="cancelled", message="已停止，阶段记录已保留")
        else:
            _update(root, status="failed", error=str(exc), message=str(exc))


def continue_idea(task_id, idea_id, action, candidate_id=None):
    state = get_idea(task_id, idea_id)
    key = task_id, idea_id
    if key in _jobs and not _jobs[key][0].done():
        raise IdeaError(409, "该 Idea 作业仍在运行")
    if action == "resume":
        if state["status"] not in {"failed", "cancelled", "interrupted"}:
            raise IdeaError(409, "当前状态无需恢复")
    else:
        if state["status"] != "done":
            raise IdeaError(409, "请先完成或恢复当前阶段")
        if not any(item["id"] == candidate_id for item in state["candidates"]):
            raise IdeaError(400, "未找到指定候选")
        if state.get("proposal"):
            state.setdefault("previous_proposals", []).append(
                {
                    "candidate_id": state["selected_id"],
                    "operation_id": state["operation_id"],
                    "proposal": state["proposal"],
                }
            )
        state.update(
            action=action,
            selected_id=candidate_id,
            operation_id=uuid.uuid4().hex,
            proposal=None,
            stage="queued",
        )
    state.update(status="queued", message="已加入执行队列", error=None)
    _save(_dir(task_id, idea_id), state)
    _launch(task_id, idea_id)
    return idea_id


def cancel(task_id, idea_id):
    state = get_idea(task_id, idea_id)
    job = _jobs.get((task_id, idea_id))
    if job and not job[0].done():
        job[1].set()
        _update(_dir(task_id, idea_id), message="正在停止当前操作")
        return get_idea(task_id, idea_id)
    return state


def recover_ideas():
    for task in task_manager.list_tasks():
        for idea in list_ideas(task.id):
            if idea["status"] not in _active:
                continue
            if not idea["frozen"] and task.status in {"failed", "cancelled"}:
                message = f"原检索任务未完成：{task.error or task.status}"
                _update(_dir(task.id, idea["id"]), status="failed", message=message, error=message)
            else:
                _update(
                    _dir(task.id, idea["id"]),
                    status="interrupted",
                    message="服务已重启，可继续此作业",
                )


async def shutdown_ideas():
    jobs = list(_jobs.values())
    for _, event in jobs:
        event.set()
    await asyncio.gather(*(job for job, _ in jobs), return_exceptions=True)


def render_markdown(state):
    proposal = state.get("proposal") or {}
    report = (state.get("conference_report") or {}).get("markdown", "")
    if proposal.get("markdown") and proposal.get("candidate_id") == state.get("selected_id"):
        return "\n\n".join(filter(None, (report, proposal["markdown"])))
    research = state.get("research") or {}
    venues = state.get("venues") or {}
    if not state["candidates"] and not research and not report and state["status"] != "done":
        raise IdeaError(409, "尚无可导出的记录")
    lines = ["# 研究候选", "", f"任务 {state['task_id']} · Idea {state['id']} · {state['status']}"]
    if report:
        lines.extend(["", report])
    if state.get("message"):
        lines.extend(["", state["message"]])
    if state["status"] == "done" and not any(
        c.get("verdict") == "shortlisted" for c in state["candidates"]
    ):
        lines.extend(["", "当前没有通过查重与证据核查的推荐方向。"])
    elif not state["candidates"]:
        lines.extend(["", "本次尚无可列出的候选。"])
    fields = {
        "claim": "假设",
        "derivation": "文献观察与假设的联系",
        "mechanism": "方法",
        "baseline": "对照方法",
        "experiment": "验证实验",
        "metrics": "指标",
        "resources": "资源",
        "rationale": "依据",
        "counterargument": "最强反对意见",
        "significance": "研究价值",
        "selection_note": "入围判断",
        "verdict": "判断",
    }
    verdict_order = {"shortlisted": 0, "uncertain": 1, "rejected": 2}
    ordered = sorted(
        state["candidates"],
        key=lambda c: (verdict_order.get(c.get("verdict"), 3), -c.get("priority", 0), c["id"]),
    )
    for item in ordered:
        lines.extend(["", f"## {item['id']} · {item['title']}", ""])
        for key, label in fields.items():
            if item.get(key):
                lines.append(f"- **{label}**　{item[key]}")
        for key, label in (("objections", "证据审查"), ("evidence_deficits", "待核实")):
            lines.extend(f"- **{label}**　{note}" for note in item.get(key, []))
        for v in item.get("venue_matches", []):
            paper = v["paper"]
            lines.append(
                f"- **投稿定位**　[{v['name']}]({v['scope_url']}) · "
                f"[{paper['title']}]({paper['url']})。{v['reason']}"
            )
        for source in item.get("closest_work", []):
            location = source.get("section") or source.get("level") or ""
            lines.extend(
                [
                    "",
                    f"- {source['title']} {source.get('url', '')} ({location})",
                    f"  {source.get('comparison', '')}",
                    f"  > {source.get('quote', '')}",
                ]
            )
        if item.get("inspiration"):
            lines.extend(["", "### 假设的文献依据", ""])
            for source in item["inspiration"]:
                lines.extend(
                    [
                        f"- {source['map_id']} · [{source['title']}]({source['url']}) "
                        f"（{source['level']}，{source['passage_id']}）",
                        f"  > {source['quote']}",
                    ]
                )
    gaps = list(dict.fromkeys([*research.get("gaps", []), *venues.get("gaps", [])]))
    if gaps:
        lines.extend(["", "## 调研缺口", "", *(f"- {gap}" for gap in gaps)])
    if research.get("map"):
        lines.extend(["", "## 研究地图", ""])
        for item in research["map"]:
            label = f"{item['map_id']} · " if item.get("map_id") else ""
            lines.extend(
                [
                    f"- {label}{item['title']} {item.get('url', '')}",
                    f"  {item.get('problem', '')} {item.get('method', '')} {item.get('limitation', '')}",
                    f"  {item.get('evaluation', '')}",
                    *[f"  {item[k]}" for k in ("conditions", "finding", "failure") if item.get(k)],
                    f"  > {item.get('quote', '')}",
                ]
            )
    if state.get("evidence"):
        lines.extend(["", "## 本轮证据来源", ""])
        for item in state["evidence"]:
            lines.append(
                f"- {item['id']} · {item['title']} ({item['level']}) {item.get('url', '')}"
            )
    return "\n".join(lines) + "\n"
