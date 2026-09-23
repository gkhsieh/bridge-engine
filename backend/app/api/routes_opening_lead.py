"""Defense mode, phase 1: a stateless opening-lead analyzer. Unlike
routes_game.py, there's no persisted Game/TrickState here -- an analysis is
just South's hand + the contract + three seats' bidding constraints, and
"simulate more" just re-runs the same analysis with another batch of
samples, weighted-merged into the last result. `analysis_id` exists purely
so a "simulate more" call doesn't have to resend the whole request; it maps
to nothing more than the immutable OpeningLeadRequest built at /analyze
time."""
import threading
import uuid
from dataclasses import replace

from fastapi import APIRouter, HTTPException
from endplay.types import Deal, Player

from backend.app.domain.errors import DomainError
from backend.app.domain.opening_lead import (
    OpeningLeadRequest,
    build_opening_lead_request,
    run_opening_lead_analysis,
)
from backend.app.domain.sampler import DealSampler
from backend.app.domain.solver import DDSolver

from .constraint_building import build_seat_constraints
from .merge_utils import (
    merge_distributions_by_key,
    merge_summed_by_key,
    merge_trick_distributions,
    merge_weighted,
    merge_weighted_by_key,
)
from .schemas import (
    OpeningLeadAnalyzeRequest,
    OpeningLeadSimulateMoreRequest,
    card_to_str,
    seat_to_str,
    str_to_card,
    str_to_seat,
    str_to_strain,
    suit_to_str,
)

router = APIRouter(prefix="/api/opening-lead", tags=["opening-lead"])

_sampler = DealSampler()
_solver = DDSolver()

# Single-process, localhost-only tool -- see routes_game.py's identical
# reasoning for _games. analysis_id is a real identifier so this could grow
# multi-session support later without a rewrite.
_analyses: dict[str, OpeningLeadRequest] = {}

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_active_job_by_analysis: dict[str, str] = {}
_accumulated_by_analysis: dict[str, dict] = {}


def _cancel_active_job(analysis_id: str) -> None:
    with _jobs_lock:
        job_id = _active_job_by_analysis.get(analysis_id)
        if job_id is None:
            return
        job = _jobs.get(job_id)
        if job is not None and job["status"] in ("sampling", "running"):
            job["cancel_event"].set()


