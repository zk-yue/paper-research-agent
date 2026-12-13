import json
from types import SimpleNamespace

import llm
from backend import conference_analysis as analysis
from backend import idea_pipeline, idea_service
from backend.retrieval import SearchResults
from backend.schemas import TaskInfo


def paper(pid, title, abstract=""):
    return {
        "conference_paper_id": pid,
        "title": title,
        "url": f"https://example.org/{pid}",
        "abstract": abstract,
        "year": "2026",
    }


class Comparison:
    def invoke(self, messages):
        data = json.loads(messages[1]["content"])
        group, sources = next(iter(data["groups"].items()))
        observed = sources[0]
        response = {
            "observations": [
                {
                    "group": group,
                    "claim": "已有方法的一个实例。",
                    "citations": [{"id": observed["id"], "quote": observed["text"]}],
                },
                {
                    "group": group,
                    "claim": "捏造的结论",
                    "citations": [{"id": observed["id"], "quote": "made up evidence"}],
                },
            ]
        }
        return SimpleNamespace(content=json.dumps(response))


def test_published_and_renamed_preprint_share_an_identity(monkeypatch):
    member = {
        **paper("forum", "Camera-ready title"),
        "abstract_url": "https://arxiv.org/abs/2602.15922v2",
    }
    preprint = {
        **paper("preprint", "Previous title"),
        "pdf_url": "https://arxiv.org/pdf/2602.15922v1.pdf",
    }
    other = paper("different", "Related but independent")
    monkeypatch.setattr(
        analysis, "retrieve_queries", lambda *args, **kwargs: SearchResults([preprint, other])
    )
    external, _ = analysis._external(["robot learning"], [member], 2026)
    assert [p["title"] for p in external] == [other["title"]]


def test_full_directory_counts_and_evidence(monkeypatch):
    from backend import conference_sources

    papers = [
        paper("a", "VLA policies for assembly"),
        paper("b", "New vision-language-action policies"),
        paper("c", "Calibrating gimbals"),
        paper("d", "World action models for navigation"),
        paper("e", "Spectral whisker alignment"),
        paper("f", "Spectral whisker morphology"),
    ]
    papers[0]["doi"] = "10.1000/abc"
    hits = [
        {**paper("ext", "A VLA baseline"), "doi": "10.1000/xyz"},
        {**paper("dup", "Alternate VLA title"), "doi": "https://doi.org/10.1000/abc"},
        {**paper("retracted", "Retracted VLA baseline"), "is_retracted": True},
    ]
    monkeypatch.setattr(analysis, "retrieve_queries", lambda *a, **k: SearchResults(hits))
    monkeypatch.setattr(
        conference_sources,
        "enrich_abstracts",
        lambda papers, progress: [
            {**p, "abstract": "Verified abstract from the authors."} for p in papers
        ],
    )
    monkeypatch.setattr(llm, "get_llm", Comparison)
    trends = analysis.analyze_conference(papers, "CoRL", 2026)
    groups = {row["title"]: row for row in trends["themes"]}
    assert set(groups["视觉语言动作模型"]["paper_ids"]) == {"a", "b"}
    assert groups["世界动作模型"]["paper_ids"] == ["d"]
    assert groups["spectral whisker"]["paper_ids"] == ["e", "f"]
    assert groups["视觉语言动作模型"]["share"] == 2 / 6
    assert trends["classified_count"] == 5
    assert trends["abstract_count"] == len(trends["enriched_papers"]) == 3
    assert trends["unclassified_count"] == 1
    for group in groups.values():
        assert set(p["conference_paper_id"] for p in group["external_evidence"]) <= {"ext"}
    assert "A VLA baseline" in trends["markdown"]
    assert "捏造" not in trends["markdown"]


