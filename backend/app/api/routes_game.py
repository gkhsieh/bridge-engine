import threading
import uuid

from fastapi import APIRouter, HTTPException
from endplay.types import Player

from backend.app.config import DEFAULT_NUM_SAMPLES
from backend.app.domain.constraints import SeatConstraints, expand_global_constraint, validate_global_constraint
from backend.app.domain.contract import Contract
from backend.app.domain.errors import DomainError
from backend.app.domain.game import Game, run_suggestions

from .constraint_building import build_seat_constraints, seat_constraints_to_dict
from .merge_utils import merge_trick_distributions, merge_weighted, merge_weighted_nested_dict
from .schemas import (
    CardHoldingModel,
    CardSuggestionModel,
    GameSetupRequest,
    GameStateResponse,
    JumpRequest,
    PlayCardRequest,
    SeatConstraintsModel,
    SeatInfoUpdateRequest,
    StartSuggestionsRequest,
    SuggestionsResponse,
    SuitLengthStatsModel,
    TricksNeededRequest,
    UndoRedoRequest,
    card_to_str,
    seat_to_str,
    str_to_card,
    str_to_seat,
    str_to_strain,
    strain_to_str,
    suit_to_str,
)

router = APIRouter(prefix="/api/game", tags=["game"])

# Single-process, localhost-only tool: an in-memory store is sufficient.
# game_id is still a real identifier (not a fixed constant) so multi-session
# support is an additive change later, not a rewrite.
_games: dict[str, Game] = {}

# Every request that touches a given game's mutable state (play/undo/redo/
# info edits/building a suggestions snapshot) holds this per-game lock for
# its duration. Without it, a play/undo on one request thread could mutate
# Game.trick_state while a suggestions snapshot was being built on another,
# handing the sampler/solver a self-inconsistent position (this was a real
# bug: DDS choked on the resulting deal with a native "Sum X is not four"
# error after undoing while a simulation was still starting up). The actual
# simulation itself runs in a background thread against an immutable
# snapshot (see run_suggestions), so it does NOT hold this lock and can't
# block gameplay while it runs.
_game_locks: dict[str, threading.Lock] = {}
_game_locks_guard = threading.Lock()

# Suggestion computation runs in a background thread so the frontend can
# poll for real progress instead of blocking on one long request. Jobs used
# to be left in memory for the life of the process (this is a single-user
# local tool, and jobs are individually small) -- but a hand played card by
# card kicks off a fresh job after nearly every play/undo, so left
# unchecked this grows for as long as the app stays open. See
# _sweep_finished_jobs and _forget_game, which bound it back down.
_suggestion_jobs: dict[str, dict] = {}
_suggestion_jobs_lock = threading.Lock()

# The DDS native library isn't safe to call from two threads at once (see
# native_lock.py), so at most one suggestions job per game should actually
# be running its simulation at any time. _active_job_by_game tracks the most
# recently started job for each game; any mutation that changes the position
# (play/undo/redo/tricks-needed/seat-info) cancels that game's active job
# via its Event so it gives up the native lock quickly instead of running to
# completion behind a fresh job for the new position.
_active_job_by_game: dict[str, str] = {}

# The last completed suggestions result for each game, kept so a "simulate
# more" request (accumulate=True) can be weighted-merged into it instead of
# replacing it outright. Cleared whenever the position actually changes
# (play/undo/redo/tricks-needed/seat-info), since it's only valid for the
# exact position it was computed against.
_accumulated_by_game: dict[str, dict] = {}


def _cancel_active_job(game_id: str) -> None:
    with _suggestion_jobs_lock:
        job_id = _active_job_by_game.get(game_id)
        if job_id is None:
            return
        job = _suggestion_jobs.get(job_id)
        if job is not None and job["status"] in ("sampling", "running"):
            job["cancel_event"].set()


def _clear_accumulator(game_id: str) -> None:
    with _suggestion_jobs_lock:
        _accumulated_by_game.pop(game_id, None)


