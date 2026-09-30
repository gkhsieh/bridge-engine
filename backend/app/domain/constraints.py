"""Bidding-derived constraints on the East/West hands.

Structured constraints (suit length, HCP, HCP-within-a-suit, exact shape)
are compiled into endplay's dealer constraint syntax. A free-text
box is also supported per defender seat; since endplay's grammar requires
bare suit terms and `hcp()` calls to be scoped to a seat (`hearts(west)`,
`hcp(west,hearts)`) but the seat is implicit for a per-defender box,
`_substitute_seat` rewrites seat-less forms (`hearts`, `hcp(hearts)`) into
their seat-qualified equivalents before handing the text to endplay's
parser. Already-qualified expressions (`hearts(west)`, `hcp(east,hearts)`)
are left untouched. The same seat-insertion treatment is extended to
`aces`/`kings`/`queens`/`jacks`/`tens` (all real endplay builtins, just
seat-scoped) and to `hascard(...)`.

`balanced`/`semibalanced`/`unbalanced` (aliased `bal`/`semibal`/`unbal`) are
free-text-only macros -- there is no checkbox for them, unlike the other
structured fields, since they're just named shortcuts for a `shape()`
pattern a user could otherwise type by hand. `balanced` means
4333/4432/5332, `semibalanced` means 5422/6322, and `unbalanced` means a
singleton, a void, or 7222 (any suit) -- these three are NOT collectively
exhaustive by design (e.g. 5431 or 6321 match none of them), matching the
user's explicit definitions rather than "balanced" vs. "everything else".

endplay's own grammar has no `balanced`, `semibalanced`, `unbalanced`,
`hcp_in_range` or `keycards` builtins, and no way to define new named
functions from within a constraint string (its function table is a fixed
set hard-coded into the parser). `_expand_macros` adds these as a textual
preprocessing step, expanding them into endplay's real syntax before it
ever reaches the parser -- e.g. `balanced`/`bal` becomes
`shape(seat, any 4333 + any 4432 + any 5332)`; `balanced(15, 17)`,
`semibalanced(15, 17)`, and `unbalanced(0, 11)` (or their aliased spellings)
all additionally AND in an HCP range the same way; `hcp_in_range(15, 17)`
becomes `hcp(seat) >= 15 and hcp(seat) <= 17`, and `hcp(15, 17)` /
`hcp(spades, 1, 3)` are plain aliases for the no-suit/suit forms
respectively -- safe because neither shape (two trailing integers, with
or without a leading suit) has any other meaning: the real `hcp()` only
ever takes `hcp(seat)` or `hcp(seat, suit)`, both identifiers, never
integers in those positions; `keycards` becomes
`aces(seat)` plus `hascard(seat, K<trump suit>)` if there's an actual trump
suit (aces only, for notrump); the trump suit is the contract's own, or can
be named directly as `keycards(clubs)` / `keycards(north, clubs)` -- needed
in Simulation mode, which has no contract. Every one of these macros -- like
`stopper`/`weaktwo`/`takeout`/`odd`/`even`/the Nth-highest family/`lowest`/
`suitlead`/`NTlead` below -- also accepts an explicit seat as its OWN first
argument (`balanced(west, 15, 17)`, `keycards(west)`, `hcp_in_range(west,
spades, 1, 3)`), distinguishable from the macro's other arguments since a
seat name is never a number or a suit name; this is what makes them usable
in a "global" constraint spanning multiple seats at once (see
validate_global_constraint), which has no single implicit seat any of them
could otherwise default to. This runs before substitute_seat's own
hcp()/hascard()/suit-token rewriting, and since its output is already
seat-qualified, that later pass leaves it untouched.

endplay's own `hascard(seat, card)` only accepts rank-then-suit card tokens
("KS", not "SK") and errors on the other order; `_rewrite_hascard_call`
normalizes either order before handing it to the real parser, and also
seat-qualifies a bare `hascard(card)`.

`fourth(card)`/`3rd5th(card)` (also spelled `fourth`/`thirdfifth`, plus
the rest of the same family -- `highest`/`first`/`1st`, `second`/`2nd`,
`third`/`3rd`, `fifth`/`5th`, `secondfourth`/`2nd4th` -- since these are
plain regex macros expanded on raw text and so aren't bound by the real
parser's identifier rules) are true iff this seat holds `card` and
exactly the right number of cards in that same suit outrank it -- expanded
to a sum of `hascard()` calls for every higher rank in that suit, since
there's no notion of card rank position in endplay's grammar at all.
`lowest(card)` is the mirror image (true iff no held card in that suit
ranks below it) but isn't part of that family's fixed-position lookup --
"the bottom" isn't a fixed position, it depends on the suit's length --
so it has its own expansion (_expand_lowest) built the same way.

`suitlead(card)`/`NTlead(card)` each build a standard opening-lead
convention on top of that family, but NOT the same one -- see
_expand_suitlead/_expand_ntlead for the current, feedback-corrected
definition of each (an earlier version wrongly shared one template
between them; suit contracts and notrump actually use different rules for
which suits get which ladder)."""
import functools
import re
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

from endplay.types import Deal, Denom, Player
from endplay.dealer.constraint import ConstraintInterpreter

# pyparsing (which ConstraintInterpreter is built on) recurses deeply per
# term in a long "+"-chain -- confirmed directly that even a single
# pre-existing fourth()/thirdfifth() call for a low card (e.g. fourth(H2),
# a worst-case 12-term hascard() sum, needed since a "2" has every other
# rank above it) sits close enough to Python's default 1000-frame
# recursion limit that ordinary extra call-stack depth -- running under
# pytest rather than a bare script, or composing several of these sums
# into one larger expression the way suitlead()/NTlead() do -- is enough
# to tip it into a RecursionError, even though the expression is fully
# valid and evaluates correctly once given more headroom (confirmed by
# reproducing the exact same failure by simply padding the call stack with
# extra no-op frames before an otherwise-identical, otherwise-succeeding
# call). Raised once here at import time, covering every call site
# (validate_free_text, SeatConstraints.compile, and deal sampling) rather
# than locally around each parse call, since every one of them can hit
# this. max() avoids lowering some larger limit an embedding application
# might have already set. 10000 is comfortably above what's ever been
# observed needed here (confirmed safe -- no crash -- padded with 6000
# extra frames beyond that in testing) while still catching a genuine
# runaway/infinite recursion bug, just after more frames than the default.
sys.setrecursionlimit(max(sys.getrecursionlimit(), 10000))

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

