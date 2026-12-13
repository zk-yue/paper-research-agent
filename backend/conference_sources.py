"""Acquire a verified conference corpus separately from related-literature search."""

import re
import time
import unicodedata
from urllib.parse import urlsplit
from xml.etree import ElementTree

from backend import conference_providers as providers
from backend import retrieval
from backend.conference_catalog import normalize_venue
from backend.conference_providers_dblp import dblp

SOURCES = {
    "CoRL": (providers.pmlr, providers.corl_program, providers.openreview, dblp),
    "RSS": (providers.rss, dblp),
    "ICRA": (dblp,),
    "IROS": (dblp,),
    "ICML": (providers.pmlr, providers.openreview, dblp),
    "ICLR": (providers.iclr, providers.openreview, dblp),
    "NeurIPS": (providers.neurips, dblp, providers.openreview),
    "CVPR": (providers.cvf, dblp),
    "ICCV": (providers.cvf, dblp),
}


def fetch_proceedings(venue, year, progress=None):
    venue = normalize_venue(venue)
    if not isinstance(year, int) or isinstance(year, bool) or not 1900 <= year <= 2100:
        raise ValueError("会议年份必须介于 1900 和 2100")
    progress = progress or (lambda message: None)
    attempts = []
    for provider in SOURCES[venue]:
        progress(f"正在核对 {venue} {year} 主会目录（{provider.__name__}）")
        try:
            data = provider(venue, year, progress)
        except providers._SOURCE_ERRORS as exc:
            attempts.append(f"{provider.__name__}：{exc}")
            continue
        data.update(
            venue=venue,
            year=year,
            paper_count=len(data["papers"]),
            abstract_count=sum(bool(p.get("abstract")) for p in data["papers"]),
        )
        data["warnings"] = attempts + data["warnings"]
        for p in data["papers"]:
            p.update(venue=venue, conference_year=year, proceedings_url=data["source_url"])
            p.setdefault("paper_id", p["conference_paper_id"])
            if p.get("abstract"):
                p.setdefault("abstract_url", p["url"])
                p.setdefault("abstract_source", data["source_kind"])
        return data
    raise ValueError(f"未能取得 {venue} {year} 主会目录。" + "；".join(attempts))


def _norm(title):
    return "".join(c for c in unicodedata.normalize("NFKC", str(title)).casefold() if c.isalnum())


def _from_detail(p):
    url = p["url"]
    host = urlsplit(url).hostname
    if fid := providers.forum_id(url):
        data = providers.get(
            "https://api2.openreview.net/notes", {"id": fid}, attempts=1, timeout=(3, 6)
        ).json()
        for note in data.get("notes", []):
            if note.get("id") != fid or not providers._field(note, "abstract"):
                continue
            return {
                "abstract": providers._field(note, "abstract"),
                "abstract_source": "OpenReview",
                "abstract_url": url,
                "pdf_url": "https://openreview.net/pdf?id=" + fid,
                "authors": "; ".join(providers._field(note, "authors") or []),
            }
        return None
    if host not in {
        "www.roboticsproceedings.org",
        "roboticsproceedings.org",
        "openaccess.thecvf.com",
        "proceedings.mlr.press",
        "proceedings.neurips.cc",
        "papers.nips.cc",
    }:
        return None
    doc = providers.html(url)
    abstract = providers.words(doc.select_one("#abstract,.abstract,p.paper-abstract"))
    if not abstract:
        label = doc.find(["b", "h2", "h3", "h4"], string=re.compile(r"^\s*abstract\s*:?\s*$", re.I))
        if label:
            sibling = (label.parent if label.parent.name == "p" else label).find_next_sibling()
            if sibling and sibling.name in ("div", "p"):
                abstract = providers.words(sibling)
    if abstract:
        return {"abstract": abstract, "abstract_source": host, "abstract_url": url}
    return None


