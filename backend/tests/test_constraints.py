import pytest
from endplay.dealer import generate_deal
from endplay.types import Denom, Player, Rank

from backend.app.domain.constraints import (
    BALANCED_SHAPE_FRAGMENT,
    SEMIBALANCED_SHAPE_FRAGMENT,
    UNBALANCED_SHAPE_FRAGMENT,
    HcpInSuitRange,
    HcpRange,
    SeatConstraints,
    SuitLengthRange,
    compile_fragment,
    substitute_seat,
    validate_free_text,
    validate_global_constraint,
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
        ("shape(4432)", "shape(west, 4432)"),
        ("shape(any 4432 + any 5332)", "shape(west, any 4432 + any 5332)"),
        ("shape(west, 4432)", "shape(west, 4432)"),  # already qualified, untouched
        ("shape(east, 4432)", "shape(east, 4432)"),  # already qualified, untouched
    ],
)
def test_substitute_seat(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_validate_free_text_accepts_valid_expression():
    assert validate_free_text("hcp(hearts) >= 3 or hearts == 1", Player.east) is None


def test_validate_free_text_rejects_broken_syntax():
    error = validate_free_text("this is not valid((( syntax", Player.east)
    assert error is not None


def test_validate_free_text_rejects_an_unknown_bare_name():
    # pyparsing accepts an unrecognized bare identifier as a deferred name
    # lookup, so this PARSES fine and previously only failed once actually
    # evaluated against a real deal during sampling, with a raw KeyError --
    # confirmed directly this made the validate button report "valid" for
    # outright nonsense like a typo'd function name.
    error = validate_free_text("asdf", Player.west)
    assert error is not None
    assert "asdf" in error


def test_validate_free_text_accepts_bare_shape_call():
    # shape() previously required an explicit seat even in free text
    # (shape(west, 4432)) unlike every other function here -- confirmed
    # directly that a bare shape(4432) failed to parse at all.
    assert validate_free_text("shape(4432)", Player.west) is None
    assert validate_free_text("shape(any 4432 + any 5332)", Player.west) is None


def test_validate_global_constraint_accepts_a_cross_seat_expression():
    assert validate_global_constraint("hcp(north)+hcp(south)==28") is None
    assert validate_global_constraint("spades(north)+spades(south)>=8") is None


def test_validate_global_constraint_rejects_a_bare_seatless_term():
    # Unlike a per-seat free-text box, there's no single implicit seat a
    # global constraint's bare terms could default to -- substitute_seat is
    # deliberately never applied here, so a bare "hcp" surfaces as a real
    # error instead of silently being guessed to mean some particular seat.
    error = validate_global_constraint("hcp>=15")
    assert error is not None


def test_validate_global_constraint_rejects_broken_syntax():
    assert validate_global_constraint("this is not valid(((") is not None


def test_validate_global_constraint_accepts_empty_text():
    assert validate_global_constraint("") is None
    assert validate_global_constraint("   ") is None


def test_validate_global_constraint_blocks_trick_function():
    error = validate_global_constraint("trick(north,spades) >= 8")
    assert error is not None
    assert "trick" in error


@pytest.mark.parametrize(
    "expr",
    [
        "balanced(west, 15, 17)",
        "balanced(west)",
        "bal(west, 15, 17)",
        "semibalanced(east, 10, 14)",
        "semibal(east)",
        "unbalanced(north)",
        "unbal(north, 0, 11)",
        "keycards(west)",
        "hcp_in_range(west, 15, 17)",
        "hcp_in_range(west, spades, 1, 3)",
        "hcp(west, 15, 17)",
        "hcp(west, spades, 1, 3)",
        "stopper(north, hearts)",
        "weaktwo(north, spades)",
        "weak2(north, spades, 6, 9)",
        "takeout(north, hearts)",
        "takeout(north, hearts, 13)",
        "odd(north, spades)",
        "even(north, spades)",
        "highest(north, HA)",
        "second(north, HK)",
        "secondfourth(north, HK)",
        "suitlead(north, HK)",
        "NTlead(north, HK)",
        "lowest(north, H2)",
    ],
)
def test_every_constraint_function_accepts_an_explicit_seat_as_first_argument(expr):
    # The whole point of item 3: every constraint function/macro must work
    # in a "global" (no implicit seat) context by naming its own seat
    # explicitly, first. Each of these previously either silently defaulted
    # to some other seat, or (balanced/semibalanced/unbalanced/keycards/
    # hcp_in_range/the hcp(...) range alias specifically) failed to parse
    # at all, since their regexes had no seat-argument slot yet.
    assert validate_global_constraint(expr) is None


def test_global_constraint_macros_still_reject_when_seat_is_omitted():
    # The flip side: a macro call with NO explicit seat has nothing sensible
    # to default to in a global constraint, and must fail clearly rather
    # than silently guessing a seat -- confirms _NO_IMPLICIT_SEAT's
    # placeholder actually surfaces as a real error instead of resolving to
    # a real seat by accident.
    for expr in ["balanced(15,17)", "balanced", "keycards", "hcp_in_range(15,17)", "stopper(hearts)"]:
        assert validate_global_constraint(expr) is not None


def test_expand_global_constraint_produces_working_native_syntax():
    from backend.app.domain.constraints import expand_global_constraint

    expanded = expand_global_constraint("balanced(west, 15, 17)")
    fn = compile_fragment(expanded)
    deal = generate_deal()
    # Whatever the answer is, it must not raise -- proves the expansion
    # produced real, evaluable dealer syntax, not just text that happens to
    # parse. Also spot-check the expansion literally mentions "west" (the
    # explicit seat), not some other seat or the placeholder sentinel.
    assert isinstance(fn(deal), bool)
    assert "west" in expanded
    assert "unspecified_seat" not in expanded


def test_global_constraint_with_explicit_seat_macro_actually_filters_deals():
    # End-to-end: balanced(west, 15, 17) used as a REAL sampling fragment
    # (not just validated) should only ever produce deals where West is
    # balanced with 15-17 HCP.
    from endplay.dealer import generate_deals
    from endplay.evaluate import hcp, is_balanced

    from backend.app.domain.constraints import expand_global_constraint

    fragment = expand_global_constraint("balanced(west, 15, 17)")
    compiled = compile_fragment(fragment)
    deals = list(generate_deals(compiled, produce=5, max_attempts=50_000))
    assert len(deals) == 5
    for deal in deals:
        assert 15 <= hcp(deal.west) <= 17
        assert is_balanced(deal.west)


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


def test_compile_rejects_invalid_shape_pattern():
    sc = SeatConstraints(shapes=["not-a-shape"])
    with pytest.raises(ConstraintError):
        sc.compile(Player.west)


def test_validate_shape_pattern_accepts_known_syntax():
    assert validate_shape_pattern("4432") is None
    assert validate_shape_pattern("any 4432") is None
    assert validate_shape_pattern("any 1xxx") is None
    assert validate_shape_pattern(BALANCED_SHAPE_FRAGMENT) is None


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
        ("hcp(15, 17)", "(hcp(west) >= 15 and hcp(west) <= 17)"),
    ],
)
def test_substitute_seat_expands_balanced_and_hcp_in_range_macros(text, expected):
    assert substitute_seat(text, Player.west) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("bal", f"(shape(west, {BALANCED_SHAPE_FRAGMENT}))"),
        ("bal(15, 17)", f"((shape(west, {BALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 15 and hcp(west) <= 17))"),
        ("semibal", f"(shape(west, {SEMIBALANCED_SHAPE_FRAGMENT}))"),
        (
            "semibal(12, 14)",
            f"((shape(west, {SEMIBALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 12 and hcp(west) <= 14))",
        ),
        ("unbal", f"(shape(west, {UNBALANCED_SHAPE_FRAGMENT}))"),
        (
            "unbal(0, 11)",
            f"((shape(west, {UNBALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 0 and hcp(west) <= 11))",
        ),
    ],
)
def test_balanced_family_aliases_expand_the_same_as_the_full_names(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_hcp_alias_does_not_disturb_already_qualified_two_arg_hcp():
    # hcp(seat, suit) -- the real, pre-existing two-argument form -- must
    # not be mistaken for the new hcp(min, max) alias just because it also
    # has two comma-separated arguments.
    assert substitute_seat("hcp(west, spades)", Player.west) == "hcp(west, spades)"
    assert substitute_seat("hcp(spades)", Player.west) == "hcp(west,spades)"


def test_hcp_suit_alias_expands_like_hcp_in_range_with_a_suit():
    assert substitute_seat("hcp(spades, 1, 3)", Player.west) == "(hcp(west,spades) >= 1 and hcp(west,spades) <= 3)"


def test_hcp_alias_and_balanced_family_aliases_are_usable_by_endplay():
    sc = SeatConstraints(free_text="hcp(15, 17) and hcp(spades, 1, 3) and bal or semibal(12, 14) or unbal")
    fragments = sc.compile(Player.west)
    generate_deal(*fragments, max_attempts=200_000)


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


def test_keycards_takes_an_explicit_trump_suit_overriding_the_contract_strain():
    assert substitute_seat("keycards(clubs)", Player.west, None) == "(aces(west) + hascard(west,KC))"
    assert substitute_seat("keycards(hearts)", Player.west, Denom.spades) == "(aces(west) + hascard(west,KH))"
    assert substitute_seat("KeyCards(Spades)", Player.west) == "(aces(west) + hascard(west,KS))"


def test_keycards_takes_seat_and_suit_together_and_seat_alone():
    assert substitute_seat("keycards(north, clubs)", Player.west) == "(aces(north) + hascard(north,KC))"
    assert substitute_seat("keycards(north)", Player.west, Denom.hearts) == "(aces(north) + hascard(north,KH))"
    assert substitute_seat("keycards(north)", Player.west) == "aces(north)"


def test_global_constraint_keycards_needs_a_suit_since_it_has_no_contract():
    from backend.app.domain.constraints import expand_global_constraint

    assert expand_global_constraint("keycards(north, clubs)") == "(aces(north) + hascard(north,KC))"
    assert validate_global_constraint("keycards(north, clubs) + keycards(south, clubs) == 5") is None


def test_the_five_keycards_or_four_plus_queen_global_constraint_is_valid_and_filters_deals():
    from backend.app.domain.constraints import expand_global_constraint

    expr = (
        "hcp(north)+hcp(south)>=28 and (keycards(north, clubs)+keycards(south,clubs)==5"
        " or keycards(north, clubs)+keycards(south,clubs)==4 and (hascard(north,qc) or hascard(south,qc)))"
    )
    assert validate_global_constraint(expr) is None
    from endplay.types import Deal

    from backend.app.domain.fast_sampler import sample_deals

    fragment = expand_global_constraint(expr)
    (deal,) = sample_deals(Deal(), [fragment], 1, 5_000_000)
    assert compile_fragment(fragment)(deal)
    ns = list(deal.north) + list(deal.south)
    aces = sum(1 for c in ns if c.rank == Rank.RA)
    king_of_clubs = any(c.rank == Rank.RK and c.suit == Denom.clubs for c in ns)
    queen_of_clubs = any(c.rank == Rank.RQ and c.suit == Denom.clubs for c in ns)
    keycards = aces + (1 if king_of_clubs else 0)
    assert keycards == 5 or (keycards == 4 and queen_of_clubs)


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
        ("unbalanced", f"(shape(west, {UNBALANCED_SHAPE_FRAGMENT}))"),
        ("semibalanced", f"(shape(west, {SEMIBALANCED_SHAPE_FRAGMENT}))"),
        (
            "unbalanced(0, 11)",
            f"((shape(west, {UNBALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 0 and hcp(west) <= 11))",
        ),
        (
            "semibalanced(15, 17)",
            f"((shape(west, {SEMIBALANCED_SHAPE_FRAGMENT})) and (hcp(west) >= 15 and hcp(west) <= 17))",
        ),
    ],
)
def test_substitute_seat_handles_controls_losers_topn_and_unbalanced(text, expected):
    assert substitute_seat(text, Player.west) == expected


