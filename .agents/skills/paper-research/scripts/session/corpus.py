"""Append-only search history with stable work numbers across retrieval rounds."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .metadata import arxiv_base_id, compact_title_key, merge_paper_metadata
from .retrieval import (
    SearchResults,
    retrieve_citing_works,
    retrieve_queries,
    retrieve_references,
)
from .storage import atomic_write_json


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def clean(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    return value.strip()


def create(root: Path, topic: str, branches: list[str]):
    data = {
        "version": 1,
        "topic": clean(topic),
        "created": now(),
        "branches": list(dict.fromkeys(map(clean, branches))),
        "rounds": [],
        "papers": {},
    }
    root.mkdir(parents=True, exist_ok=False)
    atomic_write_json(root / "session.json", data)
    return data


def identities(paper):
    values = {
        "arxiv": arxiv_base_id(paper),
        "doi": (paper.get("doi") or "").casefold().removeprefix("https://doi.org/"),
        "openalex": paper.get("openalex_id"),
        "title": compact_title_key(paper.get("title")),
    }
    return {k: v for k, v in values.items() if v}


def index_papers(papers):
    # Exact identities win. Keep ambiguous lookalikes separate for manual review.
    index = {}
    for pid, paper in papers.items():
        for key in identities(paper).items():
            index.setdefault(key, set()).add(pid)
    return index


def ingest(data, result, branch, mode, **params):
    papers = data["papers"]
    index = index_papers(papers)
    seen, added = {}, []
    invalid = 0
    for item in result:
        keys = identities(item)
        if not keys or not item.get("title"):
            invalid += 1
            continue
        pid = None
        for key in keys.items():
            candidates = index.get(key, set())
            if len(candidates) != 1:
                continue
            candidate = next(iter(candidates))
            old = identities(papers[candidate])
            if old.get("arxiv") and keys.get("arxiv") and old["arxiv"] != keys["arxiv"]:
                continue
            if key[0] == "title" and any(
                k in old and k in keys and old[k] != keys[k] for k in ("doi", "openalex")
            ):
                continue
            pid = candidate
            break
        if pid is None:
            pid = f"P{len(papers) + 1:03d}"
            added.append(pid)
        for key in keys.items():
            index.setdefault(key, set()).add(pid)
        papers[pid] = merge_paper_metadata(papers.get(pid, {}), item)
        seen.setdefault(pid, [])
        for origin in item.get("retrieval_provenance") or []:
            if origin not in seen[pid]:
                seen[pid].append(origin)
    record = {
        "id": f"Q{len(data['rounds']) + 1:02d}",
        "at": now(),
        "mode": mode,
        "branch": branch,
        **params,
        "raw": len(result),
        "invalid": invalid,
        "hits": seen,
        "added": added,
        "diagnostics": result.diagnostics,
        "warnings": result.warnings,
    }
    data["rounds"].append(record)
    return record


def search(args):
    queries = list(dict.fromkeys(map(clean, args.queries)))
    params = dict(
        queries=queries,
        year_from=args.year_from,
        limit=args.limit,
        sources=args.sources,
        budget_seconds=args.budget,
        max_pages=args.pages,
        exact_only=args.exact,
    )
    return retrieve_queries(**params), params


def trace(args, papers):
    seeds = [papers[pid] for pid in args.ids]
    result = SearchResults()
    for retrieve in (retrieve_references, retrieve_citing_works):
        batch = retrieve(seeds, args.year_from)
        result.extend(batch)
        result.diagnostics.extend(batch.diagnostics)
        result.warnings.extend(batch.warnings)
    return result, dict(seeds=args.ids, year_from=args.year_from)


def import_records(path: Path):
    """Accept raw paper lists or a named local task. Drop all old model judgments."""
    raw = load(path)
    if isinstance(raw, dict):
        screening = (raw.get("results") or {}).get("screening") or {}
        raw = raw.get("papers", []) + [
            p
            for group in ("included", "supporting", "pending", "excluded")
            for p in screening.get(group, [])
            if isinstance(p, dict) and p.get("abstract")
        ]
    if not isinstance(raw, list) or not raw:
        raise ValueError("Expected a non-empty list of papers or task.json")
    fields = (
        "title",
        "paper_id",
        "url",
        "pdf_url",
        "authors",
        "abstract",
        "abstract_url",
        "published_date",
        "year",
        "openalex_id",
        "doi",
        "referenced_works",
        "is_retracted",
        "source",
    )
    rows = []
    for p in raw:
        if not isinstance(p, dict) or not isinstance(p.get("title"), str):
            raise ValueError("Every seed needs a title")
        row = {k: p[k] for k in fields if p.get(k) is not None}
        for field in ("paper_id", "abstract", "doi", "openalex_id", "url", "pdf_url"):
            if field in row and not isinstance(row[field], str):
                raise ValueError(f"Invalid seed {field}")
        if not isinstance(row.get("referenced_works", []), list):
            raise ValueError("Invalid seed referenced_works")
        row["retrieval_provenance"] = [{"source": "local", "query": path.name}]
        rows.append(row)
    diag = dict(source="local", query=path.name, status="success", count=len(rows))
    return SearchResults(rows, diagnostics=[diag]), {"file": path.name}


def outstanding(rounds):
    """A retry only resolves the same source, year, query, variant and page."""
    pending = {}
    for r in rounds:
        if r["mode"] != "search":
            continue
        for d in r["diagnostics"]:
            key = (
                d["source"],
                d["query"],
                d.get("year_from", r["year_from"]),
                d.get("variant", "exact"),
            )
            if d["status"] in ("success", "empty"):
                for page in range(1, d.get("pages_fetched", 1) + 1):
                    pending.pop((*key, page), None)
            else:
                pending[(*key, d.get("page", 1))] = r["id"]
    return [
        dict(round=rid, source=s, query=q, year_from=y, variant=v, page=p)
        for (s, q, y, v, p), rid in pending.items()
    ]


def summary(data):
    rounds = data["rounds"]
    papers = data["papers"]
    titles = defaultdict(list)
    for pid, paper in papers.items():
        titles[compact_title_key(paper["title"])].append(pid)
    diagnostics = [d for r in rounds for d in r["diagnostics"]]
    return {
        "topic": data["topic"],
        "branches": {b: [r["id"] for r in rounds if r["branch"] == b] for b in data["branches"]},
        "rounds": len(rounds),
        "raw": sum(r["raw"] for r in rounds),
        "unique": len(papers),
        "possible_duplicates": [ids for title, ids in titles.items() if title and len(ids) > 1],
        "outstanding_searches": outstanding(rounds),
        "with_abstract": sum(bool(p.get("abstract")) for p in papers.values()),
        "flagged": [pid for pid, p in papers.items() if p.get("is_retracted")],
        "truncated": sum(bool(d.get("truncated")) for d in diagnostics),
        "statuses": dict(Counter(d["status"] for d in diagnostics)),
    }
