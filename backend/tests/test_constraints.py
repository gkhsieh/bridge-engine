import pytest
from endplay.dealer import generate_deal
from endplay.types import Denom, Player

from backend.app.domain.constraints import (
    BALANCED_SHAPE_FRAGMENT,
    HcpInSuitRange,
    HcpRange,
    SeatConstraints,
    SuitLengthRange,
    substitute_seat,
    validate_free_text,
    validate_shape_pattern,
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


def test_compile_exact_shape():
    sc = SeatConstraints(shapes=["4432"])
    assert sc.compile(Player.west) == ["shape(west, 4432)"]


def test_compile_multiple_shapes_are_ored_together():
    sc = SeatConstraints(shapes=["any 4432", "any 5332"])
    assert sc.compile(Player.east) == ["shape(east, any 4432 + any 5332)"]


def test_compile_balanced_checkbox():
    sc = SeatConstraints(balanced=True)
    assert sc.compile(Player.west) == [f"shape(west, {BALANCED_SHAPE_FRAGMENT})"]


def test_compile_rejects_invalid_shape_pattern():
    sc = SeatConstraints(shapes=["not-a-shape"])
    with pytest.raises(ConstraintError):
        sc.compile(Player.west)


def test_validate_shape_pattern_accepts_known_syntax():
    assert validate_shape_pattern("4432") is None
    assert validate_shape_pattern("any 4432") is None
    assert validate_shape_pattern("any 1xxx") is None
    assert validate_shape_pattern("any 4333 + any 4432 + any 5332 + any 5422") is None


def test_validate_shape_pattern_rejects_garbage():
    assert validate_shape_pattern("garbage") is not None


def test_singleton_shape_pattern_matches_a_hand_with_a_singleton():
    sc = SeatConstraints(shapes=["any 1xxx"])
    fragments = sc.compile(Player.west)
    # 4-4-4-1: a singleton in clubs. Should match "any 1xxx".
    deal = generate_deal(*fragments, "spades(west) == 4", "hearts(west) == 4", max_attempts=200_000)
    assert min(len(deal.west.spades), len(deal.west.hearts), len(deal.west.diamonds), len(deal.west.clubs)) == 1


@pytest.mark.parametrize(
    "text, expected",
    [
        ("balanced", f"(shape(west, {BALANCED_SHAPE_FRAGMENT}))"),
        ("hcp_in_range(15, 17)", "(hcp(west) >= 15 and hcp(west) <= 17)"),
        ("hcp_in_range(spades, 3, 5)", "(hcp(west,spades) >= 3 and hcp(west,spades) <= 5)"),
        (
            "not(balanced and hcp_in_range(15, 17))",
            f"not((shape(west, {BALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 15 and hcp(west) <= 17))",
        ),
    ],
)
def test_substitute_seat_expands_balanced_and_hcp_in_range_macros(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_balanced_and_hcp_in_range_macro_combination_is_usable_by_endplay():
    sc = SeatConstraints(free_text="not(balanced and hcp_in_range(15, 17))")
    fragments = sc.compile(Player.west)
    # Just needs to parse and run without raising -- correctness of the
    # underlying shape()/hcp() semantics is endplay's own to guarantee.
    generate_deal(*fragments, max_attempts=200_000)


def test_compile_exclude_shapes_are_subtracted():
    sc = SeatConstraints(shapes=["any 4xxx"], exclude_shapes=["any 4333"])
    assert sc.compile(Player.west) == ["shape(west, any 4xxx - any 4333)"]


def test_compile_exclude_shapes_alone_uses_universal_base_pattern():
    sc = SeatConstraints(exclude_shapes=["any 4333"])
    assert sc.compile(Player.west) == ["shape(west, xxxx - any 4333)"]


def test_balanced_and_unbalanced_together_is_rejected():
    sc = SeatConstraints(balanced=True, unbalanced=True)
    with pytest.raises(ConstraintError):
        sc.compile(Player.west)


def test_compile_unbalanced_checkbox():
    sc = SeatConstraints(unbalanced=True)
    assert sc.compile(Player.west) == [f"not(shape(west, {BALANCED_SHAPE_FRAGMENT}))"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("hascard(SK)", "hascard(west,KS)"),
        ("hascard(KS)", "hascard(west,KS)"),
        ("hascard(west, SK)", "hascard(west,KS)"),
        ("aces", "aces(west)"),
        ("aces()", "aces(west)"),
        ("aces(west)", "aces(west)"),  # already qualified, untouched
        ("kings + queens + jacks + tens", "kings(west) + queens(west) + jacks(west) + tens(west)"),
    ],
)
def test_substitute_seat_handles_hascard_and_point_count_functions(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_keycards_macro_counts_aces_plus_trump_king():
    expanded = substitute_seat("keycards", Player.west, Denom.spades)
    assert expanded == "(aces(west) + hascard(west,KS))"


def test_keycards_macro_is_aces_only_with_no_trump():
    assert substitute_seat("keycards", Player.west, None) == "aces(west)"
    assert substitute_seat("keycards", Player.west, Denom.nt) == "aces(west)"


def test_hascard_and_keycards_and_point_counts_are_usable_by_endplay():
    sc = SeatConstraints(free_text="keycards >= 1 and hascard(SA) and aces >= 1")
    fragments = sc.compile(Player.west, Denom.spades)
    generate_deal(*fragments, max_attempts=200_000)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("controls == 3", "controls(west) == 3"),
        ("control >= 6", "control(west) >= 6"),
        ("control(spades) >= 2", "control(west,spades) >= 2"),
        ("control(west, spades) >= 2", "control(west, spades) >= 2"),  # already qualified, untouched
        ("loser <= 8", "loser(west) <= 8"),
        ("loser(west, spades) <= 3", "loser(west, spades) <= 3"),  # already qualified, untouched
        ("top2 >= 1", "top2(west) >= 1"),
        ("top3(spades) >= 1", "top3(west,spades) >= 1"),
        ("unbalanced", f"(not(shape(west, {BALANCED_SHAPE_FRAGMENT})))"),
    ],
)
def test_substitute_seat_handles_controls_losers_topn_and_unbalanced(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_controls_losers_topn_are_usable_by_endplay():
    sc = SeatConstraints(free_text="controls == 3 and loser <= 8 and top2 >= 1 and unbalanced")
    fragments = sc.compile(Player.west)
    generate_deal(*fragments, max_attempts=200_000)


def test_stopper_macro_matches_the_classic_ladder():
    # West holds AS -> stopper in spades regardless of length.
    deal = generate_deal("hascard(west,AS)", max_attempts=200_000)
    sc = SeatConstraints(free_text="stopper(spades)")
    fn_text = substitute_seat(sc.free_text, Player.west)
    from endplay.dealer.constraint import ConstraintInterpreter

    assert ConstraintInterpreter().lambdify(fn_text)(deal) is True


def test_stopper_supports_explicit_seat():
    expanded = substitute_seat("stopper(east, hearts)", Player.west)
    assert expanded.startswith("(hascard(east,AH)")


def test_trick_function_is_blocked_in_free_text():
    error = validate_free_text("trick(west,spades) >= 8", Player.west)
    assert error is not None
    assert "trick" in error

    error2 = validate_free_text("tricks(west,spades) >= 8", Player.west)
    assert error2 is not None


def test_trick_function_blocked_via_seat_constraints_compile():
    sc = SeatConstraints(free_text="trick(west,spades) >= 8")
    with pytest.raises(ConstraintError):
        sc.compile(Player.west)