def test_controls_losers_topn_are_usable_by_endplay():
    sc = SeatConstraints(free_text="controls == 3 and loser <= 8 and top2 >= 1 and unbalanced")
    fragments = sc.compile(Player.west)
    generate_deal(*fragments, max_attempts=200_000)


def test_semibalanced_macro_matches_5422_and_6322_shapes():
    sc = SeatConstraints(free_text="semibalanced")
    fragments = sc.compile(Player.west)
    deal = generate_deal(*fragments, max_attempts=200_000)
    lengths = sorted(
        [len(deal.west.spades), len(deal.west.hearts), len(deal.west.diamonds), len(deal.west.clubs)]
    )
    assert lengths in ([2, 2, 4, 5], [2, 2, 3, 6])


def test_unbalanced_macro_matches_singleton_void_or_7222_shapes():
    sc = SeatConstraints(free_text="unbalanced")
    fragments = sc.compile(Player.west)
    deal = generate_deal(*fragments, max_attempts=200_000)
    lengths = sorted(
        [len(deal.west.spades), len(deal.west.hearts), len(deal.west.diamonds), len(deal.west.clubs)]
    )
    assert lengths[0] <= 1 or lengths == [2, 2, 2, 7]


def test_unbalanced_and_semibalanced_macros_with_hcp_range_are_usable_by_endplay():
    sc = SeatConstraints(free_text="unbalanced(0, 11) or semibalanced(12, 14)")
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


