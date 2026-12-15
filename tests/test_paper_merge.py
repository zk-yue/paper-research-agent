from backend.session.corpus import create, ingest
from backend.session.metadata import compact_title_key
from backend.session.retrieval import SearchResults


def test_merges_arxiv_and_imported_versions(tmp_path):
    gs_paper = {
        "title": "TacSE3:EquivariantSE (3) Motion Estimation from Low-Texture Visuotactile Images for In-Gripper Tracking and Compensation",
        "source": "google_scholar",
        "paper_id": "gs_-4504773545519295721",
        "url": "https://arxiv.org/abs/2605.17929",
        "citations": 12,
    }
    arxiv_paper = {
        "title": "TacSE3: Equivariant SE(3) Motion Estimation from Low-Texture Visuotactile Images for In-Gripper Tracking and Compensation",
        "source": "arxiv",
        "paper_id": "2605.17929v2",
        "url": "http://arxiv.org/abs/2605.17929v2",
        "pdf_url": "https://arxiv.org/pdf/2605.17929v2",
    }

    data = create(tmp_path / "run", "tracking", ["direct"])
    ingest(data, SearchResults([gs_paper, arxiv_paper]), "direct", "import")
    assert list(data["papers"]) == ["P001"]
    merged = data["papers"]["P001"]
    assert merged["paper_id"] == "2605.17929v2"
    assert merged["pdf_url"] == "https://arxiv.org/pdf/2605.17929v2"
    assert merged["citations"] == 12
    assert merged["source"] == "arxiv+google_scholar"
    assert merged["title"] == arxiv_paper["title"]


def test_matches_titles_with_missing_spaces():
    first = "Residual Rotation Correction using Tactile Equivariance"
    second = "Residual rotation correction usingtactile equivariance"
    assert compact_title_key(first) == compact_title_key(second)
