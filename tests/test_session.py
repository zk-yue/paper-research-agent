"""Offline integration checks for foreground research and its handoff contract."""

import json
import subprocess
import sys

import pytest
from backend.session import retrieval, sources
from backend.session.__main__ import main
from backend.session.corpus import load
from backend.session.storage import atomic_write_json


@pytest.fixture
def session(tmp_path, capsys):
    root = tmp_path / "run"

    def call(*argv, code=0):
        assert main([str(root), *map(str, argv)]) == code
        captured = capsys.readouterr()
        return json.loads(captured.err if code else captured.out)

    call("init", "A or B", "--branches", "direct", "counter")
    return root, call


def test_no_backend_model_or_dotenv_even_in_a_configured_checkout(tmp_path):
    script = """
import sys
def guard(event, args):
    if event in ('socket.connect','subprocess.Popen'):
        raise RuntimeError(event)
sys.addaudithook(guard)
from backend.session.__main__ import main
assert main([sys.argv[1],'init','topic','--branches','direct']) == 0
assert main([sys.argv[1],'import',sys.argv[2],'--branch','direct']) == 0
assert main([sys.argv[1],'read','P001']) == 0
assert not {'llm','settings','backend.task_manager','backend.app','codex_llm',
            'openai','langchain_core','dotenv'}.intersection(sys.modules)
"""
    file = tmp_path / "raw.json"
    atomic_write_json(file, [{"title": "Test paper", "abstract": "Verifiable source text."}])
    subprocess.run([sys.executable, "-c", script, str(tmp_path / "out"), str(file)], check=True)


def test_do_not_merge_distinct_arxiv_ids_or_adopt_model_summaries(session):
    root, call = session
    raw = root / "task.json"
    title = "Advances in contact-aware manipulation"
    first = dict(title=title, paper_id="2501.00001v1", summary_cn="fabricated text")
    second = dict(title=title, doi="https://doi.org/10.48550/arXiv.2501.00002")
    atomic_write_json(
        raw,
        {
            "papers": [first, second],
            "results": {
                "screening": {
                    "included": [
                        dict(first, paper_id="2501.00001v2", abstract="Actual authors' statement.")
                    ],
                }
            },
        },
    )
    response = call("import", raw, "--branch", "direct")
    assert response["unique"] == 2 and response["possible_duplicates"] == [["P001", "P002"]]
    assert "fabricated" not in (root / "session.json").read_text()
    first, second = call("read", "P001", "P002")
    assert first["passages"]["P001-abstract-1"]["text"] == "Actual authors' statement."
    assert second["level"] == "metadata" and not second["passages"]
    assert call("init", "reset", "--branches", "other", code=2)["error"]
    assert call("list", "--offset", 1)["total"] == 2
    assert list(call("list", "--match", "AUTHORS", "missing")["papers"]) == ["P001"]
    assert call("trace", "../escape", "--branch", "direct", code=2)["error"]


def test_import_and_read_use_the_same_arxiv_identity(session):
    root, call = session
    seeds = root / "papers.json"
    unrelated = "https://example.test/download?next=https://arxiv.org/abs/2501.00001v3"
    atomic_write_json(
        seeds,
        [
            {"title": "External link", "url": unrelated},
            {
                "title": "Versioned paper",
                "paper_id": "2501.00001",
                "pdf_url": "https://arxiv.org/pdf/2501.00001v3.pdf",
            },
        ],
    )
    assert call("import", seeds, "--branch", "direct")["unique"] == 2
    records = load(root / "session.json")["papers"]
    assert records["P001"]["url"] == unrelated
    assert records["P002"]["paper_id"] == "2501.00001v3"
    assert call("read", "P001", "--full")[0]["level"] == "metadata"


def test_exact_retries_and_trace_gaps(session, monkeypatch):
    _, call = session
    calls = []

    def fail(query, *_):
        calls.append(query)
        raise retrieval.SourceError("429", blocked=True)

    monkeypatch.setattr(retrieval, "_arxiv", fail)
    args = (
        "search",
        '"active touch"',
        "rope",
        "--branch",
        "direct",
        "--sources",
        "arxiv",
        "--exact",
    )
    response = call(*args)
    assert response["statuses"] == {"error": 1, "skipped": 1}
    assert len(response["outstanding_searches"]) == 2

    def fetch(query, limit, year, relaxed, deadline):
        assert not relaxed
        calls.append(query)
        return [dict(title="Paper", paper_id="2501.00001v2")], 1, query

    monkeypatch.setattr(retrieval, "_arxiv", fetch)
    assert len(call(*args, "--year-from", "2025")["outstanding_searches"]) == 2
    assert call(*args)["outstanding_searches"] == []
    assert len(calls) == 5
    assert list(call("list", "--round", "Q03")["papers"]) == ["P001"]
    trace = call("trace", "P001", "--branch", "citation")
    assert [d["status"] for d in trace["diagnostics"]] == ["no_reference_metadata", "no_seed_ids"]


