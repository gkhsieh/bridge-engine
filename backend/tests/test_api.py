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


def test_validate_constraint_endpoint_allows_south():
    # South is never constrained in Declaring/Opening Lead/Defense (it's
    # always the real, typed-in hand there), but Simulation mode's own
    # South box needs its "Validate" button to work like every other seat's.
    resp = client.post("/api/constraints/validate", json={"seat": "S", "text": "balanced(15,17)"})
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "error": None}


def test_generate_examples_returns_hands_matching_constraints():
    resp = client.post(
        "/api/constraints/examples",
        json={"seat": "W", "constraints": {"hcp": {"min": 20, "max": 37}, "shapes": ["any 5xxx"]}},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hands"]
    assert len(body["hands"]) <= 10
    from endplay.evaluate import hcp as hcp_eval
    from endplay.types import Hand

    for hand_str in body["hands"]:
        hand = Hand(hand_str)
        assert hcp_eval(hand) >= 20
        assert max(len(hand.spades), len(hand.hearts), len(hand.diamonds), len(hand.clubs)) >= 5


def test_generate_examples_respects_known_cards():
    resp = client.post(
        "/api/constraints/examples",
        json={"seat": "W", "constraints": {}, "known_cards": ["CQ"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hands"]
    for hand_str in body["hands"]:
        clubs = hand_str.split(".")[3]
        assert "Q" in clubs, hand_str


def test_generate_examples_excludes_north_south_cards():
    resp = client.post(
        "/api/constraints/examples",
        json={
            "seat": "W",
            "constraints": {},
            "fixed_cards": {"N": ["SA", "SK"], "S": ["SQ"]},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hands"]
    for hand_str in body["hands"]:
        spades = hand_str.split(".")[0]
        assert "A" not in spades and "K" not in spades and "Q" not in spades, hand_str


def test_generate_examples_excludes_other_defenders_known_cards():
    resp = client.post(
        "/api/constraints/examples",
        json={
            "seat": "W",
            "constraints": {},
            "fixed_cards": {"E": ["SA", "SK"]},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hands"]
    for hand_str in body["hands"]:
        spades = hand_str.split(".")[0]
        assert "A" not in spades and "K" not in spades, hand_str


def test_generate_examples_rejects_known_card_already_in_north_south():
    resp = client.post(
        "/api/constraints/examples",
        json={
            "seat": "W",
            "constraints": {},
            "known_cards": ["SA"],
            "fixed_cards": {"N": ["SA"]},
        },
    )
    assert resp.status_code == 422, resp.text


def test_generate_examples_rejects_invalid_free_text_with_422():
    # Previously uncaught here -- confirmed directly this reached the
    # client as a bare 500 instead of the normal 422 validation-error
    # shape every other bad-constraint path already uses (e.g. game setup).
    resp = client.post(
        "/api/constraints/examples",
        json={"seat": "W", "constraints": {"free_text": "asdf"}},
    )
    assert resp.status_code == 422, resp.text


def test_generate_examples_warns_when_none_found():
    resp = client.post(
        "/api/constraints/examples",
        json={
            "seat": "E",
            "constraints": {"suit_lengths": {"C": {"min": 13, "max": 13}, "D": {"min": 13, "max": 13}}},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["hands"] == []
    assert body["warning"] is not None


def test_generate_examples_allows_south():
    # South is always the fully-known real hand in Declaring/Opening Lead/
    # Defense (never constrained, so those modes never call this for it),
    # but this endpoint itself is fully seat-agnostic -- Simulation mode has
    # no fixed seat at all, so South is just as legitimate a preview target
    # there as any other seat. Previously outright rejected; confirmed that
    # restriction was a UX assumption from the other 3 modes' own usage,
    # not a technical necessity of anything this endpoint actually does.
    resp = client.post("/api/constraints/examples", json={"seat": "S", "constraints": {}})
    assert resp.status_code == 200, resp.text


def test_generate_examples_allows_north():
    # North/East/West are all valid preview seats for the opening-lead
    # solver's three unknown-hand constraint boxes.
    resp = client.post("/api/constraints/examples", json={"seat": "N", "constraints": {}})
    assert resp.status_code == 200, resp.text


def test_setup_rejects_invalid_free_text_with_422():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "constraints": {"E": {"free_text": "not valid((("}},
        },
    )
    assert resp.status_code == 422
    assert "constraints.E.free_text" in str(resp.json()["detail"])


def test_setup_rejects_invalid_global_constraints_with_422():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "global_constraints": "this is not valid(((",
        },
    )
    assert resp.status_code == 422
    assert "global_constraints" in str(resp.json()["detail"])


def test_setup_accepts_a_valid_global_constraint():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "global_constraints": "hcp(east)+hcp(west)==20",
        },
    )
    assert resp.status_code == 200, resp.text


def test_validate_global_endpoint_accepts_cross_seat_expression():
    resp = client.post("/api/constraints/validate-global", json={"text": "hcp(north)+hcp(south)==28"})
    assert resp.status_code == 200
    assert resp.json() == {"valid": True, "error": None}


def test_validate_global_endpoint_rejects_broken_syntax():
    resp = client.post("/api/constraints/validate-global", json={"text": "this is not valid((("})
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is False
    assert body["error"]


def test_state_and_play_return_404_for_unknown_game():
    assert client.get("/api/game/doesnotexist/state").status_code == 404
    assert client.post("/api/game/doesnotexist/play", json={"seat": "N", "card": "SA"}).status_code == 404


def test_play_out_of_turn_returns_409():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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


def test_jump_to_trick_boundary_navigates_and_diverging_discards_the_old_line():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    resp = client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"})
    assert resp.status_code == 200, resp.text

    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "card"})
    assert resp.status_code == 200, resp.text

    resp = client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SK"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == [{"seat": "N", "card": "SK"}]

    # Diverging with a different card discarded the ace line for good --
    # nothing left to redo back to it.
    resp = client.post(f"/api/game/{game_id}/redo", json={"scope": "card"})
    assert resp.status_code == 409

    # Jumping to trick 5 (never reached) 409s; trick 0 (the very start) works.
    resp = client.post(f"/api/game/{game_id}/jump", json={"trick_index": 5})
    assert resp.status_code == 409

    resp = client.post(f"/api/game/{game_id}/jump", json={"trick_index": 0})
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == []


def test_jump_latest_endpoint_reaches_a_mid_trick_position():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    assert client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"}).status_code == 200

    # Look back at the very start (a trick-history chip click) -- the one
    # card played so far isn't a complete trick, so /jump can only ever
    # reach trick 0 here.
    resp = client.post(f"/api/game/{game_id}/jump", json={"trick_index": 0})
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == []

    # The ">>" chip returns to the exact mid-trick position /jump itself
    # can't target.
    resp = client.post(f"/api/game/{game_id}/jump-latest")
    assert resp.status_code == 200, resp.text
    assert resp.json()["play_history"] == [{"seat": "N", "card": "SA"}]


def test_fork_endpoint_creates_an_independent_game():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    assert client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"}).status_code == 200

    resp = client.post(f"/api/game/{game_id}/fork")
    assert resp.status_code == 200, resp.text
    forked = resp.json()
    forked_id = forked["game_id"]
    assert forked_id != game_id
    assert forked["play_history"] == [{"seat": "N", "card": "SA"}]

    # Independent from here on: playing on the fork doesn't touch the original.
    assert client.post(f"/api/game/{forked_id}/play", json={"seat": "E", "card": "D2"}).status_code == 200
    original_state = client.get(f"/api/game/{game_id}/state").json()
    assert original_state["play_history"] == [{"seat": "N", "card": "SA"}]


def test_close_endpoint_frees_the_game_slot():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    resp = client.post(f"/api/game/{game_id}/close")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}

    resp = client.get(f"/api/game/{game_id}/state")
    assert resp.status_code == 404

    # Closing an already-closed (or never-existent) game is a no-op, not an error.
    resp = client.post(f"/api/game/{game_id}/close")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_future_path_previews_the_undone_continuation():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]

    assert client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"}).status_code == 200
    assert client.post(f"/api/game/{game_id}/play", json={"seat": "E", "card": "D2"}).status_code == 200

    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "trick"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["play_history"] == []
    assert body["future_path"] == [{"seat": "N", "card": "SA"}, {"seat": "E", "card": "D2"}]

    # Replaying the same first card doesn't disturb the rest of the preview.
    resp = client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["future_path"] == [{"seat": "E", "card": "D2"}]


