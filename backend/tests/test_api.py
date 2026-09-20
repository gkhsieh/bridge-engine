import time

from endplay.dealer import generate_deal
from endplay.types import Card, Deal, Denom, Player
from fastapi.testclient import TestClient

from backend.app.api.schemas import card_to_str, seat_to_str
from backend.app.main import app

client = TestClient(app)


def _lowest_legal(deal: Deal) -> Card:
    hand = deal.curhand
    curtrick = deal.curtrick
    if curtrick:
        led_suit = curtrick[0].suit
        same_suit = sorted((c for c in hand if c.suit == led_suit), key=lambda c: c.rank.value)
        if same_suit:
            return same_suit[0]
    return sorted(hand, key=lambda c: c.rank.value)[0]


def _build_reference_play(pbn: str, trump: Denom, on_lead: Player):
    deal = Deal(pbn)
    deal.trump = trump
    deal.first = on_lead
    sequence = []
    ns_tricks = ew_tricks = 0
    for _ in range(52):
        seat = deal.curplayer
        card = _lowest_legal(deal)
        trick_completes = len(deal.curtrick) == 3
        sequence.append((seat, card))
        deal.play(card)
        if trick_completes:
            if deal.first in (Player.north, Player.south):
                ns_tricks += 1
            else:
                ew_tricks += 1
    return sequence, ns_tricks, ew_tricks


def test_validate_constraint_endpoint_accepts_valid_expression():
    resp = client.post("/api/constraints/validate", json={"seat": "E", "text": "hcp(hearts) >= 3"})
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "error": None}


def test_validate_constraint_endpoint_rejects_broken_syntax():
    resp = client.post("/api/constraints/validate", json={"seat": "E", "text": "not valid((("})
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is False
    assert body["error"]


def test_setup_rejects_invalid_free_text_with_422():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "east_constraints": {"free_text": "not valid((("},
        },
    )
    assert resp.status_code == 422
    assert "east_constraints.free_text" in str(resp.json()["detail"])


def test_state_and_play_return_404_for_unknown_game():
    assert client.get("/api/game/doesnotexist/state").status_code == 404
    assert client.post("/api/game/doesnotexist/play", json={"seat": "N", "card": "SA"}).status_code == 404


def test_play_out_of_turn_returns_409():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "W",
        },
    )
    game_id = resp.json()["game_id"]
    # It's West's turn (opening lead); North trying to play should 409.
    resp = client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"})
    assert resp.status_code == 409


def test_undo_and_redo_over_http():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    resp = client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"})
    assert resp.status_code == 200
    assert resp.json()["play_history"] == [{"seat": "N", "card": "SA"}]

    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "card"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == []
    assert resp.json()["curplayer"] == "N"

    resp = client.post(f"/api/game/{game_id}/redo", json={"scope": "card"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == [{"seat": "N", "card": "SA"}]

    # nothing left to redo
    resp = client.post(f"/api/game/{game_id}/redo", json={"scope": "card"})
    assert resp.status_code == 409


def test_undo_rejects_invalid_scope():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "banana"})
    assert resp.status_code == 422


def test_suggestions_job_polls_to_completion():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
            "num_samples": 5,
        },
    )
    game_id = resp.json()["game_id"]

    resp = client.post(f"/api/game/{game_id}/suggestions/start")
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    body = None
    for _ in range(200):
        resp = client.get(f"/api/game/{game_id}/suggestions/poll/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] not in ("sampling", "running"):
            break
        time.sleep(0.01)
    assert body is not None and body["status"] == "done", body

    assert body["suggestions"]
    for s in body["suggestions"]:
        assert 0 <= s["avg_tricks"] <= 13
        assert 0 <= s["make_pct"] <= 100


def test_suggestions_start_returns_409_on_defender_turn():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "W",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.post(f"/api/game/{game_id}/suggestions/start")
    assert resp.status_code == 409


def test_poll_unknown_job_returns_404():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.get(f"/api/game/{game_id}/suggestions/poll/doesnotexist")
    assert resp.status_code == 404


def test_update_seat_info_tightens_constraints_and_pins_known_card():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    resp = client.post(
        f"/api/game/{game_id}/seats/W/info",
        json={
            "constraints": {"hcp": {"min": 8, "max": 15}},
            "known_cards": ["C2"],
        },
    )
    assert resp.status_code == 200, resp.text
    assert "C2" in resp.json()["west_known"]


def test_update_seat_info_rejects_north_south():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.post(f"/api/game/{game_id}/seats/N/info", json={})
    assert resp.status_code == 422


def test_suggestions_return_409_on_defender_turn():
    resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": "AKQJT98765432...",
            "south_hand": ".AKQJT98765432..",
            "level": 1,
            "strain": "S",
            "on_lead": "W",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.get(f"/api/game/{game_id}/suggestions")
    assert resp.status_code == 409


def test_full_hand_playthrough_over_http_matches_ground_truth():
    reference = generate_deal(seed=99001)
    north_hand = str(reference.north)
    south_hand = str(reference.south)
    pbn = str(reference)

    sequence, expected_ns, expected_ew = _build_reference_play(pbn, Denom.spades, Player.west)

    setup_resp = client.post(
        "/api/game/setup",
        json={
            "north_hand": north_hand,
            "south_hand": south_hand,
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "num_samples": 20,
        },
    )
    assert setup_resp.status_code == 200, setup_resp.text
    game_id = setup_resp.json()["game_id"]

    suggestion_checks = 0
    for seat, card in sequence:
        state = client.get(f"/api/game/{game_id}/state").json()
        if state["curplayer"] in ("N", "S"):
            sresp = client.get(f"/api/game/{game_id}/suggestions")
            assert sresp.status_code == 200, sresp.text
            body = sresp.json()
            assert body["suggestions"]
            assert card_to_str(card) in [s["card"] for s in body["suggestions"]]
            suggestion_checks += 1

        play_resp = client.post(
            f"/api/game/{game_id}/play",
            json={"seat": seat_to_str(seat), "card": card_to_str(card)},
        )
        assert play_resp.status_code == 200, play_resp.text

    assert suggestion_checks == 26
    final = client.get(f"/api/game/{game_id}/state").json()
    assert final["is_complete"]
    assert final["ns_tricks_won"] == expected_ns
    assert final["ew_tricks_won"] == expected_ew
