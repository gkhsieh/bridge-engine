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


def merge_weighted_nested_dict(
    prev_items: list[dict],
    prev_count: int,
    new_items: list[dict],
    new_count: int,
    key_field: str,
    nested_field: str,
) -> tuple[list[dict], int]:
    """Like merge_weighted, but for a field that's itself a per-seat dict
    (e.g. holdings' pct_by_seat: {seat: pct}) instead of a flat scalar."""
    total = prev_count + new_count
    if total == 0:
        return [], 0
    sums: dict = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            entry = sums.setdefault(item[key_field], {})
            for k, v in item.get(nested_field, {}).items():
                entry[k] = entry.get(k, 0.0) + v * count
    merged = [{key_field: key, nested_field: {k: v / total for k, v in vals.items()}} for key, vals in sums.items()]
    return merged, total


def merge_weighted_by_key(
    prev_items: list[dict],
    prev_count: int,
    new_items: list[dict],
    new_count: int,
    key_fields: tuple[str, ...],
    fields: tuple[str, ...],
) -> list[dict]:
    """Like merge_weighted, but keyed by a tuple of fields instead of a
    single "card" -- e.g. (seat, suit) for opening-lead's per-seat
    suit-length stats, which has no single natural key field."""
    total = prev_count + new_count
    if total == 0:
        return []
    sums: dict[tuple, dict[str, float]] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            key = tuple(item[k] for k in key_fields)
            entry = sums.setdefault(key, {f: 0.0 for f in fields})
            for f in fields:
                entry[f] += item[f] * count
    merged = []
    for key, vals in sums.items():
        entry = dict(zip(key_fields, key))
        entry.update({f: v / total for f, v in vals.items()})
        merged.append(entry)
    return merged


def merge_summed_by_key(
    prev_items: list[dict], new_items: list[dict], key_fields: tuple[str, ...], sum_fields: tuple[str, ...]
) -> list[dict]:
    """Merges raw counts (not percentages/averages) across two batches by
    plain addition, keyed by a tuple of fields -- e.g. holding_impacts'
    matching_count/sets_matching_count/total_deals, which are already
    integers, so summing them directly is exact with no
    percentage-times-count reconstruction needed the way merge_weighted's
    fields require."""
    sums: dict[tuple, dict[str, int]] = {}
    for items in (prev_items, new_items):
        for item in items:
            key = tuple(item[k] for k in key_fields)
            entry = sums.setdefault(key, {f: 0 for f in sum_fields})
            for f in sum_fields:
                entry[f] += item[f]
    merged = []
    for key, vals in sums.items():
        entry = dict(zip(key_fields, key))
        entry.update(vals)
        merged.append(entry)
    return merged


def merge_distributions_by_key(
    prev_items: list[dict],
    prev_count: int,
    new_items: list[dict],
    new_count: int,
    key_fields: tuple[str, ...],
    distribution_field: str = "distribution",
) -> dict[tuple, dict[str, float]]:
    """Like merge_trick_distributions, but keyed by a tuple of fields
    instead of a single "card" -- see merge_weighted_by_key."""
    total = prev_count + new_count
    if total == 0:
        return {}
    sums: dict[tuple, dict] = {}
    for items, count in ((prev_items, prev_count), (new_items, new_count)):
        for item in items:
            key = tuple(item[k] for k in key_fields)
            entry = sums.setdefault(key, {})
            for k, pct in item.get(distribution_field, {}).items():
                entry[k] = entry.get(k, 0.0) + pct * count
    return {key: {k: v / total for k, v in dist.items()} for key, dist in sums.items()}
