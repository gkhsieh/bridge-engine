"""Simulation mode: set constraints on all four hands, generate a batch of
deals once, then compare up to 6 contracts against that SAME batch.

Three background-job-shaped steps, not one: /generate only samples (fast --
see domain/simulation.py's module docstring for why solving is deliberately
NOT part of it), /analyze-contracts is what actually triggers double-dummy
solving the FIRST time it's called for a given analysis (its own job, with
progress, since that step is genuinely slow), caching the resulting tables
so a LATER /analyze-contracts call (e.g. after changing which contracts to
compare) skips solving entirely and finishes almost immediately -- still
through the same job/poll shape for a uniform frontend, just resolving
fast."""
import threading
import time
import uuid
from dataclasses import replace
from typing import Optional

from fastapi import APIRouter, HTTPException
from endplay.dds.ddtable import DDTable
from endplay.types import Player

from backend.app.domain.constraints import expand_global_constraint, validate_free_text, validate_global_constraint
from backend.app.domain.errors import DomainError
from backend.app.domain.sampler import DealSampler
from backend.app.domain.simulation import (
    ContractSpec,
    SimulationGenerateResult,
    SimulationRequest,
    analyze_contracts,
    combine_generate_results,
    run_dd_solving,
    run_simulation_generation,
)

from .constraint_building import build_seat_constraints
from .schemas import (
    ContractAnalysisRequest,
    SimulationMoreRequest,
    SimulationSetupRequest,
    str_to_card,
    str_to_penalty,
    str_to_seat,
    str_to_strain,
    str_to_vul,
)

router = APIRouter(prefix="/api/simulation", tags=["simulation"])

_sampler = DealSampler()

_SEAT_CHARS = ("N", "E", "S", "W")
_SEATS_BY_CHAR = {"N": Player.north, "E": Player.east, "S": Player.south, "W": Player.west}

# Single-process, localhost-only tool -- same reasoning as every other
# mode's module-level dicts (routes_game.py's _games, routes_opening_lead
# .py's _analyses): one user, one active analysis at a time. _analyses
# tracks a valid analysis_id from the moment its generate job starts (so a
# bogus id 404s even while that job is still running); _results is only
# populated once generate reaches "done". _dd_tables_cache is populated the
# FIRST time an analyze job actually solves -- see module docstring.
_analyses: set[str] = set()
_results: dict[str, SimulationGenerateResult] = {}
_requests: dict[str, SimulationRequest] = {}  # what each analysis was generated from
_dd_tables_cache: dict[str, list[DDTable]] = {}

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_active_job_by_analysis: dict[str, str] = {}

_analyze_jobs: dict[str, dict] = {}
_analyze_jobs_lock = threading.Lock()
_active_analyze_job_by_analysis: dict[str, str] = {}


def _cancel_active_job(analysis_id: str) -> None:
    with _jobs_lock:
        job_id = _active_job_by_analysis.get(analysis_id)
        if job_id is None:
            return
        job = _jobs.get(job_id)
        if job is not None and job["status"] in ("sampling", "running"):
            job["cancel_event"].set()


def _cancel_active_analyze_job(analysis_id: str) -> None:
    with _analyze_jobs_lock:
        job_id = _active_analyze_job_by_analysis.get(analysis_id)
        if job_id is None:
            return
        job = _analyze_jobs.get(job_id)
        if job is not None and job["status"] in ("solving", "running"):
            job["cancel_event"].set()


def _sweep_finished_jobs() -> None:
    with _jobs_lock:
        active_ids = set(_active_job_by_analysis.values())
        stale = [
            jid
            for jid, job in _jobs.items()
            if jid not in active_ids and job["status"] in ("done", "error", "cancelled")
        ]
        for jid in stale:
            del _jobs[jid]


def _sweep_finished_analyze_jobs() -> None:
    with _analyze_jobs_lock:
        active_ids = set(_active_analyze_job_by_analysis.values())
        stale = [
            jid
            for jid, job in _analyze_jobs.items()
            if jid not in active_ids and job["status"] in ("done", "error", "cancelled")
        ]
        for jid in stale:
            del _analyze_jobs[jid]


def _evict_other_analyses(keep_analysis_id: str) -> None:
    stale_ids = [aid for aid in _analyses if aid != keep_analysis_id]
    for aid in stale_ids:
        _cancel_active_job(aid)
        _cancel_active_analyze_job(aid)
        _analyses.discard(aid)
        _results.pop(aid, None)
        _requests.pop(aid, None)
        _dd_tables_cache.pop(aid, None)
    with _jobs_lock:
        for aid in stale_ids:
            _active_job_by_analysis.pop(aid, None)
    with _analyze_jobs_lock:
        for aid in stale_ids:
            _active_analyze_job_by_analysis.pop(aid, None)