# Rank-then-suit, matching endplay's own card-token order (e.g. "KS", "AT"
# is invalid but "TC" -- ten of clubs -- is valid: rank char then suit char).
_RANK_CHARS = frozenset("AKQJT98765432")
_SUIT_CHARS = frozenset("SHDC")
_TRUMP_SUIT_LETTER = {Denom.spades: "S", Denom.hearts: "H", Denom.diamonds: "D", Denom.clubs: "C"}

# The three balanced shapes (any suit order): 4-3-3-3, 4-4-3-2, 5-3-3-2.
BALANCED_SHAPE_FRAGMENT = "any 4333 + any 4432 + any 5332"
# The two semibalanced shapes: 5-4-2-2, 6-3-2-2.
SEMIBALANCED_SHAPE_FRAGMENT = "any 5422 + any 6322"
# Unbalanced: a singleton in some suit, a void in some suit, or 7-2-2-2.
UNBALANCED_SHAPE_FRAGMENT = "any 1xxx + any 0xxx + any 7222"

# Seat-scoped functions that already exist in endplay's grammar, all
# accepting either just a seat or a seat+suit ("hcp(west)"/"hcp(west,
# spades)"), and, like hcp(), more convenient typed bare ("control >= 6")
# or seat-less-with-suit ("control(spades) >= 6") than fully qualified.
_SEAT_SUIT_FUNC_NAMES = frozenset(
    {
        "hcp",
        "control",
        "controls",
        "loser",
        "losers",
        "aces",
        "kings",
        "queens",
        "jacks",
        "tens",
        "top2",
        "top3",
        "top4",
        "top5",
    }
)
# trick()/tricks() is deliberately excluded from every convenience mechanism
# and outright blocked in validate_free_text -- it runs a full double-dummy
# solve per candidate deal, which would make sampling extremely slow if used
# as a filter, unlike every other function here.
_BLOCKED_FUNCTIONS_RE = re.compile(r"\b(trick|tricks)\s*\(", re.IGNORECASE)

_HASCARD_CALL_RE = re.compile(r"hascard\(([^)]*)\)", re.IGNORECASE)
_SEAT_SUIT_CALL_RE = re.compile(
    r"\b(" + "|".join(_SEAT_SUIT_FUNC_NAMES) + r")\(([^)]*)\)", re.IGNORECASE
)
_SEAT_SUIT_BARE_RE = re.compile(
    r"\b(" + "|".join(_SEAT_SUIT_FUNC_NAMES) + r")\b(?!\s*\()", re.IGNORECASE
)
_SUIT_TOKEN_RE = re.compile(r"\b(" + "|".join(_SUITS) + r")\b(?!\s*\()", re.IGNORECASE)
_HCP_IN_RANGE_RE = re.compile(
    r"hcp_in_range\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(?:(" + "|".join(_SUITS)
    + r")\s*,\s*)?(-?\d+)\s*,\s*(-?\d+)\s*\)",
    re.IGNORECASE,
)
# hcp(min, max) / hcp(suit, min, max) are convenience aliases for
# hcp_in_range(min, max) / hcp_in_range(suit, min, max) -- safe because
# neither shape has any meaning of its own otherwise: the real hcp() only
# ever takes seat / seat,suit (both identifiers, never two-or-three
# comma-separated args where the last two are integers), so this can't be
# confused with hcp(west), hcp(west,spades), or hcp(spades). An explicit
# seat, when given, is always the first arg (hcp(west,15,17)/hcp(west,
# spades,15,17)) -- distinguishable from the suit slot since seat and suit
# names never overlap, so the two optional leading groups can't be confused
# with each other regardless of which (if either) is actually present.
_HCP_ALIAS_RE = re.compile(
    r"\bhcp\s*\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(?:(" + "|".join(_SUITS)
    + r")\s*,\s*)?(-?\d+)\s*,\s*(-?\d+)\s*\)",
    re.IGNORECASE,
)


def _shape_macro_re(*names: str) -> "re.Pattern[str]":
    """Matches any of `names` (e.g. a macro and its alias), each of the
    forms `name`, `name()`, `name(seat)`, `name(min, max)`, or `name(seat,
    min, max)` -- shared by balanced/semibalanced/unbalanced. An explicit
    seat, when given, is always the first (and for the 1-arg form, only)
    argument -- distinguishable from an HCP range since seat names are
    never numeric. Longer names are expected first so a shared-prefix alias
    (`bal` vs. `balanced`) doesn't get picked over the full word by an
    alternation that stops at the first successful alternative. Every
    alternative requires a leading \\b so e.g. `unbalanced(...)`'s
    "balanced(...)" substring is never mistaken for a bare `balanced(...)`
    call (only the bare-word alternative had this in the original
    single-purpose regex, which was harmless there only because
    `unbalanced` didn't yet support parameters)."""
    name_alt = "|".join(names)
    seat_alt = "|".join(_SEATS)
    return re.compile(
        rf"\b(?:{name_alt})\s*\(\s*(?:({seat_alt})\s*,\s*)?(-?\d+)\s*,\s*(-?\d+)\s*\)"  # name(seat?, 15, 17)
        rf"|\b(?:{name_alt})\s*\(\s*({seat_alt})\s*\)"  # name(seat)
        rf"|\b(?:{name_alt})\s*\(\s*\)"  # name()
        rf"|\b(?:{name_alt})\b(?!\s*\()",  # bare name
        re.IGNORECASE,
    )


