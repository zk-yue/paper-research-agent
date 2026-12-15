"""Extract addressable passages from arXiv HTML, local PDFs and abstracts."""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import requests

from .metadata import arxiv_id
from .storage import atomic_write_json

CACHE_VERSION = 1
HTML_PARSER_VERSION = 2
PASSAGE_MAX_CHARS = 1800
HTML_MAX_BYTES = 6 * 1024 * 1024
HTML_FAILURE_TTL = 3600
_HTML_INTERVAL = 3.0
_HTML_LAST_REQUEST = 0.0
_KINDS = {
    "method": r"methods?|approach(?:es)?|architectures?|frameworks?|formulations?|training|inference|algorithms?",
    "experiment": r"experiment(?:s|al)?|evaluations?|benchmarks?|results?|ablations?|implementation|datasets?",
    "limitation": r"limitations?|failures?|future work|broader impacts?|ethical",
    "discussion": r"discussions?|conclusions?",
    "related_work": r"related work|prior work",
    "introduction": r"introduction|background",
    "abstract": r"abstract",
}


class _Element:
    def __init__(self, tag="document", attrs=()):
        self.tag = tag
        self.attrs = dict(attrs)
        self.children: list[str | _Element] = []

    @property
    def classes(self):
        return set((self.attrs.get("class") or "").split())