def test_undo_rejects_invalid_scope():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "banana"})
    assert resp.status_code == 422


def test_undo_during_in_flight_suggestions_does_not_corrupt_state():
    # Regression test for a real race: undoing while a background
    # suggestions computation for the previous position was still running
    # used to corrupt shared state and crash DDS with a native "Sum X is
    # not four" error. Start a real (sizeable) simulation, immediately undo
    # without waiting (racing the background thread on purpose), then
    # confirm both the undo and the original job complete cleanly (either
    # "done", if it finished before the cancel signal reached it, or
    # "cancelled", now that undo actively cancels the superseded job to
    # avoid two simulations ever calling the non-thread-safe DDS library at
    # once) and the game is still fully usable afterward.
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
            "num_samples": 2000,
        },
    )
    game_id = resp.json()["game_id"]

    assert client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"}).status_code == 200
    # A diamond, not a heart: North holds all spades and South holds all
    # hearts in this fixture, so East's only possible discard suits are
    # diamonds/clubs.
    assert client.post(f"/api/game/{game_id}/play", json={"seat": "E", "card": "D2"}).status_code == 200

    resp = client.post(f"/api/game/{game_id}/suggestions/start")
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    resp = client.post(f"/api/game/{game_id}/undo", json={"scope": "card"})
    assert resp.status_code == 200, resp.text

    body = None
    for _ in range(500):
        resp = client.get(f"/api/game/{game_id}/suggestions/poll/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] not in ("sampling", "running"):
            break
        time.sleep(0.01)
    assert body is not None and body["status"] in ("done", "cancelled"), body

    resp = client.get(f"/api/game/{game_id}/state")
    assert resp.status_code == 200
    state = resp.json()
    assert state["curplayer"] == "E"
    assert state["current_turn_options"]

    resp = client.post(
        f"/api/game/{game_id}/play",
        json={"seat": "E", "card": state["current_turn_options"][0]},
    )
    assert resp.status_code == 200, resp.text


def test_suggestions_job_polls_to_completion():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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


def test_accumulate_merges_sample_counts_across_batches():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
            "num_samples": 5,
        },
    )
    game_id = resp.json()["game_id"]

    def run(accumulate):
        resp = client.post(f"/api/game/{game_id}/suggestions/start", json={"accumulate": accumulate})
        assert resp.status_code == 200, resp.text
        job_id = resp.json()["job_id"]
        body = None
        for _ in range(200):
            resp = client.get(f"/api/game/{game_id}/suggestions/poll/{job_id}")
            body = resp.json()
            if body["status"] not in ("sampling", "running"):
                break
            time.sleep(0.01)
        assert body is not None and body["status"] == "done", body
        return body

    first = run(accumulate=False)
    assert first["sample_count"] == 5

    second = run(accumulate=True)
    assert second["sample_count"] == 10  # merged with the first batch, not replaced
    for s in second["suggestions"]:
        assert 0 <= s["avg_tricks"] <= 13
        assert 0 <= s["make_pct"] <= 100

    # A mutation resets accumulation for the new position.
    assert client.post(f"/api/game/{game_id}/play", json={"seat": "N", "card": "SA"}).status_code == 200
    assert client.post(f"/api/game/{game_id}/play", json={"seat": "E", "card": "D2"}).status_code == 200
    third = run(accumulate=True)  # nothing to accumulate from -- fresh position
    assert third["sample_count"] == 5