def _evaluate(text, deal, seat=Player.west):
    from endplay.dealer.constraint import ConstraintInterpreter
    from endplay.types import Deal

    fn_text = substitute_seat(text, seat)
    return ConstraintInterpreter().lambdify(fn_text)(Deal(deal))


# West's hearts are A9642 -- A is 1st, 9 is 2nd, 6 is 3rd, 4 is 4th, 2 is 5th.
_WEST_HEARTS_A9642 = "N:98765432.KQJT8.. .753.JT98765432. ...AKQJT98765432 AKQJT.A9642.AKQ."
# West's hearts are 854 -- 8 is 3rd (behind A,K,Q,J,T), not 4th.
_WEST_HEARTS_854 = "N:98765432.AKQJT.. .97632.98765432. ...AKQJT98765432 AKQJT.854.AKQJT."
# West's clubs are KJ6 -- K 1st, J 2nd, 6 3rd.
_WEST_CLUBS_KJ6 = "N:98765432..AQT98 .98765432..75432 ..AKQJT98765432. AKQJT.AKQJT..KJ6"
# West's clubs are KJ876 -- K 1st, J 2nd, 8 3rd, 7 4th, 6 5th.
_WEST_CLUBS_KJ876 = "N:JT98765432...AQT .JT98765432..954 ..QJT98765432.32 AKQ.AKQ.AK.KJ876"
# West's clubs are 654 -- 6 is 1st (the top club West holds), not 3rd or 5th.
_WEST_CLUBS_654 = "N:98765432..AKQJT .98765432..98732 ..AKQJT98765432. AKQJT.AKQJT..654"