class _HTMLTree(HTMLParser):
    """Small inert HTML tree; no scripting, resource loading or browser needed."""

    VOID = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Element()
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Element(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(_Element(tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _walk(node):
    yield node
    for child in node.children:
        if isinstance(child, _Element):
            yield from _walk(child)


def _html_text(node):
    if isinstance(node, str):
        return node
    if node.tag in {"script", "style", "nav", "footer", "form", "button"}:
        return ""
    if node.tag == "math":
        alt = node.attrs.get("alttext") or node.attrs.get("aria-label")
        if alt:
            return f" ${alt}$ "
    if node.tag == "img":
        return f" {node.attrs.get('alt', '')} "
    if node.tag in {"td", "th"}:
        return " ".join("".join(_html_text(c) for c in node.children).split()) + " | "
    text = "".join(_html_text(child) for child in node.children)
    if node.tag in {
        "tr",
        "p",
        "div",
        "section",
        "figure",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
    }:
        text += "\n"
    return text


def _parse_arxiv_html(content: str, source_url: str) -> list[dict]:
    """Parse only an actual LaTeXML article, excluding bibliography and chrome."""
    parser = _HTMLTree()
    parser.feed(content)
    document = next((n for n in _walk(parser.root) if "ltx_document" in n.classes), None)
    if document is None:
        raise ValueError("Response has no arXiv full-text article")
    segments: list[dict] = []
    section_classes = {
        "ltx_section",
        "ltx_subsection",
        "ltx_subsubsection",
        "ltx_appendix",
        "ltx_abstract",
    }

    def collect(node, path=(), kind="body", anchor=""):
        if not isinstance(node, _Element):
            return
        if (
            node.tag in {"script", "style", "nav", "footer", "form"}
            or "ltx_bibliography" in node.classes
        ):
            return
        if node.classes & section_classes:
            title_node = next(
                (
                    c
                    for c in node.children
                    if isinstance(c, _Element)
                    and ("ltx_title" in c.classes or re.fullmatch(r"h[1-6]", c.tag))
                ),
                None,
            )
            title = " ".join(_html_text(title_node).split()) if title_node else ""
            if "ltx_abstract" in node.classes:
                title, kind = title or "Abstract", "abstract"
            else:
                # HTML headings are semantic elements: no PDF typography
                # heuristics are needed. Keep related-work descendants labeled
                # as context, even if they discuss another paper's method.
                identified = _heading(title)
                if identified != "references" and kind != "related_work":
                    identified = next(
                        (
                            name
                            for name, pattern in _KINDS.items()
                            if re.search(rf"\b(?:{pattern})\b", title, re.I)
                        ),
                        identified,
                    )
                if kind != "related_work" or identified == "references":
                    kind = identified or kind
            if kind == "references":
                return
            path = (*path, title) if title else path
            anchor = node.attrs.get("id") or anchor
            for child in node.children:
                if child is not title_node:
                    collect(child, path, kind, anchor)
            return
        if node.tag in {"p", "table", "figure"} or node.classes & {
            "ltx_para",
            "ltx_equation",
            "ltx_equationgroup",
        }:
            text = _html_text(node).strip()
            if not text:
                return
            section = " / ".join(path) or "Main text"
            # Adjacent paragraphs in the same section form readable source
            # spans, preserving the section's real HTML anchor.
            if segments and segments[-1]["section"] == section and segments[-1]["kind"] == kind:
                segments[-1]["text"] += "\n\n" + text
            else:
                segments.append(
                    {
                        "section": section,
                        "anchor": anchor,
                        "kind": kind,
                        "text": text,
                        "url": source_url + ("#" + quote(anchor, safe=".-_:") if anchor else ""),
                    }
                )
            return
        for child in node.children:
            collect(child, path, kind, anchor)

    collect(document)
    body = [s for s in segments if s["kind"] != "abstract"]
    if sum(len(s["text"]) for s in body) < 1500 or len({s["section"] for s in body}) < 2:
        raise ValueError(
            "HTML has insufficient full-text sections; not treating an abstract/error page as a paper"
        )
    return segments


def _arxiv_html_url(paper: dict) -> str | None:
    identifier = arxiv_id(paper)
    return f"https://arxiv.org/html/{identifier}" if identifier else None


def _request_arxiv_html(url: str) -> tuple[bytes, str]:
    global _HTML_LAST_REQUEST
    time.sleep(max(0.0, _HTML_INTERVAL - (time.monotonic() - _HTML_LAST_REQUEST)))
    started = time.monotonic()
    _HTML_LAST_REQUEST = started
    with requests.get(
        url,
        timeout=(5, 20),
        stream=True,
        allow_redirects=False,
        headers={"User-Agent": "PaperResearchSkill/0.1 (local literature survey)"},
    ) as response:
        if response.status_code != 200:
            raise ValueError(f"HTML HTTP {response.status_code}")
        if "html" not in response.headers.get("Content-Type", "").lower():
            raise ValueError("Response is not HTML")
        chunks = []
        size = 0
        for chunk in response.iter_content(chunk_size=65536):
            if time.monotonic() - started > 30:
                raise TimeoutError("HTML read exceeded 30-second budget")
            size += len(chunk)
            if size > HTML_MAX_BYTES:
                raise ValueError("HTML exceeds size budget")
            chunks.append(chunk)
        raw = b"".join(chunks)
    return raw, raw.decode("utf-8", errors="replace")


def html_source(paper: dict, cache_dir: Path, key: str) -> tuple[dict | None, str]:
    """Fetch one arXiv version with a cooldown for failed requests."""
    url = _arxiv_html_url(paper)
    if not url:
        return None, "未识别到 arXiv 地址，可用 --pdf 指定本地原文。"
    request_key = url.rsplit("/", 1)[-1]
    index_path = cache_dir / f"html-{request_key}.json"
    index = _read_json(index_path) or {}
    if index.get("status") == "ok" and index.get("url") == url:
        filename = index.get("cache_file", "")
        source = (
            _read_json(cache_dir / filename)
            if re.fullmatch(r"[0-9a-f]{12}-html-[0-9a-f]{16}\.json", filename)
            else None
        )
        if (
            source
            and source.get("source_hash") == index.get("source_hash")
            and source.get("segments")
        ):
            if source.get("parser_version") != HTML_PARSER_VERSION:
                raw_path = (cache_dir / filename).with_suffix(".html")
                try:
                    raw = raw_path.read_bytes()
                    if hashlib.sha256(raw).hexdigest() != source["source_hash"]:
                        raise ValueError("Cached original HTML hash mismatch")
                    source["segments"] = _parse_arxiv_html(
                        raw.decode("utf-8", errors="replace"), url
                    )
                    source["parser_version"] = HTML_PARSER_VERSION
                    atomic_write_json(cache_dir / filename, source)
                except (OSError, ValueError) as exc:
                    return None, f"HTML 缓存重新解析失败（{str(exc)[:120]}）。"
            return source, ""
    if (
        index.get("status") == "unavailable"
        and time.time() - index.get("checked_at", 0) < HTML_FAILURE_TTL
    ):
        return None, f"arXiv HTML 暂不可用（缓存记录为 {index.get('reason', '未知原因')}）。"
    try:
        raw, content = _request_arxiv_html(url)
        digest = hashlib.sha256(raw).hexdigest()
        # Preserve the fetched original for reproducibility and offline parser
        # improvements; a conversion failure never requires a second download.
        raw_path = cache_dir / f"{key}-html-{digest[:16]}.html"
        raw_path.write_bytes(raw)
        segments = _parse_arxiv_html(content, url)
        cache_path = cache_dir / f"{key}-html-{digest[:16]}.json"
        source = {
            "cache_version": CACHE_VERSION,
            "parser_version": HTML_PARSER_VERSION,
            "source_format": "html",
            "source_hash": digest,
            "raw_cache_path": str(raw_path.resolve()),
            "url": url,
            "segments": segments,
        }
        atomic_write_json(cache_path, source)
        atomic_write_json(
            index_path,
            {
                "status": "ok",
                "url": url,
                "source_hash": digest,
                "cache_file": cache_path.name,
                "checked_at": time.time(),
            },
        )
        return source, ""
    except (requests.RequestException, OSError, ValueError, TimeoutError, RecursionError) as exc:
        reason = str(exc)[:160]
        atomic_write_json(
            index_path,
            {"status": "unavailable", "url": url, "checked_at": time.time(), "reason": reason},
        )
        return None, f"arXiv HTML 暂不可用（{reason}）。"


def sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def pdf_pages(path: str | Path) -> list[dict]:
    """Return physical pages including blank pages, without OCR."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import DependencyError, PyPdfError
    except ImportError as exc:
        raise ValueError("Install pypdf to use --pdf") from exc

    try:
        with Path(path).open("rb") as stream:
            document = PdfReader(stream)
            return [
                {"page": index + 1, "text": page.extract_text() or ""}
                for index, page in enumerate(document.pages)
            ]
    except (PyPdfError, DependencyError) as error:
        raise ValueError("PDF text could not be read") from error


def _normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).replace("\u00ad", "")
    # PDF line wrapping can hyphenate a word without changing its meaning.
    text = re.sub(r"(?<=\w)[-‐‑]\s*\n\s*(?=\w)", "", text)
    return " ".join(text.split())


def grounded_quote(quote: str, passage: dict | str) -> bool:
    """Check a contiguous source quote, allowing whitespace and PDF line wraps.

    Do not remove punctuation, ellipses, or numbers: that would validate changed
    measurements or stitched claims. A short accidental match is not evidence.
    """
    source = passage.get("text", "") if isinstance(passage, dict) else passage
    normalized = _normalized(quote)
    if len(normalized) < 12:
        return False
    # The line-ending hyphen can itself belong to a compound (long-horizon),
    # rather than be a discretionary break (mem-ory). Accept either source
    # normalization, without stripping hyphens elsewhere in the quote.
    preserved = re.sub(r"(?<=\w)([-‐‑])\s*\n\s*(?=\w)", r"\1", str(source))
    return normalized in _normalized(source) or normalized in _normalized(preserved)


def _chunks(text: str) -> list[str]:
    text = text.strip()
    result = []
    while len(text) > PASSAGE_MAX_CHARS:
        # Keep natural sentences/lines when possible without tiny fragments.
        boundaries = [text.rfind("\n", 1000, 1600), text.rfind(". ", 1000, 1600)]
        cut = max(boundaries)
        cut = cut + 1 if cut >= 1000 else 1600
        result.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        if result and len(text) < 300 and len(result[-1]) + len(text) + 1 <= PASSAGE_MAX_CHARS:
            result[-1] += "\n" + text
        else:
            result.append(text)
    return result


def _heading(line: str) -> str | None:
    line = line.strip()
    if not line or len(line) > 120:
        return None
    cleaned = re.sub(r"^(?:\d+(?:\.\d+)*|[IVXLCDM]+|[A-Z])[.)]?\s+", "", line)
    if re.fullmatch(r"references|bibliography|literature cited", cleaned, re.I):
        return "references"
    if re.match(r"appendix\b|supplementary material\b", cleaned, re.I):
        return "body"
    # Ordinary wrapped body lines often contain "framework" or "training".
    # Require heading typography, not just a short line with a keyword.
    numbered = cleaned != line
    words = re.findall(r"[A-Za-z][A-Za-z-]*", line)
    content_words = [
        word
        for word in words
        if word.casefold() not in {"and", "of", "for", "in", "with", "the", "to", "a", "an"}
    ]
    title_case = (
        bool(content_words)
        and sum(word[0].isupper() for word in content_words) / len(content_words) >= 0.6
    )
    familiar = bool(
        re.fullmatch(
            r"(?:abstract|introduction|related work|prior work|discussion|conclusions?|limitations?|experimental (?:setup|results)|implementation details|future work)(?: and (?:limitations?|future work|conclusions?))?",
            cleaned,
            re.I,
        )
    )
    heading_like = (
        numbered
        or line.isupper()
        or familiar
        or (line[:1].isupper() and title_case and len(words) <= 12)
    )
    if heading_like:
        for kind, pattern in _KINDS.items():
            if re.search(rf"\b(?:{pattern})\b", cleaned, re.I):
                if numbered or line.isupper() or not re.search(r"[.;:]$", line):
                    return kind
    return None


def source_passages(prefix: str, record: dict) -> list[dict]:
    passages = [
        {
            "id": f"{prefix}-abstract-{i}",
            "page": None,
            "text": text,
            "kind": "abstract",
            "section": "Abstract",
            "anchor": "",
            "url": record.get("abstract_url") or record.get("url", ""),
        }
        for i, text in enumerate(_chunks(record.get("abstract", "")), 1)
    ]
    if record.get("source_format") == "html":
        for index, segment in enumerate(record["segments"], 1):
            if segment["kind"] == "abstract" and record.get("abstract"):
                continue
            for number, chunk in enumerate(_chunks(segment["text"]), 1):
                passages.append(
                    {
                        "id": f"{prefix}-h{index}-{number}",
                        "page": None,
                        "text": chunk,
                        "kind": segment["kind"],
                        "section": segment["section"],
                        "anchor": segment["anchor"],
                        "url": segment["url"],
                    }
                )
        return passages
    section = "body"
    in_references = False
    for page in record.get("pages", []):
        segments: list[tuple[str, str]] = []
        lines: list[str] = []

        def flush():
            if lines:
                segments.append((section, "\n".join(lines)))
                lines.clear()

        for line in page["text"].splitlines():
            heading = _heading(line)
            if heading == "references":
                flush()
                in_references = True
                continue
            if in_references:
                # Resume for an explicitly marked appendix, never for a cited
                # title containing a word such as "Experiments" or "Methods".
                if re.match(
                    r"^\s*(?:appendix\b|supplementary material\b|[A-Z][.)]\s+(?:additional|supplementary|experimental|implementation|method|training|evaluation|proof)\b)",
                    line,
                    re.I,
                ):
                    in_references = False
                    section = "body"
                else:
                    continue
            if heading:
                flush()
                section = heading
            lines.append(line)
        flush()
        number = 0
        for kind, text in segments:
            if kind == "abstract" and record.get("abstract"):
                continue
            for chunk in _chunks(text):
                # Keep short tables that can still support a verifiable quote.
                if len(chunk.strip()) < 12:
                    continue
                number += 1
                passages.append(
                    {
                        "id": f"{prefix}-rp{page['page']}-{number}",
                        "page": page["page"],
                        "text": chunk,
                        "kind": kind,
                        "section": kind,
                        "anchor": "",
                        "url": record.get("url", ""),
                    }
                )
    return passages
