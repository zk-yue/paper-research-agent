from datetime import datetime, timezone

from backend import idea_venues


def test_precedents_require_correct_main_track_and_a_matching_topic(monkeypatch):
    current_year = datetime.now(timezone.utc).year
    titles = ["Robust tactile grasping", "Grasping a theorem in topology"]
    labels = [
        "2025 IEEE International Conference on Robotics and Automation (ICRA)",
        "International Conference on Computer Vision, Algorithm, and Image Processing (CVAIP 2025)",
        "2025 IEEE/CVF Conference on Computer Vision and Pattern Recognition Workshops (CVPRW)",
    ]

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "message": {
                    "items": [
                        {
                            "title": [title],
                            "container-title": [label],
                            "DOI": f"10.1109/icra123.2025.{idx}.{len(title)}",
                            "published": {"date-parts": [[current_year - 1]]},
                        }
                        for idx, label in enumerate(labels)
                        for title in titles
                    ]
                }
            }

    monkeypatch.setattr(idea_venues.requests, "get", lambda *a, **kw: Reply())
    monkeypatch.setattr(idea_venues, "_proceedings", lambda *a: [])
    result = idea_venues.venue_context("tactile grasping")
    assert result["catalog"]["url"].startswith("https://www.ccf.org.cn/")
    assert not any(v["papers"] for v in result["venues"] if v["id"] != "ICRA")
    assert [p["title"] for v in result["venues"] for p in v["papers"]] == [titles[0]]


def test_venue_outage_keeps_scope_and_exposes_evidence_gap(monkeypatch):
    def unavailable(*a, **kw):
        raise idea_venues.requests.Timeout()

    monkeypatch.setattr(idea_venues, "_proceedings", unavailable)
    monkeypatch.setattr(idea_venues, "_crossref", unavailable)
    result = idea_venues.venue_context("robotic walking")
    assert result["gaps"] and all(not v["papers"] for v in result["venues"])
    assert all(v["scope_url"].startswith("https://") for v in result["venues"])
