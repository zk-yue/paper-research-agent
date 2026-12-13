from html import escape
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from backend import conference_providers as providers
from backend import conference_providers_dblp as db
from backend import conference_sources as sources


def soup(text):
    return BeautifulSoup(text, "html.parser")


def answer(payload):
    return SimpleNamespace(json=lambda: payload)


def fail(*args, **kwargs):
    raise ValueError("HTTP 403")


def corl_page(count=2):
    wam = '<a href="https://openreview.net/forum?id=Bshs9HDDiu">World Action Models are Zero-shot Policies</a>'
    vla = '<a href="https://openreview.net/forum?id=X2mRYIgshj">DualSpace-VLA: Coupling Cartesian-Space Motion Intent with Joint-Space Execution in Vision-Language-Action Policies</a>'
    embedded = f"""<h1>CoRL 2026 Accepted Papers</h1><p>{count} accepted papers · 1 oral</p>
        <ul><li class="paper">{wam}</li></ul>
        <table><tr class="paper"><td>{vla}</td></tr><tr class="paper"><td>{wam}</td></tr></table>"""
    return soup(
        f'<title>CoRL 2026 - Accepted Papers</title><div data-code="{escape(embedded, quote=True)}"></div>'
    )


@pytest.mark.parametrize("count,coverage", [(2, "complete"), (687, "partial")])
def test_corl_programme_fallback_and_missing_abstracts(monkeypatch, count, coverage):
    def catalogue(url):
        return soup("<ul></ul>") if "mlr.press" in url else corl_page(count)

    monkeypatch.setattr(providers, "html", catalogue)
    monkeypatch.setattr(providers, "openreview", fail)
    data = sources.fetch_proceedings("corl", 2026)
    assert data["expected_count"] == count and data["paper_count"] == 2
    assert data["coverage"] == coverage and data["abstract_count"] == 0
    assert {p["conference_paper_id"] for p in data["papers"]} == {
        "openreview:Bshs9HDDiu",
        "openreview:X2mRYIgshj",
    }
    assert data["source_kind"] == "official_accepted"
    assert "OpenReview" in " ".join(data["warnings"])


def test_openreview_checks_exact_accepted_group_and_second_page(monkeypatch):
    offsets = []
    group = "robot-learning.org/CoRL/2026/Conference"

    def note(id_, venue):
        return {
            "id": id_,
            "content": {
                "title": {"value": "Paper " + id_},
                "authors": {"value": ["A", "B"]},
                "abstract": {"value": "Abstract"},
                "venueid": {"value": venue},
            },
        }

    def get(url, params):
        assert params["content.venueid"] == group
        offsets.append(params["offset"])
        return answer(
            {
                "count": 3,
                "notes": [note("a", group), note("b", group + "/Submission")]
                if params["offset"] == 0
                else [note("c", group)],
            }
        )

    monkeypatch.setattr(providers, "get", get)
    data = providers.openreview("CoRL", 2026, lambda m: None)
    assert offsets == [0, 2] and data["coverage"] == "partial"
    assert [p["authors"] for p in data["papers"]] == ["A; B", "A; B"]


@pytest.mark.parametrize("venue", ["ICML", "CoRL"])
def test_pmlr_resolves_edition_and_deduplicates(monkeypatch, venue):
    index = soup(
        f'<ul><li><a href="v10">Volume 10</a> Some Workshop at {venue} 2022</li><li><a href="v101">Volume 101</a> Proceedings of {venue} 2022</li></ul>'
    )
    paper = '<div class="paper"><p class="title">Study A</p><p class="authors">A. B.</p><p class="links"><a href="a.html">abs</a></p></div>'
    volume = soup('<a href="volume.bib">bib</a>' + paper * 2)

    def page(url):
        return index if url == "https://proceedings.mlr.press/" else volume

    monkeypatch.setattr(providers, "html", page)
    monkeypatch.setattr(
        providers,
        "get",
        lambda _: SimpleNamespace(
            text="@inproceedings{a,\nurl={https://proceedings.mlr.press/v101/a.html},\nabstract={Plain {text} over\ntwo lines}\n}\n"
        ),
    )
    data = sources.fetch_proceedings(venue, 2022)
    assert data["source_url"] == "https://proceedings.mlr.press/v101/"
    assert (
        data["paper_count"] == 1 and data["papers"][0]["abstract"] == "Plain {text} over two lines"
    )