def _from_openalex(p):
    title = p["title"]
    doi = str(p.get("doi") or "").lower().removeprefix("https://doi.org/")
    params = {"filter": "doi:" + doi} if doi else {"search.title": title}
    rows, _ = retrieval._openalex_works({**params, "per-page": 3}, time.monotonic() + 10)
    for work in rows:
        if work.get("is_retracted") or not work.get("abstract_inverted_index"):
            continue
        if not doi and _norm(work.get("title", "")) != _norm(title):
            continue
        if doi and str(work.get("doi") or "").lower().removeprefix("https://doi.org/") != doi:
            continue
        info = retrieval._openalex_paper(work, title)
        return {
            **{
                k: info[k]
                for k in (
                    "abstract",
                    "authors",
                    "pdf_url",
                    "openalex_id",
                    "referenced_works",
                    "doi",
                )
            },
            "abstract_source": "OpenAlex",
            "abstract_url": info["openalex_id"],
        }
    return None


def _from_arxiv(p):
    query = " ".join(p["title"].replace('"', " ").split())
    response = retrieval._get(
        "arxiv",
        "https://export.arxiv.org/api/query",
        {
            "search_query": f'ti:"{query}"',
            "start": 0,
            "max_results": 3,
        },
        time.monotonic() + 10,
    )
    feed = ElementTree.fromstring(response.content)
    for node in feed.findall("a:entry", retrieval.ATOM):
        title = retrieval._text(node, "a:title")
        if _norm(title) != _norm(p["title"]):
            continue
        abstract = retrieval._text(node, "a:summary")
        url = retrieval._text(node, "a:id")
        if abstract and url:
            return {
                "abstract": abstract,
                "abstract_source": "arXiv",
                "abstract_url": url,
                "pdf_url": url.replace("/abs/", "/pdf/"),
                "authors": "; ".join(
                    retrieval._text(a, "a:name") for a in node.findall("a:author", retrieval.ATOM)
                ),
            }
    return None


def _from_datacite(p):
    title = p["title"].replace('"', " ")
    data = providers.get(
        "https://api.datacite.org/dois",
        {
            "query": f'titles.title:"{title}"',
            "page[size]": 3,
        },
        attempts=1,
        timeout=(3, 7),
    ).json()
    for record in data.get("data", []):
        identifier = str(record.get("id") or "").lower()
        if not re.fullmatch(r"10\.48550/arxiv\.[a-z\d./-]+", identifier):
            continue
        info = record["attributes"]
        if not any(_norm(t.get("title", "")) == _norm(p["title"]) for t in info.get("titles", [])):
            continue
        abstract = next(
            (
                d["description"]
                for d in info.get("descriptions", [])
                if d.get("descriptionType") == "Abstract" and d.get("description")
            ),
            "",
        )
        if abstract:
            arxiv_id = identifier.removeprefix("10.48550/arxiv.")
            return {
                "abstract": providers.clean(abstract),
                "abstract_source": "arXiv (DataCite)",
                "abstract_url": "https://arxiv.org/abs/" + arxiv_id,
                "pdf_url": "https://arxiv.org/pdf/" + arxiv_id,
                "authors": "; ".join(a["name"] for a in info.get("creators", []) if a.get("name")),
            }
    return None


def enrich_abstracts(papers, progress=None, *, limit=30):
    """Fill missing abstracts for selected seeds without changing corpus IDs or order."""
    rows = [dict(p) for p in papers]
    missing = [p for p in rows if p.get("title") and not p.get("abstract")][: max(0, limit)]
    for number, row in enumerate(missing, 1):
        if progress:
            progress(f"正在补充代表论文摘要 {number}/{len(missing)}")
        for lookup in (_from_detail, _from_datacite, _from_openalex, _from_arxiv):
            try:
                fields = lookup(row)
            except (
                *providers._SOURCE_ERRORS,
                TimeoutError,
                retrieval.SourceError,
                ElementTree.ParseError,
            ):
                continue
            if fields and fields.get("abstract"):
                for key, value in fields.items():
                    if value and not row.get(key):
                        row[key] = value
                break
    return rows
