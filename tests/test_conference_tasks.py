import json
import time

import pytest
from fastapi.testclient import TestClient

import research_client
from backend import idea_service
from backend.app import create_app
from backend.task_manager import task_manager


@pytest.mark.parametrize(
    "fields",
    [
        {"conference_venue": "CoRL"},
        {"conference_year": 2026},
        {"conference_venue": "unknown", "conference_year": 2026},
    ],
)
def test_conference_requires_known_venue_and_edition(fields):
    with TestClient(create_app()) as client:
        response = client.post("/api/tasks", json={"search_mode": "conference", **fields})
        assert response.status_code == 422
        assert not task_manager.list_tasks()


def test_conference_client_topics_reuse_directory_and_recover_independently(
    monkeypatch, capsys, tmp_path
):
    from backend import conference_runner

    calls = []
    failure = {"VLA"}

    def directory(venue, year, progress):
        calls.append(("fetch", venue, year))
        return {
            "source_url": "https://example.org/corl",
            "source_kind": "official_accepted",
            "expected_count": 2,
            "coverage": "complete",
            "papers": [
                {
                    "conference_paper_id": key,
                    "title": title,
                    "url": f"https://example.org/{key}",
                    "year": year,
                }
                for key, title in [("wam", "World Action Models"), ("vla", "DualSpace-VLA")]
            ],
        }

    def trends(rows, venue, year, progress):
        calls.append(("trends", venue, year))
        return {
            "total_papers": len(rows),
            "themes": [],
            "enriched_papers": [
                {
                    **rows[0],
                    "abstract": "Verified WAM abstract",
                    "abstract_source": "arXiv",
                    "abstract_url": "https://arxiv.org/abs/2602.15922",
                }
            ],
            "markdown": "# 本届热点",
        }

    def stage(action, state, snapshot, publish, cancelled):
        assert snapshot.results["conference_trends"]["total_papers"] == 2
        assert snapshot.papers[0].abstract == "Verified WAM abstract"
        assert snapshot.papers[0].abstract_url == "https://arxiv.org/abs/2602.15922"
        assert snapshot.papers[0].url == "https://example.org/wam"
        focus = state["focus"]
        if focus in failure:
            failure.remove(focus)
            raise RuntimeError("模拟单个专题中断")
        return {
            "conference_report": {"focus": focus, "markdown": f"## {focus} 专题报告"},
            "candidates": [],
        }

    monkeypatch.setattr(conference_runner, "fetch_proceedings", directory)
    monkeypatch.setattr(conference_runner, "analyze_conference", trends)
    monkeypatch.setattr(idea_service, "_run_stage", stage)
    with TestClient(create_app()) as client:

        def request(method, url, *, json, timeout, allow_redirects):
            return client.request(method, url, json=json)

        monkeypatch.setattr(research_client.requests, "request", request)

        def command(*args):
            assert research_client.main(["--base-url", "http://testserver", *args]) == 0
            return json.loads(capsys.readouterr().out)

        ref = command(
            "conference",
            "start",
            "corl",
            "2026",
            "--focus",
            "WAM",
            "--focus",
            "VLA",
            "--focus",
            " wam ",
        )
        task_id = ref["task_id"]
        prefix = f"/api/tasks/{task_id}"

        def wait_for(wanted):
            for _ in range(200):
                jobs = client.get(prefix + "/ideas").json()
                if {j["focus"]: j["status"] for j in jobs} == wanted:
                    return {j["focus"]: j["id"] for j in jobs}
                time.sleep(0.01)
            pytest.fail(f"Expected {wanted}, got {jobs}")

        jobs = wait_for({"WAM": "done", "VLA": "failed"})
        assert command("status", task_id)["trends_ready"]
        summary = command("conference", "trends", task_id)
        assert summary["proceedings"]["paper_count"] == 2
        assert summary["proceedings"]["abstract_count"] == 1
        assert "enriched_papers" not in summary["conference_trends"]
        output = tmp_path / "conference.md"
        command("conference", "export", task_id, "-o", str(output))
        assert "本届热点" in output.read_text()
        last = command("papers", task_id, "--offset", "1", "--limit", "1")["papers"]
        assert [(p["number"], p["conference_paper_id"]) for p in last] == [(2, "vla")]
        assert (
            client.post(prefix + "/ideas", json={"focus": " wam "}).json()["idea_id"] == jobs["WAM"]
        )
        command("ideas", "resume", task_id, jobs["VLA"])
        command("ideas", "start", "--task-id", task_id, "--focus", "Tactile")
        after = wait_for({"WAM": "done", "VLA": "done", "Tactile": "done"})
        assert after["WAM"] == jobs["WAM"] and after["VLA"] == jobs["VLA"]
        for focus, idea_id in after.items():
            assert (
                command("ideas", "status", task_id, idea_id)["conference_report"]["focus"] == focus
            )
            assert f"## {focus} 专题报告" in client.get(f"{prefix}/ideas/{idea_id}/export").text
        assert calls == [("fetch", "CoRL", 2026), ("trends", "CoRL", 2026)]
        assert task_manager.get_task(task_id).conference_focuses == ["WAM", "VLA", "Tactile"]