def _run_job(
    job_id: str,
    request: SimulationRequest,
    cancel_event: threading.Event,
    analysis_id: str,
    previous: Optional[SimulationGenerateResult] = None,
) -> None:
    """`previous` is set for "simulate more": the new batch's deals are then
    appended to it, and the reported counts/events/time cover the combined set."""
    started = time.perf_counter()
    try:
        for kind, payload in run_simulation_generation(request, _sampler, cancel_event):
            with _jobs_lock:
                job = _jobs[job_id]
                if kind == "progress":
                    completed, total = payload
                    job["status"] = "running"
                    job["completed"] = completed
                    job["total"] = total
                elif kind == "cancelled":
                    job["status"] = "cancelled"
                else:
                    result: SimulationGenerateResult = replace(
                        payload, elapsed_seconds=time.perf_counter() - started
                    )
                    if previous is not None:
                        result = combine_generate_results(previous, result, request)
                    _results[analysis_id] = result
                    job["status"] = "done"
                    job["sample_count"] = result.sample_count
                    job["warning"] = result.warning
                    job["attempts"] = result.attempts
                    job["elapsed_seconds"] = result.elapsed_seconds
                    job["events"] = [
                        {
                            "seat": e.seat.name[0].upper(),
                            "expression": e.expression,
                            "is_boolean": e.is_boolean,
                            "value": e.value,
                        }
                        for e in result.event_results
                    ]
                    job["global_events"] = [
                        {"expression": e.expression, "is_boolean": e.is_boolean, "value": e.value}
                        for e in result.global_event_results
                    ]
    except DomainError as e:
        with _jobs_lock:
            _jobs[job_id]["status"] = "error"
            _jobs[job_id]["message"] = str(e)


def _start_job(
    analysis_id: str, request: SimulationRequest, previous: Optional[SimulationGenerateResult] = None
) -> str:
    _cancel_active_job(analysis_id)
    _sweep_finished_jobs()
    job_id = uuid.uuid4().hex
    cancel_event = threading.Event()
    with _jobs_lock:
        _jobs[job_id] = {
            "status": "sampling",
            "completed": 0,
            "total": request.num_samples,
            "cancel_event": cancel_event,
        }
        _active_job_by_analysis[analysis_id] = job_id
    threading.Thread(
        target=_run_job, args=(job_id, request, cancel_event, analysis_id, previous), daemon=True
    ).start()
    return job_id


def _run_analyze_job(
    job_id: str,
    analysis_id: str,
    deals: list,
    specs: list[ContractSpec],
    vulnerability,
    cancel_event: threading.Event,
) -> None:
    # After "simulate more" the cache covers only the earlier deals (the list
    # only ever grows by appending), so just the new ones still need solving.
    dd_tables = _dd_tables_cache.get(analysis_id, [])
    if len(dd_tables) < len(deals):
        try:
            for kind, payload in run_dd_solving(deals[len(dd_tables):], cancel_event):
                with _analyze_jobs_lock:
                    job = _analyze_jobs[job_id]
                    if kind == "progress":
                        completed, total = payload
                        job["status"] = "running"
                        job["completed"] = completed
                        job["total"] = total
                    elif kind == "cancelled":
                        job["status"] = "cancelled"
                        return
                    else:
                        dd_tables = dd_tables + payload
        except DomainError as e:
            with _analyze_jobs_lock:
                _analyze_jobs[job_id]["status"] = "error"
                _analyze_jobs[job_id]["message"] = str(e)
            return
        _dd_tables_cache[analysis_id] = dd_tables

    rows = analyze_contracts(dd_tables, specs, vulnerability)
    with _analyze_jobs_lock:
        _analyze_jobs[job_id]["status"] = "done"
        _analyze_jobs[job_id]["rows"] = [
            {
                "avg_tricks": r.avg_tricks,
                "avg_score": r.avg_score,
                "make_rate": r.make_rate,
                "avg_imp": r.avg_imp,
                "avg_mp": r.avg_mp,
                "outcome_distribution": [
                    {"tricks": e.tricks, "pct": e.pct, "score": e.score} for e in r.outcome_distribution
                ],
            }
            for r in rows
        ]


