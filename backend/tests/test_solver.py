from endplay.types import Card, Deal, Denom, Player, Rank

from backend.app.domain.solver import SOLVE_BATCH_SIZE, DDSolver

# North holds every spade (trump), so whenever spades are led North's card is
# unbeatable and NS wins all 13 tricks no matter what anyone else plays.
# East/South/West each hold a full outside suit so every non-North play is
# forced (void in spades, so any card is "legal," but nothing they hold can
# ever beat a spade). This makes the correct answer hand-verifiable by
# inspection rather than by trusting the solver.
KNOWN_DEAL_PBN = "N:AKQJT98765432... .AKQJT98765432.. ..AKQJT98765432. ...AKQJT98765432"


def test_solve_known_all_spade_trump_hand_wins_every_trick():
    deal = Deal(KNOWN_DEAL_PBN)
    suggestions = DDSolver().solve(
        sampled_deals=[deal],
        play_history=[],
        trump=Denom.spades,
        first=Player.north,
        ns_tricks_won=0,
        tricks_needed=13,
    )
    assert len(suggestions) == 13  # every spade is a legal, equally-good opening lead
    for s in suggestions:
        assert s.avg_tricks == 13.0
        assert s.make_pct == 100.0
        assert s.trick_distribution == {13: 100.0}


def test_solve_trick_distribution_sums_to_100_across_samples():
    deal = Deal(KNOWN_DEAL_PBN)
    suggestions = DDSolver().solve(
        sampled_deals=[deal, deal, deal],
        play_history=[],
        trump=Denom.spades,
        first=Player.north,
        ns_tricks_won=0,
        tricks_needed=13,
    )
    for s in suggestions:
        assert s.trick_distribution == {13: 100.0}
        assert sum(s.trick_distribution.values()) == 100.0


def test_solve_replays_play_history_before_solving():
    # North leads a spade and East (void in spades) discards a heart; it's
    # now South's turn mid-trick. Replaying should land solve_board on South
    # (declarer's side), and since North's remaining spades are still all
    # unbeatable, the outcome is unchanged: 13 future tricks for NS from here.
    deal = Deal(KNOWN_DEAL_PBN)
    play_history = [
        Card(rank=Rank.R2, suit=Denom.spades),
        Card(rank=Rank.R2, suit=Denom.hearts),
    ]
    suggestions = DDSolver().solve(
        sampled_deals=[deal],
        play_history=play_history,
        trump=Denom.spades,
        first=Player.north,
        ns_tricks_won=0,
        tricks_needed=13,
    )
    assert len(suggestions) == 13  # South's 13 diamonds are all legal (void in spades)
    for s in suggestions:
        assert s.avg_tricks == 13.0
        assert s.make_pct == 100.0


def test_iter_solve_yields_progress_per_batch_then_final_suggestions():
    # Solving now goes through DDS's own batched, multi-threaded
    # solve_all_boards (up to SOLVE_BATCH_SIZE boards per native call)
    # instead of one solve_board call per deal, so progress advances once
    # per batch rather than once per deal -- more deals than one batch
    # holds should yield more than one progress tick.
    total = SOLVE_BATCH_SIZE + 3
    deals = [Deal(KNOWN_DEAL_PBN) for _ in range(total)]
    items = list(
        DDSolver().iter_solve(
            sampled_deals=deals,
            play_history=[],
            trump=Denom.spades,
            first=Player.north,
            ns_tricks_won=0,
            tricks_needed=13,
        )
    )
    progress_items, final = items[:-1], items[-1]
    assert progress_items == [(SOLVE_BATCH_SIZE, total), (total, total)]
    assert isinstance(final, list)
    assert len(final) == 13
    assert all(s.avg_tricks == 13.0 for s in final)


def test_iter_solve_single_batch_yields_one_progress_tick():
    deals = [Deal(KNOWN_DEAL_PBN), Deal(KNOWN_DEAL_PBN), Deal(KNOWN_DEAL_PBN)]
    items = list(
        DDSolver().iter_solve(
            sampled_deals=deals,
            play_history=[],
            trump=Denom.spades,
            first=Player.north,
            ns_tricks_won=0,
            tricks_needed=13,
        )
    )
    progress_items, final = items[:-1], items[-1]
    assert progress_items == [(3, 3)]
    assert isinstance(final, list)
    assert len(final) == 13
    assert all(s.avg_tricks == 13.0 for s in final)


def test_iter_solve_include_totals_is_distinguishable_from_progress_ticks():
    # Regression test: the terminal item with include_totals=True must not
    # collide with a (completed, total) progress tick by type -- both were
    # plain tuples in an earlier version of this method, which made every
    # progress tick get misread as the final result (opening_lead.py's own
    # "done" event fired immediately, with no progress reported at all).
    deals = [Deal(KNOWN_DEAL_PBN), Deal(KNOWN_DEAL_PBN), Deal(KNOWN_DEAL_PBN)]
    items = list(
        DDSolver().iter_solve(
            sampled_deals=deals,
            play_history=[],
            trump=Denom.spades,
            first=Player.north,
            ns_tricks_won=0,
            tricks_needed=13,
            include_totals=True,
        )
    )
    progress_items, final = items[:-1], items[-1]
    assert progress_items == [(3, 3)]
    assert isinstance(final, dict)
    assert len(final["suggestions"]) == 13
    assert all(s.avg_tricks == 13.0 for s in final["suggestions"])
    assert set(final["totals"].keys()) == {s.card for s in final["suggestions"]}
    assert all(len(totals) == 3 for totals in final["totals"].values())
