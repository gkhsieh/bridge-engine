"""Simulation mode: sample deals against per-seat constraints (all four
seats, unlike every other mode which fixes one and samples the rest), then
compare up to 6 user-chosen contracts against that same fixed batch.

Three separable steps: Generate (sampling only -- fast, well under a
second even for thousands of deals) never solves anything double-dummy.
The double-dummy table for every generated deal (run_dd_solving) is the
genuinely slow step -- confirmed directly: solving dominates end to end
(single-digit seconds for a few hundred deals, over a minute for 5000),
while sampling itself is negligible -- so it deliberately does NOT run as
part of Generate. It only runs the first time the user actually clicks
Analyze contracts, as its own background job (routes_simulation.py caches
the result per analysis_id), so the wait is attached to the action that
needs it rather than silently front-loaded before the user has even
chosen a contract to look at. analyze_contracts itself (the third step) is
pure arithmetic over an already-computed table list, so a SECOND Analyze
click with different contract rows (once solving has already happened
once) is fast and never re-solves.
"""
from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from endplay.dds.ddtable import DDTable, calc_all_tables
from endplay.types import Deal, Denom, Penalty, Player, Vul

from .constraints import compile_fragment, expand_global_constraint, substitute_seat
from .errors import ConstraintError
from .native_lock import dds_native_lock
from .sampler import DEFAULT_MAX_ATTEMPTS, DealSampler
from .scoring import dd_tricks_for_contract, round_robin_imp_mp, score_contract
from .trick_state import hand_string

# DDS's own real per-call cap for CalcAllTables -- confirmed empirically
# (_dds.MAXNOOFTABLES = 40 calls fine, 41 raises a native "Too many DD
# tables requested" DDSError). The ctypes struct behind it is sized for
# MAXNOOFTABLES * 5 = 200 entries, which looks like the natural cap at a
# glance but isn't the one the native call itself actually enforces --
# same batching idea as solver.py's SOLVE_BATCH_SIZE for solve_all_boards,
# just a different DDS entry point with a smaller real limit.
TABLE_BATCH_SIZE = 40


@dataclass(frozen=True)
class SeatEventResult:
    seat: Player
    expression: str
    is_boolean: bool
    value: float  # proportion (0-1) if is_boolean, else the raw average


def compute_seat_events(
    sampled_deals: list[Deal], events_by_seat: dict[Player, tuple[str, ...]]
) -> list[SeatEventResult]:
    """Evaluates each seat's raw event expressions against every sampled
    deal (post-generation only -- never a sampling filter, unlike an
    ordinary constraint), reporting a proportion for a boolean expression
    (e.g. "spades>=5") or an average for a numeric one (e.g. "spades").
    Reuses the exact same substitute_seat + compile_fragment primitives as
    ordinary constraints -- an event is just an expression evaluated
    instead of filtered on."""
    results: list[SeatEventResult] = []
    total = len(sampled_deals)
    if total == 0:
        return results
    for seat, expressions in events_by_seat.items():
        for expr in expressions:
            expr = expr.strip()
            if not expr:
                continue
            try:
                qualified = substitute_seat(expr, seat)
                fn = compile_fragment(qualified)
                values = [fn(deal) for deal in sampled_deals]
            except Exception as e:
                raise ConstraintError(f"{expr!r}: {e}")
            # bool is an int subclass in Python -- must check before
            # treating a numeric result as a plain number.
            is_boolean = isinstance(values[0], bool)
            if is_boolean:
                value = sum(1 for v in values if v) / total
            else:
                value = sum(values) / total
            results.append(SeatEventResult(seat=seat, expression=expr, is_boolean=is_boolean, value=value))
    return results


@dataclass(frozen=True)
class GlobalEventResult:
    """Like SeatEventResult, but for an expression spanning multiple seats
    at once (e.g. "hcp(north)+hcp(south)"), so there's no single `seat` to
    attribute it to."""

    expression: str
    is_boolean: bool
    value: float