@pytest.mark.parametrize("spelling", ["4th", "fourth"])
def test_fourth_macro_matches_the_fourth_highest_card(spelling):
    assert _evaluate(f"{spelling}(H4)", _WEST_HEARTS_A9642) is True
    assert _evaluate(f"{spelling}(4H)", _WEST_HEARTS_A9642) is True  # either card order
    assert _evaluate(f"{spelling}(H4)", _WEST_HEARTS_854) is False


@pytest.mark.parametrize("spelling", ["3rd5th", "thirdfifth"])
def test_thirdfifth_macro_matches_third_or_fifth_highest_card(spelling):
    assert _evaluate(f"{spelling}(C6)", _WEST_CLUBS_KJ6) is True
    assert _evaluate(f"{spelling}(6C)", _WEST_CLUBS_KJ876) is True  # either card order
    assert _evaluate(f"{spelling}(C6)", _WEST_CLUBS_654) is False


def test_fourth_macro_supports_explicit_seat_and_lowercase():
    expanded = substitute_seat("fourth(east, h4)", Player.west)
    assert expanded.startswith("(hascard(east,4H)")


def test_fourth_macro_is_usable_via_seat_constraints_compile():
    sc = SeatConstraints(free_text="fourth(h4)")
    fragments = sc.compile(Player.west)
    generate_deal(*fragments, max_attempts=200_000)