def test_separate_focus_jobs_freeze_and_reuse_reports(monkeypatch):
    from backend import conference_sources

    wam = paper(
        "a", "World Action Models for planning", "Our action samples improve planning accuracy."
    )
    vla = paper(
        "b", "Vision-language-action policies", "A policy uses images and language together."
    )
    task = TaskInfo(
        id="test",
        search_mode="conference",
        conference_venue="CoRL",
        conference_year=2026,
        status="completed",
        papers=[wam, vla],
        results={"proceedings": {"source_url": "https://example.org"}},
    )
    monkeypatch.setattr(conference_sources, "enrich_abstracts", lambda p, progress: p)
    calls = []

    def search(queries, **kwargs):
        calls.append(queries[0])
        return SearchResults(
            [
                {
                    **paper(
                        "extra",
                        queries[0] + " on a new benchmark",
                        "A held-out evaluation measured accuracy.",
                    ),
                    "published_date": "2024-03-01",
                },
                vla,
                wam,
            ]
        )

    def ask(self, prompt, **data):
        rows = data["groups"]["focus"]
        return {
            "observations": [
                {
                    "group": "focus",
                    "claim": self.focus,
                    "citations": [{"id": p["id"], "quote": p["text"]} for p in rows],
                }
            ]
        }

    def prepare(self, sample, indices):
        assert len(indices) == 1
        return [
            {
                **p,
                "source_level": "abstract",
                "passages": [{"text": p["abstract"], "kind": "abstract"}],
            }
            for p in sample["papers"]
        ]

    monkeypatch.setattr(analysis, "retrieve_queries", search)
    monkeypatch.setattr(idea_pipeline._Run, "ask", ask)
    monkeypatch.setattr(idea_pipeline._Run, "prepare", prepare)
    for focus, expected in (("WAM", wam), ("VLA", vla)):
        state = {
            "task_id": "test",
            "id": focus,
            "focus": focus,
            "candidates": [],
            "status": "running",
        }
        runner = idea_pipeline._Run(task, state, lambda patch: None, lambda: False)
        runner.seed()
        report = state["conference_report"]
        assert report["conference_paper_ids"] == [expected["conference_paper_id"]]
        assert len(report["external_evidence"]) == 1
        assert {p["origin"] for p in runner.sources.values()} == {"proceedings", "external"}
        assert expected["title"] in idea_service.render_markdown(state)
        # A job interrupted between the saved focus report and the seed checkpoint can reuse it.
        state["research"]["completed"] = []
        runner.seed()
    assert calls == ["world action model", "vision language action"]


def test_focus_keeps_all_directory_matches_and_links_edition_themes(monkeypatch):
    from backend import conference_sources

    papers = [
        paper(str(n), f"VLA study {n}", "Explicit evidence on dexterous transfer.")
        for n in range(12)
    ]
    papers.append(paper("late", "DualSpace-VLA: Distinct sensorimotor spaces"))
    trends = {
        "themes": [
            {
                "id": "T02",
                "title": "视觉语言动作模型",
                "count": len(papers),
                "summary": "来自本届目录。",
                "paper_ids": [p["conference_paper_id"] for p in papers],
            }
        ]
    }
    monkeypatch.setattr(conference_sources, "enrich_abstracts", lambda selected, progress: selected)
    external = paper(
        "other",
        "Evaluating VLA data efficiency",
        "We test VLA policies with sparse demonstrations.",
    )
    monkeypatch.setattr(
        analysis, "retrieve_queries", lambda *a, **kw: SearchResults([*papers, external])
    )

    def compare(prompt, **data):
        assert data["trends"][0]["id"] == "T02"
        return {
            "observations": [
                {
                    "group": "focus",
                    "kind": "open_question",
                    "claim": "相同示范数量下能否在灵巧操作任务中复现？",
                    "citations": [{"id": "E1", "quote": "sparse demonstrations"}],
                }
            ]
        }

    report = analysis.analyze_focus(papers, "CoRL", 2026, "VLA", compare, trends=trends)
    assert report["matched_count"] == 13
    assert "late" in report["matched_paper_ids"]
    assert "late" not in report["conference_paper_ids"]
    assert len(report["conference_paper_ids"]) == 12
    assert report["related_themes"][0]["matched_paper_ids"] == report["matched_paper_ids"]
    assert [p["url"] for p in report["external_evidence"]] == [external["url"]]
    assert "相同示范数量" in report["markdown"] and "T02" in report["markdown"]


