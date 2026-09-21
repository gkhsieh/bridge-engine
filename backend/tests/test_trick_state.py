import pytest
from endplay.types import Card, Denom, Player, Rank

from backend.app.domain.contract import Contract
from backend.app.domain.errors import IllegalPlayError
from backend.app.domain.trick_state import TrickState

NORTH_HAND = "AKQJ.T987.654.32"
SOUTH_HAND = "32.654.T987.AKQJ"


def new_state(on_lead: Player = Player.north) -> TrickState:
    contract = Contract(level=1, denom=Denom.spades)
    return TrickState.new(
        contract, (Player.north, Player.south), {Player.north: NORTH_HAND, Player.south: SOUTH_HAND}, on_lead
    )


def card(rank: Rank, suit: Denom) -> Card:
    return Card(rank=rank, suit=suit)


def test_new_sets_up_deal_correctly():
    state = new_state()
    assert state.curplayer == Player.north
    assert state.opening_leader == Player.north
    assert state.deal.trump == Denom.spades
    assert str(state.deal.north) == NORTH_HAND
    assert str(state.deal.south) == SOUTH_HAND


def test_unknown_seats_is_the_complement_of_known_seats():
    state = new_state()
    assert set(state.unknown_seats) == {Player.east, Player.west}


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


def test_play_rejects_east_west_card_actually_in_north_south_hand():
    # Regression test: recording an E/W "observed" play of a card that's
    # actually in a known N/S hand must be rejected immediately, not
    # silently accepted -- otherwise predeal() ends up assigning the same
    # physical card to two seats at once, which DDS only catches much
    # later (as a native error) when solving a sample built from it.
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))  # leads spades
    with pytest.raises(IllegalPlayError):
        # South holds spades (3, 2); North's still-unplayed K/Q/J are also
        # invalid, but this checks a card genuinely held by the OTHER known
        # seat (South), not just North's own remaining hand.
        state.play(Player.east, card(Rank.R3, Denom.spades))


def test_play_rejects_east_west_card_already_played_by_north_south():
    # A stricter version: the N/S card in question has ALREADY been played
    # and removed from deal.north/south, so a naive "is it still in their
    # hand" check would miss it.
    state = new_state()
    ace = card(Rank.RA, Denom.spades)
    state.play(Player.north, ace)  # now played and gone from deal.north
    with pytest.raises(IllegalPlayError):
        state.play(Player.east, ace)  # already played by North


def test_add_known_card_rejects_card_already_played_by_north_south():
    state = new_state()
    ace = card(Rank.RA, Denom.spades)
    state.play(Player.north, ace)  # already played and gone from deal.north
    with pytest.raises(IllegalPlayError):
        state.add_known_card(Player.east, ace)


def test_east_west_play_updates_ledger_automatically():
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))
    east_card = card(Rank.R2, Denom.hearts)
    state.play(Player.east, east_card)
    assert east_card in state.known_by_seat[Player.east]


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
    # East follows suit here (rather than discarding), specifically so this
    # doesn't also trigger the void inference exercised by the test below --
    # that would pin the remaining spades to West too and (correctly) force
    # West to follow suit with one of those instead of this test's pinned
    # club, which isn't what this test is about.
    state.play(Player.east, card(Rank.R5, Denom.spades))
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


def test_legal_options_restricts_to_fully_known_hand_even_when_leading():
    # Regression test: if a defender's entire remaining hand is pinned
    # (not just a single suit), their legal options must be restricted to
    # exactly that hand -- even when leading a trick, where the existing
    # follow-suit restriction (which only kicks in for a card of the LED
    # suit) doesn't apply at all. Without this, a defender known to hold
    # only spades and hearts could still be offered an unrelated
    # unaccounted diamond that actually belongs to the OTHER defender --
    # this reproduces a real bug report: West's whole remaining hand was
    # known (two diamonds), but West could still be offered a heart that
    # was actually East's, leaving East with too few options later.
    state = new_state(on_lead=Player.west)
    west_hand = [
        card(r, Denom.spades) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    ] + [
        card(r, Denom.hearts) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    ]
    assert len(west_hand) == 13
    for c in west_hand:
        state.add_known_card(Player.west, c)

    assert state.curplayer == Player.west
    options = state.legal_options()
    assert set(options) == set(west_hand)
    unaccounted_diamond = card(Rank.RA, Denom.diamonds)
    assert unaccounted_diamond not in options


