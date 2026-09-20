import pytest
from endplay.dealer import generate_deal
from endplay.types import Denom, Player

from backend.app.domain.constraints import (
    HcpInSuitRange,
    HcpRange,
    SeatConstraints,
    SuitLengthRange,
    substitute_seat,
    validate_free_text,
)
from backend.app.domain.errors import ConstraintError


def test_suit_length_range_rejects_out_of_bounds():
    with pytest.raises(ConstraintError):
        SuitLengthRange(min=-1, max=5)
    with pytest.raises(ConstraintError):
        SuitLengthRange(min=5, max=14)
    with pytest.raises(ConstraintError):
        SuitLengthRange(min=6, max=3)


def test_hcp_range_rejects_out_of_bounds():
    with pytest.raises(ConstraintError):
        HcpRange(min=-1, max=10)
    with pytest.raises(ConstraintError):
        HcpRange(min=10, max=38)
    with pytest.raises(ConstraintError):
        HcpRange(min=20, max=10)


def test_hcp_in_suit_range_rejects_out_of_bounds():
    with pytest.raises(ConstraintError):
        HcpInSuitRange(suit=Denom.hearts, min=0, max=11)
    with pytest.raises(ConstraintError):
        HcpInSuitRange(suit=Denom.hearts, min=5, max=2)


def test_compile_suit_length_exact():
    sc = SeatConstraints(suit_lengths={Denom.hearts: SuitLengthRange(min=5, max=5)})
    assert sc.compile(Player.west) == ["hearts(west) == 5"]


def test_compile_suit_length_range():
    sc = SeatConstraints(suit_lengths={Denom.spades: SuitLengthRange(min=2, max=5)})
    assert sc.compile(Player.east) == ["spades(east) >= 2", "spades(east) <= 5"]


def test_compile_suit_length_full_range_produces_no_fragment():
    sc = SeatConstraints(suit_lengths={Denom.clubs: SuitLengthRange(min=0, max=13)})
    assert sc.compile(Player.east) == []


def test_compile_hcp_range():
    sc = SeatConstraints(hcp=HcpRange(min=8, max=11))
    assert sc.compile(Player.west) == ["hcp(west) >= 8", "hcp(west) <= 11"]


def test_compile_hcp_default_full_range_produces_no_fragment():
    sc = SeatConstraints()
    assert sc.compile(Player.west) == []


def test_compile_hcp_in_suit():
    sc = SeatConstraints(hcp_in_suit=[HcpInSuitRange(suit=Denom.hearts, min=3, max=10)])
    assert sc.compile(Player.east) == ["hcp(east,hearts) >= 3"]


def test_compile_combines_all_fragment_kinds():
    sc = SeatConstraints(
        suit_lengths={Denom.spades: SuitLengthRange(min=2, max=5)},
        hcp=HcpRange(min=8, max=11),
        hcp_in_suit=[HcpInSuitRange(suit=Denom.hearts, min=3)],
        free_text="hearts >= 4",
    )
    fragments = sc.compile(Player.west)
    assert fragments == [
        "spades(west) >= 2",
        "spades(west) <= 5",
        "hcp(west) >= 8",
        "hcp(west) <= 11",
        "hcp(west,hearts) >= 3",
        "hearts(west) >= 4",
    ]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("hcp(hearts)>=3", "hcp(west,hearts)>=3"),
        ("hearts==1 or hearts>=4", "hearts(west)==1 or hearts(west)>=4"),
        ("hearts(west)>=4", "hearts(west)>=4"),  # already qualified, untouched
        ("hcp(east,hearts)>=3", "hcp(east,hearts)>=3"),  # already qualified, untouched
        ("hcp()>=10", "hcp(west)>=10"),
        ("hcp(west)>=10", "hcp(west)>=10"),  # already qualified, untouched
    ],
)
def test_substitute_seat(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_validate_free_text_accepts_valid_expression():
    assert validate_free_text("hcp(hearts) >= 3 or hearts == 1", Player.east) is None


def test_validate_free_text_rejects_broken_syntax():
    error = validate_free_text("this is not valid((( syntax", Player.east)
    assert error is not None


def test_seat_constraints_compile_raises_for_bad_free_text():
    sc = SeatConstraints(free_text="not valid((( syntax")
    with pytest.raises(ConstraintError, match="west"):
        sc.compile(Player.west)


def test_compiled_fragments_are_usable_by_endplay():
    sc = SeatConstraints(
        suit_lengths={Denom.spades: SuitLengthRange(min=2, max=5)},
        hcp=HcpRange(min=8, max=15),
        free_text="hcp(hearts) >= 2",
    )
    fragments = sc.compile(Player.west)
    deal = generate_deal(*fragments, max_attempts=100_000)
    assert 2 <= len(deal.west.spades) <= 5
