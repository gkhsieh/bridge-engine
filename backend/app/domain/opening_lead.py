"""Opening-lead analysis for defense mode: South's real hand is known, but
North (partner), East, and West are all completely unknown -- no dummy has
been revealed and no card has been played yet, since this is exactly the
decision of what to lead before any of that happens. Each of the three
unseen hands gets its own bidding-derived SeatConstraints, plus optionally
some already-known/pinned cards (e.g. an inference from the auction that
places a specific card). Monte Carlo double-dummy-solves every one of
South's candidate opening leads and reports, for each, the average number
of tricks the defense (South+North) takes and the % of samples in which
the defense takes enough tricks to set the contract.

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
neither needed any changes to be reused here.

Double-dummy-equivalent leads (e.g. holding the 3 and 2 of a suit with
nothing outstanding between them) are collapsed to a single row, keeping
only the highest card of each equivalence class as the row's `card` --
OpeningLeadResult.equivalent_cards then maps that representative back to
every card in its class (including itself), so the UI can still show all
of them together in that one row. See _filter_to_representatives.
"""
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from endplay.evaluate import hcp as _hcp
from endplay.types import Card, Deal, Denom, Player, Rank

from .constraints import SeatConstraints
from .sampler import DEFAULT_MAX_ATTEMPTS, DealSampler
from .solver import CardSuggestion, DDSolver
from .trick_state import hand_string

_SUITS = (Denom.spades, Denom.hearts, Denom.diamonds, Denom.clubs)
# North/East/West are the three unseen hands in this mode (South is always
# fully known) -- shared by the seat-stats computation and its default
# argument, so there's one place that says which seats are "the others".
_UNSEEN_SEATS = (Player.north, Player.east, Player.west)
# High to low; used only to find each suit's ADJACENT ranks (index distance
# of exactly 1) -- Rank's own .value is a bitmask (R2=4, R3=8, ... doubling
# each step), not a simple ordinal, so it can't be compared by subtraction.
_RANK_ORDER_HIGH_TO_LOW = (
    Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.RT,
    Rank.R9, Rank.R8, Rank.R7, Rank.R6, Rank.R5, Rank.R4, Rank.R3, Rank.R2,
)
_RANK_POSITION = {rank: i for i, rank in enumerate(_RANK_ORDER_HIGH_TO_LOW)}


@dataclass(frozen=True)
class SeatSuitStats:
    """One seat's expected (mean) length in one suit across the sampled
    deals, plus the full distribution (length -> % of samples with exactly
    that many) behind it -- same reasoning as solver.CardSuggestion's own
    trick_distribution: the mean alone hides whether it's a tight, confident
    estimate or an average of wildly different possible holdings."""

    seat: Player
    suit: Denom
    expected: float
    distribution: dict = field(default_factory=dict)  # length -> pct


@dataclass(frozen=True)
class SeatHcpStats:
    seat: Player
    expected: float
    distribution: dict = field(default_factory=dict)  # hcp -> pct


def compute_seat_suit_stats(
    sampled_deals: Sequence[Deal], seats: Sequence[Player] = _UNSEEN_SEATS
) -> list[SeatSuitStats]:
    """Reuses the same sampled deals already generated for the lead
    analysis -- no extra sampling needed, same principle as declaring
    mode's holdings.compute_suit_length_stats (not reused directly since
    that one is hardcoded to exactly two seats, east/west)."""
    total = len(sampled_deals)
    if total == 0:
        return []
    stats = []
    for seat in seats:
        for suit in _SUITS:
            lengths: Counter = Counter()
            for deal in sampled_deals:
                lengths[len(getattr(deal, seat.name)[suit])] += 1
            expected = sum(length * count for length, count in lengths.items()) / total
            distribution = {length: 100.0 * count / total for length, count in lengths.items()}
            stats.append(SeatSuitStats(seat=seat, suit=suit, expected=expected, distribution=distribution))
    return stats


def compute_seat_hcp_stats(
    sampled_deals: Sequence[Deal], seats: Sequence[Player] = _UNSEEN_SEATS
) -> list[SeatHcpStats]:
    total = len(sampled_deals)
    if total == 0:
        return []
    stats = []
    for seat in seats:
        hcps: Counter = Counter()
        for deal in sampled_deals:
            hcps[_hcp(getattr(deal, seat.name))] += 1
        expected = sum(h * count for h, count in hcps.items()) / total
        distribution = {h: 100.0 * count / total for h, count in hcps.items()}
        stats.append(SeatHcpStats(seat=seat, expected=expected, distribution=distribution))
    return stats


