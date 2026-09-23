"""Tests for routes_opening_lead.py's "simulate more" batch-merging logic --
_merge_batch specifically, since it was previously untested at the API
layer entirely (backend/tests/test_opening_lead.py only exercises the
domain layer, run_opening_lead_analysis, for a single unmerged batch)."""
from endplay.types import Card, Deal, Denom, Rank

from backend.app.api.routes_opening_lead import _merge_batch
from backend.app.domain.opening_lead import OpeningLeadRequest, OpeningLeadResult
from backend.app.domain.solver import CardSuggestion

SA = Card(rank=Rank.RA, suit=Denom.spades)
HK = Card(rank=Rank.RK, suit=Denom.hearts)

# South holds only SA and HK as "real" honors (plus low spot cards forming
# their own separate, irrelevant equivalence groups) -- see the deal built
# below for the full 52-card layout.
SOUTH_HAND = "A.K.98765432.432"


def _batch2_deal() -> Deal:
    # North holds every remaining unseen spade/heart honor; East and West
    # split the remaining diamond/club honors -- doesn't need to be a
    # "realistic" bidding-consistent deal, just a structurally valid 52-card
    # one so compute_holding_impacts (called inside _merge_batch) has real
    # Deal objects to check `card in hand` against.
    deal = Deal()
    deal.south = SOUTH_HAND
    deal.north = "KQJT98765432.2.."
    deal.east = ".AQJT98765.AKQ.A"
    deal.west = ".43.JT.KQJT98765"
    return deal


def _request() -> OpeningLeadRequest:
    return OpeningLeadRequest(
        south_hand=SOUTH_HAND,
        trump=Denom.nt,
        tricks_needed_for_defense=7,
        fragments=(),
        num_samples=1,
    )


def test_optimal_card_is_derived_from_merged_leads_not_the_latest_batch_alone():
    # Regression test for a real bug: "simulate more" changed which lead the
    # MAIN table highlighted as best (correctly weighted-merged across
    # batches), but the holding-sensitivity table kept referencing whatever
    # was optimal in just the LATEST batch's own, unmerged analysis --
    # visibly wrong once a small new batch's noise disagreed with a much
    # larger already-accumulated sample.
    #
    # prev (batch 1, already accumulated): 100 samples, SA clearly better
    # than HK (80% vs 50% set-rate, 8.0 vs 5.0 avg tricks).
    prev = {
        "leads": [
            {"card": "SA", "avg_tricks": 8.0, "make_pct": 80.0, "trick_distribution": {"8": 100.0}, "equivalent_cards": ["SA"]},
            {"card": "HK", "avg_tricks": 5.0, "make_pct": 50.0, "trick_distribution": {"5": 100.0}, "equivalent_cards": ["HK"]},
        ],
        "sample_count": 100,
        "suit_stats": [],
        "hcp_stats": [],
        # A pre-existing accumulated cell (North holding the king of spades)
        # to confirm the merge correctly ACCUMULATES here rather than
        # discarding it -- the true merged-optimal card (SA) doesn't
        # actually change across this merge, only batch 2's own naive local
        # pick would (wrongly) look different.
        "holding_impacts": [
            {"seat": "N", "card": "SK", "matching_count": 50, "sets_matching_count": 40, "tricks_matching_sum": 400, "total_deals": 100},
        ],
        "optimal_set_card": "SA",
        "optimal_tricks_card": "SA",
    }

    # payload (batch 2, just sampled): only 10 samples, and -- taken
    # entirely on its own -- HK looks better than SA (90% vs 60%, 9.0 vs
    # 6.0). This is exactly the shape of data the old code used directly
    # (payload.optimal_set_card/optimal_tricks_card, computed from this
    # batch alone) instead of re-deriving from the properly weighted merge.
    payload = OpeningLeadResult(
        leads=[
            CardSuggestion(card=SA, avg_tricks=6.0, make_pct=60.0, trick_distribution={6: 100.0}),
            CardSuggestion(card=HK, avg_tricks=9.0, make_pct=90.0, trick_distribution={9: 100.0}),
        ],
        sample_count=10,
        equivalent_cards={SA: [SA], HK: [HK]},
        optimal_set_card=HK,  # batch 2's own (wrong, once merged) local pick
        optimal_tricks_card=HK,
        sampled_deals=[_batch2_deal()],
        totals={SA: [8], HK: [5]},
    )

    new_state = _merge_batch(prev, payload, _request())

    # Weighted merge: SA = (80*100 + 60*10)/110 = 78.18%, HK = (50*100 +
    # 90*10)/110 = 53.6% -- SA is still clearly the true best, even though
    # batch 2 alone said otherwise. Same story for avg_tricks (7.82 vs
    # 5.36). The fix is exactly this: use the MERGED numbers, not batch 2's
    # own isolated view.
    assert new_state["optimal_set_card"] == "SA"
    assert new_state["optimal_tricks_card"] == "SA"

    # Since the TRUE optimal card didn't change (SA before, SA after), the
    # pre-existing North/SK cell must ACCUMULATE (plain addition), not reset
    # -- North holds SK in the one new deal, and SA's per-deal outcome (8
    # tricks, i.e. >=7 needed) sets the contract, so this batch contributes
    # matching_count=1, sets_matching_count=1, tricks_matching_sum=8.
    sk_north = next(
        hi for hi in new_state["holding_impacts"] if hi["seat"] == "N" and hi["card"] == "SK"
    )
    assert sk_north["matching_count"] == 51
    assert sk_north["sets_matching_count"] == 41
    assert sk_north["tricks_matching_sum"] == 408
    assert sk_north["total_deals"] == 101

    sk_north_out = next(
        hi for hi in new_state["holding_impacts_out"] if hi["seat"] == "N" and hi["card"] == "SK"
    )
    assert sk_north_out["holding_pct"] == 100.0 * 51 / 101
    assert sk_north_out["conditional_set_pct"] == 100.0 * 41 / 51
    assert sk_north_out["conditional_avg_tricks"] == 408 / 51


