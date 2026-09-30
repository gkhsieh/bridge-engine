import numpy as np
import pytest
from endplay.evaluate import hcp
from endplay.types import Card, Deal, Denom, Player, Rank

from backend.app.domain import fast_sampler as fs
from backend.app.domain.constraints import compile_fragment
from backend.app.domain.sampler import DealSampler

# Fragments the vectorized evaluator claims to support -- each is checked
# below against endplay's own evaluator on the same random deals, since the
# vectorized version is a from-scratch reimplementation of their meaning.
VECTORIZED_FRAGMENTS = [
    "hcp(north) >= 15 and hcp(north) <= 17",
    "(shape(north, any 4333 + any 4432 + any 5332))",
    "(shape(south, any 5422 + any 6322))",
    "shape(north, 5xxx - any 5332)",
    "shape(north, 4441 + any 5xxx)",
    "clubs(south) == 6",
    "hcp(north) + hcp(south) >= 28",
    "hcp(north, spades) + hcp(south, hearts) > 6",
    "hascard(west, KS)",
    "top3(west, hearts) >= 2",
    "controls(east) >= 4",
    "control(east, spades) == 2",
    "aces(north) + kings(north) == 3",
    "pt5(south) >= 2",
    "c13(north) > 5",
    "hearts(east) > spades(east) ? 1 : 0",
    "not (clubs(west) >= 3 or diamonds(west) == 0)",
    "hcp(west) != 10 && spades(west) * 2 < 9",
]


def _random_owner(rows: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    owner = np.tile(np.repeat(np.arange(4, dtype=np.int8), 13), (rows, 1))
    rng.permuted(owner, axis=1, out=owner)
    return owner


def _deal_from_owner(row: np.ndarray) -> Deal:
    deal = Deal()
    for seat, player in enumerate(Player):
        deal[player].extend([fs._ALL_CARDS[i] for i in np.flatnonzero(row == seat)])
    return deal


@pytest.mark.parametrize("fragment", VECTORIZED_FRAGMENTS)
def test_vectorized_evaluation_matches_endplays_own_evaluator(fragment):
    vectorized = fs.compile_vectorized(fragment)
    assert vectorized is not None
    owner = _random_owner(400)
    mask = vectorized(owner)
    lam = compile_fragment(fragment)
    for i in range(len(owner)):
        assert bool(lam(_deal_from_owner(owner[i]))) == bool(mask[i]), (fragment, i)


# The position macros are built from SUMS of hascard() booleans -- Python
# counts True+True as 2, numpy's bool+bool is a logical OR -- so these must
# agree with endplay's evaluator too, not just the simple functions above.
MACRO_TEXTS = [
    "NTlead(H6)",
    "NTlead(H2)",
    "suitlead(H6)",
    "fourth(H4)",
    "thirdfifth(H6)",
    "secondfourth(H9)",
    "lowest(H5)",
    "highest(HK)",
    "keycards(clubs) >= 3",
    "stopper(hearts)",
]


@pytest.mark.parametrize("text", MACRO_TEXTS)
def test_vectorized_macro_expansions_match_endplays_own_evaluator(text):
    from endplay.types import Player

    from backend.app.domain.constraints import substitute_seat

    fragment = substitute_seat(text, Player.west)
    vectorized = fs.compile_vectorized(fragment)
    assert vectorized is not None
    owner = _random_owner(1500, seed=7)
    mask = vectorized(owner)
    lam = compile_fragment(fragment)
    for i in range(len(owner)):
        assert bool(lam(_deal_from_owner(owner[i]))) == bool(mask[i]), (text, i)
    assert mask.any()  # a mask that never fires would make this comparison vacuous


@pytest.mark.parametrize("fragment", ["losers(north) <= 6", "cccc(north) > 10", "hcp(north) / 2 > 3"])
def test_unsupported_fragments_are_not_vectorized(fragment):
    assert fs.compile_vectorized(fragment) is None


def test_sampled_deals_satisfy_every_constraint_and_are_complete():
    fragments = ["hcp(north) >= 15 and hcp(north) <= 17", "clubs(south) >= 5"]
    deals = fs.sample_deals(Deal(), fragments, 20, 1_000_000)
    assert len(deals) == 20
    for deal in deals:
        assert 15 <= hcp(deal.north) <= 17
        assert len(deal.south.clubs) >= 5
        assert all(len(deal[p]) == 13 for p in Player)
        assert len({c for p in Player for c in deal[p]}) == 52


def test_predealt_cards_are_kept_and_the_rest_dealt_around_them():
    predeal = Deal()
    predeal.north = "AK92.QJ3.T84.K75"
    deals = fs.sample_deals(predeal, ["hcp(south) >= 8"], 10, 1_000_000)
    assert len(deals) == 10
    for deal in deals:
        assert set(deal.north) == set(predeal.north)
        assert hcp(deal.south) >= 8
        assert all(len(deal[p]) == 13 for p in Player)


def test_unsupported_fragments_are_still_enforced_via_the_exact_check():
    # Only "hcp(north) >= 12" can be vectorized; the losers() term can't,
    # and must still hold on every returned deal.
    from endplay.evaluate import losers

    fragments = ["hcp(north) >= 12", "losers(north) <= 7"]
    deals = fs.sample_deals(Deal(), fragments, 10, 1_000_000)
    assert len(deals) == 10
    for deal in deals:
        assert hcp(deal.north) >= 12
        assert losers(deal.north) <= 7


def test_all_unsupported_fragments_fall_back_to_endplay():
    deals = fs.sample_deals(Deal(), ["losers(north) <= 6"], 5, 200_000)
    assert len(deals) == 5


def test_stops_at_max_attempts_and_returns_what_it_found():
    # A void in every suit is impossible -- nothing can ever match.
    deals = fs.sample_deals(Deal(), ["spades(north) + hearts(north) + diamonds(north) + clubs(north) == 12"], 5, 10_000)
    assert deals == []


def test_fully_predealt_deal_is_returned_as_is():
    predeal = Deal()
    predeal.north = "AKQJT98765432..."
    predeal.east = ".AKQJT98765432.."
    predeal.south = "..AKQJT98765432."
    predeal.west = "...AKQJT98765432"
    deals = fs.sample_deals(predeal, ["hcp(north) == 10"], 3, 1_000)
    assert len(deals) == 3


def test_iter_sample_deals_reports_progress_then_done():
    kinds = [kind for kind, _ in fs.iter_sample_deals(Deal(), ["hcp(north) >= 10"], 5, 100_000)]
    assert kinds[-1] == "done"
    assert set(kinds[:-1]) <= {"progress"}


def test_sampler_iter_reports_found_out_of_requested():
    events = list(DealSampler().sample_without_fallback_iter(Deal(), ["hcp(north) >= 10"], 5, 100_000))
    assert events[-1][0] == "done"
    assert len(events[-1][1].deals) == 5
    assert 5 <= events[-1][1].attempts <= 100_000
    assert all(payload == (found, 5) for kind, payload in events[:-1] for found in [payload[0]])