def _sweep_finished_jobs() -> None:
    """Evicts job entries that (a) are done/errored/cancelled and (b) are
    not the current active job for any game. A job that's still mid-
    simulation is left alone even if its game is gone -- deleting it out
    from under _run_suggestions_job, which looks itself up by id on every
    progress tick, would crash that background thread with a KeyError.
    Called on every new suggestions job, so a session accumulates at most
    a small handful of still-running jobs rather than every job ever
    created."""
    with _suggestion_jobs_lock:
        active_ids = set(_active_job_by_game.values())
        stale = [
            jid
            for jid, job in _suggestion_jobs.items()
            if jid not in active_ids and job["status"] in ("done", "error", "cancelled")
        ]
        for jid in stale:
            del _suggestion_jobs[jid]


def _forget_game(game_id: str) -> None:
    """Frees one game's slot and every piece of per-game_id bookkeeping for
    it -- called both when the frontend explicitly closes a tab (see the
    /close endpoint) and, in bulk across every id, whenever it discards a
    whole set of tabs (starting a genuinely new hand from setup). A job
    still mid-simulation for this game is asked to cancel but its entry is
    left for _sweep_finished_jobs to actually remove once that's safe."""
    _cancel_active_job(game_id)
    _games.pop(game_id, None)
    _game_locks.pop(game_id, None)
    _accumulated_by_game.pop(game_id, None)
    with _suggestion_jobs_lock:
        _active_job_by_game.pop(game_id, None)


def _merge_suit_length_stats(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int
) -> tuple[list[dict], int]:
    """Like _merge_weighted, but for suit-length stats: each item carries a
    nested per-length distribution dict (count -> %) per seat alongside the
    plain expected-value fields, so the distributions need their own
    sample-count-weighted merge (keyed by count) rather than being treated
    as opaque scalars."""
    total = prev_count + new_count
    if total == 0:
        return [], 0
    sums: dict[str, dict] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item["suit"], {"expected_by_seat": {}, "distribution_by_seat": {}})
            for seat, expected in item["expected_by_seat"].items():
                entry["expected_by_seat"][seat] = entry["expected_by_seat"].get(seat, 0.0) + expected * count
            for seat, distribution in item["distribution_by_seat"].items():
                seat_dist = entry["distribution_by_seat"].setdefault(seat, {})
                for length, pct in distribution.items():
                    seat_dist[length] = seat_dist.get(length, 0.0) + pct * count

    merged = [
        {
            "suit": suit,
            "expected_by_seat": {seat: v / total for seat, v in vals["expected_by_seat"].items()},
            "distribution_by_seat": {
                seat: {k: v / total for k, v in dist.items()} for seat, dist in vals["distribution_by_seat"].items()
            },
        }
        for suit, vals in sums.items()
    ]
    return merged, total


def _get_game(game_id: str) -> Game:
    game = _games.get(game_id)
    if game is None:
        raise HTTPException(status_code=404, detail=f"no such game: {game_id}")
    return game


def _get_game_lock(game_id: str) -> threading.Lock:
    with _game_locks_guard:
        lock = _game_locks.get(game_id)
        if lock is None:
            lock = threading.Lock()
            _game_locks[game_id] = lock
        return lock


def _build_state_response(game_id: str, game: Game) -> GameStateResponse:
    ts = game.trick_state
    leader = ts.deal.first
    current_trick = [
        {"seat": seat_to_str(leader.next(i)), "card": card_to_str(card)}
        for i, card in enumerate(ts.deal.curtrick)
    ]
    # Pins share the same linear history as plays (see Game._advance) but,
    # like before, never show up in the play/trick history -- only real
    # plays do (a pin never appears in TrickState.play_history at all).
    play_history = [{"seat": seat_to_str(s), "card": card_to_str(c)} for s, c in ts.play_history]
    future_path = [{"seat": seat_to_str(s), "card": card_to_str(c)} for s, c in game.future_cards()]
    played_by_seat = {
        seat: {c for s, c in ts.play_history if s is seat} for seat in ts.unknown_seats
    }
    known_hands = {seat_to_str(seat): [card_to_str(c) for c in getattr(ts.deal, seat.name)] for seat in ts.known_seats}
    unknown_known_cards = {
        seat_to_str(seat): [card_to_str(c) for c in ts.known_by_seat[seat] if c not in played_by_seat[seat]]
        for seat in ts.unknown_seats
    }
    unknown_remaining = {seat_to_str(seat): 13 - len(played_by_seat[seat]) for seat in ts.unknown_seats}
    return GameStateResponse(
        game_id=game_id,
        level=ts.contract.level,
        strain=strain_to_str(ts.contract.denom),
        declarer=seat_to_str(ts.contract.declarer),
        dummy=seat_to_str(ts.contract.declarer.partner),
        on_lead=seat_to_str(ts.opening_leader),
        tricks_needed=game.tricks_needed,
        known_hands=known_hands,
        unknown_known_cards=unknown_known_cards,
        unknown_remaining=unknown_remaining,
        curplayer=seat_to_str(game.curplayer),
        current_trick=current_trick,
        ns_tricks_won=ts.ns_tricks_won,
        ew_tricks_won=ts.ew_tricks_won,
        play_history=play_history,
        future_path=future_path,
        is_complete=game.is_complete,
        current_turn_options=[card_to_str(c) for c in game.legal_options()],
        can_undo=game.can_undo,
        can_redo=game.can_redo,
    )


