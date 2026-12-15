"""Search and verify paper evidence for the current session. Returns JSON."""

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

from .audit import render, verify
from .corpus import create, import_records, ingest, load, search, summary, trace
from .evidence import read
from .storage import atomic_write_json


def bounded(low, high):
    def parse(value):
        n = int(value)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"expected {low}..{high}")
        return n

    return parse


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path, help="one local directory per question, single writer")
    commands = cli.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init")
    init.add_argument("topic")
    init.add_argument("--branches", nargs="+", required=True)
    query = commands.add_parser("search")
    query.add_argument("queries", nargs="+")
    query.add_argument(
        "--sources", choices=["arxiv", "openalex"], nargs="+", default=["arxiv", "openalex"]
    )
    query.add_argument(
        "--exact", action="store_true", help="Disable relaxed and recent supplements"
    )
    query.add_argument("--limit", type=bounded(1, 100), default=25)
    query.add_argument("--pages", type=bounded(1, 3), default=1)
    query.add_argument("--budget", type=bounded(1, 180), default=120)
    follow = commands.add_parser("trace")
    follow.add_argument("ids", nargs="+")
    local = commands.add_parser("import")
    local.add_argument("file", type=Path)
    for cmd in (query, follow, local):
        cmd.add_argument("--branch", required=True)
    for cmd in (query, follow):
        cmd.add_argument("--year-from", type=bounded(1900, 2100), default=1900)
    commands.add_parser("status")
    show = commands.add_parser("list")
    show.add_argument("ids", nargs="*")
    show.add_argument("--round")
    show.add_argument("--match", nargs="+", help="Match any literal in titles or abstracts")
    show.add_argument("--abstract", action="store_true")
    show.add_argument("--offset", type=bounded(0, 10**7), default=0)
    show.add_argument("--limit", type=bounded(1, 500), default=50)
    sources = commands.add_parser("read")
    sources.add_argument("ids", nargs="+")
    mode = sources.add_mutually_exclusive_group()
    mode.add_argument(
        "--full", action="store_true", help="Try arXiv HTML, otherwise return abstract"
    )
    mode.add_argument("--pdf", type=Path, help="Use an explicitly matched local PDF")
    sources.add_argument("--match", nargs="+")
    sources.add_argument("--offset", type=bounded(0, 10**7), default=0)
    sources.add_argument("--limit", type=bounded(0, 200), default=3)
    check = commands.add_parser("check", help="Validate the main session's review.json")
    check.add_argument(
        "--export", action="store_true", help="Also write evidence.md inside the run"
    )
    return cli


def archive_export(root):
    out = root / "evidence.md"
    if out.exists():
        previous = out.with_name(f"evidence.previous-{uuid4().hex[:12]}.md")
        out.rename(previous)
        return str(previous)


def execute(args):
    path = args.run / "session.json"
    if args.action == "init":
        return summary(create(args.run, args.topic, args.branches))
    data = load(path)
    if data["version"] != 1:
        raise ValueError("Unsupported session version")
    papers = data["papers"]
    if args.action == "check":
        review = load(args.run / "review.json")
        result, claims = verify(args.run, data, review)
        out = args.run / "evidence.md"
        if args.export or out.exists():
            content = render(data, review, result, claims)
            if out.exists() and out.read_text(encoding="utf-8") != content:
                result["previous"] = archive_export(args.run)
            if args.export:
                if not out.exists():
                    with out.open("x", encoding="utf-8") as stream:
                        stream.write(content)
                result["export"] = str(out)
        return result
    if args.action == "status":
        return {
            **summary(data),
            "history": [
                {k: v for k, v in r.items() if k not in ("hits", "added", "diagnostics")}
                | {"hits": len(r["hits"]), "added": len(r["added"])}
                for r in data["rounds"]
            ],
        }
    if args.action == "read":
        return read(args.run, papers, args)
    if args.action == "list":
        ids = args.ids or list(papers)
        if args.round:
            hits = {r["id"]: r["hits"] for r in data["rounds"]}[args.round]
            ids = [pid for pid in ids if pid in hits]
        if args.match:
            terms = [term.casefold() for term in args.match]
            ids = [
                pid
                for pid in ids
                if any(
                    term in (papers[pid].get(field) or "").casefold()
                    for field in ("title", "abstract")
                    for term in terms
                )
            ]
        fields = ["title", "url", "published_date", "is_retracted"]
        if args.abstract:
            fields.append("abstract")
        return {
            "total": len(ids),
            "offset": args.offset,
            "papers": {
                pid: {k: papers[pid].get(k) for k in fields}
                for pid in ids[args.offset : args.offset + args.limit]
            },
        }
    if args.action == "search":
        result, params = search(args)
    elif args.action == "trace":
        result, params = trace(args, papers)
    else:
        result, params = import_records(args.file)
    if args.branch not in data["branches"]:
        data["branches"].append(args.branch)
    record = ingest(data, result, args.branch, args.action, **params)
    previous = archive_export(args.run)
    atomic_write_json(path, data)
    return {
        **summary(data),
        "round": record["id"],
        "previous": previous,
        "added": len(record["added"]),
        "hits": len(record["hits"]),
        "warnings": record["warnings"],
        "diagnostics": record["diagnostics"],
    }


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        error = {"error": str(exc)}
        if args.action == "check" and (args.run / "session.json").is_file():
            try:
                error["previous"] = archive_export(args.run)
            except OSError:
                error["warning"] = "Stale export. Do not deliver."
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