@dataclass(frozen=True)
class OpeningLeadResult:
    leads: list[CardSuggestion]
    warning: Optional[str] = None
    sample_count: int = 0
    # Maps each surviving lead's card (the equivalence-class representative)
    # to every card in that class, including itself -- e.g. {S3: [S3, S2]}
    # -- so the UI can show all of them together in that one row, not just
    # the representative.
    equivalent_cards: dict = field(default_factory=dict)
    suit_stats: list = field(default_factory=list)  # list[SeatSuitStats]
    hcp_stats: list = field(default_factory=list)  # list[SeatHcpStats]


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
    north_known: frozenset = field(default_factory=frozenset)
    east_known: frozenset = field(default_factory=frozenset)
    west_known: frozenset = field(default_factory=frozenset)
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


def build_opening_lead_request(
    south_hand: str,
    trump: Denom,
    level: int,
    north_constraints: SeatConstraints,
    east_constraints: SeatConstraints,
    west_constraints: SeatConstraints,
    num_samples: int,
    north_known_cards: Iterable[Card] = (),
    east_known_cards: Iterable[Card] = (),
    west_known_cards: Iterable[Card] = (),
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
        north_known=frozenset(north_known_cards),
        east_known=frozenset(east_known_cards),
        west_known=frozenset(west_known_cards),
        max_attempts=max_attempts,
    )


def _equivalence_representatives(south_hand: str) -> dict[Card, Card]:
    """Maps every one of South's own cards to its equivalence-class
    representative: the highest card in the maximal run of touching
    (consecutive-rank) cards South holds in that suit. Two cards are
    DD-equivalent for the purposes of choosing an opening lead iff no card
    of any rank strictly between them exists ANYWHERE in the deck -- for
    directly-adjacent ranks that's automatically true (nothing can be
    between two adjacent ranks), and it closes transitively along a whole
    run, e.g. holding Q,J,9,8 of a suit forms two separate two-card runs
    {Q,J} and {9,8} (not one four-card run), since the missing T breaks the
    chain between J and 9."""
    hand = Deal()
    hand.south = south_hand
    representative: dict[Card, Card] = {}
    for suit in _SUITS:
        held = sorted((c.rank for c in hand.south if c.suit == suit), key=lambda r: _RANK_POSITION[r])
        run_leader = None
        prev_pos = None
        for rank in held:
            pos = _RANK_POSITION[rank]
            if prev_pos is None or pos - prev_pos != 1:
                run_leader = rank
            representative[Card(rank=rank, suit=suit)] = Card(rank=run_leader, suit=suit)
            prev_pos = pos
    return representative


def _equivalence_groups(south_hand: str) -> dict[Card, list[Card]]:
    """Maps each equivalence-class representative to every card in that
    class (including itself), sorted highest to lowest."""
    representative = _equivalence_representatives(south_hand)
    groups: dict[Card, list[Card]] = {}
    for card, rep in representative.items():
        groups.setdefault(rep, []).append(card)
    for cards in groups.values():
        cards.sort(key=lambda c: _RANK_POSITION[c.rank])
    return groups


def _filter_to_representatives(
    south_hand: str, leads: list[CardSuggestion]
) -> tuple[list[CardSuggestion], dict[Card, list[Card]]]:
    groups = _equivalence_groups(south_hand)
    filtered = [lead for lead in leads if lead.card in groups]
    return filtered, groups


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
    if request.north_known:
        predeal.north = hand_string(set(request.north_known))
    if request.east_known:
        predeal.east = hand_string(set(request.east_known))
    if request.west_known:
        predeal.west = hand_string(set(request.west_known))

    sample_result = sampler.sample(
        predeal, list(request.fragments), request.num_samples, max_attempts=request.max_attempts
    )

    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    # Reuses the sampled deals above -- no extra sampling needed, doesn't
    # depend on solving.
    suit_stats = compute_seat_suit_stats(sample_result.deals)
    hcp_stats = compute_seat_hcp_stats(sample_result.deals)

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

    leads, groups = _filter_to_representatives(request.south_hand, leads)
    yield (
        "done",
        OpeningLeadResult(
            leads=leads,
            warning=sample_result.warning,
            sample_count=len(sample_result.deals),
            equivalent_cards=groups,
            suit_stats=suit_stats,
            hcp_stats=hcp_stats,
        ),
    )
