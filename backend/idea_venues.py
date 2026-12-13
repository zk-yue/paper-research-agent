"""Venue scope and verifiable examples for civilian robotics research proposals."""

import re
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# Keep the edition explicit: conference ranking is a versioned input to a run.
CATALOG = {
    "version": "CCF 第七版（2026）",
    "url": "https://www.ccf.org.cn/Academic_Evaluation/By_category/",
}
# A robotics-relevant subset of the conference catalogue plus the four requested venues.
# Scope summaries are paired with links to the society or conference itself.
_VENUES = {
    "CoRL": ("Conference on Robot Learning", "机器人与机器学习的交叉研究", "https://www.corl.org/"),
    "RSS": (
        "Robotics: Science and Systems",
        "机器人科学、算法与系统",
        "https://roboticsconference.org/information/cfp/",
    ),
    "ICRA": (
        "International Conference on Robotics and Automation",
        "机器人与自动化的方法和系统",
        "https://www.ieee-ras.org/conferences-workshops/fully-sponsored/icra/",
    ),
    "IROS": (
        "International Conference on Intelligent Robots and Systems",
        "智能机器人与系统",
        "https://www.ieee-ras.org/conferences-workshops/financially-co-sponsored/iros/",
    ),
    "CVPR": (
        "Conference on Computer Vision and Pattern Recognition",
        "计算机视觉与模式识别",
        "https://cvpr.thecvf.com/",
    ),
    "ICCV": (
        "International Conference on Computer Vision",
        "计算机视觉",
        "https://iccv.thecvf.com/",
    ),
    "NeurIPS": (
        "Conference on Neural Information Processing Systems",
        "机器学习方法与应用",
        "https://neurips.cc/",
    ),
    "ICML": (
        "International Conference on Machine Learning",
        "机器学习方法与实验",
        "https://icml.cc/",
    ),
    "AAAI": (
        "AAAI Conference on Artificial Intelligence",
        "人工智能方法与应用",
        "https://aaai.org/conference/aaai/",
    ),
    "ICLR": (
        "International Conference on Learning Representations",
        "表征学习、强化学习与泛化",
        "https://iclr.cc/Conferences/2026/CallForPapers",
    ),
    "ACL": (
        "Annual Meeting of the Association for Computational Linguistics",
        "计算语言学和自然语言处理，可评估具身语言研究",
        "https://www.aclweb.org/portal/acl",
    ),
}
_ROBOTICS = {"CoRL", "RSS", "ICRA", "IROS"}
_STOP = set(
    "with from using learning robot robots robotic robotics based paper research model approach study under through towards versus when effects and for the".split()
)
_HEADERS = {"User-Agent": "PaperResearchAgent/0.1 (research venue lookup)"}


def _terms(text):
    return {word for word in re.findall(r"[a-z]{3,}", text.casefold()) if word not in _STOP}


@lru_cache(maxsize=6)
def _proceedings(venue, year, url):
    """Parse only main-proceedings paper entries from a known volume, cache successful reads."""
    response = requests.get(url, timeout=(4, 10), headers=_HEADERS)
    response.raise_for_status()
    soup = BeautifulSoup(response.content, "html.parser")
    if venue in {"CoRL", "ICML"}:
        entries = [
            (paper.select_one(".title"), paper.select_one('.links a[href$=".html"]'))
            for paper in soup.select("div.paper")
        ]
    else:
        entries = [(a, a) for a in soup.find_all("a", href=re.compile(r"^p\d+\.html$"))]
    papers = [
        {
            "title": title.get_text(" ", strip=True),
            "url": urljoin(url, link["href"]),
            "year": year,
            "source": url,
        }
        for title, link in entries
        if title and link
    ]
    if not papers:
        raise ValueError("未解析到正式论文条目")
    return papers


