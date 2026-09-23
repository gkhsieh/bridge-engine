from endplay.types import Card, Denom, Player, Rank

from backend.app.api.schemas import card_to_str
from backend.app.domain.constraints import SeatConstraints
from backend.app.domain.opening_lead import build_opening_lead_request, run_opening_lead_analysis
from backend.app.domain.sampler import DealSampler
from backend.app.domain.solver import DDSolver

# South holds every spade (trump), so whenever South leads a spade it's
# unbeatable and South+North (the defense) wins all 13 tricks no matter what
# anyone else plays. North/East/West are pinned to one full outside suit
# each via KNOWN CARDS (not suit-length constraints -- generate_deals'
# rejection sampling essentially never finds a deal satisfying three
# simultaneous "exactly this suit" constraints by pure chance within any
# reasonable attempt budget, confirmed directly: it silently fell back to
# ignoring them and returning genuinely random deals every time, which only
# went unnoticed because South's complete spade holding makes the
# avg_tricks/make_pct assertions below true regardless of how the other 39
# cards are distributed. Known-card pinning leaves generate_deals nothing
# left to search for -- the whole 52-card deal is already fully specified --
# so it's both deterministic and fast, same technique as
# test_solver.py's KNOWN_DEAL_PBN.
SOUTH_ALL_SPADES = "AKQJT98765432..."
NORTH_ALL_HEARTS = [Card(rank=r, suit=Denom.hearts) for r in Rank]
EAST_ALL_DIAMONDS = [Card(rank=r, suit=Denom.diamonds) for r in Rank]
WEST_ALL_CLUBS = [Card(rank=r, suit=Denom.clubs) for r in Rank]


def _fully_determined_request(level: int = 3, num_samples: int = 3):
    return build_opening_lead_request(
        south_hand=SOUTH_ALL_SPADES,
        trump=Denom.spades,
        level=level,
        north_constraints=SeatConstraints(),
        east_constraints=SeatConstraints(),
        west_constraints=SeatConstraints(),
        num_samples=num_samples,
        north_known_cards=NORTH_ALL_HEARTS,
        east_known_cards=EAST_ALL_DIAMONDS,
        west_known_cards=WEST_ALL_CLUBS,
    )


def test_known_all_spade_trump_hand_the_defense_wins_every_trick():
    request = _fully_determined_request(level=1)  # defense needs 8-1=7 tricks to set; wins all 13
    *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())
    assert result.sample_count == 3
    assert result.warning is None  # genuinely satisfied, not a fallback to random deals
    # All 13 spades are one continuous touching run (A down to 2, nothing
    # missing between any of them), so they're all DD-equivalent and
    # collapse to a single representative row: the ace.
    assert len(result.leads) == 1
    assert card_to_str(result.leads[0].card) == "SA"
    for lead in result.leads:
        assert lead.avg_tricks == 13.0
        assert lead.make_pct == 100.0
        assert lead.trick_distribution == {13: 100.0}
    # All 13 spades belong to the ace's equivalence class.
    ace = result.leads[0].card
    assert {card_to_str(c) for c in result.equivalent_cards[ace]} == {
        f"S{r}" for r in ("A", "K", "Q", "J", "T", "9", "8", "7", "6", "5", "4", "3", "2")
    }


# South's hand from a real user bug report: T532 spades, QJ98532 hearts, a
# singleton diamond 3, a singleton club 2. Hand-verifiable equivalence
# classes (a maximal run of touching -- consecutive-rank -- cards South
# holds in a suit): spades {T} / {5} / {3,2}; hearts {Q,J} / {9,8} / {5} /
# {3,2}; diamonds {3}; clubs {2} -- 9 classes total from 13 cards.
EQUIVALENCE_TEST_HAND = "T532.QJ98532.3.2"


def test_equivalent_cards_collapse_to_a_single_representative_row():
    request = build_opening_lead_request(
        south_hand=EQUIVALENCE_TEST_HAND,
        trump=Denom.nt,
        level=3,
        north_constraints=SeatConstraints(),
        east_constraints=SeatConstraints(),
        west_constraints=SeatConstraints(),
        num_samples=3,
    )
    *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())
    leads = {card_to_str(lead.card) for lead in result.leads}
    assert len(result.leads) == 9
    assert leads == {"ST", "S5", "S3", "HQ", "H9", "H5", "H3", "D3", "C2"}

    by_card = {card_to_str(lead.card): lead.card for lead in result.leads}
    def equiv(card_str):
        return {card_to_str(c) for c in result.equivalent_cards[by_card[card_str]]}

    assert equiv("ST") == {"ST"}
    assert equiv("S5") == {"S5"}
    assert equiv("S3") == {"S3", "S2"}
    assert equiv("HQ") == {"HQ", "HJ"}
    assert equiv("H9") == {"H9", "H8"}
    assert equiv("H5") == {"H5"}
    assert equiv("H3") == {"H3", "H2"}
    assert equiv("D3") == {"D3"}
    assert equiv("C2") == {"C2"}


TOP_RANKS = (Rank.RA, Rank.RK, Rank.RQ, Rank.RJ, Rank.RT)


