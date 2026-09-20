import threading
import uuid

from fastapi import APIRouter, HTTPException
from endplay.types import Player

from backend.app.config import DEFAULT_NUM_SAMPLES
from backend.app.domain.constraints import (
    HcpInSuitRange,
    HcpRange,
    SeatConstraints,
    SuitLengthRange,
)
from backend.app.domain.contract import Contract
from backend.app.domain.errors import DomainError
from backend.app.domain.game import Game

from .schemas import (
    CardSuggestionModel,
    GameSetupRequest,
    GameStateResponse,
    PlayCardRequest,
    SeatConstraintsModel,
    SeatInfoUpdateRequest,
    SuggestionsResponse,
    UndoRedoRequest,
    card_to_str,
    seat_to_str,
    str_to_card,
    str_to_seat,
    str_to_strain,
    str_to_suit,
    strain_to_str,
)

router = APIRouter(prefix="/api/game", tags=["game"])

# Single-process, localhost-only tool: an in-memory store is sufficient.
# game_id is still a real identifier (not a fixed constant) so multi-session
# support is an additive change later, not a rewrite.
_games: dict[str, Game] = {}

# Suggestion computation runs in a background thread so the frontend can
# poll for real progress instead of blocking on one long request. Jobs are
# small and this is a single-user local tool, so completed jobs are simply
# left in memory rather than cleaned up.
_suggestion_jobs: dict[str, dict] = {}
_suggestion_jobs_lock = threading.Lock()


def _get_game(game_id: str) -> Game:
    game = _games.get(game_id)
    if game is None:
        raise HTTPException(status_code=404, detail=f"no such game: {game_id}")
    return game


def _build_seat_constraints(
    model: SeatConstraintsModel, seat: Player, field_prefix: str
) -> SeatConstraints:
    errors: list[dict] = []
    suit_lengths: dict = {}
    for suit_str, rng in model.suit_lengths.items():
        try:
            suit = str_to_suit(suit_str)
            suit_lengths[suit] = SuitLengthRange(min=rng.min, max=rng.max)
        except (DomainError, ValueError) as e:
            errors.append({"field": f"{field_prefix}.suit_lengths.{suit_str}", "message": str(e)})

    hcp_in_suit = []
    for i, rng in enumerate(model.hcp_in_suit):
        try:
            suit = str_to_suit(rng.suit)
            hcp_in_suit.append(HcpInSuitRange(suit=suit, min=rng.min, max=rng.max))
        except (DomainError, ValueError) as e:
            errors.append({"field": f"{field_prefix}.hcp_in_suit[{i}]", "message": str(e)})

    try:
        hcp = HcpRange(min=model.hcp.min, max=model.hcp.max)
    except DomainError as e:
        errors.append({"field": f"{field_prefix}.hcp", "message": str(e)})
        hcp = HcpRange()

    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    constraints = SeatConstraints(
        suit_lengths=suit_lengths, hcp=hcp, hcp_in_suit=hcp_in_suit, free_text=model.free_text
    )
    try:
        constraints.compile(seat)  # validated eagerly so setup fails fast, not on first suggestion
    except DomainError as e:
        raise HTTPException(
            status_code=422, detail={"errors": [{"field": f"{field_prefix}.free_text", "message": str(e)}]}
        )
    return constraints