@pytest.mark.parametrize(
    "spelling,position,deal",
    [
        ("1st", 1, _WEST_HEARTS_A9642),
        ("highest", 1, _WEST_HEARTS_A9642),
        ("first", 1, _WEST_HEARTS_A9642),
        ("2nd", 2, _WEST_HEARTS_A9642),
        ("second", 2, _WEST_HEARTS_A9642),
        ("3rd", 3, _WEST_HEARTS_A9642),
        ("third", 3, _WEST_HEARTS_A9642),
        ("5th", 5, _WEST_HEARTS_A9642),
        ("fifth", 5, _WEST_HEARTS_A9642),
    ],
)
def test_single_position_macros_match_only_their_own_position(spelling, position, deal):
    # A9642: A=1st, 9=2nd, 6=3rd, 4=4th, 2=5th.
    ranks_by_position = {1: "A", 2: "9", 3: "6", 4: "4", 5: "2"}
    for p, rank in ranks_by_position.items():
        expected = p == position
        assert _evaluate(f"{spelling}(H{rank})", deal) is expected


@pytest.mark.parametrize("spelling", ["2nd4th", "secondfourth"])
def test_secondfourth_macro_matches_second_or_fourth_highest_card(spelling):
    # A9642: 9 is 2nd, 4 is 4th; A (1st) and 6 (3rd) shouldn't match.
    assert _evaluate(f"{spelling}(H9)", _WEST_HEARTS_A9642) is True
    assert _evaluate(f"{spelling}(H4)", _WEST_HEARTS_A9642) is True
    assert _evaluate(f"{spelling}(HA)", _WEST_HEARTS_A9642) is False
    assert _evaluate(f"{spelling}(H6)", _WEST_HEARTS_A9642) is False