_BALANCED_RE = _shape_macro_re("balanced", "bal")
_SEMIBALANCED_RE = _shape_macro_re("semibalanced", "semibal")
_UNBALANCED_RE = _shape_macro_re("unbalanced", "unbal")
_KEYCARDS_RE = re.compile(
    r"\bkeycards\s*\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS) + r")\s*\)"  # keycards(seat?, suit)
    r"|\bkeycards\s*\(\s*(" + "|".join(_SEATS) + r")\s*\)"  # keycards(seat)
    r"|\bkeycards\b(?!\s*\()",  # bare keycards
    re.IGNORECASE,
)
_SUIT_WORD_TO_LETTER = {"spades": "S", "hearts": "H", "diamonds": "D", "clubs": "C"}
_STOPPER_RE = re.compile(
    r"stopper\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS) + r")\s*\)",
    re.IGNORECASE,
)
_WEAKTWO_RE = re.compile(
    r"\b(?:weaktwo|weak2)\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS)
    + r")\s*(?:,\s*(-?\d+)\s*,\s*(-?\d+)\s*)?\)",
    re.IGNORECASE,
)
_TAKEOUT_RE = re.compile(
    r"\btakeout\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS)
    + r")\s*(?:,\s*(-?\d+)\s*)?\)",
    re.IGNORECASE,
)
_ODD_RE = re.compile(
    r"\bodd\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS) + r")\s*\)",
    re.IGNORECASE,
)
_EVEN_RE = re.compile(
    r"\beven\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?(" + "|".join(_SUITS) + r")\s*\)",
    re.IGNORECASE,
)

# Highest to lowest -- used to count how many cards in a suit outrank a
# given one, which is what "the Nth-highest card is X" comes down to.
_RANK_ORDER_HIGH_TO_LOW = "AKQJT98765432"
# highest()/second()/third()/fourth()/fifth() (single positions) and
# secondfourth()/thirdfifth() (either-of-two positions), plus each's
# numeral spelling (1st/2nd/3rd/4th/5th, 2nd4th/3rd5th) -- these are macros
# expanded by regex on raw text before it ever reaches the real parser, so
# they aren't constrained by that parser's identifier rules the way a real
# function name would be -- each maps to which 1-based positions count as
# a match. `first` is an added alias for position 1, alongside the
# pre-existing `highest`/`1st`.
_NTH_HIGHEST_POSITIONS = {
    "1st": (1,),
    "highest": (1,),
    "first": (1,),
    "2nd": (2,),
    "second": (2,),
    "3rd": (3,),
    "third": (3,),
    "4th": (4,),
    "fourth": (4,),
    "5th": (5,),
    "fifth": (5,),
    "2nd4th": (2, 4),
    "secondfourth": (2, 4),
    "3rd5th": (3, 5),
    "thirdfifth": (3, 5),
}
# Multi-position names listed before the single-position names they'd
# otherwise share a prefix with (2nd4th before 2nd, 3rd5th before 3rd) --
# doesn't actually change which one can match a given input (each
# alternative still needs `\s*\(` to immediately follow it, which a
# partial prefix match never satisfies), but keeps the intent obvious
# without relying on that.
_NTH_HIGHEST_RE = re.compile(
    r"\b(2nd4th|secondfourth|3rd5th|thirdfifth|1st|highest|first|2nd|second|3rd|third|4th|fourth|5th|fifth)"
    r"\s*\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?([A-Za-z0-9]{2})\s*\)",
    re.IGNORECASE,
)


def _rewrite_seat_suit_call(match: "re.Match[str]", seat_name: str) -> str:
    func_name = match.group(1)
    args = [a.strip() for a in match.group(2).split(",") if a.strip()]
    if any(a.lower() in _SEATS for a in args):
        return match.group(0)  # already seat-qualified
    if not args:
        return f"{func_name}({seat_name})"
    if len(args) == 1 and args[0].lower() in _SUITS:
        return f"{func_name}({seat_name},{args[0]})"
    return match.group(0)  # unrecognized shape; let the parser raise on it


def _normalize_card_token(token: str) -> str:
    """Accepts a 2-char card token in either rank-then-suit ("KS") or
    suit-then-rank ("SK") order and returns it in the rank-then-suit order
    endplay's hascard() actually expects; anything else is passed through
    unchanged and left for the real parser to reject."""
    t = token.strip().upper()
    if len(t) == 2 and t[0] in _SUIT_CHARS and t[1] in _RANK_CHARS:
        return t[1] + t[0]  # was suit-then-rank; swap to rank-then-suit
    return t


def _rewrite_hascard_call(match: "re.Match[str]", seat_name: str) -> str:
    raw_args = [a.strip() for a in match.group(1).split(",") if a.strip()]
    args = [_normalize_card_token(a) if len(a) == 2 else a for a in raw_args]
    if any(a.lower() in _SEATS for a in args):
        return f"hascard({','.join(args)})"  # already seat-qualified; card order may still need fixing
    if len(args) == 1:
        return f"hascard({seat_name},{args[0]})"
    return match.group(0)  # unrecognized shape; let the parser raise on it


_SHAPE_CALL_RE = re.compile(r"\bshape\(([^)]*)\)", re.IGNORECASE)


def _rewrite_shape_call(match: "re.Match[str]", seat_name: str) -> str:
    """Seat-qualifies a bare `shape(pattern)` the same way
    _rewrite_hascard_call does for hascard() -- confirmed directly this
    was missing entirely: a free-text `shape(4432)` (no seat) previously
    failed to parse at all, contradicting the syntax reference's own claim
    that shape works like every other bare function here. A shape pattern
    itself (e.g. "any 4432 + any 5332") never contains a comma -- only
    spaces, digits/x, and +/- -- so splitting on just the first one can't
    misread part of the pattern as a second argument."""
    raw = match.group(1)
    if "," in raw:
        first, _, _rest = raw.partition(",")
        if first.strip().lower() in _SEATS:
            return match.group(0)  # already seat-qualified
    return f"shape({seat_name}, {raw.strip()})"


