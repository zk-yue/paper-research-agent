import time

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.benchmark_follow import (
    follow_benchmark,
    judge_paper,
    merge_model_profile,
    parse_html,
    parse_source,
    phrase_in,
    profile_from_sources,
)
from backend.task_manager import task_manager

PAGE = """
<html><head><title>UniVTAC</title></head><body>
<h1>UniVTAC: A Unified Simulation Platform</h1>
<p>arXiv:2602.10093</p>
<h2>Simulation Experiments</h2>
<table>
<tr><th>Method</th><th>Lift Bottle</th><th>Insert Tube</th><th>Avg</th></tr>
<tr><td>ACT + UniVTAC</td><td>71.0%</td><td>56.0%</td><td>48.0%</td></tr>
<tr><td>VITaL</td><td>72.0%</td><td>34.0%</td><td>40.5%</td></tr>
</table>
<h2>Real-World Experiments</h2>
<table>
<tr><th>Task</th><th>Vision Only</th><th>Vision + UniVTAC</th><th>Gain</th></tr>
<tr><td>Insert Tube</td><td>55.0%</td><td>85.0%</td><td>+30.0%</td></tr>
</table>
</body></html>
"""

TABLE = """
<p>We report UniVTAC simulation results for the same tasks.</p>
<table>
<tr><th>Method</th><th>Lift Bottle</th><th>Insert Tube</th></tr>
<tr><td>Ours</td><td>80.0%</td><td>40.0%</td></tr>
</table>
"""

SEED = {
    "title": "UniVTAC: A Unified Simulation Platform",
    "paper_id": "2602.10093",
    "openalex_id": "https://openalex.org/W1",
    "abstract": "We introduce UniVTAC.",
    "year": "2026",
    "url": "https://arxiv.org/abs/2602.10093",
}


def test_source_parser_accepts_page_arxiv_and_title():
    page = parse_source("https://univtac.github.io/")
    assert page["url"] == "https://univtac.github.io/" and not page["arxiv_id"]
    arxiv = parse_source("arXiv:2602.10093")
    assert arxiv["arxiv_id"] == "2602.10093" and not arxiv["title"]
    assert parse_source("Visuo-tactile benchmark")["title"] == "Visuo-tactile benchmark"


def test_name_match_does_not_cross_word_boundaries():
    assert phrase_in("policies on UniVTAC", "UniVTAC")
    assert not phrase_in("SuperUniVTAC reports 99.0%", "UniVTAC")


def test_project_page_keeps_simulation_and_real_scores_separate():
    document = parse_html(PAGE)
    profile = profile_from_sources(
        document["title"], document["text"], document["tables"], all_tables=True
    )
    assert profile["name"] == "UniVTAC"
    scores = {(item["setting"], item["task"], item["method"]): item["value"] for item in profile["results"]}
    assert scores[("simulation", "Lift Bottle", "VITaL")] == "72.0%"
    assert scores[("simulation", "Insert Tube", "ACT + UniVTAC")] == "56.0%"
    assert scores[("real", "Insert Tube", "Vision + UniVTAC")] == "85.0%"
    assert "Avg" not in {item["task"] for item in profile["results"]}
    assert all(item["method"] != "Gain" for item in profile["results"])


def test_comparisons_use_the_matching_setting_and_ignore_unaligned_numbers():
    document = parse_html(PAGE)
    profile = profile_from_sources(
        "UniVTAC: A Unified Simulation Platform", document["text"], document["tables"], all_tables=True
    )
    higher = judge_paper(
        {
            "title": "Simulation follow-up",
            "abstract": "On UniVTAC, Lift Bottle reaches 90.0% in simulation.",
            "channels": ["name"],
        },
        SEED,
        profile,
    )
    assert higher["relation"] == "evaluated"
    assert higher["beats"] == "higher"
    assert higher["evidence"][0]["comparisons"][0]["seed_best"] == "72.0%"

    real = judge_paper(
        {
            "title": "Real follow-up",
            "abstract": "On UniVTAC, Insert Tube reaches 90.0% in the real world.",
            "channels": ["name"],
        },
        SEED,
        profile,
    )
    assert real["evidence"][0]["comparisons"][0]["seed_best"] == "85.0%"

    ambiguous = judge_paper(
        {
            "title": "Unspecified follow-up",
            "abstract": "On UniVTAC, Insert Tube reaches 90.0% success.",
            "channels": ["name"],
        },
        SEED,
        profile,
    )
    assert ambiguous["relation"] == "evaluated"
    assert ambiguous["beats"] == "unknown"


