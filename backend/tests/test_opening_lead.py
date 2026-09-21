from endplay.types import Denom

from backend.app.domain.constraints import SeatConstraints, SuitLengthRange
from backend.app.domain.opening_lead import build_opening_lead_request, run_opening_lead_analysis
from backend.app.domain.sampler import DealSampler
from backend.app.domain.solver import DDSolver

# South holds every spade (trump), so whenever South leads a spade it's
# unbeatable and South+North (the defense) wins all 13 tricks no matter what
# anyone else plays. North/East/West are pinned to one full outside suit
# each via suit-length constraints, so the deal is fully determined and the
# correct answer is hand-verifiable by inspection, same technique as
# test_solver.py's KNOWN_DEAL_PBN.
SOUTH_ALL_SPADES = "AKQJT98765432..."


def _fully_determined_request(level: int = 3, num_samples: int = 3):
    north = SeatConstraints(suit_lengths={Denom.hearts: SuitLengthRange(min=13, max=13)})
    east = SeatConstraints(suit_lengths={Denom.diamonds: SuitLengthRange(min=13, max=13)})
    west = SeatConstraints(suit_lengths={Denom.clubs: SuitLengthRange(min=13, max=13)})
    return build_opening_lead_request(
        south_hand=SOUTH_ALL_SPADES,
        trump=Denom.spades,
        level=level,
        north_constraints=north,
        east_constraints=east,
        west_constraints=west,
        num_samples=num_samples,
    )


def test_known_all_spade_trump_hand_the_defense_wins_every_trick():
    request = _fully_determined_request(level=1)  # defense needs 8-1=7 tricks to set; wins all 13
    *_, (_, result) = run_opening_lead_analysis(request, DealSampler(), DDSolver())
    assert result.sample_count == 3
    assert len(result.leads) == 13  # every spade is a legal, equally-good opening lead
    for lead in result.leads:
        assert lead.avg_tricks == 13.0
        assert lead.make_pct == 100.0
        assert lead.trick_distribution == {13: 100.0}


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


def test_progress_is_reported_before_the_final_result():
    request = _fully_determined_request(num_samples=3)
    items = list(run_opening_lead_analysis(request, DealSampler(), DDSolver()))
    kinds = [kind for kind, _ in items]
    assert kinds[-1] == "done"
    assert "progress" in kinds