@pytest.mark.parametrize("venue", ["CVPR", "ICCV"])
def test_cvf_excludes_workshop_and_other_year(monkeypatch, venue):
    def entry(s, year):
        return f'<dt class="ptitle"><a href="/content/{s}{year}/html/ABC.html">Test</a></dt><dd>Author</dd>'

    monkeypatch.setattr(
        providers,
        "html",
        lambda _: soup(
            "<dl>" + entry(venue, 2025) + entry(venue + "W", 2025) + entry(venue, 2024) + "</dl>"
        ),
    )
    data = sources.fetch_proceedings(venue, 2025)
    assert data["paper_count"] == 1 and data["papers"][0]["authors"] == "Author"


def test_rss_directory_and_detail(monkeypatch):
    def page(url):
        if url.endswith("index.html"):
            return soup(
                '<table><tr><td><a href="p001.html">Dynamics</a><i>J Smith</i></td><td><a href="p001.pdf">PDF</a></td></tr></table>'
            )
        return soup("<p><b>Abstract:</b></p><p>Experimental evidence.</p>")

    monkeypatch.setattr(providers, "html", page)
    data = sources.fetch_proceedings("RSS", 2025)
    enriched = sources.enrich_abstracts(data["papers"])
    assert data["papers"][0]["abstract"] == ""
    assert enriched[0]["abstract"] == "Experimental evidence."
    assert enriched[0]["abstract_url"].endswith("/rss21/p001.html")


@pytest.mark.parametrize(
    "markup",
    [
        '<h2 class="section-label">Abstract</h2><p class="paper-abstract">A <i>verified</i> result.</p>',
        "<h2>Abstract</h2><p>A <i>verified</i> result.</p>",
    ],
)
def test_neurips_official_detail_abstract(monkeypatch, markup):
    url = "https://proceedings.neurips.cc/paper_files/paper/2023/hash/example-Abstract-Conference.html"
    monkeypatch.setattr(providers, "html", lambda link: soup(markup))
    row = sources.enrich_abstracts([providers.paper("Study", url)])[0]
    assert row["abstract"] == "A verified result."
    assert row["abstract_url"] == url
    assert row["abstract_source"] == "proceedings.neurips.cc"


@pytest.mark.parametrize(
    "year,tracks",
    [
        (2021, [""]),
        (2023, ["Conference", "Datasets_and_Benchmarks"]),
        (2024, ["Conference", "Datasets_and_Benchmarks_Track"]),
        (2025, ["Conference", "Datasets_and_Benchmarks_Track", "Position_Paper_Track"]),
    ],
)
def test_neurips_all_papers_in_selected_proceedings(monkeypatch, year, tracks):
    stem = f"/paper_files/paper/{year}"
    main = f"{stem}/vol38-main-conference" if year == 2025 else stem
    title = f"Advances in Neural Information Processing Systems {year - 1987}" + (
        " Main Conference" if year == 2025 else ""
    )
    index = f'<a href="{main}">{title}</a>'
    if year == 2025:
        index += (
            f'<a href="{stem}">Advances in Neural Information Processing Systems 38 Creative AI</a>'
        )
    index += f'<a href="https://datasets-benchmarks-proceedings.neurips.cc/paper/{year}">Datasets and Benchmarks</a>'

    def link(track):
        suffix = "-" + track if track else ""
        return f'<li data-track="{track.lower()}"><a href="{stem}/hash/p-Abstract{suffix}.html">{track or "Paper"}</a></li>'

    def page(url):
        if url == "https://proceedings.neurips.cc/":
            return soup(index)
        assert url == "https://proceedings.neurips.cc" + main
        return soup(
            f'<h1>{title}</h1><span class="paper-count">{len(tracks)} papers</span>'
            + '<ul class="paper-list">'
            + "".join(map(link, tracks))
            + "</ul>"
            + "<nav><ul>"
            + link("Workshop")
            + link("Creative_AI_Track")
            + link("Demo")
            + "</ul></nav>"
        )

    monkeypatch.setattr(providers, "html", page)
    d = sources.fetch_proceedings("NeurIPS", year)
    assert [p["title"] for p in d["papers"]] == [t or "Paper" for t in tracks]
    assert d["coverage"] == "complete" and d["expected_count"] == len(tracks)


def test_neurips_openreview_fallback_identifies_limited_coverage(monkeypatch):
    group = "NeurIPS.cc/2025/Conference"
    monkeypatch.setattr(
        providers,
        "get",
        lambda *a: answer(
            {
                "notes": [
                    {
                        "id": "p",
                        "content": {"venueid": {"value": group}, "title": {"value": "A study"}},
                    }
                ],
                "count": 1,
            }
        ),
    )
    data = providers.openreview("NeurIPS", 2025, lambda _: None)
    assert data["coverage"] == "partial" and data["expected_count"] is None
    assert "Conference 分组" in data["warnings"][-1]


