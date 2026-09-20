import threading
import uuid

from fastapi import APIRouter, HTTPException
from endplay.types import Player

from backend.app.config import DEFAULT_NUM_SAMPLES
from backend.app.domain.contract import Contract
from backend.app.domain.errors import DomainError
from backend.app.domain.game import Game, run_suggestions

from .constraint_building import build_seat_constraints, seat_constraints_to_dict
from .schemas import (
    CardHoldingModel,
    CardSuggestionModel,
    GameSetupRequest,
    GameStateResponse,
    JumpRequest,
    PlayCardRequest,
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
# poll for real progress instead of blocking on one long request. Jobs are
# small and this is a single-user local tool, so completed jobs are simply
# left in memory rather than cleaned up.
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


def _merge_weighted(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int, fields: tuple[str, ...]
) -> tuple[list[dict], int]:
    """Combines two batches of per-card percentage/average results into a
    single sample-count-weighted result, e.g. avg_tricks or make_pct for the
    same card across two separate simulation runs. A card missing from one
    batch (e.g. a holding-probability entry that was 100%/0% -- and so
    omitted -- in one batch purely by small-sample chance) contributes 0 for
    that batch's share; rare, and only slightly under-weights that one card
    in that edge case."""
    total = prev_count + new_count
    if total == 0:
        return [], 0
    sums: dict[str, dict[str, float]] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item["card"], {f: 0.0 for f in fields})
            for f in fields:
                entry[f] += item[f] * count
    merged = [{"card": card, **{f: v / total for f, v in vals.items()}} for card, vals in sums.items()]
    return merged, total


def _merge_suit_length_stats(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int
) -> tuple[list[dict], int]:
    """Like _merge_weighted, but for suit-length stats: each item carries a
    nested per-length distribution dict (count -> %) alongside the plain
    expected-value fields, so the distributions need their own
    sample-count-weighted merge (keyed by count) rather than being treated
    as opaque scalars."""
    total = prev_count + new_count
    if total == 0:
        return [], 0
    sums: dict[str, dict] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(
                item["suit"],
                {"west_expected": 0.0, "east_expected": 0.0, "west_distribution": {}, "east_distribution": {}},
            )
            entry["west_expected"] += item["west_expected"] * count
            entry["east_expected"] += item["east_expected"] * count
            for length, pct in item["west_distribution"].items():
                entry["west_distribution"][length] = entry["west_distribution"].get(length, 0.0) + pct * count
            for length, pct in item["east_distribution"].items():
                entry["east_distribution"][length] = entry["east_distribution"].get(length, 0.0) + pct * count

    merged = [
        {
            "suit": suit,
            "west_expected": vals["west_expected"] / total,
            "east_expected": vals["east_expected"] / total,
            "west_distribution": {k: v / total for k, v in vals["west_distribution"].items()},
            "east_distribution": {k: v / total for k, v in vals["east_distribution"].items()},
        }
        for suit, vals in sums.items()
    ]
    return merged, total


def _merge_trick_distributions(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int
) -> dict[str, dict[str, float]]:
    """Merges each card's trick_distribution (tricks -> %) across two
    batches, sample-count-weighted. Returns {card: {tricks: pct}}, meant to
    be stitched back onto the _merge_weighted-computed avg_tricks/make_pct
    for the same cards -- kept separate from _merge_weighted since that
    helper only handles flat scalar fields, not a nested distribution."""
    total = prev_count + new_count
    if total == 0:
        return {}
    sums: dict[str, dict[str, float]] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item["card"], {})
            for tricks, pct in item.get("trick_distribution", {}).items():
                entry[tricks] = entry.get(tricks, 0.0) + pct * count
    return {card: {t: v / total for t, v in dist.items()} for card, dist in sums.items()}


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


def _node_entry(node) -> dict:
    return {"node_id": node.id, "seat": seat_to_str(node.seat), "card": card_to_str(node.card)}


