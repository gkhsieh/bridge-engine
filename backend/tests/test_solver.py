from endplay.types import Card, Deal, Denom, Player, Rank

from backend.app.domain.solver import DDSolver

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


def test_iter_solve_yields_progress_then_final_suggestions():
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
    assert progress_items == [(1, 3), (2, 3), (3, 3)]
    assert isinstance(final, list)
    assert len(final) == 13
    assert all(s.avg_tricks == 13.0 for s in final)
