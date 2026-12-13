"""Read edition-specific catalogues. Each provider must establish main-track membership."""

import re
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

_HEADERS = {"User-Agent": "PaperResearchAgent/0.1 (academic proceedings lookup)"}
_SOURCE_ERRORS = (requests.RequestException, ValueError, KeyError, TypeError)


def get(url, params=None, *, attempts=2, timeout=(6, 25)):
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(url, params=params, headers=_HEADERS, timeout=timeout)
            if response.status_code == 200:
                return response
            if response.status_code < 500 or attempt == attempts:
                raise ValueError(f"HTTP {response.status_code}")
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == attempts:
                raise ValueError(
                    f"{urlsplit(url).hostname} 网络请求失败（{type(exc).__name__}）"
                ) from exc
    raise ValueError("目录请求失败")


def html(url):
    return BeautifulSoup(get(url).content, "html.parser")


def clean(value):
    return " ".join(str(value or "").split())


def words(node):
    return clean(node.get_text(" ", strip=True)) if node else ""


def forum_id(url):
    parts = urlsplit(url or "")
    if parts.hostname == "openreview.net" and parts.path == "/forum":
        ids = parse_qs(parts.query).get("id", [])
        if len(ids) == 1 and re.fullmatch(r"[\w-]+", ids[0]):
            return ids[0]
    return ""


def paper(title, url, *, authors="", abstract="", identifier=None, **extra):
    return {
        "conference_paper_id": identifier or url,
        "title": clean(title),
        "url": url,
        "authors": clean(authors),
        "abstract": clean(abstract),
        **extra,
    }


def result(rows, url, kind, *, expected=None, warnings=(), incomplete=False):
    by_id = {}
    for row in rows:
        if row["title"] and row["url"] and row["conference_paper_id"]:
            by_id.setdefault(row["conference_paper_id"], row)
    if not by_id:
        raise ValueError("未取得可核实的主会论文条目")
    notes = list(warnings)
    if expected is not None and len(by_id) != expected:
        incomplete = True
        notes.append(f"来源标明 {expected} 篇，已取得 {len(by_id)} 篇唯一论文。")
    return {
        "papers": list(by_id.values()),
        "source_url": url,
        "source_kind": kind,
        "expected_count": expected,
        "coverage": "partial" if incomplete else "complete",
        "warnings": notes,
    }


def _field(note, key):
    value = note.get("content", {}).get(key)
    return value.get("value") if isinstance(value, dict) else value


_GROUPS = {
    "CoRL": "robot-learning.org/CoRL",
    "ICLR": "ICLR.cc",
    "NeurIPS": "NeurIPS.cc",
    "ICML": "ICML.cc",
}


def openreview(venue, year, progress):
    group = f"{_GROUPS[venue]}/{year}/Conference"
    url = f"https://openreview.net/group?id={group}"
    rows, seen = [], set()
    offset, expected = 0, None
    warnings = []
    while True:
        try:
            data = get(
                "https://api2.openreview.net/notes",
                {
                    "content.venueid": group,
                    "limit": 500,
                    "offset": offset,
                    "sort": "id:asc",
                },
            ).json()
            batch = data["notes"]
            expected = int(data["count"])
            if not isinstance(batch, list):
                raise ValueError("notes 不是列表")
            before = len(seen)
            for note in batch:
                if _field(note, "venueid") != group:
                    continue
                identifier = note.get("forum") or note.get("id")
                if not identifier or identifier in seen or not _field(note, "title"):
                    continue
                seen.add(identifier)
                rows.append(
                    paper(
                        _field(note, "title"),
                        "https://openreview.net/forum?id=" + identifier,
                        identifier="openreview:" + identifier,
                        authors="; ".join(_field(note, "authors") or []),
                        abstract=_field(note, "abstract"),
                        keywords=_field(note, "keywords") or [],
                        pdf_url="https://openreview.net/pdf?id=" + identifier,
                    )
                )
            offset += len(batch)
            if offset >= expected or not batch or len(seen) == before:
                break
            progress(f"OpenReview 已读取 {len(rows)}/{expected} 篇")
        except _SOURCE_ERRORS as exc:
            if not rows:
                raise
            warnings.append(f"OpenReview 分页中断（{exc}）。")
            break
    data = result(
        rows,
        url,
        "official_accepted",
        expected=expected,
        warnings=warnings,
        incomplete=bool(warnings),
    )
    if venue == "NeurIPS" and year >= 2022:
        data.update(coverage="partial", expected_count=None)
        data["warnings"].append(
            f"只核实了 OpenReview Conference 分组（来源记录 {expected} 篇），其余正式卷轨道尚未核实。"
        )
    return data


