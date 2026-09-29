from endplay.types import Denom, Penalty, Player, Vul

from backend.app.domain.scoring import imps_for_diff, round_robin_imp_mp, score_contract


def test_imps_for_diff_at_every_table_boundary():
    assert imps_for_diff(0) == 0
    assert imps_for_diff(10) == 0
    assert imps_for_diff(11) == 1
    assert imps_for_diff(20) == 1
    assert imps_for_diff(40) == 1
    assert imps_for_diff(41) == 2
    assert imps_for_diff(3990) == 23
    assert imps_for_diff(3991) == 24
    assert imps_for_diff(4000) == 24
    assert imps_for_diff(50000) == 24  # far past the table, still capped


def test_imps_for_diff_sign_mirrors_the_input():
    assert imps_for_diff(-11) == -1
    assert imps_for_diff(-4000) == -24
    assert imps_for_diff(-0) == 0


def test_round_robin_imp_mp_with_fewer_than_two_rows_is_all_zero_not_none():
    imp, mp = round_robin_imp_mp([])
    assert imp == [] and mp == []
    imp, mp = round_robin_imp_mp([500.0])
    assert imp == [0.0] and mp == [0.0]


def test_round_robin_imp_mp_two_rows():
    # 420 vs -100: diff 520 falls in the (490, 590] band -> 11 imps.
    imp, mp = round_robin_imp_mp([420.0, -100.0])
    assert imp == [11.0, -11.0]
    assert mp == [100.0, 0.0]


def test_round_robin_imp_mp_three_rows_with_a_tie():
    # row0=100, row1=100 (tie with row0), row2=50.
    # row0 vs row1: diff 0 -> 0 imps, 0.5 matchpoints (tie).
    # row0 vs row2: diff 50 -> (40,80] band -> 2 imps, 1 matchpoint (win).
    imp, mp = round_robin_imp_mp([100.0, 100.0, 50.0])
    assert imp == [1.0, 1.0, -2.0]
    assert mp == [75.0, 75.0, 0.0]


def test_score_contract_4S_making_exactly_not_vulnerable():
    # 4 spades = 4*30 = 120 (game), +300 non-vul game bonus = 420.
    score = score_contract(4, Denom.spades, Player.south, Penalty.passed, dd_tricks=10, vul=Vul.none)
    assert score == 420


def test_score_contract_4S_making_exactly_vulnerable():
    # Same contract, vulnerable: +500 vul game bonus instead of +300.
    score = score_contract(4, Denom.spades, Player.south, Penalty.passed, dd_tricks=10, vul=Vul.both)
    assert score == 620


def test_score_contract_3NT_down_one_doubled_vulnerable():
    # First doubled undertrick, vulnerable = -200.
    score = score_contract(3, Denom.nt, Player.south, Penalty.doubled, dd_tricks=8, vul=Vul.both)
    assert score == -200


def test_score_contract_vulnerability_depends_on_declarers_side_not_a_global_flag():
    # Vul.ns: South (NS) is vulnerable, East (EW) is not, for the identical
    # contract/result -- confirms score_contract passes the raw Vul through
    # to Contract.score() rather than pre-resolving "is declarer vulnerable"
    # itself (that logic already lives correctly inside endplay's Contract).
    south_score = score_contract(4, Denom.spades, Player.south, Penalty.passed, dd_tricks=10, vul=Vul.ns)
    east_score = score_contract(4, Denom.spades, Player.east, Penalty.passed, dd_tricks=10, vul=Vul.ns)
    assert south_score == 620  # vulnerable
    assert east_score == 420  # not vulnerable


def test_score_contract_sign_is_positive_for_declarer_negative_for_defenders():
    made = score_contract(3, Denom.nt, Player.south, Penalty.passed, dd_tricks=9, vul=Vul.none)
    down = score_contract(3, Denom.nt, Player.south, Penalty.passed, dd_tricks=8, vul=Vul.none)
    assert made > 0
    assert down < 0