def test_pinning_a_defenders_full_hand_infers_the_other_defenders_hand():
    # New feature: once a defender's entire remaining hand is pinned (known),
    # every other still-unaccounted card has nowhere else to be and must
    # belong to the OTHER defender -- pin it automatically.
    state = new_state(on_lead=Player.west)
    west_hand = [
        card(r, Denom.spades) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    ] + [
        card(r, Denom.hearts) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    ]
    assert len(west_hand) == 13
    for c in west_hand[:-1]:
        state.add_known_card(Player.west, c)
    assert len(state.known_by_seat[Player.east]) == 0  # West's hand isn't fully known yet

    state.add_known_card(Player.west, west_hand[-1])  # completes West's hand
    expected_east = {
        card(r, Denom.diamonds) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    } | {
        card(r, Denom.clubs) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    }
    assert state.known_by_seat[Player.east] == expected_east


def test_playing_the_last_unknown_card_of_a_fully_known_hand_infers_other_defender():
    # Same inference, but triggered by an ordinary observed PLAY (which
    # shrinks the "remaining" count) rather than a pin -- not just
    # add_known_card's own path.
    state = new_state(on_lead=Player.west)
    west_hand = [
        card(r, Denom.spades) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    ] + [
        card(r, Denom.hearts) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    ]
    for c in west_hand[:-1]:  # pin all but one
        state.add_known_card(Player.west, c)
    assert len(state.known_by_seat[Player.east]) == 0

    state.play(Player.west, west_hand[-1])  # leads the last, previously-unpinned card
    expected_east = {
        card(r, Denom.diamonds) for r in (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.R3, Rank.R2)
    } | {
        card(r, Denom.clubs) for r in (Rank.RT, Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4)
    }
    assert state.known_by_seat[Player.east] == expected_east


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
    assert remaining_spades <= state.known_by_seat[Player.west]


def test_west_must_follow_suit_once_void_inference_pins_led_suit():
    # Regression test: North leads a spade, East discards (inferring East is
    # void and pinning every remaining spade to West), South follows suit.
    # West is now proven to hold spades -- they must follow suit, not
    # discard an off-suit card, even though other suits are still generally
    # "unaccounted for" and would otherwise be offered as legal options.
    state = new_state()
    state.play(Player.north, card(Rank.RA, Denom.spades))  # leads spades
    state.play(Player.east, card(Rank.R2, Denom.hearts))  # discards -> pins remaining spades to west
    state.play(Player.south, card(Rank.R2, Denom.spades))  # follows suit
    assert state.curplayer == Player.west
    options = state.legal_options()
    assert options
    assert all(c.suit == Denom.spades for c in options)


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


# --- Defense-mode-shaped construction: known_seats = (South, dummy), where
# dummy is East or West (not a partnership with South) -- exercises the
# generalization beyond declaring mode's fixed (north, south). ---


def test_defense_mode_known_seats_south_and_west_dummy():
    contract = Contract(level=1, denom=Denom.spades, declarer=Player.east)
    state = TrickState.new(
        contract,
        (Player.south, Player.west),
        {Player.south: SOUTH_HAND, Player.west: NORTH_HAND},
        Player.north,
    )
    assert set(state.unknown_seats) == {Player.north, Player.east}
    assert state.curplayer == Player.north

    # North (unknown, real partner) leads; East (unknown, declarer) and
    # South (known, hearts 6/5/4) follow; West (known, dummy, hearts
    # T/9/8/7) plays last and wins with the highest heart -- a trick won
    # by West (declaring side, since declarer=East) must NOT be tallied as
    # ns_tricks_won just because West happens to be a "known" seat in this
    # mode.
    state.play(Player.north, card(Rank.R2, Denom.hearts))
    state.play(Player.east, card(Rank.R3, Denom.hearts))
    state.play(Player.south, card(Rank.R4, Denom.hearts))
    state.play(Player.west, card(Rank.R7, Denom.hearts))
    assert state.ew_tricks_won == 1
    assert state.ns_tricks_won == 0
