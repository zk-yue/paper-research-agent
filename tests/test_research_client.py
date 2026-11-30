import json

from fastapi.testclient import TestClient

import research_client
from backend import review_service, survey_writer
from backend.app import create_app
from backend.routes import tasks
from backend.schemas import PaperInfo
from backend.task_manager import task_manager


def test_client_reuses_task_and_exports_the_numbered_selection(monkeypatch, capsys, tmp_path):
    async def search(task_id):
        task_manager.update_task(
            task_id,
            status="completed",
            papers=[PaperInfo(title=name, relevance_reason="主题匹配") for name in ("A", "B", "C")],
        )

    async def write(task, review, root, invoke, update, cancelled):
        titles = [task.papers[i].title for i in review["paper_indices"]]
        update(content="# 综述\n" + ", ".join(titles) + "\n")

    monkeypatch.setattr(tasks, "execute_task", search)
    monkeypatch.setattr(review_service, "get_llm", object)
    monkeypatch.setattr(survey_writer, "generate_survey", write)
    with TestClient(create_app()) as app:

        def request(method, url, *, json, timeout, allow_redirects):
            return app.request(method, url, json=json, follow_redirects=allow_redirects)

        monkeypatch.setattr(research_client.requests, "request", request)

        def run(*args):
            assert research_client.main(["--base-url", "http://testserver", *args]) == 0
            return json.loads(capsys.readouterr().out)

        submission = run("submit", "触觉", "--year-from", "2024", "--rounds", "5")
        task_id = submission["task_id"]
        assert submission["url"] == f"http://testserver/task/{task_id}"
        task = task_manager.get_task(task_id)
        assert (task.topic, task.year_from, task.search_mode) == ("触觉", 2024, "deep")
        assert task.deep_rounds == 5
        assert run("list")[0]["task_id"] == task_id
        papers = run("papers", task_id)["papers"]
        assert [(p["number"], p["title"]) for p in papers] == [(1, "A"), (2, "B"), (3, "C")]
        assert papers[2]["relevance_reason"] == "主题匹配"
        for invalid in ("0", "4"):
            assert research_client.main(["review", task_id, "--papers", invalid]) == 1
        assert not (task.results or {}).get("custom_reviews")
        capsys.readouterr()
        review_id = run("review", task_id, "--papers", "3", "1", "--language", "en")["review_id"]
        status = run("status", task_id)
        assert status["status"] == "completed" and status["paper_count"] == 3
        assert [(r["id"], r["status"]) for r in status["reviews"]] == [(review_id, "done")]
        assert review_service.get_review(task_id, review_id)["language"] == "en"
        output = tmp_path / "chosen.md"
        run("export", task_id, review_id, "-o", str(output))
        assert output.read_bytes() == "# 综述\nC, A\n".encode()
        assert research_client.main(["export", task_id, "missing", "-o", str(output)]) == 1
        assert output.read_bytes() == "# 综述\nC, A\n".encode()
        assert len(task_manager.tasks) == 1


def test_idea_client_resumes_from_ids_and_preserves_paper_numbers(monkeypatch, capsys, tmp_path):
    import time

    from backend import idea_service

    async def search(task_id):
        task_manager.update_task(
            task_id,
            status="completed",
            papers=[PaperInfo(title=title) for title in ("A", "B", "C")],
        )

    def stage(action, state, task, publish, cancelled):
        if action == "generate":
            return {"candidates": [{"id": "C01", "title": "触觉", "verdict": "shortlisted"}]}
        assert state["selected_id"] == "C01"
        return {"proposal": {"candidate_id": "C01", "markdown": "# 假设\n"}}

    monkeypatch.setattr(tasks, "execute_task", search)
    monkeypatch.setattr(idea_service, "_run_stage", stage)
    with TestClient(create_app()) as app:

        def request(method, url, *, json, timeout, allow_redirects):
            return app.request(method, url, json=json, follow_redirects=allow_redirects)

        monkeypatch.setattr(research_client.requests, "request", request)

        def run(*args):
            assert research_client.main(["ideas", *args]) == 0
            return json.loads(capsys.readouterr().out)

        def completed(ref):
            for _ in range(100):
                state = run("status", ref["task_id"], ref["idea_id"], "--full")
                if state["status"] == "done":
                    return state
                assert state["status"] in {"queued", "running", "waiting"}
                time.sleep(0.01)
            raise AssertionError("test job did not finish")

        ref = run("start", "--topic", "机器人触觉", "--rounds", "4")
        assert task_manager.get_task(ref["task_id"]).deep_rounds == 4
        assert completed(ref)["paper_indices"] == [0, 1, 2]
        selected = run("start", "--task-id", ref["task_id"], "--papers", "3", "1")
        assert completed(selected)["paper_indices"] == [2, 0]
        assert len(run("list", ref["task_id"])) == 2
        ids = (selected["task_id"], selected["idea_id"])
        assert f"/task/{ids[0]}?tab=ideas&idea={ids[1]}" in selected["url"]
        run("deepen", *ids, "C01")
        assert completed(selected)["proposal"]["candidate_id"] == "C01"
        output = tmp_path / "proposal.md"
        assert run("export", *ids, "-o", str(output))["file"] == str(output)
        assert output.read_text() == "# 假设\n"
        assert len(task_manager.tasks) == 1


def test_idea_client_reports_created_task_after_connection_loss(monkeypatch, capsys):
    from requests import Timeout

    responses = iter([{"task_id": "known"}, Timeout("request timed out")])

    def api(*args):
        result = next(responses)
        if isinstance(result, Timeout):
            raise result

        class Reply:
            def json(self):
                return result

        return Reply()

    monkeypatch.setattr(research_client, "api", api)
    assert research_client.main(["ideas", "start", "--topic", "机器人触觉"]) == 1
    assert "ideas list known" in capsys.readouterr().err