def _expand_hcp_in_range(match: "re.Match[str]", default_seat_name: str) -> str:
    explicit_seat, suit, lo, hi = match.group(1), match.group(2), match.group(3), match.group(4)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    if suit:
        suit = suit.lower()
        return f"(hcp({seat_name},{suit}) >= {lo} and hcp({seat_name},{suit}) <= {hi})"
    return f"(hcp({seat_name}) >= {lo} and hcp({seat_name}) <= {hi})"


def _expand_shape_macro(match: "re.Match[str]", default_seat_name: str, shape_fragment: str) -> str:
    """Shared expansion for balanced/semibalanced/unbalanced: the bare shape
    check, optionally ANDed with an HCP range when called with (min, max) --
    group(1)/group(2)/group(3) come from the numeric-range branch of
    _shape_macro_re's regex (seat, lo, hi), group(4) from the seat-only
    branch; at most one of group(1)/group(4) is ever set, since only one
    alternative of that regex can match a given occurrence."""
    explicit_seat = match.group(1) or match.group(4)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    shape_expr = f"(shape({seat_name}, {shape_fragment}))"
    if match.group(2) is not None:
        lo, hi = match.group(2), match.group(3)
        return f"({shape_expr} and (hcp({seat_name}) >= {lo} and hcp({seat_name}) <= {hi}))"
    return shape_expr


def _expand_keycards(match: "re.Match[str]", default_seat_name: str, trump: Optional[Denom]) -> str:
    """The trump suit is the explicit one from keycards(suit)/keycards(seat,
    suit) if given, else the contract's own (Declaring/Defense/Opening Lead
    know it; Simulation mode has none, so it must be spelled out there)."""
    explicit_seat = match.group(1) or match.group(3)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    if match.group(2):
        letter = _SUIT_WORD_TO_LETTER[match.group(2).lower()]
    elif trump is None or trump == Denom.nt:
        return f"aces({seat_name})"
    else:
        letter = _TRUMP_SUIT_LETTER[trump]
    return f"(aces({seat_name}) + hascard({seat_name},K{letter}))"


def _expand_stopper(match: "re.Match[str]", default_seat_name: str) -> str:
    """A+ (any length), Kx+ (K plus >=2 total), Qxx+ (Q plus >=3 total), or
    JTxx+ (both J and T plus >=4 total) -- the classic NT-stopper ladder.
    Not a real endplay builtin (there's no notion of "stopper" in the DSL at
    all), so this is expanded entirely to hascard()/suit-length checks."""
    explicit_seat, suit = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    suit = suit.lower()
    letter = _SUIT_WORD_TO_LETTER[suit]
    ace, king, queen, jack, ten = (f"{r}{letter}" for r in "AKQJT")
    return (
        f"(hascard({seat_name},{ace})"
        f" or (hascard({seat_name},{king}) and {suit}({seat_name})>=2)"
        f" or (hascard({seat_name},{queen}) and {suit}({seat_name})>=3)"
        f" or (hascard({seat_name},{jack}) and hascard({seat_name},{ten})"
        f" and {suit}({seat_name})>=4))"
    )


def _expand_weaktwo(match: "re.Match[str]", default_seat_name: str) -> str:
    """weaktwo(suit)/weak2(suit) (min/max HCP default to 5/10, or
    weaktwo(suit, min, max) for an explicit range): a 6-card suit, that
    HCP range, at least 2 HCP in the suit itself, and no side 4+-card
    major -- i.e. a weak two in a major promises no OTHER 4-card major,
    and a weak two in a minor promises neither major is 4+ cards. Written
    as "no major other than the bid suit itself reaches length 4" rather
    than three separate suit-specific branches, since that's exactly
    equivalent to the user's original spades/hearts/minor-case
    definition -- checking a major against itself is always vacuously
    satisfied at length 6 (a major can't be both the 6-card suit and a
    SIDE 4-card suit at once), so the bid suit's own case is never wrongly
    excluded by this collapsed form."""
    explicit_seat, suit = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    suit = suit.lower()
    min_hcp, max_hcp = match.group(3), match.group(4)
    if min_hcp is None:
        min_hcp, max_hcp = "5", "10"
    no_side_major = " and ".join(
        f"{major}({seat_name})<4" for major in ("spades", "hearts") if major != suit
    )
    return (
        f"({suit}({seat_name})==6 and {no_side_major}"
        f" and hcp({seat_name})>={min_hcp} and hcp({seat_name})<={max_hcp}"
        f" and hcp({seat_name},{suit})>=2)"
    )


def _expand_takeout(match: "re.Match[str]", default_seat_name: str) -> str:
    """takeout(suit)/takeout(suit, min_hcp) (min_hcp defaults to 12): a
    takeout double of `suit` -- a doubleton or fewer in that suit, at
    least 3 cards in each of the other three suits (support for whichever
    one partner picks), each of those other suits capped at 5, and each
    major (regardless of whether it's the takeout suit itself, where the
    cap is already implied by the doubleton limit, or one of the other
    suits) capped at 4 -- a 5+-card major usually gets shown by
    overcalling it directly instead of doubling."""
    explicit_seat, suit = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    suit = suit.lower()
    min_hcp = match.group(3) or "12"
    other_suits = [s for s in ("spades", "hearts", "diamonds", "clubs") if s != suit]
    support_clauses = " and ".join(
        f"{s}({seat_name})>=3 and {s}({seat_name})<=5" for s in other_suits
    )
    return (
        f"(hcp({seat_name})>={min_hcp} and {suit}({seat_name})<=2"
        f" and {support_clauses}"
        f" and spades({seat_name})<5 and hearts({seat_name})<5)"
    )


