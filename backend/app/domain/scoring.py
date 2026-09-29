"""Duplicate bridge scoring, IMPs, and matchpoints for Simulation mode.

Duplicate score itself isn't reimplemented here -- endplay already vendors
a complete, correct WBF/ACBL scoring table as endplay.types.Contract.score
(passed/doubled/redoubled undertricks by vulnerability, trick score,
game/slam bonuses, insult bonus, overtrick values), just unused anywhere
else in this app. Its sign convention (positive = declarer's side scored,
negative = defenders scored) is exactly what Simulation mode's "Score"
column wants, so score_contract below is a thin wrapper, not a
reimplementation.

IMPs and matchpoints, on the other hand, don't exist anywhere in this app
or in endplay (its own constraint-DSL imp() function is a literal
`raise NotImplementedError`) -- both are implemented fresh here.

Simulation mode compares up to 6 user-entered contracts against each
other (there's no external "field" of other tables' results the way a
real tournament has) -- round_robin_imp_mp treats the entered contracts as
their own small round-robin field: for one deal, each row's IMP/matchpoint
value is the average of its pairwise comparisons against every other row.
"""
from __future__ import annotations

from endplay.dds.ddtable import DDTable
from endplay.types import Contract, Denom, Penalty, Player, Vul

# The standard WBF/ACBL score-difference -> IMP scale. Each entry is the
# upper bound of a score-difference band and the IMPs awarded for a
# difference in that band (inclusive) -- e.g. a difference of 15 falls in
# the (10, 40] -> wait, no: bands are inclusive of their own upper bound
# and exclusive of the previous one, e.g. 0-10 -> 0 imps, 20-40 -> 1 imp.
# A difference strictly between two listed bounds (e.g. 15) uses the next
# band up (40 -> 1 imp), matching how every published IMP table is read.
IMP_TABLE: list[tuple[int, int]] = [
    (10, 0), (40, 1), (80, 2), (120, 3), (160, 4), (210, 5), (260, 6),
    (310, 7), (360, 8), (420, 9), (490, 10), (590, 11), (740, 12),
    (890, 13), (1090, 14), (1290, 15), (1490, 16), (1740, 17), (1990, 18),
    (2240, 19), (2490, 20), (2990, 21), (3490, 22), (3990, 23),
]
MAX_IMPS = 24


def imps_for_diff(diff: float) -> int:
    """Signed IMPs for a score difference (declarer-perspective score_a -
    score_b). Magnitude is looked up in IMP_TABLE; the sign is copied from
    `diff` itself."""
    magnitude = abs(diff)
    for upper_bound, imps in IMP_TABLE:
        if magnitude <= upper_bound:
            return imps if diff >= 0 else -imps
    return MAX_IMPS if diff >= 0 else -MAX_IMPS


def round_robin_imp_mp(scores: list[float]) -> tuple[list[float], list[float]]:
    """For one deal's list of per-contract-row scores (declarer-perspective,
    same order as the caller's contract list), returns
    (imp_per_row, matchpoint_pct_per_row): each row's value is the AVERAGE
    of its pairwise comparisons against every OTHER row, since there's no
    external field to compare against here -- the entered rows are their
    own field. Matchpoints per comparison are 1/0.5/0 (win/tie/loss),
    summed then turned into a 0-100 percentage over the (n-1) comparisons.

    Returns all zeros when fewer than 2 rows are given -- the caller (
    analyze_contracts) treats that as "not applicable" (None on the wire),
    not a real 0, since a single contract has nothing to compare against.
    """
    n = len(scores)
    if n < 2:
        return [0.0] * n, [0.0] * n
    imp_totals = [0.0] * n
    mp_totals = [0.0] * n
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            diff = scores[i] - scores[j]
            imp_totals[i] += imps_for_diff(diff)
            if scores[i] > scores[j]:
                mp_totals[i] += 1.0
            elif scores[i] == scores[j]:
                mp_totals[i] += 0.5
    comparisons = n - 1
    imp_avg = [t / comparisons for t in imp_totals]
    mp_pct = [100.0 * t / comparisons for t in mp_totals]
    return imp_avg, mp_pct


def dd_tricks_for_contract(table: DDTable, strain: Denom, declarer: Player) -> int:
    """Named wrapper around DDTable's own dual-order indexing, purely for
    readability at call sites."""
    return table[strain, declarer]


def score_contract(
    level: int, strain: Denom, declarer: Player, penalty: Penalty, dd_tricks: int, vul: Vul
) -> int:
    """The duplicate score for a contract played by `declarer`, given the
    double-dummy trick count actually taken -- positive when the declaring
    side scores (made/overtricks, doubled or not), negative when the
    defenders do (declarer's side went down)."""
    contract = Contract(
        level=level, denom=strain, declarer=declarer, penalty=penalty, result=dd_tricks - (level + 6)
    )
    return contract.score(vul)
