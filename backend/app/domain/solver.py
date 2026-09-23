"""The double-dummy half of the single-dummy simulation: replay the known
play history onto each sampled deal, solve the resulting mid-trick position,
and aggregate per-card trick counts across all samples into the numbers
shown to the user (expected tricks, % making the contract).

Only meaningful when curplayer is South or South's partner (North), since
solve_board's reported tricks are always for curplayer's own side, and
South is always physically seated North/South's real partnership -- so
`ns_tricks_won` is always the right "curplayer's side tricks so far" value
to add, whether South is declaring or defending this hand.
"""
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterator, Sequence, Union

import endplay.dds as dds
from endplay.types import Card, Deal, Denom, Player

from .errors import DomainError
from .native_lock import dds_native_lock

# DDS's own SolveAllBoardsBin call uses the native library's internal
# multi-threading to solve a whole batch of boards in parallel across CPU
# cores, instead of the single-threaded search solve_board runs per call --
# looping solve_board once per sampled deal left most cores idle and was
# measured at ~7-8x slower than batching through solve_all_boards for the
# same deals. 200 is DDS's own hard per-call limit (_dds.MAXNOOFBOARDS).
SOLVE_BATCH_SIZE = 200


@dataclass(frozen=True)
class CardSuggestion:
    card: Card
    avg_tricks: float
    make_pct: float
    # Total-tricks-if-played -> % of samples landing on exactly that many,
    # behind avg_tricks/make_pct -- shown on hover so a tight, confident
    # estimate can be told apart from an average of wildly different lines.
    trick_distribution: dict[int, float] = field(default_factory=dict)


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
        *_, suggestions = self.iter_solve(
            sampled_deals, play_history, trump, first, ns_tricks_won, tricks_needed
        )
        return suggestions

    def iter_solve(
        self,
        sampled_deals: Sequence[Deal],
        play_history: Sequence[Card],
        trump: Denom,
        first: Player,
        ns_tricks_won: int,
        tricks_needed: int,
        include_totals: bool = False,
    ) -> Iterator[Union[tuple[int, int], list[CardSuggestion]]]:
        """Generator form of `solve()`, for progress reporting: yields
        (completed, total) after each sample is processed, then finally
        yields the completed list[CardSuggestion] -- or, if `include_totals`
        is set, {"suggestions": list[CardSuggestion], "totals": totals}
        instead (a dict, deliberately NOT a tuple -- the (completed, total)
        progress ticks yielded above are themselves plain tuples, so a bare
        (suggestions, totals) tuple here would be indistinguishable from a
        progress tick by type alone), where `totals` is {card: [total
        tricks in sampled_deals[0], [1], ...]},
        the same per-deal breakdown avg_tricks/make_pct are themselves
        aggregated from, in the same order as `sampled_deals`. Opt-in and
        off by default since every other caller (game.py) only ever wants
        the aggregates; opening_lead.py's holding-impact analysis is the
        one consumer that needs the raw per-deal values too, to answer "did
        the optimal lead set the contract in the specific deals where seat
        X held card Y" without re-solving deals DDS has already solved."""
        if not sampled_deals:
            raise DomainError("no sampled deals to solve")

        total = len(sampled_deals)
        totals: dict[Card, list[int]] = {}

        positions = []
        for deal in sampled_deals:
            position = deal.copy()
            position.trump = trump
            position.first = first
            for card in play_history:
                position.play(card)
            positions.append(position)

        completed = 0
        for start in range(0, total, SOLVE_BATCH_SIZE):
            batch = positions[start : start + SOLVE_BATCH_SIZE]
            with dds_native_lock:
                solved_batch = dds.solve_all_boards(batch)
            for solved_board in solved_batch:
                for card, future_tricks in solved_board:
                    totals.setdefault(card, []).append(ns_tricks_won + future_tricks)
            completed += len(batch)
            yield (completed, total)

        suggestions = []
        for card, card_totals in totals.items():
            n = len(card_totals)
            avg_tricks = sum(card_totals) / n
            make_pct = 100.0 * sum(1 for t in card_totals if t >= tricks_needed) / n
            trick_distribution = {tricks: 100.0 * count / n for tricks, count in Counter(card_totals).items()}
            suggestions.append(
                CardSuggestion(
                    card=card, avg_tricks=avg_tricks, make_pct=make_pct, trick_distribution=trick_distribution
                )
            )

        suggestions.sort(key=lambda s: (-s.avg_tricks, str(s.card)))
        if include_totals:
            yield {"suggestions": suggestions, "totals": totals}
        else:
            yield suggestions