# suitlead(card)/NTlead(card): opening-lead conventions -- see
# _expand_suitlead/_expand_ntlead. suitlead uses 3rd/5th-best UNIFORMLY in
# a suit contract regardless of the suit's strength; NTlead splits
# 4th-best (honor OR the ten present) vs. 2nd-best (neither) at notrump.
# One fixed deal per case (West's hearts are the interesting holding).
_WEST_HEARTS_SINGLETON_6 = "N:3.AQJT72.6.AQ987 Q76.K9853.AK2.J4 AJT94.4.73.KT632 K852.6.QJT9854.5"
_WEST_HEARTS_DOUBLETON_63 = "N:43.QT8.K943.JT76 QT.AKJ52.AJ82.K2 962.974.7.AQ8543 AKJ875.63.QT65.9"
_WEST_HEARTS_DOUBLETON_Q6 = "N:8.972.AQT43.Q985 Q5.KJ853.K95.J72 AK9763.AT4.8.K63 JT42.Q6.J762.AT4"
_WEST_HEARTS_DOUBLETON_T6 = "N:Q6543.A2.Q986.A3 J2.KQJ4.AJ7.JT72 9.98753.T3.KQ854 AKT87.T6.K542.96"
_WEST_HEARTS_DOUBLETON_96 = "N:KQT54.QJ32.JT7.4 93.8754.AQ3.KT96 J7.AKT.942.QJ852 A862.96.K865.A73"
_WEST_HEARTS_HONOR_THIRD_Q86 = "N:Q8632.94.Q97.K86 T94.AJT72.K43.QJ KJ5.K53.AJ62.A53 A7.Q86.T85.T9742"
_WEST_HEARTS_WEAK_THIRD_986 = "N:T54.J53.QJ9.T852 AJ6.AKQT42.73.63 K73.7.AT865.AJ94 Q982.986.K42.KQ7"
_WEST_HEARTS_K876 = "N:AT65.AQJT5.Q.A92 KQ3.94.K943.QT65 98742.32.AJ872.K J.K876.T65.J8743"
_WEST_HEARTS_QJ876 = "N:KJ9.K3.KT8.KQJ98 AT852.A42.A532.5 3.T95.QJ976.A743 Q764.QJ876.4.T62"
_WEST_HEARTS_WEAK_FOURTH_WITH_TEN_T876 = "N:QJT3.A4.K872.Q92 7652.K9.AJ3.AT85 K98.QJ532.T95.KJ A4.T876.Q64.7643"
_WEST_HEARTS_WEAK_FOURTH_NO_TEN_9876 = "N:54.JT2.K965.7632 A97632.A53.8.KQ8 T.KQ4.QJ742.JT54 KQJ8.9876.AT3.A9"
_WEST_HEARTS_WEAK_SECOND_NO_TEN_96543 = "N:QT4.QT72.A42.AQ7 J6.AK.KQ87.86543 AK852.J8.T965.J9 973.96543.J3.KT2"
# A singleton heart, but it's the KING, not the H6 being tested.
_WEST_HEARTS_SINGLETON_K_NOT_6 = "N:.A862.AK432.AKQ3 KT73.QJ975.Q96.7 AJ965.T43.J.JT86 Q842.K.T875.9542"


@pytest.mark.parametrize(
    "deal,suitlead,ntlead",
    [
        (_WEST_HEARTS_SINGLETON_6, True, True),  # nothing to choose
        (_WEST_HEARTS_DOUBLETON_63, True, True),  # top of a worthless doubleton
        (_WEST_HEARTS_DOUBLETON_Q6, False, False),  # 6 isn't the TOP of the doubleton (Q outranks it)
        (_WEST_HEARTS_DOUBLETON_T6, False, False),  # ditto -- NTlead's weak branch is saved by the "not the ten" guard, since T IS the ten here
        (_WEST_HEARTS_DOUBLETON_96, False, False),  # fixed gap: NT's weak branch now requires length>=4, so a non-ten zero-HCP doubleton no longer bleeds through
        (_WEST_HEARTS_HONOR_THIRD_Q86, True, True),  # honor third: suit-contract ladder is unconditional; NT leads the LOWEST card from Hxx (Q86 -> the 6)
        (_WEST_HEARTS_WEAK_THIRD_986, True, False),  # suit contracts use 3rd/5th-best REGARDLESS of strength now -- this is the corrected behavior, not a bug
        (_WEST_HEARTS_K876, False, True),  # 4th-best card: NT ladder only (suit contracts use 3rd/5th)
        (_WEST_HEARTS_QJ876, True, False),  # 5th-best card: suit-contract ladder only (NT uses 4th)
        (_WEST_HEARTS_WEAK_FOURTH_WITH_TEN_T876, False, True),  # NT: the ten counts as strength on its own, even with 0 real HCP
        (_WEST_HEARTS_WEAK_FOURTH_NO_TEN_9876, False, True),  # NT's weak ladder is now secondfourth (2nd OR 4th), length>=4, no ten -- this is 4th-highest
        (_WEST_HEARTS_WEAK_SECOND_NO_TEN_96543, False, True),  # same weak ladder, this time 2nd-highest
        (_WEST_HEARTS_SINGLETON_K_NOT_6, False, False),  # per feedback: a singleton in the suit isn't enough -- it has to actually BE the card asked about
    ],
)
def test_suitlead_and_ntlead_macros(deal, suitlead, ntlead):
    assert _evaluate("suitlead(H6)", deal) is suitlead
    assert _evaluate("NTlead(H6)", deal) is ntlead


