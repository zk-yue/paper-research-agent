"""Exercise real state transitions with deterministic offline scholarly inputs."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from backend import idea_pipeline as pipeline
from backend import idea_service, idea_venues
from backend.retrieval import SearchResults
from backend.schemas import PaperInfo, TaskInfo

TEXT = "We measured slip during tabletop manipulation with tactile sensors."


class Model:
    def __init__(self):
        self.corrupt = False

    def invoke(self, messages):
        sys = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        if "绘制领域研究地图" in sys:
            val = {"rows": [self.citation(p) for p in data["papers"] if p["passages"]]}
        elif "提出至多6个" in sys:
            val = {
                "candidates": [
                    {
                        **dict.fromkeys(pipeline.DRAFT_FIELDS, "机器人滑动"),
                        "queries": ["slip tactile"],
                        "evidence_ids": list(data["evidence"])[:1],
                        "derivation": "用已有打滑测量验证新的触觉反馈假设。",
                        "title": f"Idea {i}",
                    }
                    for i in range(8)
                ]
            }
        elif "引用补检结果" in sys:
            val = {"source_ids": [p["source_id"] for p in data["references"]]}
        elif "反方审稿人" in sys:
            val = {"source_ids": [p["source_id"] for p in data["papers"]]}
        elif "对照候选机制" in sys:
            val = {
                "verdict": "shortlisted",
                "priority": 5,
                "rationale": "需检验传感器噪声",
                "closest_work": [self.citation(p) for p in data["papers"] if p["passages"]],
                "next_queries": [
                    "old tactile" if len(data["previous_queries"]) == 1 else "older feedback"
                ],
            }
        elif "独立核对" in sys:
            val = {"supported": [w["number"] for w in data["comparisons"]], "objections": []}
        elif "最强反方意见" in sys:
            val = {
                "counterargument": "环境变化可能吞噬效应",
                "significance": "控制打滑",
                "venue_matches": [{"id": "RSS", "paper_title": "Real", "reason": "机器人实验"}],
            }
        elif "形成可执行" in sys:
            val = dict.fromkeys(
                (
                    "summary",
                    "hypothesis",
                    "mechanism",
                    "minimal_experiment",
                    "go_no_go",
                    "full_experiment",
                    "requirements",
                    "risks",
                ),
                "先测量并验证",
            )
            val["venue_matches"] = [
                {"id": "RSS", "paper_title": "Missing", "reason": "无来源"},
                {"id": "RSS", "paper_title": "Real", "reason": "真实近邻"},
            ]
        else:
            raise AssertionError(sys)
        return SimpleNamespace(content=json.dumps(val, ensure_ascii=False))

    def citation(self, paper):
        p = paper["passages"][0]
        return {
            "source_id": paper["source_id"],
            "passage_id": p["passage_id"],
            "quote": "Fabricated slip evidence" if self.corrupt else p["text"],
            "comparison": "同为桌面试验，泛化性待验证",
            "overlap": "related",
            "method": "触觉检测",
        }


@pytest.fixture
def scenario(monkeypatch):
    model = Model()
    calls = []
    task = TaskInfo(
        id="test",
        status="completed",
        topic="机器人触觉",
        papers=[PaperInfo(title="Seed systems", url="https://example.test/seed")],
    )

    def prepare(task, selection, **kwargs):
        return [
            {
                **task["papers"][i],
                "source_level": "fulltext",
                "passages": [{"kind": "method", "section": "Methods", "text": TEXT}],
            }
            for i in selection
        ]

    def search(queries, **kwargs):
        assert kwargs["year_from"] == 1900
        calls.extend(queries)
        return SearchResults(
            [
                {
                    "title": "A distinct robotic experiment",
                    "url": "https://example.test/other",
                    "abstract": TEXT,
                }
            ],
            diagnostics=[{"status": "success", "source": "openalex", "query": queries[0]}],
        )

    monkeypatch.setattr(pipeline, "prepare_evidence", prepare)
    monkeypatch.setattr(pipeline, "retrieve_references", lambda *a, **kw: SearchResults())
    monkeypatch.setattr(pipeline, "retrieve_citing_works", lambda *a, **kw: SearchResults())
    monkeypatch.setattr(pipeline, "retrieve_queries", search)

    def idea_model(*, for_ideas):
        assert for_ideas
        return model

    monkeypatch.setattr(pipeline, "get_llm", idea_model)
    monkeypatch.setattr(
        idea_venues,
        "venue_context",
        lambda *a: {
            "venues": [
                {
                    "id": "RSS",
                    "name": "RSS",
                    "scope_url": "https://example.test/rss",
                    "papers": [{"title": "Real", "url": "https://example.test/real"}],
                }
            ],
            "gaps": [],
        },
    )
    return task, model, calls


def test_round_budgets_grounding_and_selective_extension(scenario):
    task, model, calls = scenario
    state = {"paper_indices": [0]}

    def run(action):
        return pipeline.run_stage(action, state, task, lambda patch: None, lambda: False)

    run("generate")
    assert calls == ["slip tactile", "old tactile"]
    assert len(state["candidates"]) == 6
    assert [c["verdict"] for c in state["candidates"]] == ["shortlisted"] * 3 + ["uncertain"] * 3
    assert len(state["evidence"]) == 2
    assert state["research"]["map"][0]["quote"] == TEXT
    state.update(selected_id="C02", operation_id="op")
    run("deepen")
    assert (
        "真实近邻" in state["proposal"]["markdown"]
        and "Missing" not in state["proposal"]["markdown"]
    )
    run("extend")
    assert [c["rounds"] for c in state["candidates"]] == [2, 3, 2, 2, 2, 2]
    assert state["proposal"] is None
    run("extend")  # re-enter the same persisted operation after interruption
    assert calls == ["slip tactile", "old tactile", "older feedback"]
    assert len(state["research"]["queries"]) == 13


def test_failure_and_interruption_reuse_checkpoints(scenario):
    task, model, calls = scenario
    saved = {}

    def checkpoint(patch):
        saved.update(deepcopy(patch))
        if any(q["query"] == "slip tactile" for q in patch["research"]["queries"]):
            raise InterruptedError

    with pytest.raises(InterruptedError):
        pipeline.run_stage("generate", {"paper_indices": [0]}, task, checkpoint, lambda: False)
    model.corrupt = True
    state = {"paper_indices": [0], **saved}
    pipeline.run_stage("generate", state, task, lambda patch: None, lambda: False)
    assert calls.count("slip tactile") == 1
    assert all(c["verdict"] == "uncertain" and not c["closest_work"] for c in state["candidates"])
    with pytest.raises(InterruptedError):
        pipeline.run_stage(
            "deepen", {**state, "selected_id": "C01"}, task, lambda patch: None, lambda: True
        )


def test_verified_duplicate_survives_later_omission(scenario, monkeypatch):
    task, model, calls = scenario
    initial = model.invoke

    def reply(messages):
        raw = initial(messages)
        if "对照候选机制" in messages[0]["content"]:
            result = json.loads(raw.content)
            if len(json.loads(messages[1]["content"])["previous_queries"]) == 1:
                result["closest_work"][0]["overlap"] = "duplicate"
            else:
                result["closest_work"] = []
            raw.content = json.dumps(result)
        return raw

    monkeypatch.setattr(model, "invoke", reply)
    state = {"paper_indices": [0]}
    pipeline.run_stage("generate", state, task, lambda patch: None, lambda: False)
    state.update(operation_id="verify-dup", selected_id="C01")
    pipeline.run_stage("extend", state, task, lambda patch: None, lambda: False)
    assert state["candidates"][0]["verdict"] == "rejected"
    assert state["candidates"][0]["closest_work"][0]["overlap"] == "duplicate"


def test_new_round_can_repair_partial_source_availability(scenario, monkeypatch):
    task, model, calls = scenario
    task.results = {"coverage_status": "partial_sources"}
    original = pipeline.retrieve_queries

    def retrieve(queries, **kwargs):
        result = original(queries, **kwargs)
        result.diagnostics.append(
            {"source": "arxiv", "status": "success" if queries == ["older feedback"] else "error"}
        )
        return result

    monkeypatch.setattr(pipeline, "retrieve_queries", retrieve)
    state = {"paper_indices": [0]}
    pipeline.run_stage("generate", state, task, lambda patch: None, lambda: False)
    assert state["research"]["parent_coverage"] == "partial_sources"
    assert all(c["verdict"] == "uncertain" for c in state["candidates"])
    state.update(operation_id="targeted", selected_id="C01")
    pipeline.run_stage("extend", state, task, lambda patch: None, lambda: False)
    assert state["candidates"][0]["verdict"] == "shortlisted"
    assert state["candidates"][0]["venue_matches"][0]["id"] == "RSS"


def test_nearest_work_references_enter_comparison_once_with_global_cache(scenario, monkeypatch):
    task, model, calls = scenario
    search = pipeline.retrieve_queries
    traced = []

    def with_references(*args, **kwargs):
        hits = search(*args, **kwargs)
        hits[0].update(openalex_id="W123", referenced_works=["https://openalex.org/W456"])
        return hits

    def trace(seeds, year_from, *, limit, budget_seconds, selected=False):
        if not selected:
            return SearchResults()  # original task seeds lack citation metadata
        assert any(p["openalex_id"] == "W123" for p in seeds if p.get("referenced_works"))
        assert year_from == 1900 and limit == 8 and len(seeds) <= 2
        traced.append(tuple(p["id"] for p in seeds))
        return SearchResults(
            [
                {
                    "title": "Earlier foundational work",
                    "abstract": TEXT,
                    "url": "https://example.test/ancestor",
                }
            ],
            diagnostics=[{"source": "openalex", "status": "success", "variant": "references"}],
        )

    monkeypatch.setattr(pipeline, "retrieve_queries", with_references)
    monkeypatch.setattr(pipeline, "retrieve_references", trace)
    state = {"paper_indices": [0]}
    pipeline.run_stage("generate", state, task, lambda patch: None, lambda: False)
    assert len(traced) == 1
    assert any(
        w["title"] == "Earlier foundational work" for w in state["candidates"][0]["closest_work"]
    )
    assert state["research"]["nearest_references"]["C02/1"]["cached"]
    assert state["candidates"][0]["query_budget"]["per_round"]["2"] == {
        "query_limit": 4,
        "queries_used": 1,
        "queries_remaining": 0,
        "reference_lookups_remaining": 0,
        "reference_limit": 8,
        "finished": True,
    }


def test_grounded_abstention_is_a_completed_outcome(scenario, monkeypatch):
    task, model, calls = scenario
    original = model.invoke

    def abstain(messages):
        if "提出至多6个" in messages[0]["content"]:
            return SimpleNamespace(content='{"candidates":[],"gap":"缺少接触力对照条件"}')
        return original(messages)

    monkeypatch.setattr(model, "invoke", abstain)
    result = pipeline.run_stage(
        "generate", {"paper_indices": [0]}, task, lambda _: None, lambda: False
    )
    assert result["candidates"] == [] and not calls
    assert "缺少接触力对照条件" in result["research"]["gaps"]


def test_forward_citation_rejects_hypothesis_after_resume(scenario, monkeypatch):
    task, model, _ = scenario
    forward_title = "Follow-up study reproducing the proposed mechanism"
    neighbor = pipeline.retrieve_queries

    def search(*args, **kwargs):
        result = neighbor(*args, **kwargs)
        result[0]["openalex_id"] = "W123"
        return result

    forward_calls = []

    def citing(seeds, year_from, **kwargs):
        assert any(s.get("openalex_id") == "W123" for s in seeds)
        assert kwargs["selected"] and kwargs["limit"] == 8
        forward_calls.append([s["id"] for s in seeds])
        return SearchResults(
            [{"title": forward_title, "abstract": TEXT, "url": "https://example.test/followup"}],
            diagnostics=[{"source": "openalex", "variant": "citing", "status": "success"}],
        )

    invoke = model.invoke

    def reply(messages):
        response = invoke(messages)
        if "对照候选机制" in messages[0]["content"]:
            data = json.loads(messages[1]["content"])
            duplicate = next(p["source_id"] for p in data["papers"] if p["title"] == forward_title)
            result = json.loads(response.content)
            for item in result["closest_work"]:
                if item["source_id"] == duplicate:
                    item["overlap"] = "duplicate"
            response.content = json.dumps(result)
        return response

    monkeypatch.setattr(pipeline, "retrieve_queries", search)
    monkeypatch.setattr(pipeline, "retrieve_citing_works", citing)
    monkeypatch.setattr(model, "invoke", reply)
    snapshot = {}

    def checkpoint(patch):
        snapshot.update(deepcopy(patch))
        trace = patch["research"].get("nearest_references", {}).get("C01/1", {})
        if "citing" in trace.get("directions", {}):
            raise InterruptedError

    with pytest.raises(InterruptedError):
        pipeline.run_stage("generate", {}, task, checkpoint, lambda: False)
    assert len(forward_calls) == 1 and snapshot["candidates"][0]["closest_work"] == []
    pipeline.run_stage("generate", snapshot, task, lambda _: None, lambda: False)
    idea = snapshot["candidates"][0]
    duplicate = next(w for w in idea["closest_work"] if w["title"] == forward_title)
    assert duplicate["overlap"] == "duplicate" and idea["verdict"] == "rejected"
    traces = snapshot["research"]["nearest_references"]
    assert duplicate["source_id"] in traces["C01/1"]["directions"]["citing"]["source_ids"]
    assert traces["C02/1"]["cached"] and len(forward_calls) == 1


@pytest.mark.parametrize("legacy", [False, True], ids=["fresh", "legacy-map-checkpoint"])
def test_missing_map_sources_are_retried_once_and_accounted_for(scenario, monkeypatch, legacy):
    task, model, _ = scenario
    papers = [
        pipeline.from_hit({"title": name, "abstract": TEXT if name != "D" else ""})
        for name in "ABCD"
    ]
    mapped_calls = []

    def reply(messages):
        batch = json.loads(messages[1]["content"])["papers"]
        mapped_calls.append([p["title"] for p in batch])
        rows = [model.citation(p) for p in batch if p["title"] == batch[0]["title"]]
        return SimpleNamespace(content=json.dumps({"rows": rows}))

    monkeypatch.setattr(model, "invoke", reply)
    state = {"evidence": papers}
    if legacy:
        first = papers[0]
        item = model.citation(pipeline.prompt_records([first])[0])
        row = pipeline.cite(item, {first["id"]: first})
        state["research"] = {"map_batches": {"0": [row]}}
    run = pipeline._Run(task, state, lambda _: None, lambda: False)
    rows = run.research_map()
    assert [r["title"] for r in rows] == ["A", "B"]
    assert run.research["map_coverage"] == {
        "selected": 4,
        "available": 3,
        "mapped": 2,
        "missing": 2,
        "metadata_only": 1,
        "missing_source_ids": [papers[i]["id"] for i in (2, 3)],
        "metadata_only_source_ids": [papers[3]["id"]],
    }
    assert any("有 2 篇未取得" in message for message in run.research["gaps"])
    pipeline._Run(task, state, lambda _: None, lambda: False).research_map()
    assert mapped_calls == ([["B", "C"]] if legacy else [["A", "B", "C"], ["B", "C"]])


def test_missing_theme_member_is_repaired_before_synthesis_is_checkpointed(scenario, monkeypatch):
    task, model, _ = scenario
    corrections = []

    def reply(messages):
        data = json.loads(messages[1]["content"])
        corrections.append(data.get("correction"))
        members = list(data["evidence"]) if data.get("correction") else ["M1"]
        return SimpleNamespace(
            content=json.dumps(
                {"themes": [{"members": members, "anchor_ids": members, "problem": "打滑识别"}]}
            )
        )

    monkeypatch.setattr(model, "invoke", reply)
    run = pipeline._Run(task, {}, lambda _: None, lambda: False)
    rows = {f"M{i}": {"source_id": f"P{i}", "quote": TEXT} for i in (1, 2)}
    run.synthesize(rows)
    assert corrections[0] is None and "漏掉" in corrections[1] and len(corrections) == 2
    assert run.research["synthesis"]["themes"][0]["map_ids"] == ["M1", "M2"]


def test_late_failure_informs_hypothesis_across_synthesis_levels(scenario, monkeypatch):
    task, model, _ = scenario
    task.papers = [
        PaperInfo(title=f"Tactile study {i}", url=f"https://example.test/s{i}")
        for i in range(1, 129)
    ]
    negative = "Slip sensing failed on wet objects even after recalibration."
    prepare = pipeline.prepare_evidence

    def prepare_studies(*args, **kwargs):
        records = prepare(*args, **kwargs)
        for record in records:
            if record["title"] == "Tactile study 120":
                record["passages"][0]["text"] = negative
        return records

    monkeypatch.setattr(pipeline, "prepare_evidence", prepare_studies)
    invoke = model.invoke
    synthesized = []

    def reply(messages):
        prompt = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        if "按研究问题、方法和实验条件综合" in prompt:
            nodes = data["themes"]
            synthesized.append([t["id"] for t in nodes])
            themes = []
            for offset in range(0, len(nodes), 4):
                members = nodes[offset : offset + 4]
                anchors = [mid for t in members for mid in t["anchor_ids"]]
                failure = next(
                    (mid for mid in anchors if data["evidence"][mid]["quote"] == negative), None
                )
                themes.append(
                    {
                        "problem": "触觉打滑识别",
                        "failure": "湿物体校准失败" if failure else "",
                        "members": [t["id"] for t in members],
                        "anchor_ids": list(dict.fromkeys([anchors[0], failure or anchors[0]])),
                    }
                )
            return SimpleNamespace(content=json.dumps({"themes": themes}))
        raw = invoke(messages)
        if "提出至多6个" in prompt:
            assert len(data["themes"]) <= pipeline.SYNTHESIS_BATCH_SIZE
            first = next(iter(data["evidence"]))
            failure = next(mid for mid, row in data["evidence"].items() if row["quote"] == negative)
            idea = json.loads(raw.content)["candidates"][0]
            idea.update(
                title="接触湿度条件化的触觉检测",
                claim="湿度条件化反馈可以修复湿物体上的打滑识别",
                derivation="已有校准在湿物体上失效；以常规触觉测量为基线检验条件化反馈。",
                evidence_ids=[first, failure],
            )
            raw.content = json.dumps({"candidates": [idea]})
        return raw

    monkeypatch.setattr(model, "invoke", reply)
    snapshot = {}

    def interrupt(patch):
        snapshot.update(deepcopy(patch))
        if patch["research"].get("synthesis_batches"):
            raise InterruptedError

    with pytest.raises(InterruptedError):
        pipeline.run_stage("generate", {}, task, interrupt, lambda: False)
    state = snapshot
    pipeline.run_stage("generate", state, task, lambda _: None, lambda: False)

    leaves = [mid for group in synthesized for mid in group if mid.startswith("M")]
    assert leaves == [f"M{i}" for i in range(1, 129)]
    assert any(group[0].startswith("G") for group in synthesized)
    matrix = state["research"]["synthesis"]
    assert matrix["mapped_rows"] == 128
    assert sorted(mid for t in matrix["themes"] for mid in t["map_ids"]) == sorted(leaves)
    idea = state["candidates"][0]
    assert "湿度" in idea["claim"]
    observation = idea["inspiration"][-1]
    late = state["research"]["map"][119]
    assert observation == late and observation["map_id"] == "M120"
    source = next(s for s in state["evidence"] if s["id"] == observation["source_id"])
    assert source["title"] == "Tactile study 120" and observation["quote"] == negative
    assert source["passages"][0]["id"] == observation["passage_id"]
    export = idea_service.render_markdown(
        {**state, "id": "ideas", "task_id": "test", "status": "done"}
    )
    candidate_section = export.split("### 假设的文献依据")[1].split("## ")[0]
    assert observation["passage_id"] in candidate_section and negative in candidate_section
    assert idea["derivation"] in export
    state.update(selected_id=idea["id"])
    pipeline.run_stage("deepen", state, task, lambda _: None, lambda: False)
    assert (
        negative in state["proposal"]["markdown"]
        and observation["url"] in state["proposal"]["markdown"]
    )


def test_unseen_inspiration_id_cannot_ground_a_candidate(scenario, monkeypatch):
    task, model, _ = scenario
    invoke = model.invoke

    def reply(messages):
        response = invoke(messages)
        if "提出至多6个" in messages[0]["content"]:
            result = json.loads(response.content)
            for idea in result["candidates"]:
                idea["evidence_ids"].append("M999")
            response.content = json.dumps(result)
        return response

    monkeypatch.setattr(model, "invoke", reply)
    with pytest.raises(ValueError, match="构思依据"):
        pipeline.run_stage("generate", {}, task, lambda _: None, lambda: False)


@pytest.mark.parametrize(
    "interrupt", [False, True], ids=["uninterrupted", "resume-after-first-batch"]
)
def test_every_candidate_is_screened_and_late_duplicate_reaches_comparison(
    scenario, monkeypatch, interrupt
):
    task, model, _ = scenario
    papers = [
        pipeline.paper_record(
            {"title": f"Tactile prior work {i}", "url": f"https://example.test/{i}"},
            [{"kind": "method", "section": "Methods", "text": TEXT}],
            "fulltext",
        )
        for i in range(1, 162)
    ]
    papers[-1]["is_retracted"] = True
    ids = [p["id"] for p in papers]
    duplicate_id = ids[82]
    idea = {
        **dict.fromkeys(pipeline.DRAFT_FIELDS, "触觉滑移实验"),
        "id": "C01",
        "closest_work": [],
    }
    state = {
        "candidates": [idea],
        "evidence": papers,
        "research": {
            # The pool mixes query and seed papers; the same paper also appears as a reference.
            "queries": [
                {
                    "candidate_id": "C01",
                    "round": 1,
                    "query": "tactile slip",
                    "query_key": "tactile slip",
                    "checked_at": "2026-01-01",
                    "source_ids": ids[:146] + [ids[1], ids[-1]],
                    "diagnostics": [{"source": "openalex", "status": "success"}],
                }
            ],
            "seed_ids": ids[146:160] + [ids[0]],
            "references": {"source_ids": [ids[2], ids[159]]},
        },
    }

    screening_calls = []
    compare_ids = []
    invoke = model.invoke

    def reply(messages):
        prompt = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        if "反方审稿人" in prompt:
            group = [p["source_id"] for p in data["papers"]]
            screening_calls.append(group)
            prioritized = sorted(group, key=lambda sid: sid != duplicate_id)
            return SimpleNamespace(content=json.dumps({"source_ids": prioritized[:5]}))
        response = invoke(messages)
        if "对照候选机制" in prompt:
            report = json.loads(response.content)
            compare_ids.extend(p["source_id"] for p in data["papers"])
            for work in report["closest_work"]:
                if work["source_id"] == duplicate_id:
                    work["overlap"] = "duplicate"
            response.content = json.dumps(report)
        return response

    monkeypatch.setattr(model, "invoke", reply)
    if interrupt:
        snapshot = deepcopy(state)

        def checkpoint(patch):
            snapshot.update(deepcopy(patch))
            if len(screening_calls) == 1:
                raise InterruptedError

        with pytest.raises(InterruptedError):
            pipeline._Run(task, state, checkpoint, lambda: False).round(idea, 1, [])
        assert len(screening_calls[0]) == 40
        # Recreate the run from persisted fields only, as the service does after a restart.
        state = snapshot
        idea = state["candidates"][0]

    pipeline._Run(task, state, lambda _: None, lambda: False).round(idea, 1, [])

    # Every original reaches the model once before nominees from each batch are compared.
    assert [len(batch) for batch in screening_calls[:4]] == [40] * 4
    assert sorted(sid for batch in screening_calls[:4] for sid in batch) == sorted(ids[:160])
    assert all(len(batch) <= 40 and ids[-1] not in batch for batch in screening_calls)
    assert duplicate_id in compare_ids and len(compare_ids) <= 5
    assert idea["verdict"] == "rejected"
    assert any(
        w["source_id"] == duplicate_id and w["overlap"] == "duplicate" for w in idea["closest_work"]
    )


def test_conference_rejection_requires_a_semantically_verified_duplicate(scenario, monkeypatch):
    task, model, _ = scenario
    # Re-evaluate an existing candidate through the same round used by extend.
    state = {"paper_indices": [0]}
    run = pipeline._Run(task, state, lambda patch: None, lambda: False)
    run.seed()
    run.conference = True
    idea = {
        **dict.fromkeys(pipeline.DRAFT_FIELDS, "A new slip experiment"),
        "id": "C01",
        "closest_work": [],
        "queries": ["slip tactile"],
        "objections": ["需要匹配初始条件。"],
    }
    state["candidates"] = [idea]
    original = model.invoke

    def respond(messages):
        system = messages[0]["content"]
        if "对照候选机制" in system:
            assert "2至5个" in system
            value = json.loads(original(messages).content)
            value["closest_work"][0]["overlap"] = "duplicate"
            value.update(
                verdict="rejected",
                rationale="模型断言已有工作完成相同实验",
                next_queries=[
                    "SALT",
                    "tactile control",
                    "(tactile OR force)",
                    "an overly long sentence about a robotics experiment",
                ],
            )
            return SimpleNamespace(content=json.dumps(value))
        if "独立核对" in system:
            return SimpleNamespace(
                content=json.dumps({"supported": [2], "objections": ["引文仅支持共享训练信号。"]})
            )
        return original(messages)

    monkeypatch.setattr(model, "invoke", respond)
    run.round(idea, 1, idea["queries"])
    assert idea["assessment"] == idea["verdict"] == "uncertain"
    assert idea["closest_work"] and all(w["overlap"] == "related" for w in idea["closest_work"])
    assert "模型断言" not in idea["rationale"]
    assert idea["objections"] == ["需要匹配初始条件。", "引文仅支持共享训练信号。"]
    assert idea["next_queries"] == ["SALT", "tactile control"]
