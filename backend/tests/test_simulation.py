from endplay.types import Card, Deal, Denom, Penalty, Player, Rank, Vul

from backend.app.domain.sampler import DealSampler
from backend.app.domain.simulation import (
    ContractSpec,
    OutcomeDistributionEntry,
    SimulationRequest,
    analyze_contracts,
    compute_global_events,
    compute_seat_events,
    run_dd_solving,
    run_simulation_generation,
)

# South holds every spade -- a fully-determined, hand-verifiable deal (same
# technique as test_opening_lead.py/test_solver.py's known-deal fixtures):
# with every other seat pinned to one full outside suit via known cards
# (not suit-length constraints -- generate_deals' rejection sampling can't
# satisfy 3+ simultaneous "exact suit" constraints in practice), the whole
# 52-card deal is fully specified, so DD results are deterministic.
SOUTH_ALL_SPADES = "AKQJT98765432..."
NORTH_ALL_HEARTS = [Card(rank=r, suit=Denom.hearts) for r in Rank]
EAST_ALL_DIAMONDS = [Card(rank=r, suit=Denom.diamonds) for r in Rank]
WEST_ALL_CLUBS = [Card(rank=r, suit=Denom.clubs) for r in Rank]


def _fully_determined_request(num_samples: int = 3, events=None) -> SimulationRequest:
    return SimulationRequest(
        known_cards={
            Player.south: frozenset(Card(rank=r, suit=Denom.spades) for r in Rank),
            Player.north: frozenset(NORTH_ALL_HEARTS),
            Player.east: frozenset(EAST_ALL_DIAMONDS),
            Player.west: frozenset(WEST_ALL_CLUBS),
        },
        events=events or {},
        num_samples=num_samples,
    )


def _pinned_deal() -> Deal:
    deal = Deal()
    deal.south = SOUTH_ALL_SPADES
    deal.north = ".AKQJT98765432.."
    deal.east = "..AKQJT98765432."
    deal.west = "...AKQJT98765432"
    return deal


def test_compute_seat_events_numeric_average():
    deals = [_pinned_deal()]
    results = compute_seat_events(deals, {Player.south: ("hcp",)})
    assert len(results) == 1
    assert results[0].is_boolean is False
    # South's 13 spades = A+K+Q+J = 10 HCP, nothing else.
    assert results[0].value == 10.0


def test_compute_seat_events_boolean_proportion():
    deals = [_pinned_deal(), _pinned_deal()]
    results = compute_seat_events(deals, {Player.south: ("spades>=5",)})
    assert results[0].is_boolean is True
    assert results[0].value == 1.0  # true on every sampled deal


def test_compute_seat_events_multiple_independent_expressions_not_and_combined():
    deals = [_pinned_deal()]
    results = compute_seat_events(deals, {Player.south: ("hcp", "spades>=5")})
    assert len(results) == 2  # each line reported independently, not AND-combined
    by_expr = {r.expression: r for r in results}
    assert by_expr["hcp"].value == 10.0
    assert by_expr["spades>=5"].value == 1.0


def test_run_simulation_generation_yields_progress_then_done_and_never_solves():
    # Generate is sampling-only -- its result carries no dd_tables (that's
    # a separate step, run_dd_solving, only invoked once Analyze needs it).
    request = _fully_determined_request(num_samples=3)
    sampler = DealSampler()
    kinds = []
    result = None
    for kind, payload in run_simulation_generation(request, sampler):
        kinds.append(kind)
        if kind == "done":
            result = payload
    assert kinds[-1] == "done"
    assert set(kinds[:-1]) <= {"progress"}
    assert result.sample_count == 3
    assert result.attempts == 3
    assert result.warning is None  # genuinely satisfied, not a fallback
    assert not hasattr(result, "dd_tables")


def test_run_dd_solving_yields_progress_then_done_matching_known_layout():
    # South holds every spade -- 4S/7S by South always makes exactly 13
    # tricks double-dummy, trump or not, since nobody can ever beat a
    # spade South leads.
    request = _fully_determined_request(num_samples=1)
    sampler = DealSampler()
    *_, (_, gen_result) = run_simulation_generation(request, sampler)
    kinds = []
    dd_tables = None
    for kind, payload in run_dd_solving(gen_result.deals):
        kinds.append(kind)
        if kind == "done":
            dd_tables = payload
    assert "progress" in kinds
    assert kinds[-1] == "done"
    assert dd_tables[0][Denom.spades, Player.south] == 13


def test_analyze_contracts_matches_hand_computable_values_for_a_known_deal():
    deals = [_pinned_deal(), _pinned_deal()]  # identical deals, deterministic averages
    *_, (_, dd_tables) = run_dd_solving(deals)
    contracts = [ContractSpec(level=4, strain=Denom.spades, penalty=Penalty.passed, declarer=Player.south)]
    rows = analyze_contracts(dd_tables, contracts, Vul.none)
    assert len(rows) == 1
    row = rows[0]
    assert row.avg_tricks == 13.0
    assert row.make_rate == 1.0
    # 4S making with 3 overtricks, not vulnerable: 120 (contract) + 300
    # (game bonus) + 3*30 (overtricks) = 510.
    assert row.avg_score == 510.0
    assert row.avg_imp is None  # only one contract -- nothing to compare against
    assert row.avg_mp is None
    # Both identical deals give the same 13-trick outcome, so the whole
    # distribution collapses to one entry at 100%, with that trick count's
    # own score (matching avg_score, since every deal lands on it).
    assert len(row.outcome_distribution) == 1
    entry = row.outcome_distribution[0]
    assert entry.tricks == 13
    assert entry.pct == 100.0
    assert entry.score == 510