def _build_state_response(game_id: str, game: Game) -> GameStateResponse:
    ts = game.trick_state
    leader = ts.deal.first
    current_trick = [
        {"seat": seat_to_str(leader.next(i)), "card": card_to_str(card)}
        for i, card in enumerate(ts.deal.curtrick)
    ]
    play_history = [
        {"seat": seat_to_str(seat), "card": card_to_str(card)} for seat, card in ts.play_history
    ]
    played_east = {c for s, c in ts.play_history if s is Player.east}
    played_west = {c for s, c in ts.play_history if s is Player.west}
    return GameStateResponse(
        game_id=game_id,
        level=ts.contract.level,
        strain=strain_to_str(ts.contract.denom),
        declarer=seat_to_str(ts.contract.declarer),
        on_lead=seat_to_str(ts.opening_leader),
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
        is_complete=game.is_complete,
        current_turn_options=[card_to_str(c) for c in game.legal_options()],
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

    east_constraints = _build_seat_constraints(request.east_constraints, Player.east, "east_constraints")
    west_constraints = _build_seat_constraints(request.west_constraints, Player.west, "west_constraints")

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
    return _build_state_response(game_id, game)


@router.post("/{game_id}/play", response_model=GameStateResponse)
def play_card(game_id: str, request: PlayCardRequest) -> GameStateResponse:
    game = _get_game(game_id)
    try:
        seat = str_to_seat(request.seat)
        card = str_to_card(request.card)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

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
            CardSuggestionModel(card=card_to_str(s.card), avg_tricks=s.avg_tricks, make_pct=s.make_pct)
            for s in result.suggestions
        ],
        warning=result.warning,
    )


def _run_suggestions_job(job_id: str, game: Game) -> None:
    # game.iter_suggestions() samples deals (which can take a while under
    # tight constraints) before it ever yields a progress tuple, so the job
    # starts in "sampling" -- a distinct status from "running" -- purely so
    # the UI can show that the search itself is what's taking time, rather
    # than looking indistinguishable from zero simulation progress.
    try:
        for kind, payload in game.iter_suggestions():
            with _suggestion_jobs_lock:
                job = _suggestion_jobs[job_id]
                if kind == "progress":
                    completed, total = payload
                    job["status"] = "running"
                    job["completed"] = completed
                    job["total"] = total
                else:
                    job["status"] = "done"
                    job["suggestions"] = [
                        {"card": card_to_str(s.card), "avg_tricks": s.avg_tricks, "make_pct": s.make_pct}
                        for s in payload.suggestions
                    ]
                    job["warning"] = payload.warning
    except DomainError as e:
        with _suggestion_jobs_lock:
            _suggestion_jobs[job_id]["status"] = "error"
            _suggestion_jobs[job_id]["message"] = str(e)


@router.post("/{game_id}/suggestions/start")
def start_suggestions(game_id: str) -> dict:
    """Kicks off the simulation in a background thread and returns a job id
    to poll for progress via GET .../suggestions/poll/{job_id}, instead of
    blocking one request for the whole computation."""
    game = _get_game(game_id)
    if game.curplayer not in (Player.north, Player.south):
        raise HTTPException(status_code=409, detail="suggestions are only available on North/South's turn")

    job_id = uuid.uuid4().hex
    with _suggestion_jobs_lock:
        _suggestion_jobs[job_id] = {"status": "sampling", "completed": 0, "total": game.num_samples}
    threading.Thread(target=_run_suggestions_job, args=(job_id, game), daemon=True).start()
    return {"job_id": job_id}


@router.get("/{game_id}/suggestions/poll/{job_id}")
def poll_suggestions(game_id: str, job_id: str) -> dict:
    _get_game(game_id)  # 404s if the game itself doesn't exist
    with _suggestion_jobs_lock:
        job = _suggestion_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"no such job: {job_id}")
        return dict(job)


@router.post("/{game_id}/undo", response_model=GameStateResponse)
def undo(game_id: str, request: UndoRedoRequest) -> GameStateResponse:
    game = _get_game(game_id)
    if request.scope not in ("card", "trick"):
        raise HTTPException(status_code=422, detail="scope must be 'card' or 'trick'")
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
    try:
        if request.scope == "card":
            game.redo_card()
        else:
            game.redo_trick()
    except DomainError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _build_state_response(game_id, game)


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

    constraints = _build_seat_constraints(request.constraints, seat_player, f"{seat.lower()}_constraints")
    game.update_constraints(seat_player, constraints)

    try:
        known_cards = [str_to_card(c) for c in request.known_cards]
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        for card in known_cards:
            game.add_known_card(seat_player, card)
    except DomainError as e:
        raise HTTPException(status_code=409, detail=str(e))

    return _build_state_response(game_id, game)