@pytest.fixture
def review(session, monkeypatch):
    root, call = session
    seeds = root / "seeds.json"
    atomic_write_json(
        seeds,
        [
            dict(
                title="Physical cables",
                paper_id="2501.12340",
                abstract="We measured actual failures.",
            ),
            dict(
                title="A different baseline",
                paper_id="2501.12341",
                abstract="This is an abstract only.",
            ),
        ],
    )
    call("import", seeds, "--branch", "direct")
    monkeypatch.setattr(retrieval, "_arxiv", lambda *a: ([], 0, "no matches"))
    call("search", "failure", "--branch", "counter", "--sources", "arxiv", "--exact")
    body = (
        '<article class="ltx_document">'
        + "".join(
            f'<section class="ltx_section" id="S{i}"><h2>{title}</h2><p>We saw 12 failures. {"source " * 150}</p></section>'
            for i, title in enumerate(["Methods", "Related Work"])
        )
        + "</article>"
    )
    monkeypatch.setattr(sources, "_request_arxiv_html", lambda *_: (body.encode(), body))
    result = call("read", "P002", "P001", "--full", "--match", "12 failures")
    assert list(result[0]["passages"])[0] == "P002-h1-1"
    assert result[0]["level"] == "html"
    info = dict(
        scope="Cables",
        limitations="One source",
        stopping="No more budget",
        screening=[dict(role="direct", reason="cable", papers=["P001", "P002"])],
        claims=[
            dict(
                id="E1",
                passage="P001-abstract-1",
                quote="measured actual failures",
                claim="Reports failures.",
            ),
            dict(
                id="E2", passage="P002-h1-1", quote="We saw 12 failures.", claim="Reports a count."
            ),
        ],
        ideas=[
            dict(
                id="I1",
                title="Testing",
                hypothesis="Different",
                mechanism="Count",
                basis=["E1"],
                neighbors=[dict(claim="E2", overlap="Count", delta="Timing")],
                checks=["Q02"],
                baseline="Earlier work",
                objection="Latency",
                falsifier="No difference",
                decision="advance",
                rationale="Potential",
            )
        ],
    )
    atomic_write_json(root / "review.json", info)
    return root, call, info


def test_real_export_then_changed_quote_fails_closed(review):
    root, call, info = review
    result = call("check", "--export")
    assert result["claim_levels"] == {"abstract": 1, "html": 1}
    assert result["cited_fulltext"] == 1 and result["decisions"] == {"I1": "advance"}
    content = (root / "evidence.md").read_text()
    assert "P002-h1-1" in content and "#S0" in content
    info["claims"][1]["quote"] = "We saw 13 failures."
    atomic_write_json(root / "review.json", info)
    error = call("check", "--export", code=2)
    assert "quote mismatch" in error["error"]
    assert not (root / "evidence.md").exists()
    assert next(root.glob("evidence.previous-*.md")).read_text() == content


@pytest.mark.parametrize(
    ("issue", "message"),
    [
        ("abstract", "full-text"),
        ("review", "original paper"),
        ("flag", "flagged"),
        ("stale", "stale source"),
        ("wrong_id", "unknown neighbor"),
        ("import", "search rounds"),
        ("error", "no usable"),
        ("duplicate", "duplicate claim"),
        ("cross", "quote mismatch"),
        ("no_direct", "direct evidence"),
    ],
)
def test_invalid_proposal_rejected(review, issue, message):
    root, call, info = review
    data = load(root / "session.json")
    idea = info["ideas"][0]
    if issue == "abstract":
        info["claims"][1].update(passage="P002-abstract-1", quote="This is an abstract only.")
    elif issue == "review":
        info["claims"][1]["passage"] = "P002-h2-1"
    elif issue == "flag":
        data["papers"]["P001"]["is_retracted"] = True
    elif issue == "stale":
        data["papers"]["P002"]["paper_id"] = "2501.12341v2"
    elif issue == "wrong_id":
        idea["neighbors"][0]["claim"] = "E99"
    elif issue == "import":
        idea["checks"] = ["Q01"]
    elif issue == "error":
        data["rounds"][1]["diagnostics"][0]["status"] = "error"
    elif issue == "duplicate":
        info["claims"][1]["id"] = "E1"
    elif issue == "cross":
        info["claims"][0]["passage"] = "P002-abstract-1"
    elif issue == "no_direct":
        info["screening"][0]["role"] = "adjacent"
    atomic_write_json(root / "review.json", info)
    atomic_write_json(root / "session.json", data)
    assert message in call("check", "--export", code=2)["error"]
    assert not (root / "evidence.md").exists()


def test_portable_skill_in_an_unrelated_directory(tmp_path):
    from zipfile import ZipFile

    from scripts.package_skill import package

    target = tmp_path / "skill.zip"
    package(target)
    project = tmp_path / "another project"
    project.mkdir()
    skills = project / ".agents" / "skills"
    with ZipFile(target) as archive:
        archive.extractall(skills)
    root = skills / "paper-research"
    launcher = root / "scripts" / "research.py"
    assert (root / "SKILL.md").is_file() and (root / "requirements.txt").is_file()

    def invoke(*args):
        result = subprocess.run(
            [sys.executable, "-E", str(launcher), "outputs/demo", *args],
            capture_output=True,
            text=True,
            check=True,
            cwd=project,
        )
        return json.loads(result.stdout)

    assert invoke("init", "topic", "--branches", "branch")["unique"] == 0
    atomic_write_json(project / "papers.json", [{"title": "Test", "abstract": "Original text."}])
    assert invoke("import", "papers.json", "--branch", "branch")["unique"] == 1
    assert invoke("read", "P001")[0]["passages"]["P001-abstract-1"]["text"] == "Original text."
    assert load(project / "outputs/demo/session.json")["branches"] == ["branch"]
    assert not (root / "outputs").exists()
    with pytest.raises(FileExistsError):
        package(target)