def _crossref(query, year):
    response = requests.get(
        "https://api.crossref.org/works",
        params={
            "query.bibliographic": query,
            "filter": f"type:proceedings-article,from-pub-date:{year}-01-01",
            "rows": 40,
            "select": "title,container-title,DOI,published",
        },
        timeout=(4, 10),
        headers=_HEADERS,
    )
    response.raise_for_status()
    for record in response.json()["message"]["items"]:
        container = " ".join(record.get("container-title", [])).casefold()
        if re.search(
            r"workshop|companion|symposium|adjunct|demonstration|short papers|findings", container
        ):
            continue
        # Do not accept an acronym/substring as sole evidence of main-track membership.
        for venue, (name, _, _) in _VENUES.items():
            # Names such as "International Conference on Computer Vision, Algorithm,
            # and Image Processing" describe a different conference from ICCV.
            label = re.sub(r"\s*\([^()]*\)\s*$", "", container).strip()
            if not label.endswith(name.casefold()) or not record.get("title"):
                continue
            doi = record.get("DOI", "")
            if venue in {"ICRA", "IROS", "CVPR", "ICCV"} and not re.match(
                rf"^10\.1109/{venue.casefold()}[.0-9]", doi.casefold()
            ):
                continue
            if not doi.startswith("10."):
                continue
            parts = record.get("published", {}).get("date-parts") or [[]]
            if not parts[0]:
                continue
            yield (
                venue,
                {
                    "title": BeautifulSoup(record["title"][0], "html.parser").get_text(
                        " ", strip=True
                    ),
                    "url": "https://doi.org/" + doi,
                    "year": parts[0][0],
                    "source": "Crossref",
                },
            )


def venue_profile(venue):
    name, scope, url = _VENUES[venue]
    return {"id": venue, "name": name, "scope": scope, "scope_url": url}


def venue_context(topic, candidates=None):
    """Return source-backed examples for a later fit assessment, or explicit coverage gaps."""
    year = datetime.now(timezone.utc).year
    queries = []
    for candidate in candidates or []:
        for query in candidate.get("queries", []):
            if isinstance(query, str) and _terms(query):
                queries.append(query)
    if not queries:
        queries.append(topic)
    queries = list(dict.fromkeys(queries))[:2]
    terms = _terms(" ".join([topic, *queries]))
    venues = {
        v: {
            **venue_profile(v),
            "category": "指定机器人会议" if v in _ROBOTICS else "CCF-A",
            "papers": [],
        }
        for v in _VENUES
    }
    gaps = []
    # CoRL's PMLR volume is fixed to a verified edition. RSS volumes are annual (I = 2005).
    volumes = [
        ("CoRL", 2025, "https://proceedings.mlr.press/v305/"),
        ("ICML", 2025, "https://proceedings.mlr.press/v267/"),
        ("RSS", year, f"https://www.roboticsproceedings.org/rss{year - 2004:02d}/"),
    ]
    for venue, edition, url in volumes:
        if edition < year - 3:
            continue
        try:
            venues[venue]["papers"].extend(_proceedings(venue, edition, url))
        except (requests.RequestException, ValueError) as exc:
            gaps.append(f"{venue} {edition} 论文集读取失败 ({type(exc).__name__})")
    for query in queries:
        try:
            for venue, paper in _crossref(query, year - 3):
                venues[venue]["papers"].append(paper)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            gaps.append(f"Crossref 主会论文检索失败 ({type(exc).__name__}): {query}")
    min_overlap = max(1, min(2, len(terms)))
    for venue in venues.values():
        pool = {p["url"]: p for p in venue["papers"]}
        # Title overlap retrieves examples; their actual scientific fit is judged downstream.
        matches = [
            (len(terms & _terms(p["title"])), p)
            for p in pool.values()
            if year - 3 <= p["year"] <= year
        ]
        matches.sort(key=lambda pair: (-pair[0], -pair[1]["year"], pair[1]["title"]))
        venue["papers"] = [p for score, p in matches if score >= min_overlap][:3]
    if not any(v["papers"] for v in venues.values()):
        gaps.append("尚未取得与主题匹配的近期主会论文，会议适配度待核实。")
    return {
        "catalog": dict(CATALOG),
        "venues": list(venues.values()),
        "gaps": gaps,
        "queries": queries,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
