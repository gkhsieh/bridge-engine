"""Vectorized (numpy) deal sampling.

endplay's own generate_deals() builds a full Deal object out of Python Card
objects for every single candidate and walks a parse tree per constraint --
about 14,000 candidates per second, so a rare-ish constraint that needs
200,000 attempts takes 15+ seconds. This module does the same job (uniformly
random deals consistent with a predeal, filtered by dealer-syntax
constraints) on whole batches of candidates at once:

  1. Deals are represented as an int8 (batch x 52) "owner" array (which seat
     holds each card) and shuffled in bulk with numpy.
  2. Each constraint fragment's parse tree is re-evaluated over the whole
     batch with numpy (hcp/suit lengths/shape/hascard/controls/points and the
     usual operators), most selective first, shrinking the batch as it goes.
  3. Only the few survivors are turned into endplay Deal objects, and every
     one of them is re-checked with endplay's own evaluator -- so a bug in
     the vectorized evaluator can only ever make sampling slower or reject a
     valid deal, never accept an invalid one. Any fragment using something
     not vectorized (losers, cccc, ...) is skipped in step 2 and enforced
     by that final exact check alone.
"""
from __future__ import annotations

import warnings
from typing import Callable, Optional

import numpy as np
from endplay.dealer import generate_deals
from endplay.dealer.constraint import ConstraintInterpreter
from endplay.parsers.dealer import Node
from endplay.types import Card, Deal, Denom, Player, Rank

from .constraints import compile_fragment, fragment_tree
from .native_lock import dds_native_lock

CHUNK_SIZE = 50_000

_SEAT_INDEX = {player: i for i, player in enumerate(Player)}
_SUIT_INDEX = {denom: i for i, denom in enumerate(Denom.suits())}
_PLAYERS = list(Player)


def _card_index(card: Card) -> int:
    # suit-major, ace first within a suit -- matching the order of endplay's
    # own point-scale lists (index 0 = ace).
    return _SUIT_INDEX[card.suit] * 13 + (14 - int(card.rank.to_alternate()))


_ALL_CARDS: list[Card] = [None] * 52  # type: ignore[list-item]
for _denom in Denom.suits():
    for _rank in Rank:
        _card = Card(suit=_denom, rank=_rank)
        _ALL_CARDS[_card_index(_card)] = _card

_ENV = ConstraintInterpreter()._env  # the pt0..pt9 scales
_STANDARD_HCP = [4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]
_CONTROLS = [2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]


class _Unsupported(Exception):
    """This fragment uses something the vectorized evaluator doesn't do."""


class _Features:
    """Lazily computed per-seat statistics for a batch of deals."""

    def __init__(self, owner: np.ndarray):
        self.size = owner.shape[0]
        self._owner = owner
        self._held: dict[int, np.ndarray] = {}
        self._cache: dict[tuple, np.ndarray] = {}

    def held(self, seat: int) -> np.ndarray:
        if seat not in self._held:
            self._held[seat] = (self._owner == seat).astype(np.float32)
        return self._held[seat]

    def points(self, seat: int, suit: Optional[int], scale: tuple) -> np.ndarray:
        key = ("pts", seat, suit, scale)
        if key not in self._cache:
            weights = np.zeros(52, dtype=np.float32)
            suits = range(4) if suit is None else (suit,)
            for s in suits:
                weights[s * 13 : s * 13 + 13] = scale
            self._cache[key] = self.held(seat) @ weights
        return self._cache[key]

    def suit_length(self, seat: int, suit: int) -> np.ndarray:
        return self.points(seat, suit, (1,) * 13)

    def lengths(self, seat: int) -> np.ndarray:
        key = ("lengths", seat)
        if key not in self._cache:
            self._cache[key] = np.stack([self.suit_length(seat, s) for s in range(4)], axis=1)
        return self._cache[key]

    def has_card(self, seat: int, card_index: int) -> np.ndarray:
        return self._owner[:, card_index] == seat


def _scale_tuple(scale) -> tuple:
    padded = list(scale) + [0] * (13 - len(scale))
    return tuple(float(x) for x in padded)