def test_excerpt_urls_and_verified_levels_are_separate_from_directory_url():
    from backend.survey_evidence import _arxiv_html_url, _source_passages

    p = {
        **paper("1", "An example title", "Detailed abstract evidence."),
        "abstract_url": "https://doi.org/10.48550/arXiv.2402.12345",
    }
    assert _arxiv_html_url(p) == "https://arxiv.org/html/2402.12345"
    assert _source_passages({**p, "citation_id": 1})[0]["url"] == p["abstract_url"]
    row = analysis._excerpts([p], [paper("2", "A title alone")])
    assert row[0]["url"] == p["abstract_url"]
    answer = {
        "observations": [
            {
                "group": "group",
                "kind": "observation",
                "claim": "实验改善。",
                "citations": [{"id": r["id"], "quote": r["text"]} for r in row],
            }
        ]
    }
    result = analysis._observations(lambda *a, **k: answer, {"group": row})
    assert all(o["kind"] == "open_question" for o in result["group"])


def test_interrupted_conference_draft_reuses_report_without_model_mapping(monkeypatch):
    sources = []
    for i in range(20):
        raw = paper(
            str(i), f"Study {i}", f"Exact measurement for setting {i}: we evaluated transfer."
        )
        src = idea_pipeline.from_hit(raw)
        src.update(origin="proceedings" if i < 12 else "external")
        if i < 12:
            src["conference_paper_id"] = str(i)
        sources.append(src)
    sources[-1]["is_retracted"] = True
    report = {
        "observations": [
            {
                "kind": "open_question",
                "claim": "Does transfer depend on the setting?",
                "citations": [
                    {
                        "role": "会内",
                        "title": "Study 11",
                        "quote": "Exact measurement for setting 11",
                    },
                    {
                        "role": "会外",
                        "title": "Study 18",
                        "quote": "Exact measurement for setting 18",
                    },
                ],
            },
            {
                "kind": "observation",
                "claim": "Unsupported observation",
                "citations": [
                    {
                        "role": "会内",
                        "title": "Study 11",
                        "quote": "Unrecorded claim of improvement.",
                    }
                ],
            },
        ],
        "related_themes": [{"id": "T1", "title": "迁移", "count": 13, "matched_paper_ids": ["11"]}],
    }
    state = {
        "focus": "VLA",
        "evidence": sources,
        "candidates": [],
        "conference_report": report,
        "research": {
            "completed": ["seed"],
            "seed_ids": [s["id"] for s in sources],
            "map": [{"map_id": "stale"}],
            "map_batches": {"0": []},
        },
    }
    task = TaskInfo(
        id="test",
        search_mode="conference",
        conference_venue="CoRL",
        conference_year=2026,
        status="completed",
    )
    runner = idea_pipeline._Run(task, state, lambda patch: None, lambda: False)

    def no_mapping(*args, **kwargs):
        raise AssertionError("Conference seed material was already frozen")

    for method in ("prepare", "research_map", "synthesize", "map_papers"):
        monkeypatch.setattr(runner, method, no_mapping)

    def draft(prompt, **matrix):
        assert "至多6个" not in prompt
        rows = list(matrix["evidence"].values())
        assert len(rows) == 8 == len({r["source_id"] for r in rows})
        assert set(r["origin"] for r in rows) == {"proceedings", "external"}
        assert all(r["title"] != "Study 19" for r in rows)
        assert {r["title"] for r in rows} >= {"Study 11", "Study 18"}
        assert all(idea_pipeline.cite(r, runner.sources) for r in rows)
        assert [o["claim"] for o in matrix["focus_observations"]] == [
            report["observations"][0]["claim"]
        ]
        ids = matrix["focus_observations"][0]["evidence_ids"]
        assert [matrix["evidence"][mid]["quote"] for mid in ids] == [
            "Exact measurement for setting 11",
            "Exact measurement for setting 18",
        ]
        assert matrix["themes"][0]["id"] == "T1"
        return {
            "candidates": [
                {
                    **dict.fromkeys(idea_pipeline.DRAFT_FIELDS, "Hypothesis"),
                    "evidence_ids": ids,
                    "queries": ["transfer gap"],
                    "derivation": "Test the mechanism.",
                }
            ]
        }

    monkeypatch.setattr(runner, "ask", draft)
    monkeypatch.setattr(runner, "round", lambda *a: None)
    monkeypatch.setattr(runner, "rank", lambda: None)
    runner.generate()
    assert state["candidates"][0]["conference_theme_ids"] == ["T1"]
    assert state["research"]["map_coverage"]["seed_pool_size"] == 20
    old_ids = [r["map_id"] for r in state["research"]["map"]]
    assert list(runner.conference_matrix(report)["evidence"]) == old_ids
