"""Computes, from a batch of sampled deals consistent with the known
information, how often each East/West card ends up in East's hand vs
West's -- shown to the user as "odds of holding this card" alongside the
regular suggestions, using the exact same samples already generated for the
trick-count analysis (no extra sampling needed)."""
from collections import Counter
from dataclasses import dataclass
from typing import Optional, Sequence

from endplay.types import Card, Deal


@dataclass(frozen=True)
class CardHolding:
    card: Card
    west_pct: float
    east_pct: float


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