def _eval_shape(node: Node, lengths: np.ndarray) -> np.ndarray:
    if node.dtype == Node.OPERATOR:
        if node.value == "any":
            pattern = node.first_child.value
            if len(pattern) != 4:
                raise _Unsupported("shape pattern length")
            wanted = [x for x in pattern if x is not None]
            ok = np.ones(lengths.shape[0], dtype=bool)
            for value in set(wanted):
                need = wanted.count(value)
                ok &= (lengths == value).sum(axis=1) >= need
            return ok
        lhs = _eval_shape(node.first_child, lengths)
        rhs = _eval_shape(node.last_child, lengths)
        if node.value == "+":
            return lhs | rhs
        return lhs & ~rhs
    if node.dtype == Node.VALUE:
        ok = np.ones(lengths.shape[0], dtype=bool)
        for i, want in enumerate(node.value):
            if want is not None:
                ok &= lengths[:, i] == want
        return ok
    raise _Unsupported("shape node")


def _arg_suit(node: Node) -> int:
    return _SUIT_INDEX[node.value]


def _eval_points(node: Node, feats: _Features, scale) -> np.ndarray:
    seat = _SEAT_INDEX[node.first_child.value]
    if node.n_children == 1:
        return feats.points(seat, None, _scale_tuple(scale))
    if node.n_children == 2:
        return feats.points(seat, _arg_suit(node.last_child), _scale_tuple(scale))
    raise _Unsupported("points arity")


def _eval_function(node: Node, feats: _Features):
    name = node.value
    if name == "hcp":
        return _eval_points(node, feats, _STANDARD_HCP)
    if ConstraintInterpreter._re_suit.match(name):
        suit = _SUIT_INDEX[Denom.find(name)]
        return feats.suit_length(_SEAT_INDEX[node.first_child.value], suit)
    if ConstraintInterpreter._re_pt.match(name):
        return _eval_points(node, feats, _ENV[name])
    if ConstraintInterpreter._re_namedpt.match(name):
        if name == "c13":
            idx = 9
        elif name[:-1] == "top":
            idx = 3 + int(name[-1])
        else:
            idx = "tjqka".find(name[0])
        return _eval_points(node, feats, _ENV[f"pt{idx}"])
    if name in ("control", "controls"):
        return _eval_points(node, feats, _CONTROLS)
    if name == "shape":
        return _eval_shape(node.last_child, feats.lengths(_SEAT_INDEX[node.first_child.value]))
    if name == "hascard":
        seat = _SEAT_INDEX[node.first_child.value]
        return feats.has_card(seat, _card_index(Card(node.last_child.value)))
    if name == "if":
        cond = np.asarray(_evaluate(node.first_child, feats)).astype(bool)
        return np.where(cond, _evaluate(node.middle_child, feats), _evaluate(node.last_child, feats))
    raise _Unsupported(name)


_BINARY_OPS: dict[str, Callable] = {
    "&&": np.logical_and,
    "and": np.logical_and,
    "||": np.logical_or,
    "or": np.logical_or,
    "==": np.equal,
    "!=": np.not_equal,
    "<": np.less,
    "<=": np.less_equal,
    ">": np.greater,
    ">=": np.greater_equal,
    "+": np.add,
    "-": np.subtract,
    "*": np.multiply,
}


def _as_number(value):
    array = np.asarray(value)
    return array.astype(np.int32) if array.dtype == bool else array


def _evaluate(node: Node, feats: _Features):
    if node.dtype == Node.ROOT:
        return _evaluate(node.last_child, feats)
    if node.dtype == Node.VALUE:
        return node.value
    if node.dtype == Node.FUNCTION:
        return _eval_function(node, feats)
    if node.dtype == Node.OPERATOR:
        if node.value in ("!", "not"):
            return np.logical_not(np.asarray(_evaluate(node.first_child, feats)).astype(bool))
        op = _BINARY_OPS.get(node.value)
        if op is None:  # "/" and "%" -- division by zero needs Python's own error behavior
            raise _Unsupported(node.value)
        lhs = _evaluate(node.first_child, feats)
        rhs = _evaluate(node.last_child, feats)
        if op in (np.logical_and, np.logical_or):
            lhs, rhs = np.asarray(lhs).astype(bool), np.asarray(rhs).astype(bool)
        elif op in (np.add, np.subtract, np.multiply):
            # Python counts True+True as 2 (hascard() sums are everywhere in
            # the position macros); numpy's bool+bool is a logical OR.
            lhs, rhs = _as_number(lhs), _as_number(rhs)
        return op(lhs, rhs)
    raise _Unsupported("node type")  # e.g. a bare symbol


