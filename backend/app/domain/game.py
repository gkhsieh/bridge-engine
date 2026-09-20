"""Orchestrates a single declaring-mode hand end to end: setup, recording
plays (both declarer-controlled choices and observed defender cards),
undo/redo of plays, and computing per-card suggestions via Monte Carlo
double-dummy simulation.
"""
from dataclasses import dataclass, field
from typing import Iterator

from endplay.types import Card, Player

from .constraints import SeatConstraints
from .contract import Contract
from .errors import DomainError
from .sampler import DealSampler
from .solver import CardSuggestion, DDSolver
from .trick_state import TrickState

DEFAULT_NUM_SAMPLES = 500
_DECLARING_SEATS = (Player.north, Player.south)


@dataclass(frozen=True)
class SuggestionsResult:
    suggestions: list[CardSuggestion]
    warning: str | None = None


@dataclass
class Game:
    trick_state: TrickState
    east_constraints: SeatConstraints = field(default_factory=SeatConstraints)
    west_constraints: SeatConstraints = field(default_factory=SeatConstraints)
    num_samples: int = DEFAULT_NUM_SAMPLES
    sampler: DealSampler = field(default_factory=DealSampler)
    solver: DDSolver = field(default_factory=DDSolver)
    _history: list[TrickState] = field(default_factory=list, init=False, repr=False)
    _redo_stack: list[TrickState] = field(default_factory=list, init=False, repr=False)

    @classmethod
    def setup(
        cls,
        contract: Contract,
        north_hand: str,
        south_hand: str,
        on_lead: Player,
        east_constraints: SeatConstraints | None = None,
        west_constraints: SeatConstraints | None = None,
        known_east_cards: list[Card] | None = None,
        known_west_cards: list[Card] | None = None,
        num_samples: int = DEFAULT_NUM_SAMPLES,
    ) -> "Game":
        trick_state = TrickState.new(contract, north_hand, south_hand, on_lead)
        for card in known_east_cards or []:
            trick_state.add_known_card(Player.east, card)
        for card in known_west_cards or []:
            trick_state.add_known_card(Player.west, card)
        return cls(
            trick_state=trick_state,
            east_constraints=east_constraints or SeatConstraints(),
            west_constraints=west_constraints or SeatConstraints(),
            num_samples=num_samples,
        )

    @property
    def curplayer(self) -> Player:
        return self.trick_state.curplayer

    @property
    def is_complete(self) -> bool:
        return self.trick_state.is_complete

    def legal_options(self) -> list[Card]:
        return self.trick_state.legal_options()

    def update_constraints(self, seat: Player, constraints: SeatConstraints) -> None:
        """Replaces a defender's constraints mid-hand, e.g. once the user
        infers more from the auction or the cards played so far."""
        if seat is Player.east:
            self.east_constraints = constraints
        elif seat is Player.west:
            self.west_constraints = constraints
        else:
            raise DomainError("only East/West constraints can be updated")

    def add_known_card(self, seat: Player, card: Card) -> None:
        """Pins an additional known card mid-hand (idempotent if already
        pinned to this seat)."""
        self.trick_state.add_known_card(seat, card)

    def play_card(self, seat: Player, card: Card) -> None:
        self._history.append(self.trick_state.copy())
        try:
            self.trick_state.play(seat, card)
        except DomainError:
            self._history.pop()  # don't record a play that never happened
            raise
        self._redo_stack.clear()

    def _undo_to_length(self, target_len: int) -> None:
        if not 0 <= target_len <= len(self.trick_state.play_history):
            raise DomainError("invalid undo target")
        while len(self.trick_state.play_history) > target_len:
            if not self._history:
                raise DomainError("nothing to undo")
            self._redo_stack.append(self.trick_state.copy())
            self.trick_state = self._history.pop()

    def undo_card(self) -> None:
        """Reverts the single most recent play."""
        current = len(self.trick_state.play_history)
        if current == 0:
            raise DomainError("nothing to undo")
        self._undo_to_length(current - 1)

    def undo_trick(self) -> None:
        """Reverts to the start of the current trick, or the whole previous
        trick if no cards have been played to the current one yet."""
        current = len(self.trick_state.play_history)
        if current == 0:
            raise DomainError("nothing to undo")
        self._undo_to_length(((current - 1) // 4) * 4)

    def redo_card(self) -> None:
        """Re-applies the single most recently undone play."""
        if not self._redo_stack:
            raise DomainError("nothing to redo")
        self._history.append(self.trick_state.copy())
        self.trick_state = self._redo_stack.pop()

    def redo_trick(self) -> None:
        """Re-applies undone plays up to the next trick boundary (or as many
        as are available, if fewer than a full trick were undone)."""
        if not self._redo_stack:
            raise DomainError("nothing to redo")
        current = len(self.trick_state.play_history)
        target = ((current // 4) + 1) * 4
        while self._redo_stack and len(self.trick_state.play_history) < target:
            self._history.append(self.trick_state.copy())
            self.trick_state = self._redo_stack.pop()

    def get_suggestions(self) -> SuggestionsResult:
        *_, (_, result) = self.iter_suggestions()
        return result

    def iter_suggestions(self):
        """Generator: yields ("progress", completed, total) while the
        simulation runs, then finally ("done", SuggestionsResult)."""
        if self.curplayer not in _DECLARING_SEATS:
            raise DomainError("suggestions are only available on North/South's turn")

        predeal = self.trick_state.predeal()
        fragments = self.east_constraints.compile(Player.east) + self.west_constraints.compile(
            Player.west
        )
        sample_result = self.sampler.sample(predeal, fragments, self.num_samples)

        cards_played = [card for _, card in self.trick_state.play_history]
        suggestions: list[CardSuggestion] = []
        for item in self.solver.iter_solve(
            sampled_deals=sample_result.deals,
            play_history=cards_played,
            trump=self.trick_state.contract.denom,
            first=self.trick_state.opening_leader,
            ns_tricks_won=self.trick_state.ns_tricks_won,
            tricks_needed=self.trick_state.contract.tricks_needed,
        ):
            if isinstance(item, list):
                suggestions = item
            else:
                yield ("progress", item)
        yield ("done", SuggestionsResult(suggestions=suggestions, warning=sample_result.warning))
