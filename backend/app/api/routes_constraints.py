from endplay.types import Deal, Player
from fastapi import APIRouter, HTTPException

from backend.app.domain.constraints import validate_free_text, validate_global_constraint
from backend.app.domain.errors import DealGenerationError, DomainError
from backend.app.domain.sampler import DealSampler
from backend.app.domain.trick_state import hand_string

from .constraint_building import build_seat_constraints
from .schemas import (
    ConstraintValidateRequest,
    ConstraintValidateResponse,
    GenerateExamplesRequest,
    GenerateExamplesResponse,
    GlobalConstraintValidateRequest,
    str_to_card,
    str_to_seat,
    str_to_strain,
)

router = APIRouter(prefix="/api/constraints", tags=["constraints"])

NUM_EXAMPLE_HANDS = 10
EXAMPLES_MAX_ATTEMPTS = 500


@router.post("/validate", response_model=ConstraintValidateResponse)
def validate_constraint(request: ConstraintValidateRequest) -> ConstraintValidateResponse:
    # Every seat is valid here -- validate_free_text itself is fully
    # seat-agnostic. Declaring/Opening Lead/Defense never call this for
    # South (their own real, typed-in hand, never constrained), but
    # Simulation mode's own South box is just as legitimate a target as any
    # other seat, since none of its four seats are fixed/known in advance.
    try:
        seat = str_to_seat(request.seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    trump = None
    if request.strain:
        try:
            trump = str_to_strain(request.strain)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    error = validate_free_text(request.text, seat, trump)
    return ConstraintValidateResponse(valid=error is None, error=error)


@router.post("/validate-global", response_model=ConstraintValidateResponse)
def validate_global(request: GlobalConstraintValidateRequest) -> ConstraintValidateResponse:
    """Like /validate, but for a "global" constraint spanning multiple
    seats at once (e.g. "hcp(north)+hcp(south)==28") -- every term must
    already name its own seat explicitly, since there's no single implicit
    seat a cross-seat expression could default to. See
    constraints.validate_global_constraint."""
    error = validate_global_constraint(request.text)
    return ConstraintValidateResponse(valid=error is None, error=error)


@router.post("/examples", response_model=GenerateExamplesResponse)
def generate_examples(request: GenerateExamplesRequest) -> GenerateExamplesResponse:
    """Previews up to NUM_EXAMPLE_HANDS random hands satisfying the given
    seat's constraints -- no game/predeal involved, just a fully random deal
    (all 4 hands) filtered by that seat's fragments, so the user can sanity
    -check a constraint before starting a real hand with it. Never falls
    back to ignoring the constraints on failure (unlike in-game sampling) --
    that would misleadingly show hands that don't actually satisfy what was
    typed, so an outright "not found" warning is used instead."""
    # Every seat is valid here -- see validate_constraint's own comment
    # above for why South is no longer excluded (Simulation mode has no
    # fixed/known seat at all, unlike the other three modes).
    try:
        seat = str_to_seat(request.seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    trump = None
    if request.strain:
        try:
            trump = str_to_strain(request.strain)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    try:
        constraints = build_seat_constraints(request.constraints, seat, "constraints", trump)
        fragments = constraints.compile(seat, trump)
    except DomainError as e:
        # Was previously uncaught here -- confirmed directly this let an
        # invalid free-text constraint (one that parses but fails once
        # actually evaluated, e.g. a typo'd function name) reach the
        # client as a bare 500 instead of a normal validation error, even
        # though the exact same ConstraintError is already handled this
        # way everywhere else compile() gets called (e.g. game setup).
        raise HTTPException(status_code=422, detail={"errors": [{"field": "constraints.free_text", "message": str(e)}]})

    try:
        known_cards = {str_to_card(c) for c in request.known_cards}
        fixed_cards: dict[Player, set] = {}
        for seat_str, cards in request.fixed_cards.items():
            fixed_seat = str_to_seat(seat_str)
            if fixed_seat is seat:
                raise HTTPException(
                    status_code=422, detail="fixed_cards can't include the seat being previewed"
                )
            fixed_cards[fixed_seat] = {str_to_card(c) for c in cards}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    all_fixed = set().union(*fixed_cards.values()) if fixed_cards else set()
    overlap = known_cards & all_fixed
    if overlap:
        raise HTTPException(
            status_code=422,
            detail=f"{', '.join(str(c) for c in overlap)} already assigned to another seat",
        )
    seen: set = set()
    for cards in fixed_cards.values():
        dup = seen & cards
        if dup:
            raise HTTPException(
                status_code=422,
                detail=f"{', '.join(str(c) for c in dup)} assigned to more than one seat",
            )
        seen |= cards

    predeal = Deal()
    if known_cards:
        setattr(predeal, seat.name, hand_string(known_cards))
    for fixed_seat, cards in fixed_cards.items():
        if cards:
            setattr(predeal, fixed_seat.name, hand_string(cards))

    try:
        result = DealSampler().sample_without_fallback(
            predeal, fragments, num_samples=NUM_EXAMPLE_HANDS, max_attempts=EXAMPLES_MAX_ATTEMPTS
        )
    except DealGenerationError:
        return GenerateExamplesResponse(
            hands=[],
            warning=f"no deals satisfying these constraints were found in {EXAMPLES_MAX_ATTEMPTS} attempts",
        )

    hands = [str(getattr(deal, seat.name)) for deal in result.deals]
    return GenerateExamplesResponse(hands=hands, warning=result.warning)
