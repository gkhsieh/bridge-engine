import threading

import pytest
from endplay.types import Card, Denom, Player, Rank

from backend.app.domain.constraints import SeatConstraints
from backend.app.domain.contract import Contract
from backend.app.domain.errors import DomainError
from backend.app.domain.game import Game, run_suggestions

NORTH_HAND = "AKQJ.T987.654.32"
SOUTH_HAND = "32.654.T987.AKQJ"


def card(rank: Rank, suit: Denom) -> Card:
    return Card(rank=rank, suit=suit)


def new_game() -> Game:
    return Game.setup(
        contract=Contract(level=1, denom=Denom.spades),
        hands={Player.north: NORTH_HAND, Player.south: SOUTH_HAND},
        on_lead=Player.north,
        constraints_by_seat={Player.east: SeatConstraints(), Player.west: SeatConstraints()},
        num_samples=5,
    )


def test_undo_card_reverts_single_play():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    assert len(game.trick_state.play_history) == 1
    game.undo_card()
    assert len(game.trick_state.play_history) == 0
    assert game.curplayer == Player.north


def test_undo_with_nothing_played_raises():
    game = new_game()
    with pytest.raises(DomainError):
        game.undo_card()
    with pytest.raises(DomainError):
        game.undo_trick()


def test_undo_trick_reverts_partial_trick_to_its_start():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.play_card(Player.south, card(Rank.R2, Denom.spades))
    assert len(game.trick_state.play_history) == 3
    game.undo_trick()
    assert len(game.trick_state.play_history) == 0
    assert game.curplayer == Player.north


def test_undo_trick_at_boundary_reverts_whole_previous_trick():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.play_card(Player.south, card(Rank.R2, Denom.spades))
    game.play_card(Player.west, card(Rank.R2, Denom.diamonds))
    assert len(game.trick_state.play_history) == 4
    assert game.trick_state.ns_tricks_won == 1
    game.undo_trick()
    assert len(game.trick_state.play_history) == 0
    assert game.trick_state.ns_tricks_won == 0
    assert game.curplayer == Player.north


def test_redo_card_reapplies_undone_play():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.undo_card()
    game.redo_card()
    assert len(game.trick_state.play_history) == 1
    assert game.trick_state.play_history[0] == (Player.north, card(Rank.RA, Denom.spades))


def test_redo_with_nothing_undone_raises():
    game = new_game()
    with pytest.raises(DomainError):
        game.redo_card()
    with pytest.raises(DomainError):
        game.redo_trick()


def test_new_play_after_undo_clears_redo_stack():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.undo_card()
    game.play_card(Player.north, card(Rank.RK, Denom.spades))  # a different card
    with pytest.raises(DomainError):
        game.redo_card()


def test_diverging_after_undo_preserves_the_old_branch_for_jump_back():
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    king = card(Rank.RK, Denom.spades)
    game.play_card(Player.north, ace)
    ace_node_id = game.current_path()[-1].id
    game.undo_card()
    game.play_card(Player.north, king)  # diverges -- but shouldn't destroy the ace branch
    assert game.trick_state.play_history == [(Player.north, king)]

    game.jump_to_node(ace_node_id)  # the old branch is still reachable
    assert game.trick_state.play_history == [(Player.north, ace)]


def test_replaying_the_same_card_does_not_disturb_the_existing_future():
    game = new_game()
    plays = [
        (Player.north, card(Rank.RA, Denom.spades)),
        (Player.east, card(Rank.R2, Denom.hearts)),
        (Player.south, card(Rank.R2, Denom.spades)),
        (Player.west, card(Rank.R2, Denom.diamonds)),
    ]
    for seat, c in plays:
        game.play_card(seat, c)
    game.undo_trick()  # back to before the trick; the trick is now the "future"
    assert len(game.future_preview()) == 4

    # Replaying the exact same first card of the trick should just walk back
    # into the existing branch, not create a sibling that discards the rest.
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    assert len(game.trick_state.play_history) == 1
    assert len(game.future_preview()) == 3  # the remaining 3 cards of the trick are still there
    game.redo_trick()
    assert len(game.trick_state.play_history) == 4
    assert game.trick_state.ns_tricks_won == 1


def test_jump_to_node_none_returns_to_the_very_start():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.jump_to_node(None)
    assert len(game.trick_state.play_history) == 0
    assert not game.can_undo
    assert len(game.future_preview()) == 1  # the ace play is still there to redo/jump into


def test_jump_to_node_rejects_unknown_id():
    game = new_game()
    with pytest.raises(DomainError):
        game.jump_to_node("not-a-real-node-id")


def test_current_path_and_future_preview_reflect_pins_correctly():
    # Pins share the tree but current_path()/future_preview() include them
    # (kind == "pin") -- routes_game.py filters those out for the API's
    # play_history/future_path, which only show actual card plays.
    game = new_game()
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    kinds = [n.kind for n in game.current_path()]
    assert kinds == ["pin", "play"]


