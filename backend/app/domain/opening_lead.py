"""Opening-lead analysis for defense mode: South's real hand is known, but
North (partner), East, and West are all completely unknown -- no dummy has
been revealed and no card has been played yet, since this is exactly the
decision of what to lead before any of that happens. Each of the three
unseen hands gets its own bidding-derived SeatConstraints. Monte Carlo
double-dummy-solves every one of South's 13 candidate opening leads and
reports, for each, the average number of tricks the defense (South+North)
takes and the % of samples in which the defense takes enough tricks to set
the contract.

Deliberately NOT built on Game/TrickState, which model an in-progress,
partially-known N/S-declaring hand with undo/redo/branching history -- none
of that applies here. This is a one-shot, stateless calculation on a fresh,
completely unplayed deal, so a lean sample-then-solve pipeline mirroring
game.run_suggestions() (but without its declaring-mode-specific holdings/
suit-length stats, which assume exactly two unknown seats, not three) is
all that's needed. The underlying sampler/solver machinery is already fully
seat-agnostic -- DealSampler.sample() takes any predeal, and
DDSolver.solve()'s `first`/`ns_tricks_won`/`tricks_needed` already report
tricks for whichever side is on lead, not hardcoded to declarer -- so
neither needed any changes to be reused here."""
import threading
from dataclasses import dataclass
from typing import Optional

from endplay.types import Deal, Denom, Player

from .constraints import SeatConstraints
from .sampler import DEFAULT_MAX_ATTEMPTS, DealSampler
from .solver import CardSuggestion, DDSolver


@dataclass(frozen=True)
class OpeningLeadResult:
    leads: list[CardSuggestion]
    warning: Optional[str] = None
    sample_count: int = 0


@dataclass(frozen=True)
class OpeningLeadRequest:
    """Immutable snapshot of everything needed to run one batch of the
    analysis -- same reasoning as game.SuggestionsRequest: safe to hand to
    a background thread without anything mutable to race against."""

    south_hand: str
    trump: Denom
    tricks_needed_for_defense: int  # tricks South+North need to take to set the contract
    fragments: tuple[str, ...]
    num_samples: int
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


def build_opening_lead_request(
    south_hand: str,
    trump: Denom,
    level: int,
    north_constraints: SeatConstraints,
    east_constraints: SeatConstraints,
    west_constraints: SeatConstraints,
    num_samples: int,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> OpeningLeadRequest:
    fragments = tuple(
        north_constraints.compile(Player.north, trump)
        + east_constraints.compile(Player.east, trump)
        + west_constraints.compile(Player.west, trump)
    )
    return OpeningLeadRequest(
        south_hand=south_hand,
        trump=trump,
        # Declarer's side needs level+6 tricks to make the contract, so the
        # defense sets it by taking the other 13-(level+6)+1 = 8-level.
        tricks_needed_for_defense=8 - level,
        fragments=fragments,
        num_samples=num_samples,
        max_attempts=max_attempts,
    )


def run_opening_lead_analysis(
    request: OpeningLeadRequest,
    sampler: DealSampler,
    solver: DDSolver,
    cancel_event: Optional[threading.Event] = None,
):
    """Generator form, same shape as game.run_suggestions(): yields
    ("progress", (completed, total)) while sampling/solving, then finally
    either ("done", OpeningLeadResult) or ("cancelled", None) if
    `cancel_event` is set partway through."""
    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    predeal = Deal()
    predeal.south = request.south_hand

    sample_result = sampler.sample(
        predeal, list(request.fragments), request.num_samples, max_attempts=request.max_attempts
    )

    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    leads: list[CardSuggestion] = []
    for item in solver.iter_solve(
        sampled_deals=sample_result.deals,
        play_history=[],
        trump=request.trump,
        first=Player.south,
        ns_tricks_won=0,
        tricks_needed=request.tricks_needed_for_defense,
    ):
        if isinstance(item, list):
            leads = item
        else:
            yield ("progress", item)
            if cancel_event is not None and cancel_event.is_set():
                yield ("cancelled", None)
                return
    yield (
        "done",
        OpeningLeadResult(leads=leads, warning=sample_result.warning, sample_count=len(sample_result.deals)),
    )