def test_missing_directory_is_reported_without_publishing_trends_or_starting_ideas(monkeypatch):
    from backend import conference_runner

    monkeypatch.setattr(conference_runner, "fetch_proceedings", lambda *args: {"papers": []})
    with TestClient(create_app()) as client:
        task_id = client.post(
            "/api/tasks",
            json={
                "search_mode": "conference",
                "conference_venue": "ICCV",
                "conference_year": 2026,
                "conference_focuses": ["VLA"],
            },
        ).json()["task_id"]
        path = f"/api/tasks/{task_id}"
        for _ in range(100):
            task = client.get(path).json()
            if task["status"] == "failed":
                break
            time.sleep(0.01)
        assert task["status"] == "failed" and "目录" in task["error"]
        assert client.get(path + "/conference/export").status_code == 409
        assert client.get(path + "/ideas").json() == []


def test_conference_optional_focus_and_retry_preserve_edition(monkeypatch):
    from backend.routes import tasks

    async def complete(task_id):
        task_manager.update_task(task_id, status="completed")

    monkeypatch.setattr(tasks, "execute_task", complete)
    with TestClient(create_app()) as client:
        task_id = client.post(
            "/api/tasks",
            json={
                "search_mode": "conference",
                "conference_venue": "Conference on Robot Learning",
                "conference_year": 2026,
            },
        ).json()["task_id"]
        prefix = f"/api/tasks/{task_id}"
        assert client.get(prefix + "/ideas").json() == []
        assert client.post(prefix + "/ideas", json={"focus": " "}).status_code == 400
        new_id = client.post(prefix + "/retry").json()["task_id"]
        new = client.get(f"/api/tasks/{new_id}").json()
        assert new_id != task_id
        assert (new["conference_venue"], new["conference_year"], new["conference_focuses"]) == (
            "CoRL",
            2026,
            [],
        )


def test_saved_conference_result_only_displays_audited_novelty_claims(monkeypatch):
    task = task_manager.create_task(
        search_mode="conference", conference_venue="CoRL", conference_year=2026
    )
    monkeypatch.setattr(
        idea_service,
        "_read",
        lambda path: {
            "id": "version",
            "task_id": task.id,
            "status": "done",
            "conference_report": {"markdown": "独立专题报告"},
            "candidates": [
                {
                    "id": "C01",
                    "title": "待测机制",
                    "rounds": 2,
                    "verdict": "uncertain",
                    "closest_work": [],
                    "rationale": "未经审查的实验结论",
                }
            ],
        },
    )
    with TestClient(create_app()) as client:
        prefix = f"/api/tasks/{task.id}/ideas/version"
        assert "仍待核实" in client.get(prefix).json()["candidates"][0]["rationale"]
        markdown = client.get(prefix + "/export").text
        assert "未经审查的实验结论" not in markdown and "待测机制" in markdown
