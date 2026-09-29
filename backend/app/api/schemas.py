"""Wire-format helpers and pydantic request/response models for the API.

Cards/seats/strains are represented on the wire as short ASCII strings
(e.g. "SA" for the ace of spades, "W" for West, "NT" for notrump) rather
than endplay's own unicode repr, so the API contract doesn't depend on the
internal library's string formatting.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field
from endplay.types import Card, Denom, Penalty, Player, Rank, Vul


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


def suit_to_str(denom: Denom) -> str:
    return _DENOM_TO_SUIT[denom]


_PENALTY_TO_STR = {Penalty.passed: "", Penalty.doubled: "x", Penalty.redoubled: "xx"}
_STR_TO_PENALTY = {v: k for k, v in _PENALTY_TO_STR.items()}


def penalty_to_str(penalty: Penalty) -> str:
    return _PENALTY_TO_STR[penalty]


def str_to_penalty(s: str) -> Penalty:
    if s not in _STR_TO_PENALTY:
        raise ValueError(f"invalid doubled-state {s!r}; expected one of ''/'x'/'xx'")
    return _STR_TO_PENALTY[s]


_VUL_TO_STR = {Vul.none: "none", Vul.ns: "ns", Vul.ew: "ew", Vul.both: "both"}
_STR_TO_VUL = {v: k for k, v in _VUL_TO_STR.items()}


def vul_to_str(vul: Vul) -> str:
    return _VUL_TO_STR[vul]


def str_to_vul(s: str) -> Vul:
    if s not in _STR_TO_VUL:
        raise ValueError(f"invalid vulnerability {s!r}; expected one of 'none'/'ns'/'ew'/'both'")
    return _STR_TO_VUL[s]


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
    # Raw dealer shape patterns, e.g. "4432", "any 4432", "any 1xxx"; OR'd
    # together. See constraints.SeatConstraints.shapes.
    shapes: list[str] = Field(default_factory=list)
    # Same pattern syntax, subtracted from the match set instead of OR'd in.
    exclude_shapes: list[str] = Field(default_factory=list)
    free_text: str = ""


class GameSetupRequest(BaseModel):
    # "S" for declaring mode (South declares, North is dummy); "E"/"W" for
    # defense mode (South defends, the other of E/W is dummy). Drives which
    # two seats are "known" (South + declarer.partner) and which two are
    # "unknown" (the rest) -- see game.Game.setup.
    declarer: str = "S"
    # Exactly the two known seats' starting hands, keyed by seat char.
    hands: dict[str, str] = Field(default_factory=dict)
    level: int = Field(ge=1, le=7)
    strain: str
    on_lead: str = "W"
    # Keyed by seat char, for whichever two seats are unknown this game.
    constraints: dict[str, SeatConstraintsModel] = Field(default_factory=dict)
    known_cards: dict[str, list[str]] = Field(default_factory=dict)
    num_samples: int = Field(500, ge=1, le=5000)
    # A single raw dealer-syntax fragment spanning multiple seats at once,
    # e.g. "hcp(north)+hcp(south)==28" -- see constraints.
    # validate_global_constraint for why every term must already name its
    # own seat explicitly (there's no single implicit seat here).
    global_constraints: str = ""


class OpeningLeadAnalyzeRequest(BaseModel):
    south_hand: str
    level: int = Field(ge=1, le=7)
    strain: str
    declarer: str  # "E" or "W" -- only "E" (South on lead) is currently supported
    north_constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    east_constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    west_constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    # Cards already known/pinned to that seat (e.g. an inference from the
    # auction), fixed into the predeal alongside the constraints -- same
    # concept as declaring mode's known_east_cards/known_west_cards.
    north_known_cards: list[str] = Field(default_factory=list)
    east_known_cards: list[str] = Field(default_factory=list)
    west_known_cards: list[str] = Field(default_factory=list)
    num_samples: int = Field(1000, ge=1, le=5000)
    global_constraints: str = ""


class OpeningLeadSimulateMoreRequest(BaseModel):
    # Same reasoning as StartSuggestionsRequest.max_attempts: raises the
    # deal-search budget above the sampler's default for a retry after an
    # earlier attempt only found some of the requested samples.
    max_attempts: Optional[int] = Field(None, ge=1_000, le=5_000_000)


class PlayCardRequest(BaseModel):
    seat: str
    card: str


class UndoRedoRequest(BaseModel):
    scope: str = "card"  # "card" or "trick"


class JumpRequest(BaseModel):
    trick_index: int = Field(0, ge=0)  # 0 jumps back to the very start of the hand


class SeatInfoUpdateRequest(BaseModel):
    constraints: SeatConstraintsModel = Field(default_factory=SeatConstraintsModel)
    known_cards: list[str] = Field(default_factory=list)  # additional cards to pin


class TricksNeededRequest(BaseModel):
    tricks_needed: Optional[int] = Field(None, ge=0, le=13)  # None resets to level+6


class StartSuggestionsRequest(BaseModel):
    # None uses the sampler's normal default; set higher for a "simulate
    # more" retry after a previous attempt under tight constraints only
    # found some of the requested samples.
    max_attempts: Optional[int] = Field(None, ge=1_000, le=5_000_000)
    # True merges this batch's results into the previous batch for the same
    # position (weighted by sample count) instead of replacing them --
    # "simulate more" to get a bigger, more accurate combined sample.
    accumulate: bool = False


class ConstraintValidateRequest(BaseModel):
    seat: str
    text: str
    # Optional: the contract strain currently selected in the setup form, so
    # a `keycards` macro in the text can be resolved against the real trump
    # suit rather than defaulting to "no trump" (aces only) during live
    # validation. S/H/D/C/NT, same as GameSetupRequest.strain.
    strain: Optional[str] = None


class GenerateExamplesRequest(BaseModel):
    seat: str
    constraints: SeatConstraintsModel
    # Optional, same reasoning as ConstraintValidateRequest.strain.
    strain: Optional[str] = None
    # Cards already pinned to this seat (the setup form's "known cards"
    # field) -- fixed into the preview's predeal, same as a real game does.
    known_cards: list[str] = Field(default_factory=list)
    # Cards already fixed to OTHER seats -- North/South's real hands in
    # declaring mode, or another unknown seat's own known-but-unpinned
    # cards in opening-lead mode -- so a generated example can never show
    # this seat holding a card someone else already has. Keyed by seat char
    # (any of N/E/S/W other than `seat` itself); a seat with nothing fixed
    # can simply be omitted.
    fixed_cards: dict[str, list[str]] = Field(default_factory=dict)


class SimulationMoreRequest(BaseModel):
    """"Simulate more": batch size/attempt budget for the extra deals;
    omitted fields reuse the original Generate's values."""

    num_samples: Optional[int] = Field(None, ge=1, le=5000)
    max_attempts: Optional[int] = Field(None, ge=1_000, le=100_000_000)