def compute_global_events(sampled_deals: list[Deal], expressions: tuple[str, ...]) -> list[GlobalEventResult]:
    """Like compute_seat_events, but for expressions spanning multiple seats
    at once -- every term must already name its own seat explicitly (see
    constraints.expand_global_constraint), since there's no single implicit
    seat a cross-seat expression could default to."""
    results: list[GlobalEventResult] = []
    total = len(sampled_deals)
    if total == 0:
        return results
    for expr in expressions:
        expr = expr.strip()
        if not expr:
            continue
        try:
            qualified = expand_global_constraint(expr)
            fn = compile_fragment(qualified)
            values = [fn(deal) for deal in sampled_deals]
        except Exception as e:
            raise ConstraintError(f"{expr!r}: {e}")
        is_boolean = isinstance(values[0], bool)
        if is_boolean:
            value = sum(1 for v in values if v) / total
        else:
            value = sum(values) / total
        results.append(GlobalEventResult(expression=expr, is_boolean=is_boolean, value=value))
    return results


@dataclass(frozen=True)
class SimulationRequest:
    """Immutable snapshot of everything needed to run one Generate batch --
    same reasoning as opening_lead.OpeningLeadRequest: safe to hand to a
    background thread without anything mutable to race against."""

    known_cards: dict[Player, frozenset] = field(default_factory=dict)
    constraint_fragments: tuple[str, ...] = field(default_factory=tuple)
    events: dict[Player, tuple[str, ...]] = field(default_factory=dict)
    global_events: tuple[str, ...] = field(default_factory=tuple)
    num_samples: int = 1000
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


@dataclass(frozen=True)
class SimulationGenerateResult:
    deals: list[Deal]
    event_results: list[SeatEventResult]
    global_event_results: list[GlobalEventResult]
    sample_count: int
    warning: Optional[str] = None
    attempts: Optional[int] = None  # candidate deals tried to find them, when known
    elapsed_seconds: float = 0.0  # filled in by the caller that timed the run


def combine_generate_results(
    previous: SimulationGenerateResult, new: SimulationGenerateResult, request: SimulationRequest
) -> SimulationGenerateResult:
    """"Simulate more": the new batch's deals appended to the earlier ones,
    with event statistics recomputed over the whole combined set (an average
    of averages would weight the batches wrongly) and attempts/time summed."""
    deals = previous.deals + new.deals
    both_counted = previous.attempts is not None and new.attempts is not None
    return SimulationGenerateResult(
        deals=deals,
        event_results=compute_seat_events(deals, request.events),
        global_event_results=compute_global_events(deals, request.global_events),
        sample_count=len(deals),
        warning=new.warning,
        attempts=previous.attempts + new.attempts if both_counted else None,
        elapsed_seconds=previous.elapsed_seconds + new.elapsed_seconds,
    )


def run_simulation_generation(
    request: SimulationRequest, sampler: DealSampler, cancel_event: Optional[threading.Event] = None
):
    """Generator, same shape as opening_lead.run_opening_lead_analysis:
    yields ("progress", (deals found, deals wanted)) while sampling, then finally
    either ("done", SimulationGenerateResult) or ("cancelled", None) if
    `cancel_event` is set partway through. Deliberately does NOT solve any
    double-dummy tables -- see the module docstring; that's run_dd_solving,
    invoked separately (and only once actually needed) by the Analyze step."""
    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    predeal = Deal()
    for seat, cards in request.known_cards.items():
        if cards:
            setattr(predeal, seat.name, hand_string(set(cards)))

    sampling = sampler.sample_without_fallback_iter(
        predeal, list(request.constraint_fragments), request.num_samples, max_attempts=request.max_attempts
    )
    sample_result = None
    for kind, payload in sampling:
        if cancel_event is not None and cancel_event.is_set():
            sampling.close()
            yield ("cancelled", None)
            return
        if kind == "progress":
            yield ("progress", payload)
        else:
            sample_result = payload

    event_results = compute_seat_events(sample_result.deals, request.events)
    global_event_results = compute_global_events(sample_result.deals, request.global_events)

    yield (
        "done",
        SimulationGenerateResult(
            deals=sample_result.deals,
            event_results=event_results,
            global_event_results=global_event_results,
            sample_count=len(sample_result.deals),
            warning=sample_result.warning,
            attempts=sample_result.attempts,
        ),
    )


def run_dd_solving(deals: list[Deal], cancel_event: Optional[threading.Event] = None):
    """Generator yielding ("progress", (completed, total)) while computing
    every generated deal's full 20-way double-dummy table, then ("done",
    list[DDTable]) or ("cancelled", None). This is the slow step (see
    module docstring) -- the caller (routes_simulation.py) runs it as its
    own background job the first time Analyze contracts is clicked for a
    given analysis, and caches the result so later Analyze calls (e.g.
    after changing which contracts to compare) never re-solve."""
    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return
    total = len(deals)
    dd_tables: list[DDTable] = []
    with dds_native_lock:
        for start in range(0, total, TABLE_BATCH_SIZE):
            if cancel_event is not None and cancel_event.is_set():
                yield ("cancelled", None)
                return
            batch = deals[start : start + TABLE_BATCH_SIZE]
            dd_tables.extend(calc_all_tables(batch))
            yield ("progress", (len(dd_tables), total))
    yield ("done", dd_tables)


