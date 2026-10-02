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


def test_diverging_after_undo_discards_the_old_line_for_good():
    # Diverging with a genuinely different card is the one way to lose a
    # line permanently in this linear model -- keeping both alive is a job
    # for Game.clone() (a separate tab) instead, not for undo/redo.
    game = new_game()
    ace = card(Rank.RA, Denom.spades)
    king = card(Rank.RK, Denom.spades)
    game.play_card(Player.north, ace)
    game.undo_card()
    game.play_card(Player.north, king)  # diverges -- the ace line is now gone
    assert game.trick_state.play_history == [(Player.north, king)]
    assert not game.can_redo
    with pytest.raises(DomainError):
        game.redo_card()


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
    assert len(game.future_cards()) == 4

    # Replaying the exact same first card of the trick should just walk
    # forward in the existing history, not discard the rest as a divergence.
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    assert len(game.trick_state.play_history) == 1
    assert len(game.future_cards()) == 3  # the remaining 3 cards of the trick are still there
    game.redo_trick()
    assert len(game.trick_state.play_history) == 4
    assert game.trick_state.ns_tricks_won == 1


def test_jump_to_trick_boundary_zero_returns_to_the_very_start():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.jump_to_trick_boundary(0)
    assert len(game.trick_state.play_history) == 0
    assert not game.can_undo
    assert len(game.future_cards()) == 1  # the ace play is still there to redo/jump into


def test_jump_to_trick_boundary_rejects_a_trick_never_reached():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    with pytest.raises(DomainError):
        game.jump_to_trick_boundary(3)  # this line never got anywhere near trick 4


def test_jump_to_latest_returns_to_the_furthest_point_reached():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.undo_card()
    assert len(game.trick_state.play_history) == 0
    game.jump_to_latest()
    assert len(game.trick_state.play_history) == 1
    assert not game.can_redo


def test_jump_to_latest_reaches_a_mid_trick_position():
    # Unlike jump_to_trick_boundary (only ever a multiple-of-4 position),
    # jump_to_latest has to land exactly back on a MID-trick point too --
    # the whole reason it exists (a trick-history chip's own numbered
    # click can only ever reach a trick's start).
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.play_card(Player.south, card(Rank.R2, Denom.spades))
    assert len(game.trick_state.play_history) == 3
    game.jump_to_trick_boundary(0)
    assert len(game.trick_state.play_history) == 0
    game.jump_to_latest()
    assert len(game.trick_state.play_history) == 3
    assert not game.can_redo


def test_jump_to_latest_is_a_no_op_when_already_there():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.jump_to_latest()  # already at the latest position -- should not raise
    assert len(game.trick_state.play_history) == 1
    assert not game.can_redo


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


def test_unpinning_a_card_removes_it_and_can_be_undone_and_redone():
    game = new_game()
    five = card(Rank.R5, Denom.clubs)
    game.add_known_card(Player.west, five)
    game.remove_known_card(Player.west, five)
    assert five not in game.trick_state.known_by_seat[Player.west]
    game.undo_card()
    assert five in game.trick_state.known_by_seat[Player.west]
    game.redo_card()
    assert five not in game.trick_state.known_by_seat[Player.west]


def test_unpinning_a_card_that_is_not_pinned_or_was_played_raises():
    game = new_game()
    with pytest.raises(DomainError):
        game.remove_known_card(Player.west, card(Rank.R5, Denom.clubs))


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


def test_build_suggestions_request_includes_global_constraints_fragment():
    game = Game.setup(
        contract=Contract(level=1, denom=Denom.spades),
        hands={Player.north: NORTH_HAND, Player.south: SOUTH_HAND},
        on_lead=Player.north,
        constraints_by_seat={Player.east: SeatConstraints(), Player.west: SeatConstraints()},
        num_samples=5,
        global_constraints="hcp(east)+hcp(west)==20",
    )
    request = game.build_suggestions_request()
    assert "hcp(east)+hcp(west)==20" in request.fragments


def test_build_suggestions_request_omits_empty_global_constraints():
    game = new_game()  # global_constraints defaults to ""
    request = game.build_suggestions_request()
    assert "" not in request.fragments


def test_clone_preserves_global_constraints():
    game = Game.setup(
        contract=Contract(level=1, denom=Denom.spades),
        hands={Player.north: NORTH_HAND, Player.south: SOUTH_HAND},
        on_lead=Player.north,
        constraints_by_seat={Player.east: SeatConstraints(), Player.west: SeatConstraints()},
        num_samples=5,
        global_constraints="hcp(east)+hcp(west)==20",
    )
    cloned = game.clone()
    assert cloned.global_constraints == "hcp(east)+hcp(west)==20"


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


def test_clone_produces_an_independent_game():
    # "Duplicate to new tab": play/undo/redo on the clone must never affect
    # the original, and vice versa.
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))

    clone = game.clone()
    assert clone.trick_state.play_history == game.trick_state.play_history

    clone.play_card(Player.south, card(Rank.R2, Denom.spades))
    assert len(clone.trick_state.play_history) == 3
    assert len(game.trick_state.play_history) == 2  # original untouched

    game.undo_card()
    assert len(game.trick_state.play_history) == 1
    assert len(clone.trick_state.play_history) == 3  # clone untouched


def test_clone_preserves_history_and_index():
    # The clone carries over this tab's own undo/redo history exactly,
    # including a not-yet-redone future.
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.undo_card()  # east's card is now redoable

    clone = game.clone()
    assert clone.can_undo
    assert clone.can_redo
    clone.redo_card()
    assert clone.trick_state.play_history == [
        (Player.north, card(Rank.RA, Denom.spades)),
        (Player.east, card(Rank.R2, Denom.hearts)),
    ]
    # Redoing on the clone didn't touch the original's own position.
    assert game.trick_state.play_history == [(Player.north, card(Rank.RA, Denom.spades))]