def _pbn_with_west(west: str) -> str:
    from endplay.types import Card, Deal

    deal = Deal()
    deal.west = west
    held = set(deal.west)
    rest = [Card(suit=d, rank=r) for d in Denom.suits() for r in Rank if Card(suit=d, rank=r) not in held]
    for player, chunk in zip((Player.north, Player.east, Player.south), (rest[:13], rest[13:26], rest[26:])):
        deal[player].extend(chunk)
    return deal.to_pbn()


@pytest.mark.parametrize(
    "hearts,card,expected",
    [
        ("Q86", "H6", True),  # Hxx: low from an honor-third
        ("J96", "H6", True),  # the jack counts as the honor
        ("A86", "H6", True),
        ("A86", "H8", False),  # only the LOWEST card qualifies
        ("KQ6", "H6", False),  # two honors is not Hxx
        ("986", "H6", False),  # no honor at all
    ],
)
def test_ntlead_leads_the_lowest_card_from_an_honor_third(hearts, card, expected):
    deal = _pbn_with_west(f"AT52.{hearts}.943.752")
    assert _evaluate(f"NTlead({card})", deal) is expected


def test_suitlead_macro_supports_explicit_seat_and_lowercase():
    expanded = substitute_seat("suitlead(east, h6)", Player.west)
    assert expanded.startswith("(hascard(east,6H) and (hearts(east)==1")


def test_ntlead_macro_supports_explicit_seat_and_lowercase():
    expanded = substitute_seat("NTlead(east, h6)", Player.west)
    assert expanded.startswith("(hascard(east,6H) and (hearts(east)==1")


def test_suitlead_and_ntlead_macros_are_usable_via_seat_constraints_compile():
    for text in ("suitlead(h6)", "NTlead(h6)"):
        sc = SeatConstraints(free_text=text)
        fragments = sc.compile(Player.west)
        generate_deal(*fragments, max_attempts=200_000)


# lowest(card): the mirror image of highest() -- see _expand_lowest.
@pytest.mark.parametrize("spelling", ["lowest"])
def test_lowest_macro_matches_only_the_bottom_card(spelling):
    # A9642: 2 (the bottom) is the only one with nothing held below it.
    assert _evaluate(f"{spelling}(H2)", _WEST_HEARTS_A9642) is True
    assert _evaluate(f"{spelling}(H4)", _WEST_HEARTS_A9642) is False
    assert _evaluate(f"{spelling}(HA)", _WEST_HEARTS_A9642) is False


def test_lowest_macro_supports_explicit_seat_and_lowercase():
    expanded = substitute_seat("lowest(east, h4)", Player.west)
    assert expanded.startswith("(hascard(east,4H)")


def test_lowest_macro_is_usable_via_seat_constraints_compile():
    sc = SeatConstraints(free_text="lowest(h4)")
    fragments = sc.compile(Player.west)
    generate_deal(*fragments, max_attempts=200_000)


@pytest.mark.parametrize("spelling", ["weaktwo", "weak2"])
@pytest.mark.parametrize(
    "suit, no_side_major",
    [
        ("spades", "hearts(west)<4"),
        ("hearts", "spades(west)<4"),
        ("diamonds", "spades(west)<4 and hearts(west)<4"),
        ("clubs", "spades(west)<4 and hearts(west)<4"),
    ],
)
def test_weaktwo_macro_defaults_to_5_10_hcp_and_bars_a_side_major(spelling, suit, no_side_major):
    assert substitute_seat(f"{spelling}({suit})", Player.west) == (
        f"({suit}(west)==6 and {no_side_major}"
        f" and hcp(west)>=5 and hcp(west)<=10 and hcp(west,{suit})>=2)"
    )


