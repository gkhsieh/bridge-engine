import pytest
from endplay.types import Card, Denom, Player, Rank

from backend.app.domain.contract import Contract
from backend.app.domain.errors import IllegalPlayError
from backend.app.domain.trick_state import TrickState

NORTH_HAND = "AKQJ.T987.654.32"
SOUTH_HAND = "32.654.T987.AKQJ"


def new_state(on_lead: Player = Player.north) -> TrickState:
    contract = Contract(level=1, denom=Denom.spades)
    return TrickState.new(contract, NORTH_HAND, SOUTH_HAND, on_lead)


def card(rank: Rank, suit: Denom) -> Card:
    return Card(rank=rank, suit=suit)


def test_new_sets_up_deal_correctly():
    state = new_state()
    assert state.curplayer == Player.north
    assert state.opening_leader == Player.north
    assert state.deal.trump == Denom.spades
    assert str(state.deal.north) == NORTH_HAND
    assert str(state.deal.south) == SOUTH_HAND


def test_legal_options_for_known_seat_matches_hand():
    state = new_state()
    options = state.legal_options()
    assert len(options) == 13
    assert card(Rank.RA, Denom.spades) in options


def test_legal_options_for_unknown_seat_excludes_known_and_played_cards():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))
    options = state.legal_options()
    assert state.curplayer == Player.east
    # North's remaining hand (12) + the card it just played (1) + South's
    # untouched hand (13) = 26 accounted-for cards, leaving 26 unaccounted.
    assert len(options) == 52 - 26
    assert card(Rank.RA, Denom.spades) not in options


def test_play_wrong_turn_raises():
    state = new_state()
    with pytest.raises(IllegalPlayError):
        state.play(Player.south, card(Rank.R3, Denom.spades))


def test_play_already_played_card_raises():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))
    state.play(Player.east, card(Rank.R2, Denom.hearts))
    with pytest.raises(IllegalPlayError):
        state.play(Player.south, card(Rank.RA, Denom.spades))


def test_play_illegal_follow_suit_for_known_seat_raises():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))  # leads spades
    state.play(Player.east, card(Rank.R2, Denom.hearts))  # east, unchecked
    # South holds spades (3, 2) and must follow suit, not play a heart.
    with pytest.raises(IllegalPlayError):
        state.play(Player.south, card(Rank.R6, Denom.hearts))


def test_play_east_west_card_conflicting_with_other_defender_raises():
    state = new_state()
    state.add_known_card(Player.west, card(Rank.R2, Denom.hearts))
    state.play(Player.north, card(Rank.RA, Denom.spades))
    with pytest.raises(IllegalPlayError):
        state.play(Player.east, card(Rank.R2, Denom.hearts))


def test_add_known_card_rejects_card_already_in_north_south_hand():
    state = new_state()
    with pytest.raises(IllegalPlayError):
        state.add_known_card(Player.east, card(Rank.RA, Denom.spades))


def test_east_west_play_updates_ledger_automatically():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))
    east_card = card(Rank.R2, Denom.hearts)
    state.play(Player.east, east_card)
    assert east_card in state.known_east


def test_trick_completion_updates_tally_and_winner():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))  # north, unbeatable trump
    state.play(Player.east, card(Rank.R2, Denom.hearts))  # void in spades, discards
    state.play(Player.south, card(Rank.R2, Denom.spades))  # follows suit
    assert state.ns_tricks_won == 0  # trick not complete yet
    state.play(Player.west, card(Rank.R2, Denom.diamonds))  # void in spades, discards
    assert state.ns_tricks_won == 1
    assert state.ew_tricks_won == 0
    assert state.curplayer == Player.north  # north won, leads next trick


def test_legal_options_for_unknown_seat_includes_own_pinned_unplayed_cards():
    state = new_state()
    pinned = card(Rank.R5, Denom.clubs)
    state.add_known_card(Player.west, pinned)
    state.play(Player.north, card(Rank.RA, Denom.spades))
    state.play(Player.east, card(Rank.R2, Denom.hearts))
    state.play(Player.south, card(Rank.R2, Denom.spades))
    assert state.curplayer == Player.west
    assert pinned in state.legal_options()


def test_legal_options_excludes_other_seats_pinned_cards():
    state = new_state()
    pinned_to_west = card(Rank.R5, Denom.clubs)
    state.add_known_card(Player.west, pinned_to_west)
    state.play(Player.north, card(Rank.RA, Denom.spades))
    assert state.curplayer == Player.east
    assert pinned_to_west not in state.legal_options()


def test_discard_infers_void_and_pins_remaining_suit_to_other_defender():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))  # leads spades
    state.play(Player.east, card(Rank.R2, Denom.hearts))  # discards -> void in spades
    # North holds A(played)/K/Q/J, South holds 3/2: 7 spades are unaccounted
    # for before this discard, and should now all be pinned to West.
    remaining_spades = {
        card(r, Denom.spades)
        for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    }
    assert remaining_spades <= state.known_west


def test_add_known_card_rejects_a_14th_card_for_one_seat():
    state = new_state()
    unaccounted_non_spades = [
        card(r, Denom.hearts) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    ] + [
        card(r, Denom.diamonds) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    ] + [
        card(r, Denom.clubs) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    ]
    for c in unaccounted_non_spades[:13]:
        state.add_known_card(Player.west, c)
    with pytest.raises(IllegalPlayError):
        state.add_known_card(Player.west, unaccounted_non_spades[13])


def test_predeal_reflects_ledger():
    state = new_state()
    state.add_known_card(Player.west, card(Rank.R5, Denom.clubs))
    predeal = state.predeal()
    assert str(predeal.north) == NORTH_HAND
    assert str(predeal.south) == SOUTH_HAND
    assert len(predeal.west) == 1
    assert card(Rank.R5, Denom.clubs) in predeal.west
    assert len(predeal.east) == 0