_probe_owner = np.zeros((1, 52), dtype=np.int8)


def compile_vectorized(fragment: str) -> Optional[Callable[[np.ndarray], np.ndarray]]:
    """Returns owner-array -> boolean mask for `fragment`, or None if any
    part of it isn't supported by the vectorized evaluator."""
    tree = fragment_tree(fragment)
    try:
        _evaluate(tree, _Features(_probe_owner))
    except (_Unsupported, KeyError, ValueError, TypeError):
        return None

    def run(owner: np.ndarray) -> np.ndarray:
        result = np.asarray(_evaluate(tree, _Features(owner))).astype(bool)
        return np.broadcast_to(result, (owner.shape[0],))

    return run


def sample_deals(
    predeal: Deal, fragments: list[str], num_samples: int, max_attempts: int
) -> list[Deal]:
    """Up to `num_samples` uniformly random deals consistent with `predeal`
    and satisfying every fragment, trying at most `max_attempts` candidates."""
    *_, (_, deals) = iter_sample_deals(predeal, fragments, num_samples, max_attempts)
    return deals


def iter_sample_deals(predeal: Deal, fragments: list[str], num_samples: int, max_attempts: int):
    """Generator behind sample_deals(): yields ("progress", (attempts, found))
    after each batch of candidates, then finally ("done", deals). Stopping
    early (e.g. on cancel) is just a matter of closing the generator."""
    compiled = [compile_fragment(f) for f in fragments]
    vectorized = [compile_vectorized(f) for f in fragments]
    if fragments and not any(vectorized):
        yield ("done", _sample_with_endplay(predeal, compiled, num_samples, max_attempts))
        return
    masks = [v for v in vectorized if v is not None]

    known_idx: list[int] = []
    known_owner: list[int] = []
    needs: list[int] = []
    for player in _PLAYERS:
        hand = predeal[player]
        for card in hand:
            known_idx.append(_card_index(card))
            known_owner.append(_SEAT_INDEX[player])
        needs.append(13 - len(hand))
    known_mask = np.zeros(52, dtype=bool)
    known_mask[known_idx] = True
    free_idx = np.flatnonzero(~known_mask)
    seat_of_position = np.repeat(np.arange(4, dtype=np.int8), needs)
    if len(seat_of_position) != len(free_idx):
        raise ValueError("predeal hands are inconsistent")

    rng = np.random.default_rng()
    known_owner_arr = np.asarray(known_owner, dtype=np.int8)
    template = np.tile(seat_of_position, (min(CHUNK_SIZE, max_attempts), 1))
    deals: list[Deal] = []
    attempts = 0
    while attempts < max_attempts and len(deals) < num_samples:
        chunk = min(CHUNK_SIZE, max_attempts - attempts)
        shuffled = template[:chunk].copy()
        rng.permuted(shuffled, axis=1, out=shuffled)
        if known_idx:
            owner = np.empty((chunk, 52), dtype=np.int8)
            owner[:, known_idx] = known_owner_arr
            owner[:, free_idx] = shuffled
        else:
            owner = shuffled

        positions = np.arange(chunk)
        for mask_fn in masks:
            if len(owner) == 0:
                break
            try:
                keep = mask_fn(owner)
            except Exception:
                continue  # left to the exact check below
            owner, positions = owner[keep], positions[keep]

        for row, position in zip(owner, positions):
            deal = predeal.copy()
            for seat, player in enumerate(_PLAYERS):
                cards = np.flatnonzero((row == seat) & ~known_mask)
                deal[player].extend([_ALL_CARDS[i] for i in cards])
            if all(c(deal) for c in compiled):
                deals.append(deal)
                if len(deals) == num_samples:
                    attempts += int(position) + 1
                    break
        else:
            attempts += chunk
        yield ("progress", (attempts, len(deals)))
    yield ("done", deals)


def _sample_with_endplay(
    predeal: Deal, compiled: list, num_samples: int, max_attempts: int
) -> list[Deal]:
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("ignore")
        with dds_native_lock:
            return list(
                generate_deals(
                    *compiled,
                    predeal=predeal,
                    produce=num_samples,
                    max_attempts=max_attempts,
                    strict=False,
                )
            )
