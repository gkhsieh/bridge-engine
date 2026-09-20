"""The double-dummy half of the single-dummy simulation: replay the known
play history onto each sampled deal, solve the resulting mid-trick position,
and aggregate per-card trick counts across all samples into the numbers
shown to the user (expected tricks, % making the contract).

Only meaningful when curplayer is on declarer's side (North/South), since
that's the only time solve_board's reported tricks directly represent
declarer's-side future tricks without a perspective flip.
"""
from dataclasses import dataclass
from typing import Sequence

import endplay.dds as dds
from endplay.types import Card, Deal, Denom, Player

from .errors import DomainError


@dataclass(frozen=True)
class CardSuggestion:
    card: Card
    avg_tricks: float
    make_pct: float


class DDSolver:
    def solve(
        self,
        sampled_deals: Sequence[Deal],
        play_history: Sequence[Card],
        trump: Denom,
        first: Player,
        ns_tricks_won: int,
        tricks_needed: int,
    ) -> list[CardSuggestion]:
        """`play_history` is every card played so far this hand, in order,
        from the very first card of trick 1. `ns_tricks_won` is the number
        of complete tricks North/South has already won."""
        if not sampled_deals:
            raise DomainError("no sampled deals to solve")

        totals: dict[Card, list[int]] = {}
        for deal in sampled_deals:
            position = deal.copy()
            position.trump = trump
            position.first = first
            for card in play_history:
                position.play(card)
            for card, future_tricks in dds.solve_board(position):
                totals.setdefault(card, []).append(ns_tricks_won + future_tricks)

        suggestions = []
        for card, card_totals in totals.items():
            avg_tricks = sum(card_totals) / len(card_totals)
            make_pct = (
                100.0
                * sum(1 for t in card_totals if t >= tricks_needed)
                / len(card_totals)
            )
            suggestions.append(
                CardSuggestion(card=card, avg_tricks=avg_tricks, make_pct=make_pct)
            )

        suggestions.sort(key=lambda s: (-s.avg_tricks, str(s.card)))
        return suggestions
