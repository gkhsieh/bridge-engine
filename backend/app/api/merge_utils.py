"""Shared "simulate more" merge helpers: combining two independently-run
batches of per-card Monte Carlo results into one, weighted by each batch's
sample count. Used by both declaring-mode's suggestions job
(routes_game.py) and the opening-lead analysis job (routes_opening_lead.py)
-- extracted here rather than duplicated since neither is declaring- or
opening-lead-specific."""


def merge_weighted(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int, fields: tuple[str, ...]
) -> tuple[list[dict], int]:
    """Combines two batches of per-card percentage/average results into a
    single sample-count-weighted result, e.g. avg_tricks or make_pct for the
    same card across two separate simulation runs. A card missing from one
    batch (e.g. a holding-probability entry that was 100%/0% -- and so
    omitted -- in one batch purely by small-sample chance) contributes 0 for
    that batch's share; rare, and only slightly under-weights that one card
    in that edge case."""
    total = prev_count + new_count
    if total == 0:
        return [], 0
    sums: dict[str, dict[str, float]] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item["card"], {f: 0.0 for f in fields})
            for f in fields:
                entry[f] += item[f] * count
    merged = [{"card": card, **{f: v / total for f, v in vals.items()}} for card, vals in sums.items()]
    return merged, total


def merge_trick_distributions(
    prev_items: list[dict], prev_count: int, new_items: list[dict], new_count: int
) -> dict[str, dict[str, float]]:
    """Merges each card's trick_distribution (tricks -> %) across two
    batches, sample-count-weighted. Returns {card: {tricks: pct}}, meant to
    be stitched back onto the merge_weighted-computed avg_tricks/make_pct
    for the same cards -- kept separate from merge_weighted since that
    helper only handles flat scalar fields, not a nested distribution."""
    total = prev_count + new_count
    if total == 0:
        return {}
    sums: dict[str, dict[str, float]] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item["card"], {})
            for tricks, pct in item.get("trick_distribution", {}).items():
                entry[tricks] = entry.get(tricks, 0.0) + pct * count
    return {card: {t: v / total for t, v in dist.items()} for card, dist in sums.items()}
