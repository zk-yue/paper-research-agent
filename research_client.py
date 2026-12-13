"""Command-line client for the running Paper Research Agent web backend."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

from storage import validate_identifier


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--base-url",
        default=os.getenv("PAPER_RESEARCH_URL", "http://127.0.0.1:8000"),
        help="API and built web UI origin (default: %(default)s)",
    )
    commands = cli.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="Start a topic search and return its task ID")
    submit.add_argument("topic")
    submit.add_argument("--year-from", type=int, help="First publication year (inclusive)")
    commands.add_parser("list", help="Find previous tasks and their IDs")
    status = commands.add_parser("status", help="Show search progress and review versions")
    papers = commands.add_parser("papers", help="Show numbered papers and screening evidence")
    papers.add_argument("--offset", type=int, default=0, help="Skip this many numbered papers")
    papers.add_argument("--limit", type=int, help="Maximum number of papers to show")
    review = commands.add_parser("review", help="Start a review of selected papers")
    export = commands.add_parser("export", help="Export one review version as Markdown")
    for command in (status, papers, review, export):
        command.add_argument("task_id", type=validate_identifier)
    selection = review.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--papers",
        nargs="+",
        type=int,
        metavar="N",
        help="Paper numbers from the papers command (starting at 1)",
    )
    selection.add_argument("--all", action="store_true", help="Use all retained papers")
    review.add_argument("--language", choices=("zh", "en"), default="zh")
    review.add_argument("--instructions", default="")
    export.add_argument("review_id", type=validate_identifier)
    export.add_argument("-o", "--output", type=Path, help="Write to file (default: stdout)")
    conference = commands.add_parser("conference", help="Research a single conference edition")
    conference_actions = conference.add_subparsers(dest="action", required=True)
    edition = conference_actions.add_parser("start", help="Fetch proceedings and analyze trends")
    edition.add_argument("venue", help="CoRL, RSS, ICRA, IROS, CVPR, ICCV, NeurIPS, ICML or ICLR")
    edition.add_argument("year", type=int, help="Year the conference was held")
    edition.add_argument(
        "--focus", action="append", default=[], help="One independent topic (repeatable)"
    )
    trends = conference_actions.add_parser("trends", help="Read the edition's trends and coverage")
    report = conference_actions.add_parser(
        "export", help="Export the conference trends to Markdown"
    )
    for command in (trends, report):
        command.add_argument("task_id", type=validate_identifier)
    report.add_argument("-o", "--output", type=Path)
    benchmark = commands.add_parser("benchmark", help="Find papers that report results on a benchmark")
    benchmark_actions = benchmark.add_subparsers(dest="action", required=True)
    benchmark_start = benchmark_actions.add_parser("start", help="Start from a paper, project page, or arXiv id")
    benchmark_start.add_argument("source")
    benchmark_start.add_argument("--year-from", type=int, help="First publication year of follower papers")
    benchmark_export = benchmark_actions.add_parser("export", help="Export the comparison as Markdown")
    benchmark_export.add_argument("task_id", type=validate_identifier)
    benchmark_export.add_argument("-o", "--output", type=Path)
    ideas = commands.add_parser("ideas", help="Research and test robotics hypotheses")
    actions = ideas.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="Start from a new topic or an existing task")
    source = start.add_mutually_exclusive_group(required=True)
    source.add_argument("--topic")
    source.add_argument("--task-id", type=validate_identifier)
    start.add_argument(
        "--papers", nargs="+", type=int, metavar="N", help="Existing task paper numbers"
    )
    start.add_argument("--focus", default="", help="Scientific question or constraint to focus on")
    start.add_argument("--year-from", type=int, help="First publication year for a new search")
    for command in (submit, start):
        command.add_argument(
            "--rounds",
            type=int,
            choices=range(1, 6),
            help="Maximum keyword-search rounds for a new topic (server default: 3)",
        )
    for action in ("list", "status", "deepen", "extend", "cancel", "resume", "export"):
        sub = actions.add_parser(action)
        sub.add_argument("task_id", type=validate_identifier)
        if action != "list":
            sub.add_argument("idea_id", type=validate_identifier)
        if action in {"deepen", "extend"}:
            sub.add_argument("candidate_id", type=validate_identifier)
        if action == "export":
            sub.add_argument("-o", "--output", type=Path)
        if action == "status":
            sub.add_argument(
                "--full", action="store_true", help="Include the complete evidence and query log"
            )
    return cli


def api(base, path, payload=None):
    response = requests.request(
        "GET" if payload is None else "POST",
        base + path,
        json=payload,
        timeout=30,
        allow_redirects=False,
    )
    if not 200 <= response.status_code < 300:
        raise ValueError(f"HTTP {response.status_code}: {response.text[:1000]}")
    return response


def write_export(response, output, result):
    if response.headers.get("Content-Type", "").split(";")[0] != "text/markdown":
        raise ValueError("Expected Markdown from the export endpoint")
    if output is None:
        sys.stdout.buffer.write(response.content)
        return None
    # Keep an existing export intact if a write fails.
    with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(response.content)
            stream.close()
            temp.replace(output)
        finally:
            temp.unlink(missing_ok=True)
    return {**result, "file": str(output.resolve())}


def idea_command(base, args):
    task_id = args.task_id
    if args.action == "start":
        if args.topic is not None and args.papers:
            raise ValueError("--papers requires an existing --task-id")
        if args.year_from is not None and args.topic is None:
            raise ValueError("--year-from applies to new topics")
        if args.rounds is not None and args.topic is None:
            raise ValueError("--rounds applies to new topics")
        body = {"focus": args.focus}
        if args.papers:
            if min(args.papers) < 1:
                raise ValueError("Paper numbers start at 1")
            body["paper_indices"] = [n - 1 for n in dict.fromkeys(args.papers)]
        if args.topic is not None:
            search = {"search_mode": "deep", "topic": args.topic}
            if args.year_from is not None:
                search["year_from"] = args.year_from
            if args.rounds is not None:
                search["deep_rounds"] = args.rounds
            task_id = api(base, "/api/tasks", search).json()["task_id"]
        try:
            idea_id = api(base, f"/api/tasks/{task_id}/ideas", body).json()["idea_id"]
        except (ValueError, requests.RequestException) as exc:
            raise ValueError(
                f"Task {task_id}: {exc}. Check ideas list {task_id} before retrying."
            ) from exc
    else:
        path = f"/api/tasks/{task_id}/ideas"
        if args.action == "list":
            return api(base, path).json()
        idea_id = args.idea_id
    ref = {
        "task_id": task_id,
        "idea_id": idea_id,
        "url": f"{base}/task/{task_id}?tab=ideas&idea={idea_id}",
    }
    path = f"/api/tasks/{task_id}/ideas/{idea_id}"
    if args.action == "start":
        return ref
    if args.action == "status":
        state = api(base, path).json()
        if args.full:
            return {**state, **ref}
        keys = (
            "status",
            "action",
            "stage",
            "message",
            "error",
            "selected_id",
            "candidates",
            "budget",
            "proposal",
            "conference_report",
        )
        return {**ref, **{key: state[key] for key in keys if key in state}}
    if args.action == "export":
        return write_export(api(base, path + "/export"), args.output, ref)
    payload = {"candidate_id": args.candidate_id} if args.action in {"deepen", "extend"} else {}
    api(base, f"{path}/{args.action}", payload)
    return ref


def execute(args):
    base = args.base_url.rstrip("/")
    if args.command == "ideas":
        return idea_command(base, args)
    tasks = "/api/tasks"
    if args.command == "conference":
        if args.action == "start":
            task_id = api(
                base,
                tasks,
                {
                    "search_mode": "conference",
                    "conference_venue": args.venue,
                    "conference_year": args.year,
                    "conference_focuses": args.focus,
                },
            ).json()["task_id"]
            return {"task_id": task_id, "url": f"{base}/task/{task_id}"}
        path = f"{tasks}/{args.task_id}/conference"
        if args.action == "trends":
            return api(base, path + "/trends").json()
        return write_export(api(base, path + "/export"), args.output, {"task_id": args.task_id})
    if args.command == "benchmark":
        if args.action == "start":
            payload = {"search_mode": "benchmark", "benchmark_source": args.source}
            if args.year_from is not None:
                payload["year_from"] = args.year_from
            task_id = api(base, tasks, payload).json()["task_id"]
            return {"task_id": task_id, "url": f"{base}/task/{task_id}"}
        return write_export(
            api(base, f"{tasks}/{args.task_id}/benchmark/export"),
            args.output,
            {"task_id": args.task_id},
        )
    if args.command == "list":
        rows = api(base, tasks + "?summary=true").json()
        return [
            dict(
                task_id=row["id"],
                topic=row.get("topic") or row.get("keywords"),
                status=row["status"],
                url=f"{base}/task/{row['id']}",
            )
            for row in rows
        ]
    if args.command == "submit":
        payload = {"search_mode": "deep", "topic": args.topic}
        if args.year_from is not None:
            payload["year_from"] = args.year_from
        if args.rounds is not None:
            payload["deep_rounds"] = args.rounds
        task_id = api(base, tasks, payload).json()["task_id"]
        return {"task_id": task_id, "url": f"{base}/task/{task_id}"}

    path = f"{tasks}/{args.task_id}"
    result = {"task_id": args.task_id, "url": f"{base}/task/{args.task_id}"}
    if args.command == "export":
        response = api(base, f"{path}/reviews/{args.review_id}/export")
        return write_export(response, args.output, {**result, "review_id": args.review_id})

    task = api(base, path).json()
    papers = task["papers"]
    results = task.get("results") or {}
    if args.command == "status":
        review_fields = ("id", "status", "stage", "message", "progress", "error")
        if task.get("search_mode") == "conference":
            result.update(
                proceedings=results.get("proceedings"),
                trends_ready=bool(results.get("conference_trends")),
                topics=api(base, path + "/ideas").json(),
            )
        if task.get("search_mode") == "benchmark":
            report = results.get("benchmark_report") or {}
            rows = report.get("rows") or []
            result["benchmark"] = {
                "name": report.get("name"),
                "evaluated": sum(row.get("relation") == "evaluated" for row in rows),
                "mentions": sum(row.get("relation") == "mentions" for row in rows),
                "cites_only": sum(row.get("relation") == "cites_only" for row in rows),
                "warnings": (report.get("coverage") or {}).get("warnings") or [],
            }
        return {
            **result,
            "status": task["status"],
            "steps": task["steps"],
            "error": task.get("error"),
            "paper_count": len(papers),
            "coverage_status": results.get("coverage_status"),
            "reviews": [
                {key: entry.get(key) for key in review_fields}
                for entry in results.get("custom_reviews", [])
            ],
        }
    if args.command == "papers":
        if args.offset < 0 or (args.limit is not None and args.limit < 1):
            raise ValueError("--offset must be nonnegative and --limit must be positive")
        fields = (
            "title",
            "year",
            "url",
            "relevance_score",
            "relevance_reason",
            "relevance_evidence",
            "cites_seeds",
        )
        if task.get("search_mode") == "conference":
            fields += ("conference_paper_id", "abstract")
        end = args.offset + args.limit if args.limit is not None else None
        return {
            **result,
            "status": task["status"],
            "papers": [
                {"number": n, **{key: paper.get(key) for key in fields}}
                for n, paper in enumerate(papers[args.offset : end], start=args.offset + 1)
            ],
        }

    if task["status"] in {"pending", "running"}:
        raise ValueError("Search still running. Check status and select papers after it finishes.")
    numbers = list(range(1, len(papers) + 1)) if args.all else args.papers
    if not papers or any(n < 1 or n > len(papers) for n in numbers):
        raise ValueError(f"Select existing paper numbers (task has {len(papers)} papers).")
    payload = {
        "paper_indices": [n - 1 for n in dict.fromkeys(numbers)],
        "language": args.language,
        "instructions": args.instructions,
    }
    review_id = api(base, path + "/write-review", payload).json()["review_id"]
    return {**result, "review_id": review_id}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result = execute(args)
    except (requests.RequestException, ValueError, OSError) as error:
        print(f"paper-research-client: {error}", file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