@router.post("/setup", response_model=GameStateResponse)
def setup_game(request: GameSetupRequest) -> GameStateResponse:
    try:
        strain = str_to_strain(request.strain)
        on_lead = str_to_seat(request.on_lead)
        declarer = str_to_seat(request.declarer)
    except ValueError as e:
        raise HTTPException(status_code=422, detail={"errors": [{"field": "body", "message": str(e)}]})

    dummy = declarer.partner
    known_seats = (Player.south, dummy)
    unknown_seats = tuple(s for s in Player if s not in known_seats)

    try:
        hands = {seat: request.hands[seat_to_str(seat)] for seat in known_seats}
    except KeyError as e:
        raise HTTPException(
            status_code=422,
            detail={"errors": [{"field": "hands", "message": f"missing hand for seat {e}"}]},
        )

    constraints_by_seat = {
        seat: build_seat_constraints(
            request.constraints.get(seat_to_str(seat), SeatConstraintsModel()),
            seat,
            f"constraints.{seat_to_str(seat)}",
            strain,
        )
        for seat in unknown_seats
    }

    try:
        known_cards_by_seat = {
            seat: [str_to_card(c) for c in request.known_cards.get(seat_to_str(seat), [])]
            for seat in unknown_seats
        }
    except ValueError as e:
        raise HTTPException(status_code=422, detail={"errors": [{"field": "known_cards", "message": str(e)}]})

    expanded_global_constraints = ""
    if request.global_constraints.strip():
        error = validate_global_constraint(request.global_constraints, strain)
        if error is not None:
            raise HTTPException(
                status_code=422, detail={"errors": [{"field": "global_constraints", "message": error}]}
            )
        # Expanded once here (not on every later suggestion computation) --
        # every macro (balanced/stopper/keycards/etc.) already accepts an
        # explicit seat as its own first argument, so the stored fragment is
        # plain dealer syntax ready to hand straight to the sampler.
        expanded_global_constraints = expand_global_constraint(request.global_constraints, strain)

    try:
        contract = Contract(level=request.level, denom=strain, declarer=declarer)
        game = Game.setup(
            contract=contract,
            hands=hands,
            on_lead=on_lead,
            constraints_by_seat=constraints_by_seat,
            known_cards_by_seat=known_cards_by_seat,
            num_samples=request.num_samples or DEFAULT_NUM_SAMPLES,
            global_constraints=expanded_global_constraints,
        )
    except DomainError as e:
        raise HTTPException(status_code=422, detail={"errors": [{"field": "body", "message": str(e)}]})

    game_id = uuid.uuid4().hex
    _games[game_id] = game
    return _build_state_response(game_id, game)


@router.get("/{game_id}/state", response_model=GameStateResponse)
def get_state(game_id: str) -> GameStateResponse:
    game = _get_game(game_id)
    with _get_game_lock(game_id):
        return _build_state_response(game_id, game)