def _expand_odd(match: "re.Match[str]", default_seat_name: str) -> str:
    """odd(suit): true iff this seat's ORIGINAL length in that suit (the
    dealt holding, same thing every other suit-length check here means --
    there's no notion of "cards remaining mid-play" in this constraint
    DSL, only ever a full hypothetical starting hand) is odd. Just a
    length%2 check -- endplay's grammar already has %, so no hascard()-
    style expansion is needed the way the other macros here require."""
    explicit_seat, suit = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    suit = suit.lower()
    return f"({suit}({seat_name}) % 2 == 1)"


def _expand_even(match: "re.Match[str]", default_seat_name: str) -> str:
    """even(suit): the mirror image of odd(suit) -- see its own docstring."""
    explicit_seat, suit = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    suit = suit.lower()
    return f"({suit}({seat_name}) % 2 == 0)"


def _expand_nth_highest(match: "re.Match[str]", default_seat_name: str) -> str:
    """`fourth(card)` is true iff this seat holds `card` AND exactly 3 cards
    of that same suit outrank it (i.e. it's sitting in the 4th-highest
    position of that suit, whether or not it's actually the seat's 4th
    card counting from the top of a longer holding vs. a void above it --
    "position" here means "N-1 higher cards are also held", the only
    definition of "Nth highest" that's actually checkable from what a hand
    holds). `highest` (alias `first`)/`second`/`third`/`fifth` are the same idea at
    positions 1/2/3/5; `secondfourth`/`thirdfifth` are true at EITHER of
    two positions (2 or 4, 3 or 5). Expanded entirely to hascard() sums
    since endplay's own grammar has no notion of card rank position at
    all."""
    func_name = match.group(1).lower()
    explicit_seat, card_token = match.group(2), match.group(3)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    card = _normalize_card_token(card_token)
    if len(card) != 2 or card[0] not in _RANK_CHARS or card[1] not in _SUIT_CHARS:
        return match.group(0)  # unrecognized shape; let the parser raise on it
    rank, suit = card[0], card[1]

    higher_ranks = _RANK_ORDER_HIGH_TO_LOW[: _RANK_ORDER_HIGH_TO_LOW.index(rank)]
    if higher_ranks:
        higher_count_expr = " + ".join(f"hascard({seat_name},{r}{suit})" for r in higher_ranks)
    else:
        higher_count_expr = "0"  # the ace: nothing can outrank it

    positions = _NTH_HIGHEST_POSITIONS[func_name]
    position_checks = " or ".join(f"(({higher_count_expr}) == {p - 1})" for p in positions)
    return f"(hascard({seat_name},{card}) and ({position_checks}))"


_SUIT_LETTER_TO_WORD = {v: k for k, v in _SUIT_WORD_TO_LETTER.items()}

_LOWEST_RE = re.compile(
    r"\blowest\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?([A-Za-z0-9]{2})\s*\)",
    re.IGNORECASE,
)
_SUITLEAD_RE = re.compile(
    r"\bsuitlead\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?([A-Za-z0-9]{2})\s*\)",
    re.IGNORECASE,
)
_NTLEAD_RE = re.compile(
    r"\bNTlead\(\s*(?:(" + "|".join(_SEATS) + r")\s*,\s*)?([A-Za-z0-9]{2})\s*\)",
    re.IGNORECASE,
)


def _card_and_seat(match: "re.Match[str]", default_seat_name: str) -> Optional[tuple[str, str]]:
    """Shared arg-parsing for lowest()/suitlead()/NTlead(): returns
    (seat_name, normalized_card) from a `(seat, card)` or `(card)` match,
    or None if the card token isn't recognizable (the caller then returns
    the match unchanged, same as _expand_nth_highest, letting the real
    parser raise on it)."""
    explicit_seat, card_token = match.group(1), match.group(2)
    seat_name = explicit_seat.lower() if explicit_seat else default_seat_name
    card = _normalize_card_token(card_token)
    if len(card) != 2 or card[0] not in _RANK_CHARS or card[1] not in _SUIT_CHARS:
        return None
    return seat_name, card


def _expand_lowest(match: "re.Match[str]", default_seat_name: str) -> str:
    """`lowest(card)` is true iff this seat holds `card` AND no card of
    LOWER rank in that suit is also held -- the mirror image of
    `highest()`. Expanded to a sum of hascard() calls over every lower
    rank, same technique as _expand_nth_highest (which only ever counts
    UP from a fixed position, not down to "whatever the bottom happens to
    be" -- length-independent, so it isn't part of that macro family)."""
    parsed = _card_and_seat(match, default_seat_name)
    if parsed is None:
        return match.group(0)  # unrecognized shape; let the parser raise on it
    seat_name, card = parsed
    rank, suit = card[0], card[1]

    lower_ranks = _RANK_ORDER_HIGH_TO_LOW[_RANK_ORDER_HIGH_TO_LOW.index(rank) + 1 :]
    if lower_ranks:
        lower_count_expr = " + ".join(f"hascard({seat_name},{r}{suit})" for r in lower_ranks)
    else:
        lower_count_expr = "0"  # the deuce: nothing can rank below it
    return f"(hascard({seat_name},{card}) and (({lower_count_expr}) == 0))"


def _expand_suitlead(match: "re.Match[str]", default_seat_name: str) -> str:
    """suitlead(card): true if leading `card` from this hand fits the
    standard leads convention for a SUIT contract -- singleton (nothing to
    choose), top of a worthless doubleton, or (any length 3+, regardless
    of whether the suit has an honor) 3rd-or-5th-best. Unlike NTlead,
    strength doesn't change the ladder here -- 3rd/5th-best is used
    uniformly in suit contracts, honor or not (per feedback correcting an
    earlier version of this macro that wrongly split strong/weak the same
    way NTlead does, using 2nd/4th-best for a weak suit -- that split is
    an NT-specific convention, not a suit-contract one). thirdfifth()
    can't be satisfied by a doubleton on its own (position 3 needs 2
    HELD higher cards, i.e. 3+ cards total), so unlike the old strong/weak
    split this doesn't need an explicit length guard to avoid double-
    counting the doubleton case above.

    Wrapped in an explicit hascard(card) -- per feedback, the singleton
    clause (`hearts==1`) doesn't itself check WHICH card the singleton is,
    so without this a hand with any singleton in that suit at all,
    holding some entirely different card, satisfied suitlead(card) too;
    confirmed directly this let deal generation produce hands that didn't
    actually hold the card being asked about."""
    parsed = _card_and_seat(match, default_seat_name)
    if parsed is None:
        return match.group(0)  # unrecognized shape; let the parser raise on it
    seat_name, card = parsed
    suit = _SUIT_LETTER_TO_WORD[card[1]]
    return (
        f"(hascard({seat_name},{card}) and ({suit}({seat_name})==1"
        f" or ({suit}({seat_name})==2 and highest({seat_name},{card}))"
        f" or thirdfifth({seat_name},{card})))"
    )


