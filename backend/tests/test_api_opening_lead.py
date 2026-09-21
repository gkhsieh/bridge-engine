import time

from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)

# Same fully-determined, hand-verifiable deal as test_opening_lead.py:
# South holds every spade (trump); North/East/West are pinned to one full
# outside suit each so the deal has exactly one possible shape.
SOUTH_ALL_SPADES = "AKQJT98765432..."


def _base_payload(**overrides):
    payload = {
        "south_hand": SOUTH_ALL_SPADES,
        "level": 1,
        "strain": "S",
        "declarer": "E",
        "north_constraints": {"suit_lengths": {"H": {"min": 13, "max": 13}}},
        "east_constraints": {"suit_lengths": {"D": {"min": 13, "max": 13}}},
        "west_constraints": {"suit_lengths": {"C": {"min": 13, "max": 13}}},
        "num_samples": 3,
    }
    payload.update(overrides)
    return payload


def _poll_until_done(analysis_id, job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/opening-lead/{analysis_id}/poll/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("done", "error", "cancelled"):
            return body
        time.sleep(0.05)
    raise TimeoutError("opening-lead analysis job never finished")


def test_analyze_and_poll_returns_leads_for_a_known_hand():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "analysis_id" in body and "job_id" in body

    result = _poll_until_done(body["analysis_id"], body["job_id"])
    assert result["status"] == "done"
    # All 13 spades are one continuous touching run, so they collapse to a
    # single DD-equivalent representative row (the ace).
    assert len(result["leads"]) == 1
    assert result["leads"][0]["card"] == "SA"
    for lead in result["leads"]:
        assert lead["avg_tricks"] == 13.0
        assert lead["make_pct"] == 100.0


def test_analyze_rejects_west_as_declarer():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload(declarer="W"))
    assert resp.status_code == 422
    assert "South is on lead" in resp.json()["detail"]


def test_analyze_rejects_a_hand_with_the_wrong_card_count():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload(south_hand="AKQJT9876543..."))  # 12 cards
    assert resp.status_code == 422


def test_simulate_more_accumulates_into_the_same_analysis():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload())
    analysis_id = resp.json()["analysis_id"]
    first = _poll_until_done(analysis_id, resp.json()["job_id"])
    assert first["sample_count"] == 3

    more_resp = client.post(f"/api/opening-lead/{analysis_id}/simulate-more", json={})
    assert more_resp.status_code == 200, more_resp.text
    second = _poll_until_done(analysis_id, more_resp.json()["job_id"])
    assert second["sample_count"] == 6  # 3 + 3, accumulated


def test_simulate_more_on_unknown_analysis_id_404s():
    resp = client.post("/api/opening-lead/nonexistent/simulate-more", json={})
    assert resp.status_code == 404


def test_validate_constraint_endpoint_now_accepts_north():
    resp = client.post("/api/constraints/validate", json={"seat": "N", "text": "hcp(hearts) >= 3"})
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "error": None}


def test_analyze_rejects_a_known_card_assigned_to_two_seats():
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(north_known_cards=["HA"], east_known_cards=["HA"]),
    )
    assert resp.status_code == 422


def test_analyze_uses_known_cards_to_narrow_the_predeal():
    # Pin all 13 of North's cards directly -- with North fully fixed to
    # hearts, East to diamonds, and West to clubs (via the suit-length
    # constraints already in _base_payload), the deal is still the single
    # determined shape, just specified a different way.
    north_hearts = [f"H{r}" for r in "AKQJT98765432"]
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(north_constraints={}, north_known_cards=north_hearts),
    )
    assert resp.status_code == 200, resp.text
    result = _poll_until_done(resp.json()["analysis_id"], resp.json()["job_id"])
    assert result["status"] == "done"
    assert result["leads"][0]["avg_tricks"] == 13.0


def test_analyze_collapses_equivalent_leads_to_one_row_each():
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(south_hand="T532.QJ98532.3.2", strain="NT", num_samples=3),
    )
    assert resp.status_code == 200, resp.text
    result = _poll_until_done(resp.json()["analysis_id"], resp.json()["job_id"])
    assert result["status"] == "done"
    by_card = {lead["card"]: lead for lead in result["leads"]}
    assert set(by_card) == {"ST", "S5", "S3", "HQ", "H9", "H5", "H3", "D3", "C2"}
    # Every representative row carries the full list of cards it stands in
    # for, including itself, so the UI can show all of them together.
    assert set(by_card["S3"]["equivalent_cards"]) == {"S3", "S2"}
    assert set(by_card["HQ"]["equivalent_cards"]) == {"HQ", "HJ"}
    assert set(by_card["D3"]["equivalent_cards"]) == {"D3"}


def test_equivalent_cards_survive_simulate_more_accumulation():
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(south_hand="T532.QJ98532.3.2", strain="NT", num_samples=3),
    )
    analysis_id = resp.json()["analysis_id"]
    _poll_until_done(analysis_id, resp.json()["job_id"])

    more_resp = client.post(f"/api/opening-lead/{analysis_id}/simulate-more", json={})
    result = _poll_until_done(analysis_id, more_resp.json()["job_id"])
    by_card = {lead["card"]: lead for lead in result["leads"]}
    assert set(by_card["S3"]["equivalent_cards"]) == {"S3", "S2"}
