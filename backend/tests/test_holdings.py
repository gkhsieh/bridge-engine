from endplay.types import Card, Deal, Denom, Rank

from backend.app.domain.holdings import compute_holding_probabilities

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