@router.post("/{game_id}/play", response_model=GameStateResponse)
def play_card(game_id: str, request: PlayCardRequest) -> GameStateResponse:
    game = _get_game(game_id)
    try:
        seat = str_to_seat(request.seat)
        card = str_to_card(request.card)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            game.play_card(seat, card)
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.get("/{game_id}/suggestions", response_model=SuggestionsResponse)
def get_suggestions(game_id: str) -> SuggestionsResponse:
    game = _get_game(game_id)
    try:
        result = game.get_suggestions()
    except DomainError as e:
        raise HTTPException(status_code=409, detail=str(e))

    return SuggestionsResponse(
        suggestions=[
            CardSuggestionModel(
                card=card_to_str(s.card),
                avg_tricks=s.avg_tricks,
                make_pct=s.make_pct,
                trick_distribution={str(k): v for k, v in s.trick_distribution.items()},
            )
            for s in result.suggestions
        ],
        warning=result.warning,
        holding_probabilities=[
            CardHoldingModel(
                card=card_to_str(h.card),
                pct_by_seat={seat_to_str(seat): pct for seat, pct in h.pct_by_seat.items()},
            )
            for h in result.holding_probabilities
        ],
        suit_length_stats=[
            SuitLengthStatsModel(
                suit=suit_to_str(s.suit),
                expected_by_seat={seat_to_str(seat): v for seat, v in s.expected_by_seat.items()},
                distribution_by_seat={
                    seat_to_str(seat): {str(k): v for k, v in dist.items()}
                    for seat, dist in s.distribution_by_seat.items()
                },
            )
            for s in result.suit_length_stats
        ],
        sample_count=result.sample_count,
    )


def _run_suggestions_job(job_id, request, sampler, solver, cancel_event, game_id, accumulate) -> None:
    # request is an immutable SuggestionsRequest snapshot -- this function
    # never touches the live Game/TrickState, so it's safe to run
    # unsynchronized on a background thread while gameplay continues. It can
    # still be told to give up early via cancel_event if the position it was
    # computing for has since been superseded.
    try:
        for kind, payload in run_suggestions(request, sampler, solver, cancel_event):
            with _suggestion_jobs_lock:
                job = _suggestion_jobs[job_id]
                if kind == "progress":
                    completed, total = payload
                    job["status"] = "running"
                    job["completed"] = completed
                    job["total"] = total
                elif kind == "cancelled":
                    job["status"] = "cancelled"
                else:
                    new_suggestions = [
                        {
                            "card": card_to_str(s.card),
                            "avg_tricks": s.avg_tricks,
                            "make_pct": s.make_pct,
                            "trick_distribution": {str(k): v for k, v in s.trick_distribution.items()},
                        }
                        for s in payload.suggestions
                    ]
                    new_holdings = [
                        {
                            "card": card_to_str(h.card),
                            "pct_by_seat": {seat_to_str(seat): pct for seat, pct in h.pct_by_seat.items()},
                        }
                        for h in payload.holding_probabilities
                    ]
                    new_suit_stats = [
                        {
                            "suit": suit_to_str(s.suit),
                            "expected_by_seat": {seat_to_str(seat): v for seat, v in s.expected_by_seat.items()},
                            "distribution_by_seat": {
                                seat_to_str(seat): {str(k): v for k, v in dist.items()}
                                for seat, dist in s.distribution_by_seat.items()
                            },
                        }
                        for s in payload.suit_length_stats
                    ]
                    new_count = payload.sample_count

                    prev = _accumulated_by_game.get(game_id) if accumulate else None
                    if prev:
                        suggestions, _ = merge_weighted(
                            prev["suggestions"], prev["sample_count"], new_suggestions, new_count,
                            ("avg_tricks", "make_pct"),
                        )
                        merged_dist = merge_trick_distributions(
                            prev["suggestions"], prev["sample_count"], new_suggestions, new_count,
                        )
                        for s in suggestions:
                            s["trick_distribution"] = merged_dist.get(s["card"], {})
                        holdings, _ = merge_weighted_nested_dict(
                            prev["holding_probabilities"], prev["sample_count"], new_holdings, new_count,
                            "card", "pct_by_seat",
                        )
                        suit_stats, merged_count = _merge_suit_length_stats(
                            prev["suit_length_stats"], prev["sample_count"], new_suit_stats, new_count,
                        )
                    else:
                        suggestions, holdings, suit_stats, merged_count = (
                            new_suggestions, new_holdings, new_suit_stats, new_count,
                        )

                    job["status"] = "done"
                    job["suggestions"] = suggestions
                    job["warning"] = payload.warning
                    job["holding_probabilities"] = holdings
                    job["suit_length_stats"] = suit_stats
                    job["sample_count"] = merged_count
                    _accumulated_by_game[game_id] = {
                        "suggestions": suggestions,
                        "holding_probabilities": holdings,
                        "suit_length_stats": suit_stats,
                        "sample_count": merged_count,
                    }
    except DomainError as e:
        with _suggestion_jobs_lock:
            _suggestion_jobs[job_id]["status"] = "error"
            _suggestion_jobs[job_id]["message"] = str(e)