def test_redo_trick_reapplies_up_to_next_boundary():
    game = new_game()
    plays = [
        (Player.north, card(Rank.RA, Denom.spades)),
        (Player.east, card(Rank.R2, Denom.hearts)),
        (Player.south, card(Rank.R2, Denom.spades)),
        (Player.west, card(Rank.R2, Denom.diamonds)),
    ]
    for seat, c in plays:
        game.play_card(seat, c)
    game.undo_trick()
    assert len(game.trick_state.play_history) == 0
    game.redo_trick()
    assert len(game.trick_state.play_history) == 4
    assert game.trick_state.ns_tricks_won == 1


def test_pinned_card_can_be_undone_with_no_plays_yet():
    # Regression test: add_known_card previously fell entirely outside the
    # undo/redo history, so a pin made before any card was played couldn't
    # be undone at all (undo_card's old guard was "current play count == 0
    # -> nothing to undo", which ignored pins sitting in _history).
    game = new_game()
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    assert card(Rank.R5, Denom.clubs) in game.trick_state.known_by_seat[Player.west]
    assert game.can_undo
    game.undo_card()
    assert card(Rank.R5, Denom.clubs) not in game.trick_state.known_by_seat[Player.west]
    assert not game.can_undo


def test_undo_card_after_a_pin_reverts_just_the_pin_not_the_play():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    game.undo_card()
    assert card(Rank.R5, Denom.clubs) not in game.trick_state.known_by_seat[Player.west]
    assert len(game.trick_state.play_history) == 1  # the play itself survives
    assert game.trick_state.play_history[0] == (Player.north, card(Rank.RA, Denom.spades))


def test_redo_card_reapplies_an_undone_pin():
    game = new_game()
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    game.undo_card()
    game.redo_card()
    assert card(Rank.R5, Denom.clubs) in game.trick_state.known_by_seat[Player.west]


def test_undo_trick_with_only_a_pin_and_no_plays_falls_back_to_undo_card():
    game = new_game()
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    game.undo_trick()
    assert card(Rank.R5, Denom.clubs) not in game.trick_state.known_by_seat[Player.west]
    assert not game.can_undo


def test_pinning_an_already_known_card_twice_does_not_break_redo_stack():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.undo_card()
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))  # a new action after an undo
    with pytest.raises(DomainError):
        game.redo_card()  # the old redo (re-playing SA) must have been cleared


def test_undo_after_get_suggestions_still_works():
    # Ensures history/redo bookkeeping isn't disturbed by unrelated reads.
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.get_suggestions()
    game.undo_card()
    assert len(game.trick_state.play_history) == 1


def test_suggestions_request_is_immune_to_later_mutation():
    # Regression test for a real bug: build_suggestions_request() snapshots
    # everything a background thread needs (predeal, play history, etc.).
    # If that snapshot were instead a live reference into Game, later plays/
    # undo/redo on the main thread could mutate it mid-computation and hand
    # DDS a self-inconsistent deal (this surfaced for real as a native
    # "Sum X is not four" DDS error after undoing while a simulation was
    # still starting up). Prove the snapshot is a true point-in-time copy:
    # take it, then heavily mutate the live game, then confirm the snapshot
    # still solves correctly and independently.
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    request = game.build_suggestions_request()

    # Heavily mutate the live game after the snapshot was taken.
    game.play_card(Player.south, card(Rank.R2, Denom.spades))
    game.play_card(Player.west, card(Rank.R2, Denom.diamonds))
    game.undo_trick()
    game.play_card(Player.north, card(Rank.RK, Denom.spades))

    items = list(run_suggestions(request, game.sampler, game.solver))
    kind, result = items[-1]
    assert kind == "done"
    assert result.suggestions
    for s in result.suggestions:
        assert 0 <= s.avg_tricks <= 13
        assert 0 <= s.make_pct <= 100


def test_run_suggestions_stops_immediately_if_already_cancelled():
    game = new_game()
    request = game.build_suggestions_request()
    cancel_event = threading.Event()
    cancel_event.set()
    items = list(run_suggestions(request, game.sampler, game.solver, cancel_event))
    assert items == [("cancelled", None)]


def test_run_suggestions_stops_after_cancel_event_set_mid_run():
    # Regression test: two suggestion jobs running at once used to both call
    # into the (not thread-safe) native DDS library concurrently, corrupting
    # its state -- surfacing as a native "Sum X is not four" error, and
    # sometimes making one job appear to hang behind the other. A superseded
    # job must stop promptly once told to, rather than running to completion.
    game = new_game()
    game.num_samples = 50  # enough samples that cancelling after the first is a real early-out
    request = game.build_suggestions_request()
    cancel_event = threading.Event()

    seen_progress = 0
    kind = None
    for kind, payload in run_suggestions(request, game.sampler, game.solver, cancel_event):
        if kind == "progress":
            seen_progress += 1
            cancel_event.set()  # cancel after the very first sample is solved
        else:
            break

    assert kind == "cancelled"
    assert seen_progress == 1  # stopped right after the first sample, not all 50


def test_branch_points_finds_no_branches_on_a_single_line():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    assert game.branch_points() == []


