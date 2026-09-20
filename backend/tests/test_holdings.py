from endplay.types import Card, Deal, Denom, Rank

from backend.app.domain.holdings import compute_holding_probabilities, compute_suit_length_stats

# North holds all hearts, South holds all diamonds, so every uncertainty is
# in how spades/clubs split between East/West. Variant A gives the ace of
# spades to West (who otherwise holds all 13 spades) and all clubs to East;
# variant B swaps just the ace of spades (and, to keep both hands at 13
# cards, the two of clubs) to the other seat. The king of spades never
# moves, so it stays a certainty (100% West) across both variants.
_NORTH = ".AKQJT98765432.."
_SOUTH = "..AKQJT98765432."
_EAST_A = "...AKQJT98765432"
_WEST_A = "AKQJT98765432..."
_EAST_B = "A...AKQJT9876543"
_WEST_B = "KQJT98765432...2"


def card(rank: Rank, suit: Denom) -> Card:
    return Card(rank=rank, suit=suit)


def _deal(variant: str) -> Deal:
    east, west = (_EAST_A, _WEST_A) if variant == "A" else (_EAST_B, _WEST_B)
    return Deal(f"N:{_NORTH} {east} {_SOUTH} {west}")


def test_compute_holding_probabilities_reflects_sample_mix():
    ace_of_spades = card(Rank.RA, Denom.spades)
    deals = [_deal("A"), _deal("A"), _deal("A"), _deal("B")]
    holdings = compute_holding_probabilities(deals)
    by_card = {h.card: h for h in holdings}
    assert ace_of_spades in by_card
    assert by_card[ace_of_spades].west_pct == 75.0
    assert by_card[ace_of_spades].east_pct == 25.0


def test_compute_holding_probabilities_includes_certain_unplayed_cards():
    # The king of spades is with West in every sample regardless of variant
    # -- not uncertain, but still unplayed and still East/West's, so it's
    # shown too (at 100%/0%), just like a real "definitely known" card.
    king_of_spades = card(Rank.RK, Denom.spades)
    deals = [_deal("A"), _deal("B")]
    holdings = compute_holding_probabilities(deals)
    by_card = {h.card: h for h in holdings}
    assert king_of_spades in by_card
    assert by_card[king_of_spades].west_pct == 100.0
    assert by_card[king_of_spades].east_pct == 0.0


def test_compute_holding_probabilities_excludes_already_played_cards():
    king_of_spades = card(Rank.RK, Denom.spades)
    deals = [_deal("A"), _deal("B")]
    holdings = compute_holding_probabilities(deals, exclude_cards={king_of_spades})
    assert king_of_spades not in {h.card for h in holdings}


def test_compute_holding_probabilities_empty_input():
    assert compute_holding_probabilities([]) == []


def test_compute_suit_length_stats_basic():
    # 3x variant A (West 13 spades/0 clubs, East 0 spades/13 clubs) + 1x
    # variant B (West 12 spades/1 club, East 1 spade/12 clubs).
    deals = [_deal("A"), _deal("A"), _deal("A"), _deal("B")]
    stats = compute_suit_length_stats(deals)
    by_suit = {s.suit: s for s in stats}

    spades = by_suit[Denom.spades]
    assert spades.west_expected == 12.75  # (13+13+13+12)/4
    assert spades.west_distribution == {13: 75.0, 12: 25.0}
    assert spades.east_expected == 0.25
    assert spades.east_distribution == {0: 75.0, 1: 25.0}

    hearts = by_suit[Denom.hearts]
    assert hearts.west_expected == 0.0
    assert hearts.east_expected == 0.0
    assert hearts.west_distribution == {0: 100.0}


def test_compute_suit_length_stats_subtracts_already_played_cards():
    # West's 13 sampled spades, minus the ace already played, should read
    # as 12 remaining -- not the raw sampled 13.
    ace_of_spades = card(Rank.RA, Denom.spades)
    stats = compute_suit_length_stats([_deal("A")], west_played=[ace_of_spades])
    by_suit = {s.suit: s for s in stats}
    assert by_suit[Denom.spades].west_expected == 12.0
    assert by_suit[Denom.spades].west_distribution == {12: 100.0}


def test_compute_suit_length_stats_empty_input():
    assert compute_suit_length_stats([]) == []