@pytest.mark.parametrize("spelling", ["weaktwo", "weak2"])
def test_weaktwo_macro_accepts_an_explicit_hcp_range(spelling):
    assert substitute_seat(f"{spelling}(spades, 8, 11)", Player.west) == (
        "(spades(west)==6 and hearts(west)<4"
        " and hcp(west)>=8 and hcp(west)<=11 and hcp(west,spades)>=2)"
    )


def test_weaktwo_macro_supports_explicit_seat():
    expanded = substitute_seat("weaktwo(east, hearts)", Player.west)
    assert expanded == (
        "(hearts(east)==6 and spades(east)<4"
        " and hcp(east)>=5 and hcp(east)<=10 and hcp(east,hearts)>=2)"
    )


def test_weaktwo_macro_is_usable_via_seat_constraints_compile():
    for text in ("weaktwo(spades)", "weak2(hearts, 6, 9)"):
        sc = SeatConstraints(free_text=text)
        fragments = sc.compile(Player.west)
        generate_deal(*fragments, max_attempts=200_000)


def test_takeout_macro_defaults_to_12_hcp_and_requires_support_elsewhere():
    assert substitute_seat("takeout(hearts)", Player.west) == (
        "(hcp(west)>=12 and hearts(west)<=2"
        " and spades(west)>=3 and spades(west)<=5"
        " and diamonds(west)>=3 and diamonds(west)<=5"
        " and clubs(west)>=3 and clubs(west)<=5"
        " and spades(west)<5 and hearts(west)<5)"
    )


def test_takeout_macro_accepts_an_explicit_min_hcp():
    assert substitute_seat("takeout(clubs, 15)", Player.west) == (
        "(hcp(west)>=15 and clubs(west)<=2"
        " and spades(west)>=3 and spades(west)<=5"
        " and hearts(west)>=3 and hearts(west)<=5"
        " and diamonds(west)>=3 and diamonds(west)<=5"
        " and spades(west)<5 and hearts(west)<5)"
    )


def test_takeout_macro_supports_explicit_seat():
    expanded = substitute_seat("takeout(east, spades)", Player.west)
    assert expanded.startswith("(hcp(east)>=12 and spades(east)<=2")


def test_takeout_macro_is_usable_via_seat_constraints_compile():
    for text in ("takeout(hearts)", "takeout(clubs, 15)"):
        sc = SeatConstraints(free_text=text)
        fragments = sc.compile(Player.west)
        generate_deal(*fragments, max_attempts=200_000)


@pytest.mark.parametrize("suit", ["spades", "hearts", "diamonds", "clubs"])
def test_odd_macro_checks_suit_length_parity(suit):
    assert substitute_seat(f"odd({suit})", Player.west) == f"({suit}(west) % 2 == 1)"


@pytest.mark.parametrize("suit", ["spades", "hearts", "diamonds", "clubs"])
def test_even_macro_checks_suit_length_parity(suit):
    assert substitute_seat(f"even({suit})", Player.west) == f"({suit}(west) % 2 == 0)"


def test_odd_even_macros_support_explicit_seat():
    assert substitute_seat("odd(east, spades)", Player.west) == "(spades(east) % 2 == 1)"
    assert substitute_seat("even(east, spades)", Player.west) == "(spades(east) % 2 == 0)"


def test_odd_even_macros_are_usable_via_seat_constraints_compile():
    for text in ("odd(spades)", "even(hearts)"):
        sc = SeatConstraints(free_text=text)
        fragments = sc.compile(Player.west)
        generate_deal(*fragments, max_attempts=200_000)


def test_odd_macro_matches_a_real_deal_with_an_odd_length_holding():
    sc = SeatConstraints(free_text="odd(spades)")
    fragments = sc.compile(Player.west)
    deal = generate_deal(*fragments, max_attempts=200_000)
    assert len(deal.west.spades) % 2 == 1


def test_even_macro_matches_a_real_deal_with_an_even_length_holding():
    sc = SeatConstraints(free_text="even(spades)")
    fragments = sc.compile(Player.west)
    deal = generate_deal(*fragments, max_attempts=200_000)
    assert len(deal.west.spades) % 2 == 0
