"""Wire-format helpers and pydantic request/response models for the API.

Cards/seats/strains are represented on the wire as short ASCII strings
(e.g. "SA" for the ace of spades, "W" for West, "NT" for notrump) rather
than endplay's own unicode repr, so the API contract doesn't depend on the
internal library's string formatting.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field
from endplay.types import Card, Denom, Player, Rank

_SUIT_TO_DENOM = {"S": Denom.spades, "H": Denom.hearts, "D": Denom.diamonds, "C": Denom.clubs}
_DENOM_TO_SUIT = {v: k for k, v in _SUIT_TO_DENOM.items()}
_STRAIN_TO_DENOM = {**_SUIT_TO_DENOM, "NT": Denom.nt}
_DENOM_TO_STRAIN = {v: k for k, v in _STRAIN_TO_DENOM.items()}

_RANK_TO_CHAR = {
    Rank.R2: "2", Rank.R3: "3", Rank.R4: "4", Rank.R5: "5", Rank.R6: "6",
    Rank.R7: "7", Rank.R8: "8", Rank.R9: "9", Rank.RT: "T", Rank.RJ: "J",
    Rank.RQ: "Q", Rank.RK: "K", Rank.RA: "A",
}
_CHAR_TO_RANK = {v: k for k, v in _RANK_TO_CHAR.items()}

_SEAT_TO_CHAR = {Player.north: "N", Player.east: "E", Player.south: "S", Player.west: "W"}
_CHAR_TO_SEAT = {v: k for k, v in _SEAT_TO_CHAR.items()}


def card_to_str(card: Card) -> str:
    return f"{_DENOM_TO_SUIT[card.suit]}{_RANK_TO_CHAR[card.rank]}"


def str_to_card(s: str) -> Card:
    if len(s) != 2 or s[0] not in _SUIT_TO_DENOM or s[1] not in _CHAR_TO_RANK:
        raise ValueError(f"invalid card {s!r}; expected suit+rank like 'SA' or 'HT'")
    return Card(rank=_CHAR_TO_RANK[s[1]], suit=_SUIT_TO_DENOM[s[0]])


def seat_to_str(seat: Player) -> str:
    return _SEAT_TO_CHAR[seat]


def str_to_seat(s: str) -> Player:
    if s not in _CHAR_TO_SEAT:
        raise ValueError(f"invalid seat {s!r}; expected one of N/E/S/W")
    return _CHAR_TO_SEAT[s]


def strain_to_str(denom: Denom) -> str:
    return _DENOM_TO_STRAIN[denom]


def str_to_strain(s: str) -> Denom:
    if s not in _STRAIN_TO_DENOM:
        raise ValueError(f"invalid strain {s!r}; expected one of S/H/D/C/NT")
    return _STRAIN_TO_DENOM[s]


def str_to_suit(s: str) -> Denom:
    if s not in _SUIT_TO_DENOM:
        raise ValueError(f"invalid suit {s!r}; expected one of S/H/D/C")
    return _SUIT_TO_DENOM[s]


# --- Request models ---


class SuitLengthRangeModel(BaseModel):
    min: int = Field(0, ge=0, le=13)
    max: int = Field(13, ge=0, le=13)


class HcpRangeModel(BaseModel):
    min: int = Field(0, ge=0, le=37)
    max: int = Field(37, ge=0, le=37)


class HcpInSuitRangeModel(BaseModel):
    suit: str
    min: int = Field(0, ge=0, le=10)
    max: int = Field(10, ge=0, le=10)


class SeatConstraintsModel(BaseModel):
    suit_lengths: dict[str, SuitLengthRangeModel] = Field(default_factory=dict)
    hcp: HcpRangeModel = Field(default_factory=HcpRangeModel)
    hcp_in_suit: list[HcpInSuitRangeModel] = Field(default_factory=list)
    free_text: str = ""


class GameSetupRequest(BaseModel):
    north_hand: str
    south_hand: str
    level: int = Field(ge=1, le=7)
    strain: str
    on_lead: str = "W"
    east_constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    west_constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    known_east_cards: list[str] = Field(default_factory=list)
    known_west_cards: list[str] = Field(default_factory=list)
    num_samples: int = Field(500, ge=1, le=5000)


class PlayCardRequest(BaseModel):
    seat: str
    card: str


class UndoRedoRequest(BaseModel):
    scope: str = "card"  # "card" or "trick"


class SeatInfoUpdateRequest(BaseModel):
    constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    known_cards: list[str] = Field(default_factory=list)  # additional cards to pin


class ConstraintValidateRequest(BaseModel):
    seat: str
    text: str


# --- Response models ---


class ConstraintValidateResponse(BaseModel):
    valid: bool
    error: Optional[str] = None


class GameStateResponse(BaseModel):
    game_id: str
    level: int
    strain: str
    declarer: str
    on_lead: str
    north_hand: list[str]
    south_hand: list[str]
    east_known: list[str]
    west_known: list[str]
    east_remaining: int
    west_remaining: int
    curplayer: str
    current_trick: list[dict]
    ns_tricks_won: int
    ew_tricks_won: int
    play_history: list[dict]
    is_complete: bool
    current_turn_options: list[str]


class CardSuggestionModel(BaseModel):
    card: str
    avg_tricks: float
    make_pct: float


class SuggestionsResponse(BaseModel):
    suggestions: list[CardSuggestionModel]
    warning: Optional[str] = None
