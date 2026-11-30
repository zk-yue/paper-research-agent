from unittest.mock import Mock

from backend import retrieval


def seed(name, refs, score=5, status="included"):
    return {
        "title": name,
        "paper_id": name,
        "relevance_score": score,
        "screening_status": status,
        "referenced_works": refs,
    }


def work(ref, year=2025):
    return {
        "id": f"https://openalex.org/{ref}",
        "title": f"Paper {ref}",
        "publication_date": f"{year}-01-01",
        "abstract_inverted_index": {"Robot": [0], "memory": [1]},
    }


def test_references_use_actual_direct_seed_frequency_and_server_date_filter(monkeypatch):
    papers = [
        seed(
            "Seed A",
            ["https://openalex.org/W2", "https://openalex.org/W1", "https://openalex.org/W1"],
        ),
        seed("Seed B", ["https://openalex.org/W1"]),
        seed("Supporting", ["https://openalex.org/W3"], 3, "supporting"),
        seed("Pending", ["https://openalex.org/W4"], 5, "pending"),
    ]
    fake = Mock()
    fake.json.return_value = {"meta": {"count": 3}, "results": [work("W2"), work("W1"), work("W3")]}
    get = Mock(return_value=fake)
    monkeypatch.setattr(retrieval, "_get", get)
    result = retrieval.retrieve_references(papers, 2021)
    assert [p["openalex_id"] for p in result] == [
        "https://openalex.org/W1",
        "https://openalex.org/W2",
    ]
    assert result[0]["citation_count_in_seeds"] == 2
    assert len(result[0]["citation_from"]) == 2
    assert result[0]["abstract"] == "Robot memory"
    assert get.call_args.args[2]["filter"] == "openalex:W1|W2,from_publication_date:2021-01-01"
    assert result.diagnostics[0]["seed_count"] == 2


def test_reference_lookup_is_bounded_and_never_returns_out_of_range(monkeypatch):
    papers = [seed("Seed", [f"https://openalex.org/W{i}" for i in range(70)])]
    fake = Mock()
    fake.json.return_value = {
        "meta": {"count": 60},
        "results": [work(f"W{i}", 2020 if i == 0 else 2025) for i in range(60)],
    }
    get = Mock(return_value=fake)
    monkeypatch.setattr(retrieval, "_get", get)
    result = retrieval.retrieve_references(papers, 2021, limit=100)
    assert len(result) == 20
    assert all(p["published_date"][:4] == "2025" for p in result)
    assert get.call_args.args[2]["per-page"] == 60
    assert result.diagnostics[0]["truncated"]
    assert result.warnings


def test_missing_reference_metadata_is_not_zero_results(monkeypatch):
    get = Mock()
    monkeypatch.setattr(retrieval, "_get", get)
    result = retrieval.retrieve_references([seed("No references", [])], 2021)
    get.assert_not_called()
    assert result == []
    assert result.diagnostics[0]["status"] == "no_reference_metadata"
    assert result.warnings


def test_reference_source_failure_is_preserved(monkeypatch):
    monkeypatch.setattr(
        retrieval, "_get", Mock(side_effect=retrieval.SourceError("HTTP 403", blocked=True))
    )
    result = retrieval.retrieve_references([seed("Seed", ["https://openalex.org/W1"])], 2021)
    assert result == []
    assert result.diagnostics[0]["status"] == "error"
    assert "403" in result.warnings[0]


def test_explicit_prior_art_selection_excludes_retracted_and_needs_no_topic_score(monkeypatch):
    papers = [
        {"title": "Prior art", "referenced_works": ["W1"]},
        {"title": "Retracted", "is_retracted": True, "referenced_works": ["W2"]},
    ]
    fetch = Mock()
    fetch.return_value.json.return_value = {"meta": {"count": 1}, "results": [work("W1")]}
    monkeypatch.setattr(retrieval, "_get", fetch)
    assert not retrieval.retrieve_references(papers, 1900)
    fetch.assert_not_called()
    result = retrieval.retrieve_references(papers, 1900, selected=True)
    assert result[0]["title"] == "Paper W1"
    assert result.diagnostics[0]["seed_count"] == 1


