import pytest
from endplay.evaluate import hcp
from endplay.types import Deal

from backend.app.domain.errors import DealGenerationError
from backend.app.domain.sampler import DealSampler

# North holds all 13 spades, South all 13 hearts (fixed/known); East/West are
# left empty in the predeal so generate_deals fills them from the remaining
# 26 cards (diamonds + clubs).
FIXED_PREDEAL = "N:AKQJT98765432... ... .AKQJT98765432.. ..."


def make_predeal() -> Deal:
    return Deal(FIXED_PREDEAL)


def test_sample_preserves_fixed_north_south_hands():
    result = DealSampler().sample(make_predeal(), [], num_samples=5)
    assert len(result.deals) == 5
    assert result.warning is None
    for deal in result.deals:
        assert str(deal.north) == "AKQJT98765432..."
        assert str(deal.south) == ".AKQJT98765432.."
        assert len(deal.east) == 13
        assert len(deal.west) == 13


def test_sample_respects_suit_length_constraint():
    result = DealSampler().sample(
        make_predeal(), ["clubs(east) >= 8"], num_samples=10
    )
    for deal in result.deals:
        assert len(deal.east.clubs) >= 8


def test_sample_respects_hcp_constraint():
    result = DealSampler().sample(make_predeal(), ["hcp(west) >= 10"], num_samples=10)
    for deal in result.deals:
        assert hcp(deal.west) >= 10


def test_sample_falls_back_to_predeal_only_when_constraints_are_unsatisfiable():
    # clubs(east)==13 and diamonds(east)==13 can't both hold (26 cards for
    # one 13-card hand) -- genuinely unsatisfiable, so this should fall back
    # to random deals consistent with just the predeal (N/S fixed hands),
    # with a warning, rather than raising.
    result = DealSampler().sample(
        make_predeal(),
        ["clubs(east) == 13", "diamonds(east) == 13"],
        num_samples=5,
        max_attempts=500,
    )
    assert len(result.deals) == 5
    assert result.warning is not None
    assert "known cards" in result.warning
    for deal in result.deals:
        assert str(deal.north) == "AKQJT98765432..."
        assert str(deal.south) == ".AKQJT98765432.."


def test_sample_raises_if_even_predeal_only_generation_fails(monkeypatch):
    # Defensive-fallback-also-fails path -- essentially unreachable with a
    # real (non-contradictory) predeal, so forced via monkeypatch.
    sampler = DealSampler()
    monkeypatch.setattr(sampler, "_generate", lambda *a, **k: [])
    with pytest.raises(DealGenerationError):
        sampler.sample(make_predeal(), ["clubs(east) == 13"], num_samples=5)


def test_sample_warns_when_fewer_than_requested_are_found():
    # ~20% of random deals satisfy this, so a tiny attempt budget reliably
    # finds some but not all of a much larger request.
    result = DealSampler().sample(
        make_predeal(),
        ["clubs(east) >= 8"],
        num_samples=1000,
        max_attempts=100,
    )
    assert 0 < len(result.deals) < 1000
    assert result.warning is not None
    # Denominator is max_attempts (how many candidates were actually tried),
    # not num_samples (how many were wanted) -- per feedback, "x/1000" read
    # as if 1000 were the pool size searched, when the real budget was 100.
    assert f"out of {100}" in result.warning
    assert "1000" not in result.warning
    assert str(len(result.deals)) in result.warning


def test_sample_warning_uses_singular_deal_for_exactly_one():
    # A near-impossible constraint against a tiny attempt budget reliably
    # finds 0 or 1 -- retry with a slightly different seed-independent
    # constraint isn't practical here, so this pins down the wording
    # directly instead of depending on actually finding exactly 1.
    from backend.app.domain.sampler import _too_few_deals_warning

    assert _too_few_deals_warning(1, 500) == "only found 1 deal consistent with these constraints out of 500"
    assert _too_few_deals_warning(0, 500) == "only found 0 deals consistent with these constraints out of 500"
    assert _too_few_deals_warning(3, 500) == "only found 3 deals consistent with these constraints out of 500"


def test_sample_rejects_non_positive_num_samples():
    with pytest.raises(ValueError):
        DealSampler().sample(make_predeal(), [], num_samples=0)
