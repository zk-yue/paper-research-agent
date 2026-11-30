import asyncio
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient

from backend import idea_service as ideas
from backend.app import create_app
from backend.schemas import PaperInfo
from backend.task_manager import task_manager


def task_with_papers():
    task = task_manager.create_task(keywords=["robotics"])
    task_manager.update_task(
        task.id, status="completed", papers=[PaperInfo(title="First"), PaperInfo(title="Second")]
    )
    return task


def test_workflow_uses_frozen_inputs_and_serves_markdown(monkeypatch):
    task = task_with_papers()
    operations = []

    def fake_stage(action, state, snapshot, publish, cancelled):
        operations.append(state["operation_id"])
        assert snapshot.id == task.id
        assert [snapshot.papers[i].title for i in state["paper_indices"]] == ["Second"]
        if action == "generate":
            publish(
                {
                    "stage": "evidence",
                    "evidence": [
                        {
                            "id": "S1",
                            "title": "Source",
                            "level": "abstract",
                            "url": "https://example.org/a",
                        }
                    ],
                }
            )
            return {"candidates": [{"id": "i1", "title": "候选", "claim": "hypothesis"}]}
        assert state["selected_id"] == "i1" and state["evidence"]
        return (
            {"proposal": {"markdown": "# proposal\n", "candidate_id": "i1"}}
            if action == "deepen"
            else {}
        )

    monkeypatch.setattr(ideas, "_run_stage", fake_stage)
    with TestClient(create_app()) as client:
        path = f"/api/tasks/{task.id}/ideas"
        assert client.post(path, json={"paper_indices": [-1]}).status_code == 400
        assert client.post(path, json={"paper_indices": [2]}).status_code == 400
        assert client.post(path, json={"paper_indices": [0, 0]}).status_code == 400
        idea_id = client.post(path, json={"paper_indices": [1], "focus": "robot"}).json()["idea_id"]
        detail = f"{path}/{idea_id}"

        def wait_done():
            for _ in range(100):
                state = client.get(detail).json()
                if state["status"] == "done":
                    return state
                assert state["status"] in {"running", "queued"}, state
                time.sleep(0.01)
            pytest.fail("test job timed out")

        assert wait_done()["candidates"][0]["title"] == "候选"
        assert client.get(path).json()[0]["id"] == idea_id
        assert "hypothesis" in client.get(detail + "/export").text
        task_manager.update_task(task.id, papers=[PaperInfo(title="replacement")])
        assert client.post(detail + "/deepen", json={"candidate_id": "other"}).status_code == 400
        assert (
            client.post(detail + "/deepen", json={"candidate_id": "i1"}).json()["idea_id"]
            == idea_id
        )
        wait_done()
        assert client.get(detail + "/export").text == "# proposal\n"
        assert (
            client.post(detail + "/extend", json={"candidate_id": "i1"}).json()["idea_id"]
            == idea_id
        )
        extended = wait_done()
        assert (
            extended["proposal"] is None
            and extended["previous_proposals"][0]["candidate_id"] == "i1"
        )
        assert "# proposal" not in client.get(detail + "/export").text
        assert len(set(operations)) == 3
        assert task_manager.get_task(task.id).results is None


def test_wait_then_cancel_and_resume_same_checkpoint(monkeypatch):
    task = task_manager.create_task(keywords=["robotics"])
    started = Event()
    operation_ids = []

    def fake(action, state, snapshot, publish, cancelled):
        operation_ids.append(state["operation_id"])
        if state.get("checkpoint") == "collected":
            return {"candidates": [{"id": "i", "title": "idea"}]}
        publish({"checkpoint": "collected"})
        started.set()
        while not cancelled():
            time.sleep(0.01)
        return {}

    monkeypatch.setattr(ideas, "_run_stage", fake)

    async def scenario():
        idea_id = ideas.start(task.id)
        job = ideas._jobs[task.id, idea_id][0]
        assert ideas.get_idea(task.id, idea_id)["status"] == "waiting"
        with pytest.raises(ideas.IdeaError, match="仍在运行"):
            ideas.continue_idea(task.id, idea_id, "resume")
        task_manager.update_task(task.id, status="completed", papers=[PaperInfo(title="input")])
        assert await asyncio.to_thread(started.wait, 2)
        assert ideas.idea_is_active(task.id)
        ideas.cancel(task.id, idea_id)
        await job
        state = ideas.get_idea(task.id, idea_id)
        assert state["status"] == "cancelled" and state["checkpoint"] == "collected"
        ideas.continue_idea(task.id, idea_id, "resume")
        await ideas._jobs[task.id, idea_id][0]
        assert ideas.get_idea(task.id, idea_id)["status"] == "done"
        assert len(set(operation_ids)) == 1

    asyncio.run(scenario())


def test_restart_and_failed_source_do_not_resume_silently():
    task = task_manager.create_task(keywords=["robotics"])

    async def scenario():
        idea_id = ideas.start(task.id)
        task_manager.update_task(task.id, status="failed", error="检索失败")
        await ideas._jobs[task.id, idea_id][0]
        assert "检索失败" in ideas.get_idea(task.id, idea_id)["error"]
        ideas._update(ideas._dir(task.id, idea_id), status="running")
        ideas.recover_ideas()
        assert ideas.get_idea(task.id, idea_id)["status"] == "failed"
        assert not ideas.idea_is_active(task.id)

    asyncio.run(scenario())


def test_zero_shortlist_and_corrupted_sibling_allow_export_and_recovery(monkeypatch):
    task = task_with_papers()

    def empty(*args):
        return {"research": {"gaps": ["全文证据不足"]}, "candidates": []}

    monkeypatch.setattr(ideas, "_run_stage", empty)

    async def scenario():
        idea_id = ideas.start(task.id, [])
        await ideas._jobs[task.id, idea_id][0]
        state = ideas.get_idea(task.id, idea_id)
        assert "全文证据不足" in ideas.render_markdown(state)
        broken = ideas._dir(task.id, "broken") / "state.json"
        broken.parent.mkdir()
        broken.write_text("{")
        ideas._update(ideas._dir(task.id, idea_id), status="running")
        ideas.recover_ideas()
        assert [row["id"] for row in ideas.list_ideas(task.id)] == [idea_id]
        assert ideas.get_idea(task.id, idea_id)["status"] == "interrupted"
        with pytest.raises(ideas.IdeaError, match="状态文件"):
            ideas.get_idea(task.id, "broken")

    asyncio.run(scenario())