def corl_program(venue, year, progress):
    url = f"https://{year}.corl.org/program/accepted-papers"
    outer = html(url)
    docs = [outer] + [
        BeautifulSoup(node["data-code"], "html.parser") for node in outer.select("[data-code]")
    ]
    rows, expected = [], None
    for doc in docs:
        headings = " ".join(words(node) for node in doc.select("title,h1,h2"))
        if not re.search(rf"\bCoRL\s+{year}\b", headings, re.I):
            continue
        for node in doc.find_all(["p", "span", "div"], string=re.compile("accepted papers", re.I)):
            count = re.match(r"\s*([\d,]+)\s+accepted papers\b", words(node), re.I)
            if count:
                expected = int(count[1].replace(",", ""))
                break
        for node in doc.select("li.paper a[href],tr.paper a[href],table td a[href]"):
            ident = forum_id(node["href"])
            if ident:
                rows.append(paper(words(node), node["href"], identifier="openreview:" + ident))
    data = result(rows, url, "official_accepted", expected=expected)
    try:
        bulk = openreview(venue, year, progress)
    except _SOURCE_ERRORS as exc:
        data["warnings"].append(f"OpenReview 批量摘要暂不可用（{exc}），已保留官方目录。")
    else:
        indexed = {p["conference_paper_id"]: p for p in bulk["papers"]}
        for row in data["papers"]:
            match = indexed.get(row["conference_paper_id"])
            if match:
                for key in ("abstract", "authors", "keywords", "pdf_url"):
                    row[key] = match.get(key)
                if row["abstract"]:
                    row.update(abstract_source="OpenReview", abstract_url=match["url"])
        data["warnings"].extend(bulk["warnings"])
    return data


def pmlr(venue, year, progress):
    base = "https://proceedings.mlr.press/"
    # Entire label must match; the PMLR catalogue also includes workshops at ICML.
    label = re.compile(rf"volume \d+ (?:proceedings of )?{venue} {year}(?: proceedings)?", re.I)
    volume = next(
        (
            urljoin(base, a["href"]).rstrip("/") + "/"
            for a in html(base).select("li a[href]")
            if label.fullmatch(words(a.parent)) and re.fullmatch(r"/?v\d+/?", a["href"])
        ),
        "",
    )
    if not volume:
        raise ValueError("PMLR 索引尚无该届主会卷")
    doc = html(volume)
    rows = []
    missed = 0
    for block in doc.select("div.paper"):
        link = block.select_one('.links a[href$=".html"]')
        title = words(block.select_one(".title"))
        if not link or not title:
            missed += 1
            continue
        if re.fullmatch(r"(?:Preface|Editorial|Proceedings of .*?)", title, re.I):
            continue
        url = urljoin(volume, link["href"])
        pdf = block.select_one('.links a[href$=".pdf"]')
        rows.append(
            paper(
                title,
                url,
                authors=words(block.select_one(".authors")),
                pdf_url=urljoin(volume, pdf["href"]) if pdf else "",
            )
        )
    warnings = [f"{missed} 条目录记录未能解析。"] if missed else []
    data = result(rows, volume, "official_proceedings", warnings=warnings, incomplete=bool(missed))
    # PMLR publishes a single BibTeX bibliography including abstracts. Match by canonical URL.
    bib = next((a for a in doc.select('a[href$=".bib"]') if words(a).lower() == "bib"), None)
    if bib:
        try:
            bibliography = get(urljoin(volume, bib["href"])).text
            by_url = {p["url"]: p for p in data["papers"]}
            for entry in re.split(r"(?m)^@\w+\s*[{(]", bibliography):
                u = re.search(r"(?im)^\s*url\s*=\s*[{\"]([^}\"]+)", entry)
                # PMLR emits braced, potentially multiline values; delimit by the next field.
                abstract = re.search(
                    r"(?ims)^\s*abstract\s*=\s*\{(.*?)\}\s*,?\s*(?:\n\s*\w+\s*=|\n\s*\}\s*$)", entry
                )
                if u and abstract and (p := by_url.get(u[1].strip())):
                    p.update(
                        abstract=clean(abstract[1]), abstract_source="PMLR", abstract_url=p["url"]
                    )
        except _SOURCE_ERRORS as exc:
            data["warnings"].append(f"PMLR 整卷摘要未取得（{exc}）。")
    return data


