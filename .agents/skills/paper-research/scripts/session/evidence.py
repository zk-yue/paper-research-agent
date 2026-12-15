"""Pin a paper version and return addressable original passages, never model summaries."""

import hashlib
import json
from pathlib import Path

from .corpus import load, now
from .sources import html_source, pdf_pages, sha_file, source_passages
from .storage import atomic_write_json, json_path


def fingerprint(paper):
    fields = ["paper_id", "title", "url", "abstract", "abstract_url"]
    payload = json.dumps([paper.get(k) for k in fields], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def snapshot(root, pid, paper, *, full=False, pdf=None):
    """Use an explicit local PDF, controlled arXiv HTML, or original abstract."""
    path = json_path(root / "sources", pid)
    key = fingerprint(paper)
    if path.exists() and not pdf:
        cached = load(path)
        if cached["identity"] == key and (not full or cached["level"] in ("html", "pdf")):
            return cached
    cache = root / "cache"
    record = {
        "abstract": paper.get("abstract") or "",
        "url": paper.get("url") or "",
        "abstract_url": paper.get("abstract_url"),
        "source_format": "abstract" if paper.get("abstract") else "metadata",
    }
    warnings = []
    if paper.get("is_retracted"):
        warnings.append("Withdrawn or retracted. Exclude from supporting evidence.")
    if pdf:
        digest = sha_file(pdf)
        pages = pdf_pages(pdf)
        if sum(len(page["text"].strip()) for page in pages) < 100:
            raise ValueError("No usable PDF text. Verify the file and page extraction.")
        location = cache / f"{digest}.json"
        atomic_write_json(location, {"source_hash": digest, "pages": pages})
        record.update(source_format="pdf", source_hash=digest, pages=pages)
    elif full:
        cache.mkdir(exist_ok=True)
        source, warning = html_source(paper, cache, key[:12])
        if source:
            record.update(source)
        if warning:
            warnings.append(warning)
    passages = source_passages(pid, record)
    if not any(p["kind"] != "abstract" for p in passages):
        record["source_format"] = "abstract" if passages else "metadata"
    result = {
        "id": pid,
        "identity": key,
        "at": now(),
        "level": record["source_format"],
        "source_hash": record.get("source_hash", key),
        "warnings": warnings,
        "passages": {p.pop("id"): p for p in passages},
    }
    atomic_write_json(path, result)
    return result


def read(root: Path, papers, args):
    if args.pdf and len(args.ids) != 1:
        raise ValueError("Provide exactly one paper ID with --pdf")
    rows = []
    for pid in args.ids:
        paper = papers[pid]
        source = snapshot(root, pid, paper, full=args.full, pdf=args.pdf)
        matches = [
            (key, p)
            for key, p in source["passages"].items()
            if not args.match
            or any(
                word.casefold() in (key + " " + p["section"] + " " + p["text"]).casefold()
                for word in args.match
            )
        ]
        rows.append(
            {
                "id": pid,
                "title": paper["title"],
                "level": source["level"],
                "warnings": source["warnings"],
                "total": len(source["passages"]),
                "matched": len(matches),
                "offset": args.offset,
                "passages": dict(matches[args.offset : args.offset + args.limit]),
            }
        )
    return rows
