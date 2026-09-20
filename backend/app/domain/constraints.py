"""Bidding-derived constraints on the East/West hands.

Structured constraints (suit length, HCP, HCP-within-a-suit) are compiled
into endplay's dealer constraint syntax. A free-text box is also supported
per defender seat; since endplay's grammar requires bare suit terms and
`hcp()` calls to be scoped to a seat (`hearts(west)`, `hcp(west,hearts)`)
but the seat is implicit for a per-defender box, `_substitute_seat` rewrites
seat-less forms (`hearts`, `hcp(hearts)`) into their seat-qualified
equivalents before handing the text to endplay's parser. Already-qualified
expressions (`hearts(west)`, `hcp(east,hearts)`) are left untouched.
"""
import re
from dataclasses import dataclass, field
from typing import Optional

from endplay.types import Denom, Player
from endplay.dealer.constraint import ConstraintInterpreter

from .errors import ConstraintError

_SUIT_NAMES = {
    Denom.spades: "spades",
    Denom.hearts: "hearts",
    Denom.diamonds: "diamonds",
    Denom.clubs: "clubs",
}
_SEAT_NAMES = {
    Player.north: "north",
    Player.east: "east",
    Player.south: "south",
    Player.west: "west",
}
_SUITS = frozenset(_SUIT_NAMES.values())
_SEATS = frozenset(_SEAT_NAMES.values())

_HCP_CALL_RE = re.compile(r"hcp\(([^)]*)\)", re.IGNORECASE)
_SUIT_TOKEN_RE = re.compile(r"\b(" + "|".join(_SUITS) + r")\b(?!\s*\()", re.IGNORECASE)


def _rewrite_hcp_call(match: "re.Match[str]", seat_name: str) -> str:
    args = [a.strip() for a in match.group(1).split(",") if a.strip()]
    if any(a.lower() in _SEATS for a in args):
        return match.group(0)  # already seat-qualified
    if not args:
        return f"hcp({seat_name})"
    if len(args) == 1 and args[0].lower() in _SUITS:
        return f"hcp({seat_name},{args[0]})"
    return match.group(0)  # unrecognized shape; let the parser raise on it


def substitute_seat(text: str, seat: Player) -> str:
    """Rewrites seat-less hcp()/suit-length terms in free text to be
    scoped to `seat`, leaving already seat-qualified terms untouched."""
    seat_name = _SEAT_NAMES[seat]
    placeholders: list[str] = []

    def stash_hcp(m: "re.Match[str]") -> str:
        placeholders.append(_rewrite_hcp_call(m, seat_name))
        return f"\0{len(placeholders) - 1}\0"

    masked = _HCP_CALL_RE.sub(stash_hcp, text)
    masked = _SUIT_TOKEN_RE.sub(lambda m: f"{m.group(1)}({seat_name})", masked)
    return re.sub(r"\0(\d+)\0", lambda m: placeholders[int(m.group(1))], masked)


def validate_free_text(text: str, seat: Player) -> Optional[str]:
    """Returns None if `text` parses (after seat substitution), else an
    error message suitable for display to the user."""
    if not text.strip():
        return None
    try:
        ConstraintInterpreter().parse(substitute_seat(text, seat))
    except Exception as e:  # pyparsing raises plain ParseException/ValueError
        return str(e)
    return None


@dataclass(frozen=True)
class SuitLengthRange:
    min: int = 0
    max: int = 13

    def __post_init__(self) -> None:
        if not (0 <= self.min <= 13 and 0 <= self.max <= 13 and self.min <= self.max):
            raise ConstraintError(f"invalid suit length range {self.min}-{self.max}")


@dataclass(frozen=True)
class HcpRange:
    min: int = 0
    max: int = 37

    def __post_init__(self) -> None:
        if not (0 <= self.min <= 37 and 0 <= self.max <= 37 and self.min <= self.max):
            raise ConstraintError(f"invalid HCP range {self.min}-{self.max}")


@dataclass(frozen=True)
class HcpInSuitRange:
    suit: Denom
    min: int = 0
    max: int = 10  # A+K+Q+J = the most HCP a single suit can hold

    def __post_init__(self) -> None:
        if not (0 <= self.min <= 10 and 0 <= self.max <= 10 and self.min <= self.max):
            raise ConstraintError(f"invalid HCP-in-suit range {self.min}-{self.max}")


@dataclass
class SeatConstraints:
    suit_lengths: dict[Denom, SuitLengthRange] = field(default_factory=dict)
    hcp: HcpRange = field(default_factory=HcpRange)
    hcp_in_suit: list[HcpInSuitRange] = field(default_factory=list)
    free_text: str = ""

    def compile(self, seat: Player) -> list[str]:
        """Returns dealer-syntax fragments; the caller ANDs them together
        (via generate_deals' variadic *constraints, confirmed AND-combined
        in the Phase 0 spike)."""
        seat_name = _SEAT_NAMES[seat]
        fragments: list[str] = []

        for suit, rng in self.suit_lengths.items():
            suit_name = _SUIT_NAMES[suit]
            if rng.min == rng.max:
                fragments.append(f"{suit_name}({seat_name}) == {rng.min}")
                continue
            if rng.min > 0:
                fragments.append(f"{suit_name}({seat_name}) >= {rng.min}")
            if rng.max < 13:
                fragments.append(f"{suit_name}({seat_name}) <= {rng.max}")

        if self.hcp.min == self.hcp.max:
            fragments.append(f"hcp({seat_name}) == {self.hcp.min}")
        else:
            if self.hcp.min > 0:
                fragments.append(f"hcp({seat_name}) >= {self.hcp.min}")
            if self.hcp.max < 37:
                fragments.append(f"hcp({seat_name}) <= {self.hcp.max}")

        for rng in self.hcp_in_suit:
            suit_name = _SUIT_NAMES[rng.suit]
            if rng.min == rng.max:
                fragments.append(f"hcp({seat_name},{suit_name}) == {rng.min}")
                continue
            if rng.min > 0:
                fragments.append(f"hcp({seat_name},{suit_name}) >= {rng.min}")
            if rng.max < 10:
                fragments.append(f"hcp({seat_name},{suit_name}) <= {rng.max}")

        if self.free_text.strip():
            error = validate_free_text(self.free_text, seat)
            if error is not None:
                raise ConstraintError(f"invalid constraint for {seat_name}: {error}")
            fragments.append(substitute_seat(self.free_text, seat))

        return fragments