def rss(venue, year, progress):
    if year < 2005:
        raise ValueError("RSS 创办于 2005 年")
    url = f"https://www.roboticsproceedings.org/rss{year - 2004:02d}/index.html"
    doc = html(url)
    rows = []
    for a in doc.find_all("a", href=re.compile(r"^(?:\./)?p\d+\.html$")):
        if not words(a):
            continue
        tr = a.find_parent("tr") or a.parent
        pdf = tr.select_one('a[href$=".pdf"]')
        rows.append(
            paper(
                words(a),
                urljoin(url, a["href"]),
                authors=words(tr.find("i")),
                pdf_url=urljoin(url, pdf["href"]) if pdf else "",
            )
        )
    return result(rows, url, "official_proceedings")


def cvf(venue, year, progress):
    url = f"https://openaccess.thecvf.com/{venue}{year}?day=all"
    doc = html(url)
    rows = []
    items = doc.select("dt.ptitle")
    # Earlier CVF pages link each proceedings day separately.
    if not items:
        pages = list(
            dict.fromkeys(
                urljoin(url, a["href"])
                for a in doc.select("a[href]")
                if re.fullmatch(rf"(?:/{venue}{year})?\?day=\d{{4}}-\d{{2}}-\d{{2}}", a["href"])
            )
        )
        warnings = []
        for page in pages:
            try:
                entries = html(page).select("dt.ptitle")
                if not entries:
                    raise ValueError("该日目录为空")
                items.extend(entries)
            except _SOURCE_ERRORS as exc:
                warnings.append(f"{page} 读取失败（{exc}）。")
    else:
        warnings = []
    for item in items:
        a = item.select_one("a[href]")
        if not a:
            warnings.append("一条目录记录缺少链接。")
            continue
        link = urljoin(url, a["href"])
        if not re.search(rf"/content(?:/|_){venue}_?{year}/html/", urlsplit(link).path, re.I):
            continue
        authors = item.find_next_sibling("dd")
        rows.append(
            paper(
                words(a),
                link,
                authors=words(authors),
                pdf_url=link.replace("/html/", "/papers/").removesuffix(".html") + ".pdf",
            )
        )
    return result(rows, url, "official_proceedings", warnings=warnings, incomplete=bool(warnings))


