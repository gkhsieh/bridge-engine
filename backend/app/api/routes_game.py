import json
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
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


@router.get("/{game_id}/suggestions/stream")
def stream_suggestions(game_id: str) -> StreamingResponse:
    """Newline-delimited JSON: {"type":"progress",...} lines while the
    simulation runs, then one {"type":"done",...} or {"type":"error",...}
    line. Lets the UI show real simulation progress instead of a blind wait."""
    game = _get_game(game_id)

    def generate():
        try:
            for kind, payload in game.iter_suggestions():
                if kind == "progress":
                    completed, total = payload  # payload is (completed, total)
                    yield json.dumps({"type": "progress", "completed": completed, "total": total}) + "\n"
                else:
                    yield json.dumps(
                        {
                            "type": "done",
                            "suggestions": [
                                {"card": card_to_str(s.card), "avg_tricks": s.avg_tricks, "make_pct": s.make_pct}
                                for s in payload.suggestions
                            ],
                            "warning": payload.warning,
                        }
                    ) + "\n"
        except DomainError as e:
            yield json.dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")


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