class SimulationSetupRequest(BaseModel):
    """All four seats are settable here, unlike every other mode's
    fixed-seat setup -- this mode isn't anchored to any one hand."""

    known_cards: dict[str, list[str]] = Field(default_factory=dict)
    constraints: dict[str, SeatConstraintsModel] = Field(default_factory=dict)
    # Keyed by seat char; each entry is a list of raw expression lines
    # (e.g. "spades", "spades>=5") evaluated post-generation for that
    # seat, never as a sampling filter -- see domain/simulation.py.
    events: dict[str, list[str]] = Field(default_factory=dict)
    num_samples: int = Field(500, ge=1, le=5000)
    max_attempts: int = Field(10_000_000, ge=1_000, le=100_000_000)
    # A single raw dealer-syntax fragment spanning multiple seats at once,
    # e.g. "hcp(north)+hcp(south)==28" -- see constraints.
    # validate_global_constraint.
    global_constraints: str = ""
    # Like `events`, but for expressions spanning multiple seats at once
    # (e.g. "hcp(north)+hcp(south)"), evaluated post-generation the same way.
    global_events: list[str] = Field(default_factory=list)


class ContractSpecModel(BaseModel):
    # 0 means a passout (PASS) -- strain/declarer are meaningless for it
    # and the frontend disables/blanks them, so both are optional here.
    level: int = Field(ge=0, le=7)
    strain: Optional[str] = None
    doubled: str = ""  # ""/"x"/"xx"
    declarer: Optional[str] = None


class ContractAnalysisRequest(BaseModel):
    contracts: list[ContractSpecModel] = Field(..., min_length=1, max_length=6)
    vulnerability: str = "none"  # "none"/"ns"/"ew"/"both"


class GenerateExamplesResponse(BaseModel):
    hands: list[str] = Field(default_factory=list)  # PBN shorthand, e.g. "AKQJ.T987.654.32"
    warning: Optional[str] = None


# --- Response models ---


class ConstraintValidateResponse(BaseModel):
    valid: bool
    error: Optional[str] = None


class GlobalConstraintValidateRequest(BaseModel):
    text: str


class GameStateResponse(BaseModel):
    game_id: str
    level: int
    strain: str
    declarer: str
    dummy: str  # declarer's partner -- the other known (fully-visible) seat besides South
    on_lead: str
    tricks_needed: int
    # Exactly the two known seats' current (remaining) hands, keyed by seat char.
    known_hands: dict[str, list[str]] = Field(default_factory=dict)
    # The two unknown seats' pinned-but-not-yet-played cards, keyed by seat char.
    unknown_known_cards: dict[str, list[str]] = Field(default_factory=dict)
    unknown_remaining: dict[str, int] = Field(default_factory=dict)
    curplayer: str
    current_trick: list[dict]
    ns_tricks_won: int
    ew_tricks_won: int
    play_history: list[dict]  # each {"seat", "card"}, in play order
    # Preview of the continuation still available on a plain redo (this
    # tab's own recorded future from here forward), shown grayed out ahead
    # of the current position; same shape as play_history. Empty once
    # you've diverged past wherever you last explored.
    future_path: list[dict] = Field(default_factory=list)
    is_complete: bool
    current_turn_options: list[str]
    can_undo: bool
    can_redo: bool


class CardSuggestionModel(BaseModel):
    card: str
    avg_tricks: float
    make_pct: float
    # Tricks (0-13) -> % of samples, keyed as a string since JSON object
    # keys always are; the frontend parses them back to int for sorting.
    trick_distribution: dict[str, float] = Field(default_factory=dict)


class CardHoldingModel(BaseModel):
    card: str
    pct_by_seat: dict[str, float] = Field(default_factory=dict)


class SuitLengthStatsModel(BaseModel):
    suit: str
    expected_by_seat: dict[str, float] = Field(default_factory=dict)
    # Card count (0-13) -> % of samples with exactly that many, per seat;
    # keyed as strings since JSON object keys always are, the frontend
    # parses them back to int for sorting/lookup.
    distribution_by_seat: dict[str, dict[str, float]] = Field(default_factory=dict)


class SuggestionsResponse(BaseModel):
    suggestions: list[CardSuggestionModel]
    warning: Optional[str] = None
    holding_probabilities: list[CardHoldingModel] = Field(default_factory=list)
    suit_length_stats: list[SuitLengthStatsModel] = Field(default_factory=list)
    sample_count: int = 0