def _expand_ntlead(match: "re.Match[str]", default_seat_name: str) -> str:
    """NTlead(card): true if leading `card` from this hand fits the
    standard leads convention at NOTRUMP -- singleton; top of the suit
    with only 2 or 3 cards (per feedback, extended from doubleton-only:
    "top of nothing" from a worthless tripleton is also standard at NT);
    4th-best from a suit with an honor OR the ten (per feedback, the ten
    counts as enough of a strength indicator on its own -- T876/JT876-
    style holdings lead 4th-best too, not just genuine A/K/Q/J honors);
    or 2nd-or-4th-best from a suit of length 4+ with neither an honor nor
    the ten (per feedback, correcting an earlier version that used a bare
    `second()` here with no length guard -- a plain doubleton whose higher
    card happened to be a non-ten zero-HCP rank, e.g. 9-6, satisfied
    `second()` and hcp==0 just as a genuine weak 4+-card holding would,
    bleeding through even though the doubleton clause above already
    covers every doubleton on its own); or the LOWEST card of a three-card
    suit with exactly one honor (A/K/Q/J) -- Hxx, where the two x's are
    non-honors -- i.e. low from an honor-third.

    Wrapped in an explicit hascard(card) -- per feedback, the singleton
    clause (`hearts==1`) doesn't itself check WHICH card the singleton is,
    so without this a hand with any singleton in that suit at all,
    holding some entirely different card, satisfied NTlead(card) too;
    confirmed directly this let deal generation produce hands that didn't
    actually hold the card being asked about."""
    parsed = _card_and_seat(match, default_seat_name)
    if parsed is None:
        return match.group(0)  # unrecognized shape; let the parser raise on it
    seat_name, card = parsed
    suit = _SUIT_LETTER_TO_WORD[card[1]]
    ten = f"T{card[1]}"
    honors = " + ".join(f"hascard({seat_name},{r}{card[1]})" for r in "AKQJ")
    return (
        f"(hascard({seat_name},{card}) and ({suit}({seat_name})==1"
        f" or ({suit}({seat_name})>=2 and {suit}({seat_name})<=3 and highest({seat_name},{card}))"
        f" or ({suit}({seat_name})==3 and lowest({seat_name},{card}) and ({honors})==1)"
        f" or (fourth({seat_name},{card}) and (hcp({seat_name},{suit})>=1 or hascard({seat_name},{ten})))"
        f" or ({suit}({seat_name})>=4 and secondfourth({seat_name},{card})"
        f" and hcp({seat_name},{suit})==0 and not(hascard({seat_name},{ten})))))"
    )


def _expand_macros(text: str, seat_name: str, trump: Optional[Denom]) -> str:
    """Expands the `balanced`/`semibalanced`/`unbalanced` (and their
    `bal`/`semibal`/`unbal` aliases), `hcp`-as-`hcp_in_range` alias,
    `hcp_in_range`, `keycards`, `stopper`, `weaktwo`/`weak2`, `takeout`,
    `odd`/`even`, `suitlead`/`NTlead`, the Nth-highest-position family
    (`highest`/`second`/.../`fourth`/`fifth`, `secondfourth`/`thirdfifth`),
    and `lowest` macros into endplay's real dealer syntax. `suitlead`/`NTlead` must run BEFORE the Nth-highest
    pass, not after -- they expand into text that itself contains more
    Nth-highest macro calls (e.g. `highest(west,H6)`), relying on the
    following pass over the same string to expand those too, rather than
    re-implementing that logic inline. `lowest` doesn't interact with
    either (it's not part of the Nth-highest family -- see _expand_lowest
    -- and no macro here expands into a `lowest(...)` call), so its own
    position in this sequence doesn't matter. Must run before
    substitute_seat's own hcp()/hascard()/suit-token rewriting -- its
    output is already seat-qualified, so that later pass is a no-op on
    it, rather than double-processing it."""
    text = _HCP_IN_RANGE_RE.sub(lambda m: _expand_hcp_in_range(m, seat_name), text)
    text = _HCP_ALIAS_RE.sub(lambda m: _expand_hcp_in_range(m, seat_name), text)
    text = _SEMIBALANCED_RE.sub(lambda m: _expand_shape_macro(m, seat_name, SEMIBALANCED_SHAPE_FRAGMENT), text)
    text = _BALANCED_RE.sub(lambda m: _expand_shape_macro(m, seat_name, BALANCED_SHAPE_FRAGMENT), text)
    text = _UNBALANCED_RE.sub(lambda m: _expand_shape_macro(m, seat_name, UNBALANCED_SHAPE_FRAGMENT), text)
    text = _KEYCARDS_RE.sub(lambda m: _expand_keycards(m, seat_name, trump), text)
    text = _STOPPER_RE.sub(lambda m: _expand_stopper(m, seat_name), text)
    text = _WEAKTWO_RE.sub(lambda m: _expand_weaktwo(m, seat_name), text)
    text = _TAKEOUT_RE.sub(lambda m: _expand_takeout(m, seat_name), text)
    text = _ODD_RE.sub(lambda m: _expand_odd(m, seat_name), text)
    text = _EVEN_RE.sub(lambda m: _expand_even(m, seat_name), text)
    text = _SUITLEAD_RE.sub(lambda m: _expand_suitlead(m, seat_name), text)
    text = _NTLEAD_RE.sub(lambda m: _expand_ntlead(m, seat_name), text)
    text = _NTH_HIGHEST_RE.sub(lambda m: _expand_nth_highest(m, seat_name), text)
    text = _LOWEST_RE.sub(lambda m: _expand_lowest(m, seat_name), text)
    return text


