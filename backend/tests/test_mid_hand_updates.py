import pytest
from endplay.types import Card, Denom, Player, Rank

from backend.app.domain.constraints import HcpRange, SeatConstraints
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
        hands={Player.north: NORTH_HAND, Player.south: SOUTH_HAND},
        on_lead=Player.north,
        num_samples=5,
    )


def test_update_constraints_replaces_east_or_west():
    game = new_game()
    new_constraints = SeatConstraints(hcp=HcpRange(min=10, max=15))
    game.update_constraints(Player.west, new_constraints)
    assert game.constraints_by_seat[Player.west] is new_constraints
    assert game.constraints_by_seat.get(Player.east) is not new_constraints


def test_update_constraints_rejects_north_south():
    game = new_game()
    with pytest.raises(DomainError):
        game.update_constraints(Player.north, SeatConstraints())


def test_add_known_card_mid_hand_after_some_plays():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    game.play_card(Player.east, card(Rank.R2, Denom.hearts))
    # user infers West must hold a specific card from the auction/discards
    game.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    assert card(Rank.R5, Denom.clubs) in game.trick_state.known_by_seat[Player.west]


def test_add_known_card_conflicting_with_a_play_raises():
    game = new_game()
    game.play_card(Player.north, card(Rank.RA, Denom.spades))
    east_card = card(Rank.R2, Denom.hearts)
    game.play_card(Player.east, east_card)
    with pytest.raises(DomainError):
        game.add_known_card(Player.west, east_card)  # already played by East
