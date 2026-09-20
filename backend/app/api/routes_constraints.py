from fastapi import APIRouter, HTTPException

from backend.app.domain.constraints import validate_free_text

from .schemas import ConstraintValidateRequest, ConstraintValidateResponse, str_to_seat

router = APIRouter(prefix="/api/constraints", tags=["constraints"])


@router.post("/validate", response_model=ConstraintValidateResponse)
def validate_constraint(request: ConstraintValidateRequest) -> ConstraintValidateResponse:
    try:
        seat = str_to_seat(request.seat)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if seat.name not in ("east", "west"):
        raise HTTPException(status_code=422, detail="constraints can only be validated for East/West")

    error = validate_free_text(request.text, seat)
    return ConstraintValidateResponse(valid=error is None, error=error)