def _run_job(job_id: str, request: OpeningLeadRequest, cancel_event: threading.Event, analysis_id: str, accumulate: bool) -> None:
    try:
        for kind, payload in run_opening_lead_analysis(request, _sampler, _solver, cancel_event):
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
                    new_leads = [
                        {
                            "card": card_to_str(s.card),
                            "avg_tricks": s.avg_tricks,
                            "make_pct": s.make_pct,
                            "trick_distribution": {str(k): v for k, v in s.trick_distribution.items()},
                            "equivalent_cards": [
                                card_to_str(c) for c in payload.equivalent_cards.get(s.card, [s.card])
                            ],
                        }
                        for s in payload.leads
                    ]
                    new_count = payload.sample_count

                    new_suit_stats = [
                        {
                            "seat": seat_to_str(s.seat),
                            "suit": suit_to_str(s.suit),
                            "expected": s.expected,
                            "distribution": {str(k): v for k, v in s.distribution.items()},
                        }
                        for s in payload.suit_stats
                    ]
                    new_hcp_stats = [
                        {
                            "seat": seat_to_str(s.seat),
                            "expected": s.expected,
                            "distribution": {str(k): v for k, v in s.distribution.items()},
                        }
                        for s in payload.hcp_stats
                    ]
                    new_optimal_set_card = card_to_str(payload.optimal_set_card) if payload.optimal_set_card else None
                    new_optimal_tricks_card = (
                        card_to_str(payload.optimal_tricks_card) if payload.optimal_tricks_card else None
                    )
                    new_holding_impacts = [
                        {
                            "seat": seat_to_str(hi.seat),
                            "card": card_to_str(hi.card),
                            "matching_count": hi.matching_count,
                            "sets_matching_count": hi.sets_matching_count,
                            "tricks_matching_sum": hi.tricks_matching_sum,
                            "total_deals": hi.total_deals,
                        }
                        for hi in payload.holding_impacts
                    ]

                    prev = _accumulated_by_analysis.get(analysis_id) if accumulate else None
                    # holding_impacts' sets_matching_count/tricks_matching_sum
                    # only mean anything relative to whichever cards were
                    # optimal at the time they were computed -- if more
                    # samples shifted which lead is now best (by set% and/or
                    # by avg_tricks -- independent, either can move), a prior
                    # batch's counts are for a DIFFERENT card and can't be
                    # summed against this batch's, so start the
                    # holding-impacts accumulation over instead of silently
                    # mixing two cards' outcomes together. Rare in practice
                    # (the best lead is usually stable across batches), but
                    # must not be a silent correctness bug when it does
                    # happen.
                    if prev and (
                        prev.get("optimal_set_card") != new_optimal_set_card
                        or prev.get("optimal_tricks_card") != new_optimal_tricks_card
                    ):
                        prev = {**prev, "holding_impacts": []}
                    if prev:
                        leads, merged_count = merge_weighted(
                            prev["leads"], prev["sample_count"], new_leads, new_count,
                            ("avg_tricks", "make_pct"),
                        )
                        merged_dist = merge_trick_distributions(
                            prev["leads"], prev["sample_count"], new_leads, new_count,
                        )
                        # equivalent_cards depends only on South's fixed real
                        # hand, never on the sampled deals, so it's identical
                        # across every batch -- just look it up rather than
                        # merging (merge_weighted only carries "card" plus
                        # the flat scalar fields it's told to merge).
                        equiv_by_card = {l["card"]: l["equivalent_cards"] for l in new_leads}
                        for lead in leads:
                            lead["trick_distribution"] = merged_dist.get(lead["card"], {})
                            lead["equivalent_cards"] = equiv_by_card.get(lead["card"], [lead["card"]])

                        suit_stats = merge_weighted_by_key(
                            prev["suit_stats"], prev["sample_count"], new_suit_stats, new_count,
                            ("seat", "suit"), ("expected",),
                        )
                        merged_suit_dist = merge_distributions_by_key(
                            prev["suit_stats"], prev["sample_count"], new_suit_stats, new_count,
                            ("seat", "suit"),
                        )
                        for s in suit_stats:
                            s["distribution"] = merged_suit_dist.get((s["seat"], s["suit"]), {})

                        hcp_stats = merge_weighted_by_key(
                            prev["hcp_stats"], prev["sample_count"], new_hcp_stats, new_count,
                            ("seat",), ("expected",),
                        )
                        merged_hcp_dist = merge_distributions_by_key(
                            prev["hcp_stats"], prev["sample_count"], new_hcp_stats, new_count,
                            ("seat",),
                        )
                        for h in hcp_stats:
                            h["distribution"] = merged_hcp_dist.get((h["seat"],), {})

                        merged_holding_impacts = merge_summed_by_key(
                            prev["holding_impacts"], new_holding_impacts,
                            ("seat", "card"),
                            ("matching_count", "sets_matching_count", "tricks_matching_sum", "total_deals"),
                        )
                    else:
                        leads, merged_count = new_leads, new_count
                        suit_stats, hcp_stats = new_suit_stats, new_hcp_stats
                        merged_holding_impacts = new_holding_impacts

                    leads.sort(key=lambda lead: (-lead["avg_tricks"], lead["card"]))

                    # Raw counts -> the percentages the frontend actually
                    # renders, only at the end -- merging happens in count
                    # space (see merge_summed_by_key's docstring for why).
                    holding_impacts_out = []
                    for hi in merged_holding_impacts:
                        total = hi["total_deals"]
                        matching = hi["matching_count"]
                        holding_pct = 100.0 * matching / total if total else 0.0
                        conditional_set_pct = (
                            100.0 * hi["sets_matching_count"] / matching if matching else None
                        )
                        conditional_avg_tricks = (
                            hi["tricks_matching_sum"] / matching if matching else None
                        )
                        holding_impacts_out.append(
                            {
                                "seat": hi["seat"],
                                "card": hi["card"],
                                "holding_pct": holding_pct,
                                "conditional_set_pct": conditional_set_pct,
                                "conditional_avg_tricks": conditional_avg_tricks,
                            }
                        )

                    job["status"] = "done"
                    job["leads"] = leads
                    job["warning"] = payload.warning
                    job["sample_count"] = merged_count
                    job["suit_stats"] = suit_stats
                    job["hcp_stats"] = hcp_stats
                    job["holding_impacts"] = holding_impacts_out
                    job["optimal_set_card"] = new_optimal_set_card
                    job["optimal_tricks_card"] = new_optimal_tricks_card
                    _accumulated_by_analysis[analysis_id] = {
                        "leads": leads,
                        "sample_count": merged_count,
                        "suit_stats": suit_stats,
                        "hcp_stats": hcp_stats,
                        "holding_impacts": merged_holding_impacts,
                        "optimal_set_card": new_optimal_set_card,
                        "optimal_tricks_card": new_optimal_tricks_card,
                    }
    except DomainError as e:
        with _jobs_lock:
            _jobs[job_id]["status"] = "error"
            _jobs[job_id]["message"] = str(e)