@router.post("/{game_id}/suggestions/start")
def start_suggestions(game_id: str, request_body: StartSuggestionsRequest = StartSuggestionsRequest()) -> dict:
    """Snapshots the current position (fast, under the game lock) and kicks
    off the actual simulation in a background thread against that snapshot
    -- returns a job id to poll via GET .../suggestions/poll/{job_id}.
    Optional max_attempts lets "simulate more" retry with a bigger
    deal-search budget than the sampler's normal default; accumulate=True
    weighted-merges this batch into the previous one for the same position
    instead of replacing it."""
    game = _get_game(game_id)
    with _get_game_lock(game_id):
        try:
            request = game.build_suggestions_request(max_attempts=request_body.max_attempts)
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        sampler, solver = game.sampler, game.solver

    _cancel_active_job(game_id)  # this position supersedes whatever job was running before
    _sweep_finished_jobs()

    job_id = uuid.uuid4().hex
    cancel_event = threading.Event()
    with _suggestion_jobs_lock:
        _suggestion_jobs[job_id] = {
            "status": "sampling",
            "completed": 0,
            "total": request.num_samples,
            "cancel_event": cancel_event,
        }
        _active_job_by_game[game_id] = job_id
    threading.Thread(
        target=_run_suggestions_job,
        args=(job_id, request, sampler, solver, cancel_event, game_id, request_body.accumulate),
        daemon=True,
    ).start()
    return {"job_id": job_id}


@router.get("/{game_id}/suggestions/poll/{job_id}")
def poll_suggestions(game_id: str, job_id: str) -> dict:
    _get_game(game_id)  # 404s if the game itself doesn't exist
    with _suggestion_jobs_lock:
        job = _suggestion_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
        return {k: v for k, v in job.items() if k != "cancel_event"}


@router.post("/{game_id}/undo", response_model=GameStateResponse)
def undo(game_id: str, request: UndoRedoRequest) -> GameStateResponse:
    game = _get_game(game_id)
    if request.scope not in ("card", "trick"):
        raise HTTPException(status_code=422, detail="scope must be 'card' or 'trick'")
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            if request.scope == "card":
                game.undo_card()
            else:
                game.undo_trick()
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.post("/{game_id}/redo", response_model=GameStateResponse)
def redo(game_id: str, request: UndoRedoRequest) -> GameStateResponse:
    game = _get_game(game_id)
    if request.scope not in ("card", "trick"):
        raise HTTPException(status_code=422, detail="scope must be 'card' or 'trick'")
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            if request.scope == "card":
                game.redo_card()
            else:
                game.redo_trick()
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.post("/{game_id}/jump", response_model=GameStateResponse)
def jump(game_id: str, request: JumpRequest) -> GameStateResponse:
    """Moves directly to the position right before trick_index's own first
    card -- e.g. clicking a trick chip (past or, if a future preview is
    available, a grayed-out future one) in the UI. trick_index=0 goes back
    to the very start of the hand. This never discards anything -- unlike
    diverging with a play, a jump within this tab's own recorded history
    keeps its future exactly as it was."""
    game = _get_game(game_id)
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            game.jump_to_trick_boundary(request.trick_index)
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.post("/{game_id}/jump-latest", response_model=GameStateResponse)
def jump_latest(game_id: str) -> GameStateResponse:
    """Moves directly to the furthest point this tab has ever reached,
    whether or not that happens to land on a trick boundary -- the ">>"
    chip at the end of the trick-history row. Unlike /jump (which only
    ever targets a full-trick-aligned position), this reaches a mid-trick
    position too, e.g. after undoing a single card rather than a whole
    trick. Never discards anything, same as /jump."""
    game = _get_game(game_id)
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        game.jump_to_latest()
        return _build_state_response(game_id, game)