def test_holding_impacts_reset_when_the_merged_optimal_card_actually_changes():
    # Companion case: here the true merged-optimal card DOES change (a
    # landslide batch 2 flips the weighted average), so the accumulated
    # holding_impacts -- computed relative to the OLD optimal card -- can no
    # longer be summed against a new batch computed relative to a DIFFERENT
    # card, and must be discarded instead of silently mixed together.
    prev = {
        "leads": [
            {"card": "SA", "avg_tricks": 6.0, "make_pct": 51.0, "trick_distribution": {"6": 100.0}, "equivalent_cards": ["SA"]},
            {"card": "HK", "avg_tricks": 5.0, "make_pct": 49.0, "trick_distribution": {"5": 100.0}, "equivalent_cards": ["HK"]},
        ],
        "sample_count": 10,
        "suit_stats": [],
        "hcp_stats": [],
        "holding_impacts": [
            {"seat": "N", "card": "SK", "matching_count": 5, "sets_matching_count": 3, "tricks_matching_sum": 30, "total_deals": 10},
        ],
        "optimal_set_card": "SA",
        "optimal_tricks_card": "SA",
    }
    payload = OpeningLeadResult(
        leads=[
            CardSuggestion(card=SA, avg_tricks=2.0, make_pct=5.0, trick_distribution={2: 100.0}),
            CardSuggestion(card=HK, avg_tricks=9.0, make_pct=95.0, trick_distribution={9: 100.0}),
        ],
        sample_count=1000,
        equivalent_cards={SA: [SA], HK: [HK]},
        optimal_set_card=HK,
        optimal_tricks_card=HK,
        sampled_deals=[_batch2_deal()],
        totals={SA: [2], HK: [9]},
    )

    new_state = _merge_batch(prev, payload, _request())

    assert new_state["optimal_set_card"] == "HK"
    assert new_state["optimal_tricks_card"] == "HK"

    # North's SK cell must NOT include the stale prev entry (computed
    # relative to SA) -- only this batch's own (relative to the now-correct
    # HK) contributes. North holds SK in the one deal, HK's per-deal outcome
    # is 9 tricks (>=7, sets), so matching_count=1, sets_matching_count=1 --
    # NOT 5+1=6 or 3+1=4, which would mean the stale SA-relative data leaked
    # through.
    sk_north = next(
        hi for hi in new_state["holding_impacts"] if hi["seat"] == "N" and hi["card"] == "SK"
    )
    assert sk_north["matching_count"] == 1
    assert sk_north["sets_matching_count"] == 1
    assert sk_north["tricks_matching_sum"] == 9
    assert sk_north["total_deals"] == 1