def _build_state_response(game_id: str, game: Game) -> GameStateResponse:
    ts = game.trick_state
    leader = ts.deal.first
    current_trick = [
        {"seat": seat_to_str(leader.next(i)), "card": card_to_str(card)}
        for i, card in enumerate(ts.deal.curtrick)
    ]
    # Pins share the same action tree as plays (see Game.PlayNode) but,
    # like before, never show up in the play/trick history -- only "play"
    # nodes do.
    play_history = [_node_entry(n) for n in game.current_path() if n.kind == "play"]
    future_path = [_node_entry(n) for n in game.future_preview() if n.kind == "play"]
    played_east = {c for s, c in ts.play_history if s is Player.east}
    played_west = {c for s, c in ts.play_history if s is Player.west}
    return GameStateResponse(
        game_id=game_id,
        level=ts.contract.level,
        strain=strain_to_str(ts.contract.denom),
        declarer=seat_to_str(ts.contract.declarer),
        on_lead=seat_to_str(ts.opening_leader),
        tricks_needed=game.tricks_needed,
        north_hand=[card_to_str(c) for c in ts.deal.north],
        south_hand=[card_to_str(c) for c in ts.deal.south],
        east_known=[card_to_str(c) for c in ts.known_east if c not in played_east],
        west_known=[card_to_str(c) for c in ts.known_west if c not in played_west],
        east_remaining=13 - len(played_east),
        west_remaining=13 - len(played_west),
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
        known_east_cards = [str_to_card(c) for c in request.known_east_cards]
        known_west_cards = [str_to_card(c) for c in request.known_west_cards]
    except ValueError as e:
        raise HTTPException(status_code=422, detail={"errors": [{"field": "body", "message": str(e)}]})

    east_constraints = build_seat_constraints(
        request.east_constraints, Player.east, "east_constraints", strain
    )
    west_constraints = build_seat_constraints(
        request.west_constraints, Player.west, "west_constraints", strain
    )

    try:
        contract = Contract(level=request.level, denom=strain)
        game = Game.setup(
            contract=contract,
            north_hand=request.north_hand,
            south_hand=request.south_hand,
            on_lead=on_lead,
            east_constraints=east_constraints,
            west_constraints=west_constraints,
            known_east_cards=known_east_cards,
            known_west_cards=known_west_cards,
            num_samples=request.num_samples or DEFAULT_NUM_SAMPLES,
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
            CardHoldingModel(card=card_to_str(h.card), west_pct=h.west_pct, east_pct=h.east_pct)
            for h in result.holding_probabilities
        ],
        suit_length_stats=[
            SuitLengthStatsModel(
                suit=suit_to_str(s.suit),
                west_expected=s.west_expected,
                east_expected=s.east_expected,
                west_distribution={str(k): v for k, v in s.west_distribution.items()},
                east_distribution={str(k): v for k, v in s.east_distribution.items()},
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
                        {"card": card_to_str(h.card), "west_pct": h.west_pct, "east_pct": h.east_pct}
                        for h in payload.holding_probabilities
                    ]
                    new_suit_stats = [
                        {
                            "suit": suit_to_str(s.suit),
                            "west_expected": s.west_expected,
                            "east_expected": s.east_expected,
                            "west_distribution": {str(k): v for k, v in s.west_distribution.items()},
                            "east_distribution": {str(k): v for k, v in s.east_distribution.items()},
                        }
                        for s in payload.suit_length_stats
                    ]
                    new_count = payload.sample_count

                    prev = _accumulated_by_game.get(game_id) if accumulate else None
                    if prev:
                        suggestions, _ = _merge_weighted(
                            prev["suggestions"], prev["sample_count"], new_suggestions, new_count,
                            ("avg_tricks", "make_pct"),
                        )
                        merged_dist = _merge_trick_distributions(
                            prev["suggestions"], prev["sample_count"], new_suggestions, new_count,
                        )
                        for s in suggestions:
                            s["trick_distribution"] = merged_dist.get(s["card"], {})
                        holdings, _ = _merge_weighted(
                            prev["holding_probabilities"], prev["sample_count"], new_holdings, new_count,
                            ("west_pct", "east_pct"),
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
    """Moves directly to any position in this game's action tree -- e.g.
    clicking a trick chip (past or, if a future preview is available,
    grayed-out future) in the UI. node_id=None goes back to the very start
    of the hand. Unlike play/undo/redo, this never discards anything: any
    branch not on the path to the target stays right where it is, still
    reachable by jumping again."""
    game = _get_game(game_id)
    _cancel_active_job(game_id)
    _clear_accumulator(game_id)
    with _get_game_lock(game_id):
        try:
            game.jump_to_node(request.node_id)
        except DomainError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return _build_state_response(game_id, game)


@router.get("/{game_id}/seats/{seat}/info")
def get_seat_info(game_id: str, seat: str) -> dict:
    """The current structured constraints AND known-but-unplayed cards for a
    defender, so the frontend's mid-hand info editor can pre-populate with
    what's already set/pinned rather than always starting blank -- this is
    also what keeps the setup form's "known cards" field and the mid-hand
    "pin known card(s)" field in sync: both read/write the exact same
    known_east/known_west ledger, so a card pinned mid-hand shows up here
    the next time this panel is opened."""
    game = _get_game(game_id)
    try:
        seat_player = str_to_seat(seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if seat_player not in (Player.east, Player.west):
        raise HTTPException(status_code=422, detail="seat must be E or W")

    with _get_game_lock(game_id):
        constraints = game.east_constraints if seat_player is Player.east else game.west_constraints
        info = seat_constraints_to_dict(constraints)
        ts = game.trick_state
        ledger = ts.known_east if seat_player is Player.east else ts.known_west
        played = {c for s, c in ts.play_history if s is seat_player}
        info["known_cards"] = [card_to_str(c) for c in ledger if c not in played]
        return info


@router.post("/{game_id}/seats/{seat}/info", response_model=GameStateResponse)
def update_seat_info(game_id: str, seat: str, request: SeatInfoUpdateRequest) -> GameStateResponse:
    """Lets the user tighten a defender's constraints or pin newly-inferred
    known cards mid-hand, as they learn more from the cards played."""
    game = _get_game(game_id)
    try:
        seat_player = str_to_seat(seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if seat_player not in (Player.east, Player.west):
        raise HTTPException(status_code=422, detail="seat must be E or W")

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
            for card in known_cards:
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