@router.post("/{game_id}/fork", response_model=GameStateResponse)
def fork_game(game_id: str) -> GameStateResponse:
    """"Duplicate to new tab": clones this game (deal, everything played so
    far, and its own undo/redo history) into a brand-new, fully independent
    game_id -- playing/undoing/redoing on either one from here on never
    affects the other."""
    game = _get_game(game_id)
    with _get_game_lock(game_id):
        cloned = game.clone()
    new_game_id = uuid.uuid4().hex
    _games[new_game_id] = cloned
    return _build_state_response(new_game_id, cloned)


@router.post("/{game_id}/close")
def close_game(game_id: str) -> dict:
    """Frees a tab's game slot when it's closed in the UI. A no-op (not an
    error) if the game is already gone -- a stale double-click on a tab's
    close button shouldn't surface an error."""
    _forget_game(game_id)
    return {"ok": True}


@router.get("/{game_id}/seats/{seat}/info")
def get_seat_info(game_id: str, seat: str) -> dict:
    """The current structured constraints AND known-but-unplayed cards for
    an unknown seat, so the frontend's mid-hand info editor can pre-populate
    with what's already set/pinned rather than always starting blank --
    this is also what keeps the setup form's "known cards" field and the
    mid-hand "pin known card(s)" field in sync: both read/write the exact
    same known_by_seat ledger, so a card pinned mid-hand shows up here the
    next time this panel is opened."""
    game = _get_game(game_id)
    try:
        seat_player = str_to_seat(seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if seat_player not in game.trick_state.unknown_seats:
        raise HTTPException(status_code=422, detail="seat must be one of this game's two unknown seats")

    with _get_game_lock(game_id):
        constraints = game.constraints_by_seat.get(seat_player, SeatConstraints())
        info = seat_constraints_to_dict(constraints)
        ts = game.trick_state
        ledger = ts.known_by_seat[seat_player]
        played = {c for s, c in ts.play_history if s is seat_player}
        info["known_cards"] = [card_to_str(c) for c in ledger if c not in played]
        return info


@router.post("/{game_id}/seats/{seat}/info", response_model=GameStateResponse)
def update_seat_info(game_id: str, seat: str, request: SeatInfoUpdateRequest) -> GameStateResponse:
    """Lets the user tighten an unknown seat's constraints or pin
    newly-inferred known cards mid-hand, as they learn more from the cards
    played."""
    game = _get_game(game_id)
    try:
        seat_player = str_to_seat(seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if seat_player not in game.trick_state.unknown_seats:
        raise HTTPException(status_code=422, detail="seat must be one of this game's two unknown seats")

    constraints = build_seat_constraints(
        request.constraints, seat_player, f"{seat.lower()}_constraints", game.trick_state.contract.denom
    )

    try:
        known_cards = [str_to_card(c) for c in request.known_cards]
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        game.update_constraints(seat_player, constraints)
        try:
            # The submitted list is the seat's full set of pinned cards (the
            # panel is pre-filled from GET .../info), so anything pinned
            # that's missing from it was deleted by the user.
            ts = game.trick_state
            played = {c for s, c in ts.play_history if s is seat_player}
            requested = set(known_cards)
            for card in [c for c in ts.known_by_seat[seat_player] if c not in played and c not in requested]:
                game.remove_known_card(seat_player, card)
            for card in known_cards:
                if card not in game.trick_state.known_by_seat[seat_player]:
                    game.add_known_card(seat_player, card)
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.post("/{game_id}/tricks-needed", response_model=GameStateResponse)
def set_tricks_needed(game_id: str, request: TricksNeededRequest) -> GameStateResponse:
    """Overrides how many tricks count as "making it" for the rest of this
    hand -- defaults to level+6, but adjustable, e.g. once making the
    contract is hopeless and the real question is the cheapest way down."""
    game = _get_game(game_id)
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            game.set_tricks_needed_override(request.tricks_needed)
        except DomainError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return _build_state_response(game_id, game)