@router.post("/generate")
def generate(request: SimulationSetupRequest) -> dict:
    errors: list[dict] = []

    known_cards: dict[Player, frozenset] = {}
    for seat_char in _SEAT_CHARS:
        raw_cards = request.known_cards.get(seat_char, [])
        try:
            known_cards[_SEATS_BY_CHAR[seat_char]] = frozenset(str_to_card(c) for c in raw_cards)
        except ValueError as e:
            errors.append({"field": f"known_cards.{seat_char}", "message": str(e)})

    seen: set = set()
    for seat_char in _SEAT_CHARS:
        cards = known_cards.get(_SEATS_BY_CHAR[seat_char], frozenset())
        dup = seen & cards
        if dup:
            errors.append(
                {
                    "field": f"known_cards.{seat_char}",
                    "message": f"{', '.join(str(c) for c in dup)} assigned to more than one seat",
                }
            )
        seen |= cards

    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    fragments: list[str] = []
    for seat_char in _SEAT_CHARS:
        model = request.constraints.get(seat_char)
        if model is None:
            continue
        seat_constraints = build_seat_constraints(model, _SEATS_BY_CHAR[seat_char], f"constraints.{seat_char}")
        fragments.extend(seat_constraints.compile(_SEATS_BY_CHAR[seat_char]))

    events: dict[Player, tuple] = {}
    for seat_char in _SEAT_CHARS:
        lines = [line.strip() for line in request.events.get(seat_char, []) if line.strip()]
        for i, line in enumerate(lines):
            error = validate_free_text(line, _SEATS_BY_CHAR[seat_char])
            if error is not None:
                errors.append({"field": f"events.{seat_char}[{i}]", "message": error})
        if lines:
            events[_SEATS_BY_CHAR[seat_char]] = tuple(lines)

    if request.global_constraints.strip():
        error = validate_global_constraint(request.global_constraints)
        if error is not None:
            errors.append({"field": "global_constraints", "message": error})
        else:
            # Simulation mode has no fixed contract/trump context (unlike
            # Declaring/Opening Lead), so the `keycards` macro -- the only
            # one `trump` affects -- just falls back to its own no-trump
            # (aces-only) default here.
            fragments.append(expand_global_constraint(request.global_constraints))

    global_events_lines = [line.strip() for line in request.global_events if line.strip()]
    for i, line in enumerate(global_events_lines):
        error = validate_global_constraint(line)
        if error is not None:
            errors.append({"field": f"global_events[{i}]", "message": error})

    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    sim_request = SimulationRequest(
        known_cards=known_cards,
        constraint_fragments=tuple(fragments),
        events=events,
        global_events=tuple(global_events_lines),
        num_samples=request.num_samples,
        max_attempts=request.max_attempts,
    )

    analysis_id = uuid.uuid4().hex
    _evict_other_analyses(keep_analysis_id=analysis_id)
    _analyses.add(analysis_id)
    _requests[analysis_id] = sim_request
    job_id = _start_job(analysis_id, sim_request)
    return {"analysis_id": analysis_id, "job_id": job_id}


@router.post("/{analysis_id}/generate-more")
def generate_more(analysis_id: str, body: SimulationMoreRequest) -> dict:
    """"Simulate more": another batch under the SAME constraints/events the
    analysis was generated with (not whatever the form says now, so the
    combined deals stay one consistent sample), appended to its deals."""
    previous = _results.get(analysis_id)
    base_request = _requests.get(analysis_id)
    if previous is None or base_request is None:
        raise HTTPException(
            status_code=404,
            detail=f"no generated deals for analysis {analysis_id} -- generate deals first",
        )
    more_request = replace(
        base_request,
        num_samples=body.num_samples or base_request.num_samples,
        max_attempts=body.max_attempts or base_request.max_attempts,
    )
    return {"job_id": _start_job(analysis_id, more_request, previous)}


@router.get("/{analysis_id}/poll/{job_id}")
def poll(analysis_id: str, job_id: str) -> dict:
    if analysis_id not in _analyses:
        raise HTTPException(status_code=404, detail=f"no such analysis: {analysis_id}")
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
        return {k: v for k, v in job.items() if k != "cancel_event"}


@router.post("/{analysis_id}/analyze-contracts")
def analyze_contracts_route(analysis_id: str, request: ContractAnalysisRequest) -> dict:
    result = _results.get(analysis_id)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"no generated deals for analysis {analysis_id} -- generate deals first",
        )

    try:
        vulnerability = str_to_vul(request.vulnerability)
        specs = []
        for c in request.contracts:
            if c.level == 0:
                specs.append(ContractSpec(level=0))
            else:
                specs.append(
                    ContractSpec(
                        level=c.level,
                        strain=str_to_strain(c.strain),
                        penalty=str_to_penalty(c.doubled),
                        declarer=str_to_seat(c.declarer),
                    )
                )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    if all(spec.is_passout for spec in specs):
        raise HTTPException(status_code=422, detail="enter at least one real contract, not just PASS")

    _cancel_active_analyze_job(analysis_id)
    _sweep_finished_analyze_jobs()
    job_id = uuid.uuid4().hex
    cancel_event = threading.Event()
    already_cached = analysis_id in _dd_tables_cache
    with _analyze_jobs_lock:
        _analyze_jobs[job_id] = {
            "status": "running" if already_cached else "solving",
            "completed": len(result.deals) if already_cached else 0,
            "total": len(result.deals),
            "cancel_event": cancel_event,
        }
        _active_analyze_job_by_analysis[analysis_id] = job_id
    threading.Thread(
        target=_run_analyze_job,
        args=(job_id, analysis_id, result.deals, specs, vulnerability, cancel_event),
        daemon=True,
    ).start()
    return {"job_id": job_id}


@router.get("/{analysis_id}/analyze-poll/{job_id}")
def analyze_poll(analysis_id: str, job_id: str) -> dict:
    if analysis_id not in _analyses:
        raise HTTPException(status_code=404, detail=f"no such analysis: {analysis_id}")
    with _analyze_jobs_lock:
        job = _analyze_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
        return {k: v for k, v in job.items() if k != "cancel_event"}
