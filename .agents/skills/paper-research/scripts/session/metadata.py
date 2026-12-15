"""Paper identity and version-aware merging for the session corpus."""

import html
import re
import unicodedata
from urllib.parse import urlsplit

_ARXIV_ID = r"\d{4}\.\d{4,5}(?:v\d+)?"


def compact_title_key(title: str) -> str:
    """Ignore leading labels, punctuation and whitespace in title comparisons."""
    key = unicodedata.normalize("NFKC", html.unescape(title or "").strip().lower())
    key = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", key)
    return re.sub(r"[\W_]+", "", key)


def _arxiv_link_id(value: str) -> str | None:
    """Accept a DOI or an arXiv path, ignoring unrelated URL text."""
    if value.lower().startswith(("arxiv.org/", "www.arxiv.org/", "export.arxiv.org/")):
        value = "https://" + value
    parsed = urlsplit(value)
    if parsed.hostname in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        match = re.fullmatch(rf"/(?:abs|pdf|html)/({_ARXIV_ID})(?:\.pdf)?", parsed.path, re.I)
    elif parsed.hostname in {"doi.org", "dx.doi.org"}:
        match = re.fullmatch(rf"/10\.48550/arxiv\.({_ARXIV_ID})", parsed.path, re.I)
    else:
        match = re.fullmatch(rf"10\.48550/arxiv\.({_ARXIV_ID})", value, re.I)
    return match.group(1) if match else None


def arxiv_id(paper: dict) -> str | None:
    """Prefer an explicit version of the same paper across metadata fields."""
    value = str(paper.get("paper_id") or "").strip()
    match = re.fullmatch(rf"(?:arxiv:)?({_ARXIV_ID})", value, re.I)
    identifier = match.group(1) if match else None
    for field in ("url", "pdf_url", "doi", "abstract_url"):
        if identifier and "v" in identifier.lower():
            break
        link = paper.get(field)
        if not link:
            continue
        candidate = _arxiv_link_id(str(link).strip())
        if candidate and (not identifier or candidate.lower().split("v")[0] == identifier):
            identifier = candidate
    return identifier


def arxiv_base_id(paper: dict) -> str | None:
    identifier = arxiv_id(paper)
    return identifier.lower().split("v")[0] if identifier else None


def _arxiv_version(arxiv_id: str | None) -> int:
    if not arxiv_id:
        return 0
    m = re.search(r"v(\d+)$", arxiv_id, re.IGNORECASE)
    return int(m.group(1)) if m else 0


def _source_set(paper: dict, identifier: str | None) -> set[str]:
    source_text = str(paper.get("source") or "").lower()
    sources: set[str] = {
        s for s in source_text.split("+") if s in {"arxiv", "google_scholar", "openalex"}
    }
    if "arxiv" in source_text:
        sources.add("arxiv")
    if "google" in source_text or str(paper.get("paper_id") or "").startswith("gs_"):
        sources.add("google_scholar")
    if identifier and not sources:
        sources.add("arxiv")
    return sources


def _has_value(value) -> bool:
    return value not in (None, "", [], {})


def _numeric_max(existing, incoming):
    values = [v for v in (existing, incoming) if isinstance(v, (int, float))]
    if values:
        return max(values)
    return existing if _has_value(existing) else incoming


def merge_paper_metadata(existing: dict, incoming: dict) -> dict:
    """Keep author metadata, versioned source links and provenance together."""
    old_id, new_id = arxiv_id(existing), arxiv_id(incoming)
    old_sources = _source_set(existing, old_id)
    new_sources = _source_set(incoming, new_id)
    old_priority = ("arxiv" in old_sources, _arxiv_version(old_id))
    new_priority = ("arxiv" in new_sources, _arxiv_version(new_id))
    if not existing or ("arxiv" in new_sources and new_priority > old_priority):
        primary, secondary = incoming, existing
    else:
        primary, secondary = existing, incoming

    merged = dict(primary)
    for key, value in secondary.items():
        if not _has_value(merged.get(key)) and _has_value(value):
            merged[key] = value

    for key in ("citations", "citation_count_in_seeds"):
        value = _numeric_max(existing.get(key), incoming.get(key))
        if _has_value(value):
            merged[key] = value

    if existing.get("is_retracted") or incoming.get("is_retracted"):
        merged["is_retracted"] = True

    sources = old_sources | new_sources
    if sources and existing:
        merged["source"] = "+".join(
            source for source in ("arxiv", "openalex", "google_scholar") if source in sources
        )

    for field in (
        "matched_queries",
        "retrieval_provenance",
        "referenced_works",
        "citation_from",
        "cites_seeds",
    ):
        values = []
        for paper in (existing, incoming):
            for value in paper.get(field) or []:
                if value not in values:
                    values.append(value)
        if values:
            merged[field] = values

    identifier = new_id if new_id and new_priority > old_priority else old_id or new_id
    if identifier:
        merged["paper_id"] = identifier
        merged["url"] = f"http://arxiv.org/abs/{identifier}"
        merged["pdf_url"] = f"https://arxiv.org/pdf/{identifier}"

    return merged