def test_holding_impacts_are_one_row_per_literal_card_not_dd_equivalence_grouped():
    # South holds every spade, North every heart, East every diamond, West
    # every club (see _fully_determined_request) -- so every one of the
    # unseen honors is deterministically held by exactly one seat, giving an
    # exact, hand-verifiable expectation for every single (seat, card) cell.
    # Per feedback, holding_impacts must have one row per literal card (e.g.
    # the king and queen of a suit are separate rows, unlike South's own
    # candidate leads, which DO collapse DD-equivalent cards together), and
    # is restricted to the honors (A/K/Q/J/T) -- South's own spade honors are
    # all South's, so the only unseen honors are hearts/diamonds/clubs'
    # A/K/Q/J/T: 5 ranks x 3 suits x 3 seats = 45, confirmed here directly by
    # counting rows, not just checking a few cards.
    request = _fully_determined_request(level=1, num_samples=3)
    *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())

    # Only one lead survives equivalence-filtering here (the ace of spades
    # represents all 13 touching spades), so both "optimal" cards -- by
    # set% (IMPs) and by avg_tricks (MPs) -- necessarily agree on it.
    assert card_to_str(result.optimal_set_card) == "SA"
    assert card_to_str(result.optimal_tricks_card) == "SA"

    assert len(result.holding_impacts) == 5 * 3 * 3

    by_seat_card = {
        (seat_char, card_to_str(hi.card)): hi
        for hi in result.holding_impacts
        for seat_char in [{Player.north: "N", Player.east: "E", Player.west: "W"}[hi.seat]]
    }
    assert len(by_seat_card) == 5 * 3 * 3  # every (seat, card) pair is distinct -- no accidental grouping
    assert all(card_str[0] != "S" for _, card_str in by_seat_card.keys())  # South's own spade honors excluded
    assert all(card_str[1] in "AKQJT" for _, card_str in by_seat_card.keys())  # restricted to honors

    for rank in TOP_RANKS:
        heart, diamond, club = card_to_str(Card(rank=rank, suit=Denom.hearts)), \
            card_to_str(Card(rank=rank, suit=Denom.diamonds)), card_to_str(Card(rank=rank, suit=Denom.clubs))
        # North holds every heart, no diamonds or clubs; East the reverse for
        # diamonds; West the reverse for clubs -- all fully deterministic.
        assert by_seat_card[("N", heart)].matching_count == 3
        assert by_seat_card[("N", diamond)].matching_count == 0
        assert by_seat_card[("N", club)].matching_count == 0
        assert by_seat_card[("E", diamond)].matching_count == 3
        assert by_seat_card[("E", heart)].matching_count == 0
        assert by_seat_card[("W", club)].matching_count == 3
        assert by_seat_card[("W", heart)].matching_count == 0
        # South's complete spade-trump holding sets the contract regardless
        # of who holds what elsewhere, so every conditional subset still
        # sets 100% of the time, same as the blind rate -- zero delta
        # everywhere, not just for the cards that happen to be held.
        assert by_seat_card[("N", heart)].sets_matching_count == 3
        assert by_seat_card[("E", diamond)].sets_matching_count == 3
        assert by_seat_card[("W", club)].sets_matching_count == 3
        # Same reasoning for tricks_matching_sum (the MPs/avg-tricks side):
        # every deal in the matching subset takes exactly 13 tricks, so the
        # sum over `matching_count` deals is just matching_count * 13.
        assert by_seat_card[("N", heart)].tricks_matching_sum == 3 * 13
        assert by_seat_card[("E", diamond)].tricks_matching_sum == 3 * 13
        assert by_seat_card[("W", club)].tricks_matching_sum == 3 * 13
        assert by_seat_card[("N", diamond)].tricks_matching_sum == 0  # matching_count is 0 here


def test_set_pct_reflects_the_defenses_required_trick_count():
    # Winning all 13 tricks always clears any defensive target from 1-13,
    # so make_pct (interpreted as set%) should be 100 regardless of level.
    for level in (1, 4, 7):
        request = _fully_determined_request(level=level)
        *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())
        assert all(lead.make_pct == 100.0 for lead in result.leads)


def test_tricks_needed_for_defense_is_eight_minus_level():
    request = build_opening_lead_request(
        south_hand=SOUTH_ALL_SPADES,
        trump=Denom.spades,
        level=4,
        north_constraints=SeatConstraints(),
        east_constraints=SeatConstraints(),
        west_constraints=SeatConstraints(),
        num_samples=10,
    )
    assert request.tricks_needed_for_defense == 4


def test_seat_suit_and_hcp_stats_are_hand_verifiable():
    # North holds all 13 hearts, East all 13 diamonds, West all 13 clubs --
    # so each seat's expected length is 13 in exactly one suit and 0 in the
    # other three, and each seat's expected HCP is exactly 10 (AKQJ of
    # their one suit), with zero variance (every sample is identical).
    request = _fully_determined_request(num_samples=5)
    *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())

    by_seat_suit = {(s.seat, s.suit): s for s in result.suit_stats}
    assert by_seat_suit[(Player.north, Denom.hearts)].expected == 13.0
    assert by_seat_suit[(Player.north, Denom.hearts)].distribution == {13: 100.0}
    assert by_seat_suit[(Player.north, Denom.spades)].expected == 0.0
    assert by_seat_suit[(Player.east, Denom.diamonds)].expected == 13.0
    assert by_seat_suit[(Player.west, Denom.clubs)].expected == 13.0

    by_seat = {h.seat: h for h in result.hcp_stats}
    assert set(by_seat) == {Player.north, Player.east, Player.west}
    for seat in (Player.north, Player.east, Player.west):
        assert by_seat[seat].expected == 10.0
        assert by_seat[seat].distribution == {10: 100.0}


def test_progress_is_reported_before_the_final_result():
    request = _fully_determined_request(num_samples=3)
    items = list(run_opening_lead_analysis(request, DealSampler(), DDSolver()))
    kinds = [kind for kind, _ in items]
    assert kinds[-1] == "done"
    assert "progress" in kinds