def test_forward_citations_require_real_edges_and_filter_at_source(monkeypatch):
    papers = [
        seed("https://openalex.org/W1", []),
        seed("W2", []),
        seed("W1", []),
        seed("Arxiv-only", []),
        seed("W3", [], score=1),
    ]
    works = [
        {**work("W9"), "referenced_works": ["W2"]},
        {**work("W7", 2021), "referenced_works": ["https://openalex.org/W1", "W2"]},
        {**work("W8", 2010), "referenced_works": ["W2"]},
        {**work("W1"), "referenced_works": ["W2"]},
        {**work("W10"), "is_retracted": True, "referenced_works": ["W1"]},
        {**work("W11"), "referenced_works": ["W100"]},
        {**work("W12"), "publication_date": None, "referenced_works": ["W2"]},
    ]
    fetch = Mock(return_value=Mock(json=lambda: {"meta": {"count": 1245}, "results": works}))
    monkeypatch.setattr(retrieval, "_get", fetch)
    monkeypatch.setenv("OPENALEX_API_KEY", "private-test-value")
    result = retrieval.retrieve_citing_works(papers, 2021)
    params = fetch.call_args.args[2]
    assert params["filter"] == "cites:W1|W2,from_publication_date:2021-01-01"
    assert params["sort"] == "publication_date:desc"
    (row,) = result.diagnostics
    assert (row["seed_count"], row["requested_seed_count"], row["unverified_count"]) == (3, 2, 1)
    assert row["truncated"] and row["total"] == 1245
    assert "private-test-value" not in str(result.diagnostics) + str(result.warnings)
    assert [p["title"] for p in result] == ["Paper W7", "Paper W9"]
    assert result[0]["cites_seeds"] == ["W1", "W2"]
    (edge,) = result[0]["retrieval_provenance"]
    assert edge["variant"] == "citing" and edge["cited_seed_ids"] == ["W1", "W2"]


def test_forward_citations_bound_selected_seeds_and_output(monkeypatch):
    seeds = [{"paper_id": f"W{i}"} for i in range(1, 41)]
    works = [{**work(f"W{i}"), "referenced_works": ["W2"]} for i in range(101, 151)]
    fetch = Mock(return_value=Mock(json=lambda: {"meta": {"count": 50}, "results": works}))
    monkeypatch.setattr(retrieval, "_get", fetch)
    result = retrieval.retrieve_citing_works(seeds, 2021, limit=90, selected=True)
    assert result.diagnostics[0]["requested_seed_count"] == 20
    assert result.diagnostics[0]["seeds_with_openalex_id"] == 40
    assert result.diagnostics[0]["truncated"] and len(result) == 20


def test_forward_missing_ids_empty_results_unverified_and_errors_are_distinct(monkeypatch):
    fetch = Mock(return_value=Mock(json=lambda: {"meta": {"count": 0}, "results": []}))
    monkeypatch.setattr(retrieval, "_get", fetch)
    papers = [seed("W1|W2", []), seed("https://example.org/W3", []), seed("W2,filter:x", [])]
    assert retrieval.retrieve_citing_works(papers, 2021).diagnostics[0]["status"] == "no_seed_ids"
    fetch.assert_not_called()
    papers = [seed("W3", [])]
    assert retrieval.retrieve_citing_works(papers, 2021).diagnostics[0]["status"] == "empty"
    fetch.return_value.json = lambda: {"meta": {"count": 1}, "results": [work("W90")]}
    result = retrieval.retrieve_citing_works(papers, 2021)
    assert result.diagnostics[0]["status"] == "unverified" and result.warnings
    fetch.side_effect = retrieval.SourceError("HTTP 403")
    result = retrieval.retrieve_citing_works(papers, 2021)
    assert result.diagnostics[0]["status"] == "error" and "403" in result.warnings[0]
