"""Shared validation/construction of a SeatConstraints domain object from
the wire-format SeatConstraintsModel, used by both routes_game.py (setup,
mid-hand edit) and routes_constraints.py (the "generate examples" preview)."""
from endplay.types import Denom, Player
from fastapi import HTTPException

from backend.app.domain.constraints import (
    HcpInSuitRange,
    HcpRange,
    SeatConstraints,
    SuitLengthRange,
    validate_shape_pattern,
)
from backend.app.domain.errors import DomainError

from .schemas import SeatConstraintsModel, str_to_suit, suit_to_str


def build_seat_constraints(
    model: SeatConstraintsModel, seat: Player, field_prefix: str, trump: Denom | None = None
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

    def _validated_patterns(patterns: list[str], field_name: str) -> list[str]:
        result = []
        for i, pattern in enumerate(patterns):
            pattern = pattern.strip()
            if not pattern:
                continue
            error = validate_shape_pattern(pattern)
            if error is not None:
                errors.append({"field": f"{field_prefix}.{field_name}[{i}]", "message": error})
            else:
                result.append(pattern)
        return result

    shapes = _validated_patterns(model.shapes, "shapes")
    exclude_shapes = _validated_patterns(model.exclude_shapes, "exclude_shapes")

    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})

    constraints = SeatConstraints(
        suit_lengths=suit_lengths,
        hcp=hcp,
        hcp_in_suit=hcp_in_suit,
        shapes=shapes,
        exclude_shapes=exclude_shapes,
        balanced=model.balanced,
        unbalanced=model.unbalanced,
        free_text=model.free_text,
    )
    try:
        constraints.compile(seat, trump)  # validated eagerly so setup fails fast, not on first suggestion
    except DomainError as e:
        raise HTTPException(
            status_code=422, detail={"errors": [{"field": f"{field_prefix}.free_text", "message": str(e)}]}
        )
    return constraints


def seat_constraints_to_dict(constraints: SeatConstraints) -> dict:
    return {
        "suit_lengths": {
            suit_to_str(suit): {"min": rng.min, "max": rng.max}
            for suit, rng in constraints.suit_lengths.items()
        },
        "hcp": {"min": constraints.hcp.min, "max": constraints.hcp.max},
        "hcp_in_suit": [
            {"suit": suit_to_str(rng.suit), "min": rng.min, "max": rng.max}
            for rng in constraints.hcp_in_suit
        ],
        "shapes": list(constraints.shapes),
        "exclude_shapes": list(constraints.exclude_shapes),
        "balanced": constraints.balanced,
        "unbalanced": constraints.unbalanced,
        "free_text": constraints.free_text,
    }
