"""Check passage identity, physical PDF pages, and arXiv HTML caching offline."""

import json

import pytest
from backend.session import sources
from backend.session.evidence import snapshot
from pypdf import PdfWriter
from pypdf.errors import DependencyError
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


@pytest.fixture
def paper():
    return {
        "title": "Memory and Planning",
        "url": "https://arxiv.org/abs/2601.12345v1",
        "abstract": "Our memory architecture plans subtasks using persistent state.",
    }


def write_pdf(path, page_texts):
    with PdfWriter() as document:
        for text in page_texts:
            page = document.add_blank_page(width=800, height=1200)
            if text:
                # A tiny, original PDF text stream keeps fixtures independent
                # of renderers and third-party paper files. Hex strings avoid
                # PDF literal-string escape ambiguity in test sentences.
                font = DictionaryObject(
                    {
                        NameObject("/Type"): NameObject("/Font"),
                        NameObject("/Subtype"): NameObject("/Type1"),
                        NameObject("/BaseFont"): NameObject("/Helvetica"),
                    }
                )
                page[NameObject("/Resources")] = DictionaryObject(
                    {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
                )
                lines = ["BT /F1 10 Tf 12 TL 30 1150 Td"]
                for line in text.splitlines():
                    lines.append(f"<{line.encode('ascii').hex()}> Tj T*")
                lines.append("ET")
                content = DecodedStreamObject()
                content.set_data("\n".join(lines).encode("ascii"))
                page[NameObject("/Contents")] = document._add_object(content)
        document.write(path)
    return path


def test_pdf_snapshot_keeps_page_numbers_and_source_identity(tmp_path, paper):
    method = "2 Method\n" + "A recurrent memory updates task state. " * 20
    limits = "4 Limitations\n" + "The policy can fail under delayed observations. " * 20
    path = write_pdf(tmp_path / "paper.pdf", ["", method, "", limits])
    first = snapshot(tmp_path, "P007", paper, pdf=path)
    assert first["level"] == "pdf"
    assert first["passages"]["P007-rp2-1"]["kind"] == "method"
    assert first["passages"]["P007-rp4-1"]["kind"] == "limitation"
    assert snapshot(tmp_path, "P007", paper, full=True) == first
    cache = tmp_path / "cache" / (first["source_hash"] + ".json")
    pages = json.loads(cache.read_text())["pages"]
    assert [page["page"] for page in pages] == [1, 2, 3, 4]
    assert pages[0]["text"] == pages[2]["text"] == ""
    write_pdf(path, [method, "3 Experiments\nThe updated version adds a new comparison."])
    second = snapshot(tmp_path, "P007", paper, pdf=path)
    assert first["source_hash"] != second["source_hash"]
    assert second["passages"]["P007-rp2-1"]["kind"] == "experiment"
    assert json.loads(cache.read_text())["pages"] == pages


def test_bibliography_is_excluded_and_appendix_remains_available(tmp_path, paper):
    path = write_pdf(
        tmp_path / "paper.pdf",
        [
            "1 Method\n" + "The planner uses recurrent memory. " * 30,
            "References\n[1] Another paper claims unrelated success.\n" * 10,
            "A. Additional Experiments\n"
            + "Delayed observations reduce success in the memory ablation. " * 20,
        ],
    )
    passages = snapshot(tmp_path, "P001", paper, pdf=path)["passages"].values()
    assert any(p["page"] == 3 and p["kind"] == "experiment" for p in passages)
    assert all(p["page"] != 2 and len(p["text"]) <= 1800 for p in passages)


@pytest.mark.parametrize("original", [b"", b"%PDF-1.7\ncorrupt synthetic test document\n"])
def test_broken_pdf_keeps_existing_snapshot(tmp_path, paper, original):
    previous = snapshot(tmp_path, "P001", paper)
    path = tmp_path / "broken.pdf"
    path.write_bytes(original)
    with pytest.raises(ValueError, match="PDF text could not be read"):
        snapshot(tmp_path, "P001", paper, pdf=path)
    assert path.read_bytes() == original
    assert snapshot(tmp_path, "P001", paper) == previous


def test_empty_or_encrypted_pdf_cannot_become_evidence(tmp_path, paper):
    path = write_pdf(tmp_path / "blank.pdf", [""])
    with pytest.raises(ValueError, match="No usable PDF text"):
        snapshot(tmp_path, "P001", paper, pdf=path)
    with PdfWriter() as document:
        document.add_blank_page(width=800, height=1200)
        document.encrypt("example-test-password")
        document.write(path)
    with pytest.raises(ValueError, match="PDF text could not be read"):
        snapshot(tmp_path, "P001", paper, pdf=path)
    assert not (tmp_path / "sources" / "P001.json").exists()


def test_missing_optional_pdf_dependency(tmp_path, paper, monkeypatch):
    path = write_pdf(tmp_path / "paper.pdf", ["A synthetic document. " * 20])

    def unavailable(*args, **kwargs):
        raise DependencyError("Optional PDF decryption backend is unavailable")

    monkeypatch.setattr("pypdf.PdfReader", unavailable)
    with pytest.raises(ValueError, match="PDF text could not be read"):
        snapshot(tmp_path, "P001", paper, pdf=path)


def test_grounded_quote_normalizes_pdf_line_wraps_but_rejects_changed_claims():
    text = "Our frame-level recurrent mem-\nory improves success from 21.5% to 42.0%."
    assert sources.grounded_quote("recurrent memory improves success", text)
    assert sources.grounded_quote("success from 21.5% to 42.0%", {"text": text})
    assert not sources.grounded_quote("success from 21.5% to 92.0%", text)
    assert not sources.grounded_quote("Our frame-level ... improves success", text)
    assert not sources.grounded_quote("memory", text)
    assert not sources.grounded_quote("Memory uses 12 MB for cache", "Memory uses 12 mB for cache")
    assert sources.grounded_quote(
        "long-horizon control needs memory", "long-\nhorizon control needs memory"
    )


def test_wrapped_prose_keywords_are_not_section_headings():
    # These are real line-wrapping shapes that previously relabelled an entire
    # introduction as methods, overwhelming actual late-method evidence.
    for line in (
        "framework that operates in a cyclic See Think Sketch",
        "Our proposed framework is designed to",
        "spatial understanding, the training data comprises 3.4M",
        "prediction, Spatial Pointing datasets [17, 73, 79, 82, 86]",
        "(contact points, approach directions, object relations) stays",
    ):
        assert sources._heading(line) is None
    assert sources._heading("3.2. Action Sketcher Framework") == "method"
    assert sources._heading("Experimental setup") == "experiment"


def article_html():
    return (
        """<html><body><nav>Not paper evidence</nav><article class="ltx_document">
    <h1 class="ltx_title">Memory and Planning</h1>
    <div class="ltx_abstract"><h6 class="ltx_title">Abstract</h6><p>A short abstract.</p></div>
    <section class="ltx_section" id="S1"><h2 class="ltx_title">1 Method</h2>
    <div class="ltx_para" id="S1.p1"><p>"""
        + "Memory retrieval produces subgoals for an action expert. " * 20
        + """</p></div>
    <div class="ltx_equation"><math alttext="m_t = f(m_{t-1}, o_t)"><mi>duplicate math markup</mi></math></div></section>
    <section class="ltx_section" id="S2"><h2 class="ltx_title">2 Experiments</h2>
    <p>"""
        + "The evaluation separates task success, memory accuracy and inference latency. " * 20
        + """</p>
    <figure class="ltx_table"><figcaption>Table 1: Success on matched task settings.</figcaption>
    <table><tr><th>Method</th><th>Success</th></tr><tr><td>Ours</td><td>42.0%</td></tr></table></figure></section>
    <section class="ltx_bibliography" id="bib"><h2 class="ltx_title">References</h2>
    <p>SHOULD_NOT_BECOME_EVIDENCE Another paper scored 99%.</p></section>
    </article></body></html>"""
    )


def test_html_preserves_sections_math_tables_and_removes_reference_list():
    segments = sources._parse_arxiv_html(article_html(), "https://arxiv.org/html/2601.12345v1")
    text = "\n".join(s["text"] for s in segments)
    assert "$m_t = f(m_{t-1}, o_t)$" in text
    assert "duplicate math markup" not in text
    assert "Ours | 42.0% |" in text
    assert "SHOULD_NOT_BECOME_EVIDENCE" not in text
    assert "Not paper evidence" not in text
    assert {s["anchor"] for s in segments} >= {"S1", "S2"}
    for html in (
        "<html><h1>Not found</h1></html>",
        '<article class="ltx_document"><div class="ltx_abstract"><p>'
        + "Only abstract. " * 500
        + "</p></div></article>",
    ):
        with pytest.raises(ValueError):
            sources._parse_arxiv_html(html, "https://arxiv.org/html/2601.12345v1")


def test_html_cached_and_reparsed_by_version(tmp_path, paper, monkeypatch):
    urls = []

    def fetch(url):
        urls.append(url)
        content = article_html()
        return content.encode(), content

    monkeypatch.setattr(sources, "_request_arxiv_html", fetch)
    first = snapshot(tmp_path, "P001", paper, full=True)
    assert first["level"] == "html"
    assert all(p["page"] is None for p in first["passages"].values())
    assert any(p["url"].endswith("v1#S2") for p in first["passages"].values())
    assert snapshot(tmp_path, "P001", paper, full=True) == first

    # A second record of this version can reuse the same cached original.
    path = next((tmp_path / "cache").glob("*-html-*.json"))
    cached = json.loads(path.read_text())
    cached["parser_version"] = 0
    path.write_text(json.dumps(cached))
    reparsed = snapshot(tmp_path, "P002", paper, full=True)
    assert reparsed["source_hash"] == first["source_hash"]
    assert json.loads(path.read_text())["parser_version"] == sources.HTML_PARSER_VERSION
    assert urls == ["https://arxiv.org/html/2601.12345v1"]
    paper["url"] = "https://arxiv.org/abs/2601.12345v2"
    updated = snapshot(tmp_path, "P001", paper, full=True)
    assert urls[-1].endswith("v2")
    assert any(p["url"].endswith("v2#S2") for p in updated["passages"].values())


def test_html_failure_cooldown_retains_abstract(tmp_path, paper, monkeypatch):
    calls = []

    def unavailable(url):
        calls.append(url)
        raise ValueError("HTML HTTP 404")

    monkeypatch.setattr(sources, "_request_arxiv_html", unavailable)
    first = snapshot(tmp_path, "P001", paper, full=True)
    second = snapshot(tmp_path, "P001", paper, full=True)
    assert len(calls) == 1
    assert first["level"] == second["level"] == "abstract"
    assert "404" in second["warnings"][0] and "缓存" in second["warnings"][0]
    assert second["passages"]["P001-abstract-1"]["text"] == paper["abstract"]


def test_html_semantic_headings_and_related_work_context():
    content = article_html().replace(
        '<section class="ltx_bibliography"',
        '<section class="ltx_appendix" id="A"><h2 class="ltx_title">Appendix A Future Work</h2>'
        "<p>This limitation requires evaluation under partial observability.</p></section>"
        '<section class="ltx_section" id="RW"><h2 class="ltx_title">Related Work</h2>'
        '<section class="ltx_subsection" id="RW1"><h3 class="ltx_title">Other Methods</h3>'
        "<p>Someone else proposed a framework with a better result.</p></section></section>"
        '<section class="ltx_bibliography"',
    )
    segments = sources._parse_arxiv_html(content, "https://arxiv.org/html/2601.12345v1")
    assert next(s for s in segments if s["anchor"] == "A")["kind"] == "limitation"
    assert next(s for s in segments if s["anchor"] == "RW1")["kind"] == "related_work"


def test_html_error_template_does_not_replace_abstract(tmp_path, paper, monkeypatch):
    content = '<article class="ltx_document"><p>Conversion is unavailable.</p></article>'
    monkeypatch.setattr(sources, "_request_arxiv_html", lambda url: (content.encode(), content))
    record = snapshot(tmp_path, "P001", paper, full=True)
    assert record["level"] == "abstract"
    assert record["passages"]["P001-abstract-1"]["text"] == paper["abstract"]
    assert "insufficient full-text sections" in record["warnings"][0]
    assert list((tmp_path / "cache").glob("*.html"))


def test_html_url_preserves_version_and_rejects_unrelated_hosts():
    assert sources._arxiv_html_url(
        {"paper_id": "2601.12345", "url": "https://arxiv.org/abs/2601.12345v3"}
    ).endswith("v3")
    assert sources._arxiv_html_url({"url": "https://arxiv.org.evil.test/abs/2601.12345v3"}) is None
    assert (
        sources._arxiv_html_url({"url": "https://example.test/download?arxiv.org/abs/2601.12345"})
        is None
    )


def test_request_disallows_redirects_and_limits_download_size(monkeypatch):
    calls = []

    class Response:
        status_code = 200
        headers = {"Content-Type": "text/html"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_content(self, chunk_size):
            yield b"too much body"

    def get(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    monkeypatch.setattr(sources.requests, "get", get)
    monkeypatch.setattr(sources, "HTML_MAX_BYTES", 5)
    with pytest.raises(ValueError, match="size budget"):
        sources._request_arxiv_html("https://arxiv.org/html/2601.12345v1")
    assert calls[0][1]["allow_redirects"] is False