def _start_job(analysis_id: str, request: OpeningLeadRequest, accumulate: bool) -> str:
    _cancel_active_job(analysis_id)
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
        target=_run_job,
        args=(job_id, request, cancel_event, analysis_id, accumulate),
        daemon=True,
    ).start()
    return job_id


@router.post("/analyze")
def analyze(request: OpeningLeadAnalyzeRequest) -> dict:
    try:
        strain = str_to_strain(request.strain)
        declarer = str_to_seat(request.declarer)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if declarer is not Player.east:
        raise HTTPException(
            status_code=422,
            detail=(
                "opening-lead analysis only applies when South is on lead (East as declarer) -- "
                "when West declares, North (your partner) makes the opening lead instead, which "
                "this tool doesn't cover yet"
            ),
        )

    north_constraints = build_seat_constraints(request.north_constraints, Player.north, "north_constraints", strain)
    east_constraints = build_seat_constraints(request.east_constraints, Player.east, "east_constraints", strain)
    west_constraints = build_seat_constraints(request.west_constraints, Player.west, "west_constraints", strain)

    probe = Deal()
    try:
        probe.south = request.south_hand
    except ValueError as e:
        raise HTTPException(status_code=422, detail={"errors": [{"field": "south_hand", "message": str(e)}]})
    if len(probe.south) != 13:
        raise HTTPException(
            status_code=422,
            detail={"errors": [{"field": "south_hand", "message": f"expected 13 cards, found {len(probe.south)}"}]},
        )

    try:
        south_cards = set(probe.south)
        north_known = {str_to_card(c) for c in request.north_known_cards}
        east_known = {str_to_card(c) for c in request.east_known_cards}
        west_known = {str_to_card(c) for c in request.west_known_cards}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    all_known = [south_cards, north_known, east_known, west_known]
    seen: set = set()
    for cards in all_known:
        dup = seen & cards
        if dup:
            raise HTTPException(
                status_code=422,
                detail=f"{', '.join(str(c) for c in dup)} assigned to more than one seat",
            )
        seen |= cards

    lead_request = build_opening_lead_request(
        south_hand=request.south_hand,
        trump=strain,
        level=request.level,
        north_constraints=north_constraints,
        east_constraints=east_constraints,
        west_constraints=west_constraints,
        num_samples=request.num_samples,
        north_known_cards=north_known,
        east_known_cards=east_known,
        west_known_cards=west_known,
    )

    analysis_id = uuid.uuid4().hex
    _analyses[analysis_id] = lead_request
    job_id = _start_job(analysis_id, lead_request, accumulate=False)
    return {"analysis_id": analysis_id, "job_id": job_id}


@router.post("/{analysis_id}/simulate-more")
def simulate_more(
    analysis_id: str, request_body: OpeningLeadSimulateMoreRequest = OpeningLeadSimulateMoreRequest()
) -> dict:
    lead_request = _analyses.get(analysis_id)
    if lead_request is None:
        raise HTTPException(status_code=404, detail=f"no such analysis: {analysis_id}")
    if request_body.max_attempts is not None:
        lead_request = replace(lead_request, max_attempts=request_body.max_attempts)
        _analyses[analysis_id] = lead_request
    job_id = _start_job(analysis_id, lead_request, accumulate=True)
    return {"job_id": job_id}


@router.get("/{analysis_id}/poll/{job_id}")
def poll(analysis_id: str, job_id: str) -> dict:
    if analysis_id not in _analyses:
        raise HTTPException(status_code=404, detail=f"no such analysis: {analysis_id}")
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
        return {k: v for k, v in job.items() if k != "cancel_event"}