def test_one_sentence_can_score_several_tasks_without_using_the_baseline_percent():
    profile = {
        "name": "UniVTAC",
        "aliases": ["UniVTAC"],
        "tasks": ["Pull-out Key", "Lift Can"],
        "results": [
            {"task": "Pull-out Key", "setting": "simulation", "value": "47.0%", "method": "VITaL", "quote": "VITaL key"},
            {"task": "Lift Can", "setting": "simulation", "value": "29.0%", "method": "ACT + UniVTAC", "quote": "ACT can"},
        ],
    }
    row = judge_paper(
        {
            "title": "Astra",
            "abstract": "Adding tactile input improves four UniVTAC tasks: Pull-out Key increases from 30% to 90%, Lift Can from 80% to 100%.",
            "channels": ["name"],
        },
        SEED,
        profile,
    )
    assert row["beats"] == "higher"
    scores = {item["task"]: item["follower_value"] for item in row["evidence"][0]["comparisons"]}
    assert scores == {"Pull-out Key": "90%", "Lift Can": "100%"}
    dropped = judge_paper(
        {
            "title": "Ablation",
            "abstract": "Skipping the first stage lowers success on UniVTAC: Lift Bottle drops from 91% to 27%.",
            "channels": ["name"],
        },
        SEED,
        {
            "name": "UniVTAC",
            "aliases": ["UniVTAC"],
            "tasks": ["Lift Bottle"],
            "results": [
                {
                    "task": "Lift Bottle",
                    "setting": "simulation",
                    "value": "72.0%",
                    "method": "VITaL",
                    "quote": "VITaL bottle",
                }
            ],
        },
    )
    assert dropped["evidence"][0]["comparisons"][0]["follower_value"] == "91%"
    listed = judge_paper(
        {
            "title": "Ablation list",
            "abstract": (
                "On UniVTAC, Lift Bottle drops from 91% to 27%, Pull-out Key from 92% to 72%, "
                "and the eight-task average falls from 83.4% to 65.8%."
            ),
            "channels": ["name"],
        },
        SEED,
        {
            "name": "UniVTAC",
            "aliases": ["UniVTAC"],
            "tasks": ["Lift Bottle", "Pull-out Key"],
            "results": [
                {"task": "Lift Bottle", "setting": "simulation", "value": "72.0%", "method": "VITaL", "quote": "bottle"},
                {"task": "Pull-out Key", "setting": "simulation", "value": "47.0%", "method": "VITaL", "quote": "key"},
            ],
        },
    )
    listed_scores = {item["task"]: item["follower_value"] for item in listed["evidence"][0]["comparisons"]}
    assert listed_scores == {"Lift Bottle": "91%", "Pull-out Key": "92%"}


def test_a_percent_near_the_name_is_not_a_benchmark_result_without_a_task_or_success_rate():
    profile = {"name": "UniVTAC", "aliases": ["UniVTAC"], "tasks": ["Lift Bottle"], "results": []}
    row = judge_paper(
        {
            "title": "Unrelated table",
            "abstract": "UniVTAC " + " ".join(f"T{i} {i}.0%" for i in range(40)),
            "channels": ["name"],
        },
        SEED,
        profile,
    )
    assert row["relation"] == "mentions"


def test_model_profile_drops_names_and_numbers_absent_from_the_source():
    text = "UniVTAC reports 71.0% on Lift Bottle during simulation experiments."
    profile = {"name": "UniVTAC", "aliases": ["UniVTAC"], "tasks": [], "results": []}
    merged = merge_model_profile(
        profile,
        {
            "name": "TactileBenchmark",
            "aliases": ["tactile", "UniVTAC Benchmark"],
            "results": [
                {
                    "method": "Ours",
                    "task": "Lift Bottle",
                    "value": "99.0%",
                    "quote": "UniVTAC reports 99.0% on Lift Bottle",
                },
                {
                    "method": "Ours",
                    "task": "Lift Bottle",
                    "value": "71.0%",
                    "quote": "UniVTAC reports 71.0% on Lift Bottle",
                },
            ],
        },
        text,
    )
    assert merged["name"] == "UniVTAC"
    assert "tactile" not in {alias.casefold() for alias in merged["aliases"]}
    assert [item["value"] for item in merged["results"]] == ["71.0%"]