def test_suggestions_start_returns_409_on_defender_turn():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
    assert "C2" in resp.json()["unknown_known_cards"]["W"]


def test_update_seat_info_can_remove_a_previously_pinned_card():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "N",
        },
    )
    game_id = resp.json()["game_id"]
    url = f"/api/game/{game_id}/seats/W/info"

    resp = client.post(url, json={"known_cards": ["DK", "C2"]})
    assert sorted(resp.json()["unknown_known_cards"]["W"]) == ["C2", "DK"]

    # The panel is pre-filled with what's pinned; deleting one and saving
    # must un-pin it, not silently keep it.
    resp = client.post(url, json={"known_cards": ["C2"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["unknown_known_cards"]["W"] == ["C2"]
    assert client.get(url).json()["known_cards"] == ["C2"]

    resp = client.post(url, json={"known_cards": []})
    assert resp.json()["unknown_known_cards"]["W"] == []


def test_update_seat_info_keeps_cards_the_seat_already_played():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
            "level": 1,
            "strain": "S",
            "on_lead": "W",
        },
    )
    game_id = resp.json()["game_id"]
    url = f"/api/game/{game_id}/seats/W/info"
    client.post(url, json={"known_cards": ["C2"]})
    client.post(f"/api/game/{game_id}/play", json={"seat": "W", "card": "C2"})
    # C2 is now PLAYED, so it can't be un-pinned; saving with it missing is fine.
    resp = client.post(url, json={"known_cards": []})
    assert resp.status_code == 200, resp.text


def test_update_seat_info_rejects_north_south():
    resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
            "declarer": "S",
            "hands": {"N": "AKQJT98765432...", "S": ".AKQJT98765432.."},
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
            "declarer": "S",
            "hands": {"N": north_hand, "S": south_hand},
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


def test_defense_mode_full_hand_playthrough_over_http():
    # Declarer=E, so dummy is West: South+West are known (South's own hand
    # and dummy, both entered at setup), North+East are unknown -- and only
    # South's turns should offer suggestions, since South never chooses
    # dummy's card in real defense.
    reference = generate_deal(seed=99002)
    south_hand = str(reference.south)
    west_hand = str(reference.west)
    pbn = str(reference)

    sequence, expected_ns, expected_ew = _build_reference_play(pbn, Denom.spades, Player.west)

    setup_resp = client.post(
        "/api/game/setup",
        json={
            "declarer": "E",
            "hands": {"S": south_hand, "W": west_hand},
            "level": 1,
            "strain": "S",
            "on_lead": "W",
            "num_samples": 20,
        },
    )
    assert setup_resp.status_code == 200, setup_resp.text
    game_id = setup_resp.json()["game_id"]
    state = setup_resp.json()
    assert state["dummy"] == "W"
    assert set(state["known_hands"].keys()) == {"S", "W"}
    assert set(state["unknown_known_cards"].keys()) == {"N", "E"}

    suggestion_checks = 0
    for seat, card in sequence:
        state = client.get(f"/api/game/{game_id}/state").json()
        if state["curplayer"] == "S":
            sresp = client.get(f"/api/game/{game_id}/suggestions")
            assert sresp.status_code == 200, sresp.text
            body = sresp.json()
            assert body["suggestions"]
            assert card_to_str(card) in [s["card"] for s in body["suggestions"]]
            suggestion_checks += 1
        else:
            # Not South's turn -- suggestions must be refused even for the
            # other known seat (dummy/West), unlike declaring mode.
            assert client.get(f"/api/game/{game_id}/suggestions").status_code == 409

        play_resp = client.post(
            f"/api/game/{game_id}/play",
            json={"seat": seat_to_str(seat), "card": card_to_str(card)},
        )
        assert play_resp.status_code == 200, play_resp.text

    assert suggestion_checks == 13
    final = client.get(f"/api/game/{game_id}/state").json()
    assert final["is_complete"]
    assert final["ns_tricks_won"] == expected_ns
    assert final["ew_tricks_won"] == expected_ew
