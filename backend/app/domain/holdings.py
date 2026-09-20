"""Computes, from a batch of sampled deals consistent with the known
information, how often each East/West card ends up in East's hand vs
West's -- shown to the user as "odds of holding this card" alongside the
regular suggestions, using the exact same samples already generated for the
trick-count analysis (no extra sampling needed)."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional, Sequence

from endplay.types import Card, Deal, Denom

_SUITS = (Denom.spades, Denom.hearts, Denom.diamonds, Denom.clubs)


@dataclass(frozen=True)
class CardHolding:
    card: Card
    west_pct: float
    east_pct: float


@dataclass(frozen=True)
class SuitLengthStats:
    """West/east's expected (mean) length in one suit across the sampled
    deals, plus the full distribution (card count -> % of samples with
    exactly that many) behind it -- the expected value alone hides whether
    it's a tight, confident estimate or an average of wildly different
    possible holdings."""

    suit: Denom
    west_expected: float
    east_expected: float
    west_distribution: dict[int, float] = field(default_factory=dict)
    east_distribution: dict[int, float] = field(default_factory=dict)


def compute_suit_length_stats(
    sampled_deals: Sequence[Deal],
    west_played: Sequence[Card] = (),
    east_played: Sequence[Card] = (),
) -> list[SuitLengthStats]:
    """A sampled deal's west/east hand is the ORIGINAL 13 cards each was
    dealt, including whatever they've since played (the predeal that
    generated these samples pins already-played cards to the seat that
    played them, same as any other known card) -- so `west_played`/
    `east_played` (that seat's play_history entries) are subtracted from
    every sample's raw suit length to get what's actually still in hand,
    which is what "expected cards remaining in this suit" should mean
    mid-hand. The subtracted amount is a fixed, already-known quantity
    (not itself sampled), so it just shifts the whole distribution left by
    a constant -- still exact, not an approximation."""
    total = len(sampled_deals)
    if total == 0:
        return []

    west_played_by_suit = Counter(c.suit for c in west_played)
    east_played_by_suit = Counter(c.suit for c in east_played)

    stats = []
    for suit in _SUITS:
        west_lengths: Counter = Counter()
        east_lengths: Counter = Counter()
        for deal in sampled_deals:
            west_lengths[len(deal.west[suit]) - west_played_by_suit[suit]] += 1
            east_lengths[len(deal.east[suit]) - east_played_by_suit[suit]] += 1

        west_expected = sum(length * count for length, count in west_lengths.items()) / total
        east_expected = sum(length * count for length, count in east_lengths.items()) / total
        west_distribution = {length: 100.0 * count / total for length, count in west_lengths.items()}
        east_distribution = {length: 100.0 * count / total for length, count in east_lengths.items()}

        stats.append(
            SuitLengthStats(
                suit=suit,
                west_expected=west_expected,
                east_expected=east_expected,
                west_distribution=west_distribution,
                east_distribution=east_distribution,
            )
        )
    return stats


def compute_holding_probabilities(
    sampled_deals: Sequence[Deal], exclude_cards: Optional[set[Card]] = None
) -> list[CardHolding]:
    """`exclude_cards` (typically the cards already played this hand) are
    left out since they're already shown elsewhere (as played, with a trick
    number). Everything else still with East/West is included, even a
    fully-known/pinned card (100%/0%) -- that's a real, useful "odds" entry
    too (not yet played, definitely with one seat), not just the genuinely
    uncertain ones."""
    total = len(sampled_deals)
    if total == 0:
        return []
    exclude_cards = exclude_cards or set()

    west_counts: Counter = Counter()
    east_counts: Counter = Counter()
    for deal in sampled_deals:
        west_counts.update(deal.west)
        east_counts.update(deal.east)

    holdings = []
    for card in set(west_counts) | set(east_counts):
        if card in exclude_cards:
            continue
        west_pct = 100.0 * west_counts.get(card, 0) / total
        east_pct = 100.0 * east_counts.get(card, 0) / total
        holdings.append(CardHolding(card=card, west_pct=west_pct, east_pct=east_pct))

    holdings.sort(key=lambda h: (h.card.suit, -h.card.rank.value))
    return holdings