def test_analyze_contracts_imp_and_mp_are_none_for_a_single_contract_but_populated_for_two():
    deals = [_pinned_deal()]
    *_, (_, dd_tables) = run_dd_solving(deals)
    better = ContractSpec(level=4, strain=Denom.spades, penalty=Penalty.passed, declarer=Player.south)
    # 7NT by South is not makeable double-dummy the same way (needs the other
    # three suits to run too) -- North/East/West's outside-suit honors block
    # it, so this contract scores far worse than 4S on this exact layout.
    worse = ContractSpec(level=7, strain=Denom.nt, penalty=Penalty.passed, declarer=Player.south)
    rows = analyze_contracts(dd_tables, [better, worse], Vul.none)
    assert rows[0].avg_imp is not None and rows[0].avg_mp is not None
    assert rows[0].avg_score > rows[1].avg_score
    assert rows[0].avg_imp > 0  # better contract shows a positive average IMP
    assert rows[0].avg_mp > 50.0  # and a winning matchpoint percentage
    # Symmetric: the worse contract's numbers mirror the better one's.
    assert rows[1].avg_imp == -rows[0].avg_imp
    assert rows[1].avg_mp == 100.0 - rows[0].avg_mp


def test_imps_and_mps_are_always_from_norths_and_souths_point_of_view():
    # East has every diamond, so 4D by East makes all 13 tricks: a big
    # positive score for EW's side, i.e. a big NEGATIVE one for NS -- worse
    # for NS than 4S by South (a big positive for NS). Comparing the two
    # raw declarer-side scores would call them equal.
    deals = [_pinned_deal()]
    *_, (_, dd_tables) = run_dd_solving(deals)
    ns_contract = ContractSpec(level=4, strain=Denom.spades, penalty=Penalty.passed, declarer=Player.south)
    ew_contract = ContractSpec(level=4, strain=Denom.diamonds, penalty=Penalty.passed, declarer=Player.east)
    rows = analyze_contracts(dd_tables, [ns_contract, ew_contract], Vul.none)
    assert rows[0].avg_score > 0 and rows[1].avg_score > 0  # Score stays declarer-side
    assert rows[0].avg_imp > 0  # NS does far better with the first contract
    assert rows[1].avg_imp == -rows[0].avg_imp
    assert rows[0].avg_mp == 100.0 and rows[1].avg_mp == 0.0


def test_analyze_contracts_passout_is_always_zero_and_needs_no_dd_lookup():
    deals = [_pinned_deal()]
    *_, (_, dd_tables) = run_dd_solving(deals)
    made = ContractSpec(level=4, strain=Denom.spades, penalty=Penalty.passed, declarer=Player.south)
    passout = ContractSpec(level=0)
    rows = analyze_contracts(dd_tables, [made, passout], Vul.none)
    pass_row = rows[1]
    assert pass_row.avg_tricks == 0.0
    assert pass_row.avg_score == 0.0
    assert pass_row.make_rate == 0.0  # by spec, not "always trivially makes"
    assert pass_row.outcome_distribution == [OutcomeDistributionEntry(tricks=0, pct=100.0, score=0)]
    # The made contract still compares normally against the passout's
    # deterministic 0 score.
    assert rows[0].avg_imp is not None and rows[0].avg_imp > 0
    assert rows[0].avg_mp == 100.0


def test_compute_global_events_numeric_average_across_seats():
    deals = [_pinned_deal()]
    # South's 13 spades = 10 HCP; North's 13 hearts = A+K+Q+J = 10 HCP too.
    results = compute_global_events(deals, ("hcp(north)+hcp(south)",))
    assert len(results) == 1
    assert results[0].is_boolean is False
    assert results[0].value == 20.0


def test_compute_global_events_boolean_proportion_across_seats():
    deals = [_pinned_deal(), _pinned_deal()]
    results = compute_global_events(deals, ("hcp(north)+hcp(south)==20",))
    assert results[0].is_boolean is True
    assert results[0].value == 1.0


def test_compute_global_events_skips_blank_lines():
    deals = [_pinned_deal()]
    results = compute_global_events(deals, ("", "  ", "hcp(south)"))
    assert len(results) == 1
    assert results[0].expression == "hcp(south)"


def test_run_simulation_generation_includes_global_event_results():
    request = SimulationRequest(
        known_cards={
            Player.south: frozenset(Card(rank=r, suit=Denom.spades) for r in Rank),
            Player.north: frozenset(NORTH_ALL_HEARTS),
            Player.east: frozenset(EAST_ALL_DIAMONDS),
            Player.west: frozenset(WEST_ALL_CLUBS),
        },
        global_events=("hcp(north)+hcp(south)",),
        num_samples=1,
    )
    sampler = DealSampler()
    *_, (_, result) = run_simulation_generation(request, sampler)
    assert len(result.global_event_results) == 1
    assert result.global_event_results[0].value == 20.0