def substitute_seat(text: str, seat: Player, trump: Optional[Denom] = None) -> str:
    """Expands the balanced/semibalanced/unbalanced/hcp_in_range/keycards/
    stopper macros, then rewrites seat-less hcp()/control()/loser()/aces-family/topN/
    hascard()/shape()/suit-length terms in free text to be scoped to `seat`
    (and normalizes hascard's card-token order), leaving already
    seat-qualified terms untouched. `trump` (the contract's trump suit, if
    any) only affects the `keycards` macro."""
    seat_name = _SEAT_NAMES[seat]
    text = _expand_macros(text, seat_name, trump)
    placeholders: list[str] = []

    def stash(rewritten: str) -> str:
        placeholders.append(rewritten)
        return f"\0{len(placeholders) - 1}\0"

    masked = _SEAT_SUIT_CALL_RE.sub(lambda m: stash(_rewrite_seat_suit_call(m, seat_name)), text)
    masked = _HASCARD_CALL_RE.sub(lambda m: stash(_rewrite_hascard_call(m, seat_name)), masked)
    masked = _SHAPE_CALL_RE.sub(lambda m: stash(_rewrite_shape_call(m, seat_name)), masked)
    masked = _SEAT_SUIT_BARE_RE.sub(lambda m: f"{m.group(1)}({seat_name})", masked)
    masked = _SUIT_TOKEN_RE.sub(lambda m: f"{m.group(1)}({seat_name})", masked)
    return re.sub(r"\0(\d+)\0", lambda m: placeholders[int(m.group(1))], masked)


def validate_shape_pattern(pattern: str) -> Optional[str]:
    """Returns None if `pattern` (e.g. "4432", "any 1xxx") parses as a
    dealer shape pattern, else an error message suitable for display. Seat
    doesn't affect whether a shape pattern is syntactically valid, so this
    always checks against a fixed placeholder seat."""
    try:
        ConstraintInterpreter().parse(f"shape(north, {pattern})")
    except Exception as e:
        return str(e)
    return None


def _validate_fragment(fragment: str) -> None:
    """Raises ConstraintError if `fragment` (already seat-qualified dealer
    syntax, e.g. a compiled shape() call) doesn't parse -- used for
    structured fields built from raw user text (shape patterns), which,
    unlike the other structured fields, aren't otherwise guaranteed valid
    just by construction. Goes through the same compile_fragment cache as
    everything else, not a fresh ConstraintInterpreter().parse() -- this
    runs on every single call to SeatConstraints.compile() (i.e. every
    card played in a hand, per Game.build_suggestions_request()), so an
    unchanged shape fragment shouldn't be reparsed from scratch every
    time, same reasoning as compile_fragment's own docstring."""
    try:
        compile_fragment(fragment)
    except Exception as e:  # pyparsing raises plain ParseException/ValueError
        raise ConstraintError(f"invalid shape constraint: {e}")


@functools.lru_cache(maxsize=512)
def compile_fragment(fragment: str) -> Callable[[Deal], object]:
    """Parses already seat-qualified dealer-syntax text (as produced by
    substitute_seat) into an evaluatable callable, cached by exact text.

    Confirmed directly this matters a lot: pyparsing's grammar (which
    ConstraintInterpreter is built on) takes over a second to parse the
    largest expressions this DSL can produce -- e.g. suitlead()/NTlead()
    for the lowest card in a suit, the worst case, since a "2" has every
    other rank above it, expanding to multiple duplicated ~12-term
    hascard() sums (thirdfifth()'s two position checks, plus suitlead()
    combining highest() with thirdfifth(), each embedding the same sum
    again) -- roughly 6x the cost of parsing just one such sum on its own,
    not the ~3x flat multiple its size would suggest, so this scales worse
    than linearly with expression size. That cost was being paid
    repeatedly for the exact same unchanged text: validate_free_text()
    parsed it twice (once directly, once again inside lambdify()),
    SeatConstraints.compile() called validate_free_text() again, and
    generate_deals() parsed the resulting fragment string a third time --
    and since Game.build_suggestions_request() calls compile() fresh on
    every single card played, that multi-second cost was being paid again
    on every move for the whole rest of the hand, not just once. Caching
    by text turns every one of those into an instant lookup after the
    first, with no correctness risk: this DSL never uses set_env(), so a
    given fragment's compiled meaning never depends on anything other than
    its own text."""
    interpreter = ConstraintInterpreter()
    tree = interpreter.parse(fragment)
    _FRAGMENT_TREES[fragment] = tree
    return interpreter.lambdify(tree)


_FRAGMENT_TREES: dict[str, object] = {}


def fragment_tree(fragment: str):
    """The parse tree compile_fragment() built for `fragment` (parsing it
    first if needed), for evaluators that walk it themselves -- see
    fast_sampler.py."""
    compile_fragment(fragment)
    tree = _FRAGMENT_TREES.get(fragment)
    if tree is None:  # compile_fragment's lru_cache hit, but the tree dict was never filled
        tree = ConstraintInterpreter().parse(fragment)
        _FRAGMENT_TREES[fragment] = tree
    return tree


