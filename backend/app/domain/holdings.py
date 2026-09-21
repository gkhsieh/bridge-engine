"""Computes, from a batch of sampled deals consistent with the known
information, how often each unknown seat's card ends up in which of the
two unknown seats' hands -- shown to the user as "odds of holding this
card" alongside the regular suggestions, using the exact same samples
already generated for the trick-count analysis (no extra sampling needed).

Which two seats are "unknown" varies by mode (see trick_state.py's
module docstring), so every function here is parametrized by
`unknown_seats` rather than hardcoded to east/west."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

from endplay.types import Card, Deal, Denom, Player

_SUITS = (Denom.spades, Denom.hearts, Denom.diamonds, Denom.clubs)


@dataclass(frozen=True)
class CardHolding:
    card: Card
    pct_by_seat: dict[Player, float] = field(default_factory=dict)


@dataclass(frozen=True)
class SuitLengthStats:
    """Each unknown seat's expected (mean) length in one suit across the
    sampled deals, plus the full distribution (card count -> % of samples
    with exactly that many) behind it -- the expected value alone hides
    whether it's a tight, confident estimate or an average of wildly
    different possible holdings."""

    suit: Denom
    expected_by_seat: dict[Player, float] = field(default_factory=dict)
    distribution_by_seat: dict[Player, dict[int, float]] = field(default_factory=dict)


def compute_suit_length_stats(
    sampled_deals: Sequence[Deal],
    unknown_seats: Sequence[Player],
    played_by_seat: Optional[Mapping[Player, Sequence[Card]]] = None,
) -> list[SuitLengthStats]:
    """A sampled deal's unknown-seat hand is the ORIGINAL 13 cards each was
    dealt, including whatever they've since played (the predeal that
    generated these samples pins already-played cards to the seat that
    played them, same as any other known card) -- so `played_by_seat`
    (that seat's play_history entries) is subtracted from every sample's
    raw suit length to get what's actually still in hand, which is what
    "expected cards remaining in this suit" should mean mid-hand. The
    subtracted amount is a fixed, already-known quantity (not itself
    sampled), so it just shifts the whole distribution left by a constant
    -- still exact, not an approximation."""
    total = len(sampled_deals)
    if total == 0:
        return []
    played_by_seat = played_by_seat or {}
    played_by_seat_suit = {
        seat: Counter(c.suit for c in cards) for seat, cards in played_by_seat.items()
    }

    stats = []
    for suit in _SUITS:
        expected_by_seat: dict[Player, float] = {}
        distribution_by_seat: dict[Player, dict[int, float]] = {}
        for seat in unknown_seats:
            already_played = played_by_seat_suit.get(seat, Counter())[suit]
            lengths: Counter = Counter()
            for deal in sampled_deals:
                lengths[len(getattr(deal, seat.name)[suit]) - already_played] += 1
            expected_by_seat[seat] = sum(length * count for length, count in lengths.items()) / total
            distribution_by_seat[seat] = {length: 100.0 * count / total for length, count in lengths.items()}
        stats.append(
            SuitLengthStats(suit=suit, expected_by_seat=expected_by_seat, distribution_by_seat=distribution_by_seat)
        )
    return stats


def compute_holding_probabilities(
    sampled_deals: Sequence[Deal],
    unknown_seats: Sequence[Player],
    exclude_cards: Optional[set[Card]] = None,
) -> list[CardHolding]:
    """`exclude_cards` (typically the cards already played this hand) are
    left out since they're already shown elsewhere (as played, with a trick
    number). Everything else still with an unknown seat is included, even a
    fully-known/pinned card (100%/0%) -- that's a real, useful "odds" entry
    too (not yet played, definitely with one seat), not just the genuinely
    uncertain ones."""
    total = len(sampled_deals)
    if total == 0:
        return []
    exclude_cards = exclude_cards or set()

    counts_by_seat: dict[Player, Counter] = {seat: Counter() for seat in unknown_seats}
    for deal in sampled_deals:
        for seat in unknown_seats:
            counts_by_seat[seat].update(getattr(deal, seat.name))

    all_cards = set()
    for counts in counts_by_seat.values():
        all_cards |= set(counts)

    holdings = []
    for card in all_cards:
        if card in exclude_cards:
            continue
        pct_by_seat = {seat: 100.0 * counts_by_seat[seat].get(card, 0) / total for seat in unknown_seats}
        holdings.append(CardHolding(card=card, pct_by_seat=pct_by_seat))

    holdings.sort(key=lambda h: (h.card.suit, -h.card.rank.value))
    return holdings
