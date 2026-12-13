"""Resolve DBLP proceedings volumes, then enumerate only their inproceedings children."""

import re

from backend.conference_providers import _SOURCE_ERRORS, get, paper, result

_STREAMS = {
    "ICRA": ("icra", r"robotics and automation"),
    "IROS": ("iros", r"intelligent robots and systems"),
    "RSS": ("rss", r"robotics:\s*science and systems"),
    "ICML": ("icml", r"conference on machine learning"),
    "CoRL": ("corl", r"conference on robot learning"),
    "NeurIPS": ("nips", r"advances in neural information processing systems"),
    "ICLR": ("iclr", r"conference on learning representations"),
    "CVPR": ("cvpr", r"computer vision and pattern recognition"),
    "ICCV": ("iccv", r"international conference on computer vision"),
}
_SPARQL = "https://sparql.dblp.org/sparql"


def _select(query):
    payload = get(
        _SPARQL,
        {
            "query": "PREFIX dblp: <https://dblp.org/rdf/schema#> " + query,
            "format": "json",
        },
    ).json()
    return [{k: v["value"] for k, v in row.items()} for row in payload["results"]["bindings"]]


def dblp(venue, year, progress):
    series, main_name = _STREAMS[venue]
    stream = f"https://dblp.org/streams/conf/{series}"
    volumes = _select(f"""
        SELECT DISTINCT ?volume ?title ?toc WHERE {{
          ?volume a dblp:Editorship; dblp:publishedInStream <{stream}>;
                      dblp:title ?title; dblp:listedOnTocPage ?toc .
          FILTER(CONTAINS(STR(?title), "{year}"))
        }} ORDER BY ?volume""")
    candidates = {}
    for vol in volumes:
        title = vol["title"]
        if venue == "NeurIPS" and re.search(r"\bcreative ai\b", title, re.I):
            continue
        if not re.search(main_name, title, re.I) or not re.search(rf"\b{year}\b", title):
            continue
        if re.search(
            r"workshops?|companion|tutorials?|symposium|challenges?|datasets and benchmarks|adjunct|doctoral|demonstration|supplement",
            title,
            re.I,
        ):
            continue
        if re.fullmatch(rf"https://dblp\.org/rec/conf/{series}/[\w.:-]+", vol["volume"]):
            candidates[vol["volume"]] = vol
    if not candidates:
        raise ValueError("DBLP 尚无可核实的该届主会卷")
    match = "VALUES ?v { " + " ".join(f"<{v}>" for v in candidates) + " }"
    match += " ?p a dblp:Inproceedings; dblp:publishedAsPartOf ?v ."
    size = _select("SELECT (COUNT(DISTINCT ?p) AS ?count) WHERE { " + match + " }")
    expected = int(size[0]["count"])
    rows, warnings = [], []
    for offset in range(0, expected, 500):
        try:
            # The subquery pages paper identities (not one-to-many author/DOI rows).
            records = _select(
                """
                SELECT ?p (SAMPLE(?t) AS ?title) (SAMPLE(?d) AS ?doi)
                       (GROUP_CONCAT(DISTINCT ?name; SEPARATOR="; ") AS ?authors)
                WHERE { { SELECT DISTINCT ?p WHERE { """
                + match
                + f""" }}
                          ORDER BY ?p LIMIT 500 OFFSET {offset} }}
                  ?p dblp:title ?t .
                  OPTIONAL {{ ?p dblp:doi ?d }}
                  OPTIONAL {{ ?p dblp:authoredBy ?a . ?a dblp:primaryCreatorName ?name }}
                }} GROUP BY ?p ORDER BY ?p"""
            )
            if not records:
                raise ValueError("分页返回空记录")
            for record in records:
                uri = record["p"]
                rows.append(
                    paper(
                        record["title"],
                        record.get("doi") or uri,
                        authors=record.get("authors"),
                        identifier=uri,
                        doi=record.get("doi", ""),
                        dblp_url=uri,
                    )
                )
            progress(f"已读取 DBLP 主会目录 {len(rows)}/{expected} 篇")
        except _SOURCE_ERRORS as exc:
            if not rows:
                raise
            warnings.append(f"DBLP 分页中断（{exc}）。")
            break
    urls = list(dict.fromkeys(v["toc"] for v in candidates.values()))
    data = result(rows, urls[0], "bibliographic_index", expected=expected, warnings=warnings)
    data["volume_urls"] = urls
    return data
