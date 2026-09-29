import time

from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)

# Same fully-determined, hand-verifiable deal as test_opening_lead.py: South
# holds every spade (trump); North/East/West are pinned to one full outside
# suit each via known cards (NOT suit-length constraints -- confirmed
# directly that generate_deals' rejection sampling essentially never
# satisfies three simultaneous "exactly this suit" constraints by chance,
# and silently falls back to ignoring them; this only went unnoticed
# because South's complete spade holding makes avg_tricks/make_pct true
# regardless of how the other 39 cards fall. Known-card pinning leaves
# nothing left to search for, so it's both deterministic and fast).
SOUTH_ALL_SPADES = "AKQJT98765432..."
NORTH_ALL_HEARTS = [f"H{r}" for r in "AKQJT98765432"]
EAST_ALL_DIAMONDS = [f"D{r}" for r in "AKQJT98765432"]
WEST_ALL_CLUBS = [f"C{r}" for r in "AKQJT98765432"]


def _base_payload(**overrides):
    payload = {
        "south_hand": SOUTH_ALL_SPADES,
        "level": 1,
        "strain": "S",
        "declarer": "E",
        "north_known_cards": NORTH_ALL_HEARTS,
        "east_known_cards": EAST_ALL_DIAMONDS,
        "west_known_cards": WEST_ALL_CLUBS,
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
    assert result["warning"] is None  # genuinely determined, not a fallback to random deals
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


def test_analyze_rejects_invalid_global_constraints():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload(global_constraints="this is not valid((("))
    assert resp.status_code == 422
    assert "global_constraints" in str(resp.json()["detail"])


def test_analyze_accepts_a_valid_global_constraint():
    resp = client.post(
        "/api/opening-lead/analyze", json=_base_payload(global_constraints="hcp(north)+hcp(west)==20")
    )
    assert resp.status_code == 200, resp.text
    result = _poll_until_done(resp.json()["analysis_id"], resp.json()["job_id"])
    assert result["status"] == "done"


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


def test_analyze_collapses_equivalent_leads_to_one_row_each():
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(
            south_hand="T532.QJ98532.3.2",
            strain="NT",
            num_samples=3,
            north_known_cards=[],
            east_known_cards=[],
            west_known_cards=[],
        ),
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


def test_analyze_returns_hand_verifiable_seat_suit_and_hcp_stats():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload())
    result = _poll_until_done(resp.json()["analysis_id"], resp.json()["job_id"])

    by_seat_suit = {(s["seat"], s["suit"]): s for s in result["suit_stats"]}
    assert by_seat_suit[("N", "H")]["expected"] == 13.0
    assert by_seat_suit[("N", "H")]["distribution"] == {"13": 100.0}
    assert by_seat_suit[("N", "S")]["expected"] == 0.0
    assert by_seat_suit[("E", "D")]["expected"] == 13.0
    assert by_seat_suit[("W", "C")]["expected"] == 13.0

    by_seat = {h["seat"]: h for h in result["hcp_stats"]}
    assert set(by_seat) == {"N", "E", "W"}
    for seat in ("N", "E", "W"):
        assert by_seat[seat]["expected"] == 10.0
        assert by_seat[seat]["distribution"] == {"10": 100.0}


def test_seat_stats_survive_simulate_more_accumulation():
    resp = client.post("/api/opening-lead/analyze", json=_base_payload())
    analysis_id = resp.json()["analysis_id"]
    _poll_until_done(analysis_id, resp.json()["job_id"])

    more_resp = client.post(f"/api/opening-lead/{analysis_id}/simulate-more", json={})
    result = _poll_until_done(analysis_id, more_resp.json()["job_id"])
    by_seat_suit = {(s["seat"], s["suit"]): s for s in result["suit_stats"]}
    assert by_seat_suit[("N", "H")]["expected"] == 13.0
    by_seat = {h["seat"]: h for h in result["hcp_stats"]}
    assert by_seat["N"]["expected"] == 10.0


def test_equivalent_cards_survive_simulate_more_accumulation():
    resp = client.post(
        "/api/opening-lead/analyze",
        json=_base_payload(
            south_hand="T532.QJ98532.3.2",
            strain="NT",
            num_samples=3,
            north_known_cards=[],
            east_known_cards=[],
            west_known_cards=[],
        ),
    )
    analysis_id = resp.json()["analysis_id"]
    _poll_until_done(analysis_id, resp.json()["job_id"])

    more_resp = client.post(f"/api/opening-lead/{analysis_id}/simulate-more", json={})
    result = _poll_until_done(analysis_id, more_resp.json()["job_id"])
    by_card = {lead["card"]: lead for lead in result["leads"]}
    assert set(by_card["S3"]["equivalent_cards"]) == {"S3", "S2"}