@dataclass(frozen=True)
class ContractSpec:
    """level=0 represents a passout (PASS) -- strain/penalty/declarer are
    meaningless for it and left None; tricks/score/make_rate are always
    exactly 0 for that row (per spec, not e.g. "always makes trivially"),
    and it needs no double-dummy lookup at all."""

    level: int
    strain: Optional[Denom] = None
    penalty: Optional[Penalty] = None
    declarer: Optional[Player] = None

    @property
    def is_passout(self) -> bool:
        return self.level == 0


@dataclass(frozen=True)
class OutcomeDistributionEntry:
    """One distinct double-dummy trick count observed for a contract row,
    the % of generated deals landing on it, and the score that trick count
    produces for this specific contract/vulnerability -- enough to drive
    both the Tricks and Score hover breakdowns from one shared structure,
    since score is a pure function of (contract, vulnerability, tricks)."""

    tricks: int
    pct: float
    score: int


@dataclass(frozen=True)
class ContractAnalysisRow:
    avg_tricks: float
    avg_score: float
    make_rate: float
    avg_imp: Optional[float]
    avg_mp: Optional[float]
    outcome_distribution: list[OutcomeDistributionEntry]


def analyze_contracts(
    dd_tables: list[DDTable], contracts: list[ContractSpec], vulnerability: Vul
) -> list[ContractAnalysisRow]:
    """Pure, synchronous, no DDS calls -- everything needed (each deal's
    full 20-way DD table) was already computed once at Generate time, so
    changing/re-analyzing contract rows is just table lookups + scoring
    arithmetic, never a re-sample or re-solve."""
    n = len(contracts)
    total = len(dd_tables)
    tricks_sum = [0] * n
    score_sum = [0.0] * n
    made_count = [0] * n
    imp_sum = [0.0] * n
    mp_sum = [0.0] * n
    tricks_counters: list[Counter] = [Counter() for _ in range(n)]

    for table in dd_tables:
        deal_scores = []
        deal_tricks = []
        for spec in contracts:
            if spec.is_passout:
                tricks, score = 0, 0
            else:
                tricks = dd_tricks_for_contract(table, spec.strain, spec.declarer)
                score = score_contract(spec.level, spec.strain, spec.declarer, spec.penalty, tricks, vulnerability)
            deal_scores.append(score)
            deal_tricks.append(tricks)
        # Score is from each row's own declaring side, but IMPs/MPs compare
        # rows against each other, so they all need ONE point of view: NS's.
        ns_scores = [
            -score if spec.declarer in (Player.east, Player.west) else score
            for spec, score in zip(contracts, deal_scores)
        ]
        imp_row, mp_row = round_robin_imp_mp(ns_scores)
        for i, spec in enumerate(contracts):
            tricks_sum[i] += deal_tricks[i]
            score_sum[i] += deal_scores[i]
            tricks_counters[i][deal_tricks[i]] += 1
            if not spec.is_passout and deal_tricks[i] >= spec.level + 6:
                made_count[i] += 1
            imp_sum[i] += imp_row[i]
            mp_sum[i] += mp_row[i]

    has_comparison = n >= 2
    rows = []
    for i, spec in enumerate(contracts):
        if spec.is_passout:
            distribution = [OutcomeDistributionEntry(tricks=0, pct=100.0, score=0)]
        else:
            distribution = [
                OutcomeDistributionEntry(
                    tricks=tricks,
                    pct=100.0 * count / total,
                    score=score_contract(spec.level, spec.strain, spec.declarer, spec.penalty, tricks, vulnerability),
                )
                for tricks, count in sorted(tricks_counters[i].items(), key=lambda item: -item[0])
            ]
        rows.append(
            ContractAnalysisRow(
                avg_tricks=tricks_sum[i] / total,
                avg_score=score_sum[i] / total,
                make_rate=made_count[i] / total,
                avg_imp=imp_sum[i] / total if has_comparison else None,
                avg_mp=mp_sum[i] / total if has_comparison else None,
                outcome_distribution=distribution,
            )
        )
    return rows