def test_iclr_deduplicates_synthetic_oral_events_and_excludes_other_tracks(monkeypatch):
    group = "ICLR.cc/2026/Conference"

    def event(name, sourceid, eventid, fid, venue=group):
        return {
            "id": eventid,
            "sourceid": sourceid,
            "name": name,
            "decision": "Accept (Oral)",
            "sourceurl": "https://openreview.net/group?id=" + venue,
            "paper_url": "https://openreview.net/forum?id=" + fid,
        }

    events = [
        event("Accepted", -42, 10, "2026-Oral-synthetic"),
        event("Accepted", 42, 11, "real"),
        event("Workshop", 100, 12, "extra", "ICLR.cc/2026/Workshop"),
    ]
    monkeypatch.setattr(
        providers,
        "get",
        lambda url: answer(
            {"count": 3, "results": events} if "posters" in url else {"11": "Accepted abstract"}
        ),
    )
    data = sources.fetch_proceedings("ICLR", 2026)
    assert (
        data["paper_count"] == 1 and data["papers"][0]["conference_paper_id"] == "openreview:real"
    )
    assert data["abstract_count"] == 1


def test_iclr_inline_abstracts_in_older_editions(monkeypatch):
    event = {
        "id": 123,
        "sourceid": 42,
        "name": "Accepted",
        "decision": "Accept (Poster)",
        "sourceurl": "https://openreview.net/group?id=ICLR.cc/2024/Conference",
        "paper_url": "https://openreview.net/forum?id=real",
        "abstract": "Inline evidence.",
    }

    def get(url):
        assert url.endswith("-orals-posters.json")
        return answer({"count": 1, "results": [event]})

    monkeypatch.setattr(providers, "get", get)
    data = sources.fetch_proceedings("ICLR", 2024)
    assert data["abstract_count"] == 1 and data["warnings"] == []


@pytest.mark.parametrize(
    "venue,full_name",
    [("ICRA", "Robotics and Automation"), ("IROS", "Intelligent Robots and Systems")],
)
def test_dblp_count_selected_volume_only(monkeypatch, venue, full_name):
    uri = f"https://dblp.org/rec/conf/{venue.lower()}/2025"

    def select(query):
        if "Editorship" in query:
            return [
                {
                    "volume": uri,
                    "title": "Conference on " + full_name + " 2025",
                    "toc": "https://dblp.org/db/volume",
                },
                {
                    "volume": uri + "w",
                    "title": full_name + " 2025 Workshops",
                    "toc": "https://dblp.org/db/workshop",
                },
            ]
        assert uri + "w" not in query
        if "COUNT" in query:
            return [{"count": "3"}]
        return [
            {
                "p": uri + "a",
                "title": "A volume paper",
                "authors": "First",
                "doi": "https://doi.org/10.abc/example",
            }
        ]

    monkeypatch.setattr(db, "_select", select)
    data = sources.fetch_proceedings(venue, 2025)
    assert data["expected_count"] == 3 and data["paper_count"] == 1
    assert data["source_kind"] == "bibliographic_index" and data["coverage"] == "partial"


def test_enrichment_rejects_nearby_title(monkeypatch):
    orig = providers.paper("My new method", "https://openreview.net/forum?id=one")
    monkeypatch.setattr(providers, "get", lambda *args, **kwargs: answer({}))
    monkeypatch.setattr(
        sources.retrieval,
        "_openalex_works",
        lambda *a: ([{"title": "My new model", "abstract_inverted_index": {"abc": [1]}}], 1),
    )
    monkeypatch.setattr(sources, "_from_arxiv", lambda p: None)
    assert sources.enrich_abstracts([orig])[0]["abstract"] == ""
    assert sources.enrich_abstracts([orig], limit=0) == [orig]


def test_datacite_enrichment_preserves_conference_identity(monkeypatch):
    orig = providers.paper(
        "My new method", "https://openreview.net/forum?id=one", identifier="openreview:one"
    )
    metadata = {
        "id": "10.48550/arXiv.2602.15922",
        "attributes": {
            "titles": [{"title": "My New Method"}],
            "descriptions": [{"descriptionType": "Abstract", "description": "Evidence."}],
        },
    }
    monkeypatch.setattr(
        providers,
        "get",
        lambda url, *args, **kwargs: answer({"data": [metadata]} if "datacite" in url else {}),
    )
    row = sources.enrich_abstracts([orig])[0]
    assert row["abstract_url"] == "https://arxiv.org/abs/2602.15922"
    assert row["abstract"] == "Evidence." and row["url"] == orig["url"]
    assert row["conference_paper_id"] == "openreview:one"


def test_no_verified_catalog_is_error(monkeypatch):
    monkeypatch.setitem(sources.SOURCES, "CoRL", (fail,))
    with pytest.raises(ValueError, match="HTTP 403"):
        sources.fetch_proceedings("CoRL", 2026)