def test_branch_points_finds_an_abandoned_trick_after_diverging():
    # Play a full trick, undo it entirely, then play a DIFFERENT first card
    # -- the original trick is now an abandoned branch, still fully
    # reachable, that branch_points() should surface.
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    east_card = card(Rank.R2, Denom.hearts)
    south_card = card(Rank.R2, Denom.spades)
    west_card = card(Rank.R2, Denom.diamonds)
    game.play_card(Player.north, ace)
    game.play_card(Player.east, east_card)
    game.play_card(Player.south, south_card)
    game.play_card(Player.west, west_card)
    west_node_id = game.current_path()[-1].id  # deepest point of the original branch

    game.undo_trick()
    king = card(Rank.RK, Denom.spades)
    game.play_card(Player.north, king)  # diverges from the ace branch
    king_node_id = game.current_path()[-1].id

    branches = game.branch_points()
    assert len(branches) == 1
    branch = branches[0]
    assert branch["trick_index"] == 0
    assert branch["alt_cards"] == [
        (Player.north, ace),
        (Player.east, east_card),
        (Player.south, south_card),
        (Player.west, west_card),
    ]
    assert branch["jump_node_id"] == west_node_id  # deepest point down that old branch, not just its first card
    assert branch["branch_node_id"] != king_node_id  # identifies the ace branch itself, not the current (king) line

    # Jumping there resumes the old branch exactly where it left off.
    game.jump_to_node(branch["jump_node_id"])
    assert game.trick_state.play_history == [
        (Player.north, ace),
        (Player.east, east_card),
        (Player.south, south_card),
        (Player.west, west_card),
    ]


def test_branch_points_reflects_future_preview_too():
    # Diverging further down the tree (past the current position) is also
    # surfaced -- branch_points() looks at the future-preview, not just
    # the realized play history.
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    east_card = card(Rank.R2, Denom.hearts)
    game.play_card(Player.north, ace)
    game.play_card(Player.east, east_card)
    game.undo_card()  # back to right after the ace; east_card is now the future-preview
    other_east_card = card(Rank.R3, Denom.hearts)
    game.play_card(Player.east, other_east_card)  # diverges from east_card's branch

    branches = game.branch_points()
    assert len(branches) == 1
    assert branches[0]["alt_cards"] == [(Player.north, ace), (Player.east, east_card)]


def test_branch_node_id_resumes_the_branch_card_by_card():
    # Same mid-trick divergence as test_branch_points_reflects_future_preview_too
    # (ace stays played; east's card is what diverges).
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    east_card = card(Rank.R2, Denom.hearts)
    south_card = card(Rank.R2, Denom.spades)
    game.play_card(Player.north, ace)
    game.play_card(Player.east, east_card)
    game.play_card(Player.south, south_card)  # give the abandoned branch further exploration
    game.undo_card()  # back to right after east_card
    game.undo_card()  # back to right after the ace
    other_east_card = card(Rank.R3, Denom.hearts)
    game.play_card(Player.east, other_east_card)

    branch = game.branch_points()[0]
    game.jump_to_node(branch["branch_node_id"])
    # Lands right after the branch's own first diverging card (east_card),
    # not one card short of it -- jump_to_node has no way to make a SHARED
    # position (the ace) prefer one child over another as its future
    # preview, so landing there instead left whichever line was already
    # last-active (other_east_card) previewed, not the abandoned one.
    assert [c for _, c in game.trick_state.play_history] == [ace, east_card]
    # Whatever that branch already explored past its own first card is
    # still there as its own future-preview, resumable one card at a time.
    assert [n.card for n in game.future_preview()] == [south_card]


def test_delete_branch_removes_it_and_everything_under_it():
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    east_card = card(Rank.R2, Denom.hearts)
    south_card = card(Rank.R2, Denom.spades)
    west_card = card(Rank.R2, Denom.diamonds)
    game.play_card(Player.north, ace)
    game.play_card(Player.east, east_card)
    game.play_card(Player.south, south_card)
    game.play_card(Player.west, west_card)
    deepest_id = game.current_path()[-1].id

    game.undo_trick()
    king = card(Rank.RK, Denom.spades)
    game.play_card(Player.north, king)

    branch = game.branch_points()[0]
    game.delete_branch(branch["branch_node_id"])

    assert game.branch_points() == []
    with pytest.raises(DomainError):
        game.jump_to_node(branch["branch_node_id"])
    with pytest.raises(DomainError):
        game.jump_to_node(deepest_id)  # the whole abandoned subtree is gone, not just its root


def test_delete_branch_rejects_the_current_line():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    current_id = game.current_path()[-1].id
    with pytest.raises(DomainError):
        game.delete_branch(current_id)


def test_delete_branch_rejects_an_ancestor_of_the_current_position():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    root_level_id = game.current_path()[0].id
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    with pytest.raises(DomainError):
        game.delete_branch(root_level_id)


def test_delete_branch_rejects_unknown_node():
    game = new_game()
    with pytest.raises(DomainError):
        game.delete_branch("not-a-real-id")
