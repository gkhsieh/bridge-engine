"""Orchestrates a single declaring-mode hand end to end: setup, recording
plays (both declarer-controlled choices and observed defender cards), and
computing per-card suggestions via Monte Carlo double-dummy simulation.
"""
from dataclasses import dataclass, field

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

    def play_card(self, seat: Player, card: Card) -> None:
        self.trick_state.play(seat, card)

    def get_suggestions(self) -> SuggestionsResult:
        if self.curplayer not in _DECLARING_SEATS:
            raise DomainError("suggestions are only available on North/South's turn")

        predeal = self.trick_state.predeal()
        fragments = self.east_constraints.compile(Player.east) + self.west_constraints.compile(
            Player.west
        )
        sample_result = self.sampler.sample(predeal, fragments, self.num_samples)

        cards_played = [card for _, card in self.trick_state.play_history]
        suggestions = self.solver.solve(
            sampled_deals=sample_result.deals,
            play_history=cards_played,
            trump=self.trick_state.contract.denom,
            first=self.trick_state.opening_leader,
            ns_tricks_won=self.trick_state.ns_tricks_won,
            tricks_needed=self.trick_state.contract.tricks_needed,
        )
        return SuggestionsResult(suggestions=suggestions, warning=sample_result.warning)