def neurips(venue, year, progress):
    # The year-only URL can identify a different book (Creative AI in 2025).
    base = "https://proceedings.neurips.cc/"
    main_book = re.compile(
        r"(?:Advances in )?Neural Information Processing Systems \d+(?: Main Conference)?", re.I
    )
    books = [
        a
        for a in html(base).select("a[href]")
        if main_book.fullmatch(words(a))
        and re.fullmatch(rf"/(?:paper_files/paper|paper)/{year}(?:/[\w-]+)?/?", a["href"])
    ]
    if len(books) != 1:
        raise ValueError("NeurIPS 官方索引未能唯一定位该届主会正式卷")
    url = urljoin(base, books[0]["href"])
    doc = html(url)
    if words(doc.find("h1")).casefold() != words(books[0]).casefold():
        raise ValueError("NeurIPS 卷页与官方索引的主会卷名不一致")
    total = re.fullmatch(r"([\d,]+) papers?", words(doc.select_one(".paper-count")), re.I)
    expected = int(total[1].replace(",", "")) if total else None
    rows = []
    for a in doc.select('.paper-list li a[href*="-Abstract"]'):
        li = a.find_parent("li")
        href = a["href"]
        if not re.fullmatch(
            rf"/(?:paper_files/paper|paper)/{year}/hash/[\w-]+-Abstract(?:-[\w-]+)?\.html",
            href,
            re.I,
        ):
            continue
        link = urljoin(url, href)
        rows.append(
            paper(
                words(a),
                link,
                authors=words(li.select_one(".paper-authors,i")),
                track=words(li.select_one(".paper-track-badge")),
            )
        )
    return result(rows, url, "official_proceedings", expected=expected)


def iclr(venue, year, progress):
    site = "https://iclr.cc"
    url = f"{site}/virtual/{year}/papers.html"
    prefix = f"{site}/static/virtual/data/iclr-{year}"
    payload = get(prefix + "-orals-posters.json").json()
    events = payload["results"]
    if not isinstance(events, list):
        raise ValueError("会议 JSON 缺少活动列表")
    incomplete = bool(payload.get("next")) or len(events) != payload.get("count", len(events))
    warnings = ["当前会议 JSON 未包含全部活动。"] if incomplete else []
    abstracts = {}
    abstract_problem = ""
    if any(not event.get("abstract") for event in events):
        try:
            abstracts = get(prefix + "-abstracts.json").json()
            if not isinstance(abstracts, dict):
                raise ValueError("摘要数据格式异常")
        except _SOURCE_ERRORS as exc:
            abstracts = {}
            abstract_problem = str(exc)
    rows = []
    group = f"ICLR.cc/{year}/Conference"
    seen = set()
    # The schedule creates a second event for an oral, sometimes with a synthetic forum URL.
    events = sorted(events, key=lambda e: str(e.get("sourceid", "")).startswith("-"))
    for e in events:
        if parse_qs(urlsplit(e.get("sourceurl") or "").query).get("id") != [group]:
            continue
        if not str(e.get("decision") or "").lower().startswith("accept"):
            continue
        link = e.get("paper_url") or ""
        fid = forum_id(link)
        number = str(e.get("sourceid") or "").lstrip("-") or fid
        if not number or number in seen:
            continue
        if not fid or fid.startswith(f"{year}-"):
            link = urljoin(site, e.get("virtualsite_url") or "")
            if link == site:
                warnings.append("一条主会记录缺少论文链接。")
                incomplete = True
                continue
            ident = link
        else:
            ident = "openreview:" + fid
        seen.add(number)
        rows.append(
            paper(
                e["name"],
                link,
                identifier=ident,
                authors="; ".join(a["fullname"] for a in e.get("authors", []) if a.get("fullname")),
                abstract=abstracts.get(str(e.get("id"))) or e.get("abstract"),
                keywords=e.get("keywords") or [],
                abstract_source="ICLR",
                abstract_url=urljoin(site, e.get("virtualsite_url") or ""),
                pdf_url=e.get("paper_pdf_url") or "",
            )
        )
    # Oral + poster presentations may list the same paper under different event IDs.
    rows.sort(key=lambda p: not p["abstract"])
    if abstract_problem and any(not p["abstract"] for p in rows):
        warnings.append(f"部分 ICLR 官方摘要缺失，补充摘要文件不可用（{abstract_problem}）。")
    return result(rows, url, "official_accepted", warnings=warnings, incomplete=incomplete)