def validate_free_text(text: str, seat: Player, trump: Optional[Denom] = None) -> Optional[str]:
    """Returns None if `text` parses AND evaluates (after seat
    substitution), else an error message suitable for display to the
    user. Both checks are needed: pyparsing's grammar accepts an unknown
    bare identifier (e.g. a typo, or a nonexistent function name typed
    without parens) as a deferred name lookup, so something like "asdf"
    parses just fine and only fails once actually evaluated against a
    deal, with a raw KeyError -- confirmed directly this made the
    validate button report "valid" for outright nonsense, only to then
    fail with an opaque 500 once it reached actual deal generation. An
    empty Deal() is a safe, cheap stand-in for this: every real function
    in this DSL (hcp/hascard/shape/suitlead/etc.) evaluates against it
    without error (they just report the obvious "holds nothing" answer),
    confirmed directly across this app's whole macro set, so any
    exception raised here is a genuine problem with the text, not an
    artifact of the placeholder deal being empty. Not airtight -- a typo
    behind a short-circuited branch (e.g. "hcp(west)>=99 and psycho",
    where the empty deal makes the left side False) still won't be
    caught, since Python boolean operators never evaluate the right side
    in that case -- but it catches the common shape of this mistake (a
    bad function name used standalone, or as the clause that actually
    ends up deciding the result against a plausible test deal)."""
    if not text.strip():
        return None
    if _BLOCKED_FUNCTIONS_RE.search(text):
        return (
            "trick()/tricks() can't be used in constraints -- it re-solves double-dummy for "
            "every candidate deal during sampling, which would make deal generation extremely slow"
        )
    expanded = substitute_seat(text, seat, trump)
    try:
        fn = compile_fragment(expanded)
    except Exception as e:  # pyparsing raises plain ParseException/ValueError
        return str(e)
    try:
        fn(Deal())
    except KeyError as e:
        return f"unknown name or function: {e}"
    except Exception as e:
        return f"'{text.strip()}' isn't a valid constraint: {e}"
    return None


# Fed to _expand_macros as the "default seat" for a global constraint,
# which has no single implicit seat the way a per-seat box does. Every
# macro still expands correctly when given ITS OWN explicit seat argument
# (that always takes precedence over this default -- see e.g.
# _expand_shape_macro); this sentinel only ever surfaces in the expanded
# text when a macro was called WITHOUT one (a real mistake in a global
# constraint), where it deliberately produces an invalid, non-seat
# identifier so the real parser/evaluator rejects it with a clear "unknown
# name" error instead of silently guessing which seat was meant.
_NO_IMPLICIT_SEAT = "unspecified_seat"


def expand_global_constraint(text: str, trump: Optional[Denom] = None) -> str:
    """Like substitute_seat, but for a "global" constraint spanning multiple
    seats at once (e.g. "hcp(north)+hcp(south)==28" or "balanced(west, 15,
    17)") -- every macro (balanced/stopper/keycards/etc.) already accepts an
    explicit seat as its own first argument (see _expand_macros' docstring),
    so this runs that same expansion pass, just with no real seat to fall
    back to for a macro call that omits one (see _NO_IMPLICIT_SEAT).
    Deliberately does NOT run substitute_seat's OWN bare-term rewriting
    (hearts>=5 -> hearts(seat)>=5) -- that rewrite has no sensible target
    seat here either, so a bare, un-seated native term (a plain `hcp`, not
    `hcp(north)`) is left alone and surfaces as its own clear "unknown name"
    error once evaluated, the same way a forgotten-seat macro call does."""
    return _expand_macros(text, _NO_IMPLICIT_SEAT, trump)


def validate_global_constraint(text: str, trump: Optional[Denom] = None) -> Optional[str]:
    """Like validate_free_text, but for a "global" constraint -- see
    expand_global_constraint. A bare/seat-less term (native or macro)
    surfaces as a real error here (usually a KeyError from the unqualified
    name), which is the correct outcome -- not something to silently guess
    a seat for."""
    if not text.strip():
        return None
    if _BLOCKED_FUNCTIONS_RE.search(text):
        return (
            "trick()/tricks() can't be used in constraints -- it re-solves double-dummy for "
            "every candidate deal during sampling, which would make deal generation extremely slow"
        )
    expanded = expand_global_constraint(text, trump)
    try:
        fn = compile_fragment(expanded)
    except Exception as e:
        return str(e)
    try:
        fn(Deal())
    except KeyError as e:
        return f"unknown name, function, or un-seated term: {e}"
    except Exception as e:
        return f"'{text.strip()}' isn't a valid constraint: {e}"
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
    # Each entry is a raw dealer shape pattern, e.g. "4432" (exact suit
    # order: spades-hearts-diamonds-clubs), "any 4432" (any suit order), or
    # "any 1xxx" (a singleton in some suit, rest unconstrained). Multiple
    # entries are OR'd together, same as endplay's own "pat1 + pat2" syntax.
    shapes: list[str] = field(default_factory=list)
    # Same pattern syntax as `shapes`, but subtracted from the match set
    # instead of OR'd in (endplay's own "pat1 - pat2" syntax) -- "shapes
    # matching any of `shapes` but none of `exclude_shapes`".
    exclude_shapes: list[str] = field(default_factory=list)
    free_text: str = ""

    def compile(self, seat: Player, trump: Optional[Denom] = None) -> list[str]:
        """Returns dealer-syntax fragments; the caller ANDs them together
        (via generate_deals' variadic *constraints, confirmed AND-combined
        in the Phase 0 spike). `trump` (the contract's trump suit, if any)
        only affects the free-text `keycards` macro."""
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

        shape_patterns = [s.strip() for s in self.shapes if s.strip()]
        exclude_patterns = [s.strip() for s in self.exclude_shapes if s.strip()]
        if shape_patterns or exclude_patterns:
            base = " + ".join(shape_patterns) if shape_patterns else "xxxx"
            combined = base + "".join(f" - {p}" for p in exclude_patterns)
            fragment = f"shape({seat_name}, {combined})"
            _validate_fragment(fragment)
            fragments.append(fragment)

        if self.free_text.strip():
            error = validate_free_text(self.free_text, seat, trump)
            if error is not None:
                raise ConstraintError(f"invalid constraint for {seat_name}: {error}")
            fragments.append(substitute_seat(self.free_text, seat, trump))

        return fragments
