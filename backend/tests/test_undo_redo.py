import pytest
from endplay.types import Card, Denom, Player, Rank

from backend.app.domain.constraints import SeatConstraints
from backend.app.domain.contract import Contract
from backend.app.domain.errors import DomainError
from backend.app.domain.game import Game

NORTH_HAND = "AKQJ.T987.654.32"
SOUTH_HAND = "32.654.T987.AKQJ"


def card(rank: Rank, suit: Denom) -> Card:
    return Card(rank=rank, suit=suit)


def new_game() -> Game:
    return Game.setup(
        contract=Contract(level=1, denom=Denom.spades),
        north_hand=NORTH_HAND,
        south_hand=SOUTH_HAND,
        on_lead=Player.north,
        east_constraints=SeatConstraints(),
        west_constraints=SeatConstraints(),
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


def test_undo_after_get_suggestions_still_works():
    # Ensures history/redo bookkeeping isn't disturbed by unrelated reads.
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    game.get_suggestions()
    game.undo_card()
    assert len(game.trick_state.play_history) == 1