def test_follow_counts_grounded_results_and_keeps_citations_separate():
    document = parse_html(TABLE)

    def fetch_page(url):
        assert url == "https://univtac.github.io/"
        parsed = parse_html(PAGE)
        parsed["warnings"] = []
        return parsed

    def lookup(parsed):
        assert parsed["arxiv_id"] == "2602.10093"
        return {"paper": dict(SEED), "warnings": []}

    def search(queries, year_from):
        assert year_from == 2026 and '"UniVTAC"' in queries
        return {
            "papers": [
                dict(SEED),
                {
                    "title": "SuperUniVTAC reports 99.0% on Lift Bottle",
                    "abstract": "A different name.",
                    "year": "2026",
                },
                {
                    "title": "Sentence follower",
                    "abstract": "On UniVTAC, Lift Bottle reaches 90.0% in simulation.",
                    "year": "2026",
                    "url": "https://arxiv.org/abs/2603.00001",
                },
                {
                    "title": "Table follower",
                    "abstract": "We test on UniVTAC.",
                    "year": "2026",
                    "url": "https://arxiv.org/abs/2603.00002",
                },
                {"title": "Name only", "abstract": "We discuss UniVTAC but report no score here.", "year": "2026"},
            ],
            "diagnostics": [],
            "warnings": [],
        }

    def citing(openalex_id, year_from):
        assert openalex_id.endswith("W1") and year_from == 2026
        return {
            "papers": [
                {
                    "title": "Citation only",
                    "abstract": "Tactile grasping without the benchmark name.",
                    "openalex_id": "https://openalex.org/W9",
                    "year": "2026",
                }
            ],
            "total": 4,
            "truncated": True,
            "warnings": [],
        }

    def read_fulltext(paper):
        if paper.get("title") == "Table follower":
            return {"text": document["text"], "tables": document["tables"], "status": "fulltext"}
        return {"text": "", "tables": [], "status": "unavailable"}

    report = follow_benchmark(
        "https://univtac.github.io/",
        2026,
        io={
            "fetch_page": fetch_page,
            "lookup": lookup,
            "search": search,
            "citing": citing,
            "read_fulltext": read_fulltext,
            "complete_profile": lambda profile, title, text: profile,
        },
    )
    by_title = {row["title"]: row for row in report["rows"]}
    assert "UniVTAC: A Unified Simulation Platform" not in by_title
    assert "SuperUniVTAC reports 99.0% on Lift Bottle" not in by_title
    assert by_title["Sentence follower"]["beats"] == "higher"
    assert by_title["Table follower"]["beats"] == "mixed"
    assert by_title["Table follower"]["evidence_level"] == "fulltext"
    assert by_title["Name only"]["relation"] == "mentions"
    assert by_title["Citation only"]["relation"] == "cites_only"
    assert report["coverage"]["citation_truncated"]
    assert "施引超过本次上限" in report["markdown"]


def _wait(client, task_id):
    for _ in range(100):
        task = client.get(f"/api/tasks/{task_id}").json()
        if task["status"] in {"completed", "failed"}:
            return task
        time.sleep(0.01)
    pytest.fail("benchmark task did not finish")


def test_benchmark_task_exports_report_and_rejects_a_blank_source(monkeypatch):
    from backend import benchmark_runner

    def fake(source, year_from, progress):
        progress("resolve", "识别")
        progress("report", "整理")
        return {
            "name": "UniVTAC",
            "source": source,
            "seed": {"title": "UniVTAC", "url": "https://arxiv.org/abs/2602.10093", "year": "2026"},
            "aliases": ["UniVTAC"],
            "tasks": [],
            "seed_results": [],
            "rows": [
                {
                    "title": "Sentence follower",
                    "authors": "A",
                    "year": "2026",
                    "url": "https://arxiv.org/abs/2603.00001",
                    "paper_id": "2603.00001",
                    "relation": "evaluated",
                    "channels": ["name"],
                    "evidence_level": "abstract",
                    "beats": "higher",
                    "evidence": [{"quote": "On UniVTAC, Lift Bottle reaches 90.0%.", "comparisons": []}],
                }
            ],
            "coverage": {
                "queries": ['"UniVTAC"'],
                "name_hits": 1,
                "citation_total": 0,
                "citation_returned": 0,
                "citation_truncated": False,
                "candidates": 1,
                "fulltext_checked": 0,
                "fulltext_unavailable": 0,
                "warnings": [],
            },
            "markdown": "# UniVTAC\n\nSentence follower\n",
        }

    monkeypatch.setattr(benchmark_runner, "follow_benchmark", fake)
    with TestClient(create_app()) as client:
        rejected = client.post("/api/tasks", json={"search_mode": "benchmark", "benchmark_source": "  "})
        assert rejected.status_code == 422
        task_id = client.post(
            "/api/tasks",
            json={"search_mode": "benchmark", "benchmark_source": " https://univtac.github.io/ ", "year_from": 2026},
        ).json()["task_id"]
        task = _wait(client, task_id)
        assert task["status"] == "completed"
        assert task["topic"] == "UniVTAC"
        assert task["papers"][0]["relevance_evidence"].startswith("On UniVTAC")
        exported = client.get(f"/api/tasks/{task_id}/benchmark/export")
        assert exported.status_code == 200
        assert "Sentence follower" in exported.text
        assert task_manager.get_task(task_id).benchmark_source == "https://univtac.github.io/"


def test_benchmark_failure_is_reported_without_a_report(monkeypatch):
    from backend import benchmark_runner

    def fail(source, year_from, progress):
        progress("resolve", "识别")
        raise ValueError("未能识别 benchmark 名称")

    monkeypatch.setattr(benchmark_runner, "follow_benchmark", fail)
    with TestClient(create_app()) as client:
        task_id = client.post(
            "/api/tasks",
            json={"search_mode": "benchmark", "benchmark_source": "https://example.org/bench"},
        ).json()["task_id"]
        task = _wait(client, task_id)
        assert task["status"] == "failed"
        assert "未能识别" in task["error"]
        assert client.get(f"/api/tasks/{task_id}/benchmark/export").status_code == 409
