"""Orchestrates a single hand (declaring or defending) end to end: setup,
recording plays (both suggestible-seat choices and observed unknown-seat
cards), undo/redo/jump-to-any-point navigation through a tree of what's
actually been tried, and computing per-card suggestions via Monte Carlo
double-dummy simulation. See trick_state.py's module docstring for how
"known"/"unknown" seats generalize across declaring and defense mode.
"""
import threading
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

from endplay.types import Card, Deal, Denom, Player

from .constraints import SeatConstraints
from .contract import Contract
from .errors import DomainError
from .holdings import CardHolding, SuitLengthStats, compute_holding_probabilities, compute_suit_length_stats
from .sampler import DEFAULT_MAX_ATTEMPTS, DealSampler
from .solver import CardSuggestion, DDSolver
from .trick_state import TrickState

DEFAULT_NUM_SAMPLES = 1000
_NS_PARTNERSHIP = (Player.north, Player.south)


@dataclass(frozen=True)
class SuggestionsResult:
    suggestions: list[CardSuggestion]
    warning: str | None = None
    holding_probabilities: list[CardHolding] = field(default_factory=list)
    suit_length_stats: list[SuitLengthStats] = field(default_factory=list)
    sample_count: int = 0


@dataclass(frozen=True)
class SuggestionsRequest:
    """Everything needed to compute suggestions for one specific position,
    captured as an immutable snapshot so the (slow) computation can run on a
    background thread without ever touching the live, mutable Game again --
    otherwise a concurrent play/undo/redo on the request thread could mutate
    Game mid-computation and hand DDS a self-inconsistent deal."""

    predeal: Deal
    fragments: tuple[str, ...]
    num_samples: int
    play_history: tuple[Card, ...]
    trump: Denom
    first: Player
    ns_tricks_won: int
    tricks_needed: int
    unknown_seats: tuple[Player, Player]
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    played_by_seat: dict[Player, tuple[Card, ...]] = field(default_factory=dict)


def run_suggestions(
    request: SuggestionsRequest,
    sampler: DealSampler,
    solver: DDSolver,
    cancel_event: threading.Event | None = None,
):
    """Generator form of the actual computation, operating only on the
    captured `request` (never on a Game). Yields ("progress", (completed,
    total)) while the simulation runs, then finally either ("done",
    SuggestionsResult) or, if `cancel_event` is set partway through (because
    this position was superseded by a later play/undo/redo/tricks-needed
    change before this job finished), ("cancelled", None).

    Checked once before sampling and again after every sample solved (not
    mid-sample -- solve_board itself isn't interruptible), so a superseded
    job gives up its share of the DDS native lock (see native_lock.py)
    promptly instead of running to completion behind a fresh job that
    actually matters."""
    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    sample_result = sampler.sample(
        request.predeal, list(request.fragments), request.num_samples, max_attempts=request.max_attempts
    )

    if cancel_event is not None and cancel_event.is_set():
        yield ("cancelled", None)
        return

    # Reuses the same sampled deals already generated above -- no extra
    # sampling needed for the "odds of holding this card" display. Cards
    # already played are excluded -- they're shown elsewhere (as played,
    # with a trick number) -- but a still-unplayed, fully-known/pinned card
    # is included at 100%/0%, not just the genuinely uncertain ones.
    holding_probabilities = compute_holding_probabilities(
        sample_result.deals, request.unknown_seats, exclude_cards=set(request.play_history)
    )
    suit_length_stats = compute_suit_length_stats(
        sample_result.deals, request.unknown_seats, played_by_seat=request.played_by_seat
    )

    suggestions: list[CardSuggestion] = []
    for item in solver.iter_solve(
        sampled_deals=sample_result.deals,
        play_history=list(request.play_history),
        trump=request.trump,
        first=request.first,
        ns_tricks_won=request.ns_tricks_won,
        tricks_needed=request.tricks_needed,
    ):
        if isinstance(item, list):
            suggestions = item
        else:
            yield ("progress", item)
            if cancel_event is not None and cancel_event.is_set():
                yield ("cancelled", None)
                return
    yield (
        "done",
        SuggestionsResult(
            suggestions=suggestions,
            warning=sample_result.warning,
            holding_probabilities=holding_probabilities,
            suit_length_stats=suit_length_stats,
            sample_count=len(sample_result.deals),
        ),
    )


@dataclass
class PlayNode:
    """One action (a play or a pin) in the game's tree of what's actually
    been tried. `state` is the full TrickState snapshot immediately after
    this action. Siblings under the same parent are alternate continuations
    from that point (e.g. you played the ace, undid, then played the king
    instead) -- neither destroys the other; both remain reachable, which is
    what lets a later "jump" revisit either one."""

    kind: str  # "play" or "pin"
    seat: Player
    card: Card
    state: TrickState
    parent: Optional["PlayNode"]
    children: list["PlayNode"] = field(default_factory=list)
    # Which child was most recently active from this node -- the default
    # target for a plain redo, and what a "future preview" (the grayed
    # tricks shown ahead of the current position) follows.
    last_child: Optional["PlayNode"] = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass
class Game:
    trick_state: TrickState
    # Keyed by the two unknown seats (trick_state.unknown_seats).
    constraints_by_seat: dict[Player, SeatConstraints] = field(default_factory=dict)
    # Seats the live suggestion engine runs for -- i.e. the seats the user
    # actually chooses cards for with help. Equals known_seats in declaring
    # mode (declarer plays both their own hand and dummy's); just (south,)
    # in defense mode (a defender never chooses dummy's card -- declarer
    # does).
    suggestible_seats: tuple[Player, ...] = (Player.north, Player.south)
    num_samples: int = DEFAULT_NUM_SAMPLES
    sampler: DealSampler = field(default_factory=DealSampler)
    solver: DDSolver = field(default_factory=DDSolver)
    tricks_needed_override: int | None = None
    # The tree root is implicit (the initial, pre-any-action state); it has
    # no PlayNode of its own, so _initial_state is kept separately and
    # _current_node/_root_children/_root_last_child use None to mean "at
    # the root." _nodes_by_id makes any node (on the current path or on a
    # previously-visited branch) directly reachable for jump_to_node.
    _initial_state: TrickState = field(init=False, repr=False)
    _current_node: Optional[PlayNode] = field(default=None, init=False, repr=False)
    _root_children: list[PlayNode] = field(default_factory=list, init=False, repr=False)
    _root_last_child: Optional[PlayNode] = field(default=None, init=False, repr=False)
    _nodes_by_id: dict[str, PlayNode] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._initial_state = self.trick_state.copy()

    @classmethod
    def setup(
        cls,
        contract: Contract,
        hands: dict[Player, str],
        on_lead: Player,
        constraints_by_seat: dict[Player, SeatConstraints] | None = None,
        known_cards_by_seat: dict[Player, list[Card]] | None = None,
        num_samples: int = DEFAULT_NUM_SAMPLES,
    ) -> "Game":
        """`hands` must have exactly two entries, for whichever two seats
        are known -- South plus dummy (contract.declarer.partner). In
        declaring mode declarer is South, so dummy is North, exactly
        today's behavior; in defense mode declarer is East/West and dummy
        is the other of the two. Both `constraints_by_seat` and
        `known_cards_by_seat` are keyed by the two remaining (unknown)
        seats. `suggestible_seats` -- who the live suggestion engine runs
        for -- is derived from declarer, not passed in: both known seats
        when declarer is South (declarer plays their own hand and
        dummy's), else South alone (a defender never chooses dummy's
        card)."""
        dummy = contract.declarer.partner
        known_seats = (Player.south, dummy)
        trick_state = TrickState.new(contract, known_seats, hands, on_lead)
        for seat, cards in (known_cards_by_seat or {}).items():
            for card in cards:
                trick_state.add_known_card(seat, card)
        suggestible_seats = known_seats if contract.declarer is Player.south else (Player.south,)
        return cls(
            trick_state=trick_state,
            constraints_by_seat=dict(constraints_by_seat or {}),
            suggestible_seats=suggestible_seats,
            num_samples=num_samples,
        )

    @property
    def curplayer(self) -> Player:
        return self.trick_state.curplayer

    @property
    def is_complete(self) -> bool:
        return self.trick_state.is_complete

    @property
    def can_undo(self) -> bool:
        return self._current_node is not None

    @property
    def can_redo(self) -> bool:
        return self._current_last_child() is not None

    @property
    def tricks_needed(self) -> int:
        """level + 6 by default -- but only when the suggestible seats ARE
        the declaring side (declaring mode, where declarer is South).
        In defense mode (declarer is East/West), the suggestible seat
        (South) is on the DEFENDING side, so the relevant target is how
        many tricks the defense needs to SET the contract instead:
        13 - (level+6) + 1, the same formula opening_lead.py uses as
        `8 - level`. Overridable mid-hand either way (e.g. once making/
        breaking the contract is clearly settled and the question becomes
        the cheapest/best remaining line)."""
        if self.tricks_needed_override is not None:
            return self.tricks_needed_override
        base = self.trick_state.contract.tricks_needed
        if self.trick_state.contract.declarer in _NS_PARTNERSHIP:
            return base
        return 13 - base + 1

    def set_tricks_needed_override(self, tricks_needed: int | None) -> None:
        if tricks_needed is not None and not 0 <= tricks_needed <= 13:
            raise DomainError("tricks needed must be between 0 and 13")
        self.tricks_needed_override = tricks_needed

    def legal_options(self) -> list[Card]:
        return self.trick_state.legal_options()

    def update_constraints(self, seat: Player, constraints: SeatConstraints) -> None:
        """Replaces an unknown seat's constraints mid-hand, e.g. once the
        user infers more from the auction or the cards played so far."""
        if seat not in self.trick_state.unknown_seats:
            raise DomainError("only the two unknown seats' constraints can be updated")
        self.constraints_by_seat[seat] = constraints

    def _current_children(self) -> list[PlayNode]:
        return self._current_node.children if self._current_node is not None else self._root_children

    def _current_last_child(self) -> Optional[PlayNode]:
        return self._current_node.last_child if self._current_node is not None else self._root_last_child

    def _advance(self, kind: str, seat: Player, card: Card, apply: Callable[[TrickState], None]) -> None:
        """Shared machinery for play_card/add_known_card: reuse the existing
        child if this exact action already has one at the current position
        (replaying a branch, e.g. redoing by playing the same card again --
        doesn't touch the tree at all), otherwise apply it to a fresh copy
        of the state and record it as a new sibling (a genuine new branch --
        any other existing children, e.g. an old continuation this diverges
        from, are left untouched and still reachable via jump_to_node).
        Either way, the node we're leaving remembers this as its
        most-recently-active child."""
        children = self._current_children()
        existing = next((n for n in children if n.kind == kind and n.seat == seat and n.card == card), None)
        if existing is None:
            new_state = self.trick_state.copy()
            apply(new_state)  # raises DomainError on failure; nothing recorded if so
            existing = PlayNode(kind=kind, seat=seat, card=card, state=new_state, parent=self._current_node)
            self._nodes_by_id[existing.id] = existing
            children.append(existing)
        if self._current_node is not None:
            self._current_node.last_child = existing
        else:
            self._root_last_child = existing
        self._current_node = existing
        self.trick_state = existing.state

    def add_known_card(self, seat: Player, card: Card) -> None:
        """Pins an additional known card mid-hand (idempotent if already
        pinned to this seat). Recorded in the same action tree as
        play_card, so pinning a card -- like playing one -- can be undone
        and isn't lost if you later diverge elsewhere."""
        self._advance("pin", seat, card, lambda ts: ts.add_known_card(seat, card))

    def play_card(self, seat: Player, card: Card) -> None:
        self._advance("play", seat, card, lambda ts: ts.play(seat, card))

    def undo_card(self) -> None:
        """Reverts the single most recent action -- a played card, or a card
        pinned to a defender's known-card ledger via add_known_card. Unlike
        undo_trick, this doesn't target a play-count at all (a pin doesn't
        change one); it just steps to the parent of the current node,
        whatever kind it is."""
        if self._current_node is None:
            raise DomainError("nothing to undo")
        parent = self._current_node.parent
        self._current_node = parent
        self.trick_state = parent.state if parent is not None else self._initial_state

    def undo_trick(self) -> None:
        """Reverts to the start of the current trick, or the whole previous
        trick if no cards have been played to the current one yet -- or, if
        nothing has been played at all (only pins so far), just the single
        most recent pin, same as undo_card."""
        if self._current_node is None:
            raise DomainError("nothing to undo")
        current = len(self.trick_state.play_history)
        if current == 0:
            self.undo_card()
            return
        target_len = ((current - 1) // 4) * 4
        while len(self.trick_state.play_history) > target_len:
            self.undo_card()

    def redo_card(self) -> None:
        """Re-applies the most recently active child of the current node."""
        target = self._current_last_child()
        if target is None:
            raise DomainError("nothing to redo")
        self._current_node = target
        self.trick_state = target.state

    def redo_trick(self) -> None:
        """Re-applies undone plays up to the next trick boundary (or as many
        as are available, if fewer than a full trick were undone)."""
        if self._current_last_child() is None:
            raise DomainError("nothing to redo")
        current = len(self.trick_state.play_history)
        target_len = ((current // 4) + 1) * 4
        while self._current_last_child() is not None and len(self.trick_state.play_history) < target_len:
            self.redo_card()

    def jump_to_node(self, node_id: Optional[str]) -> None:
        """Moves directly to any node ever created in this game's action
        tree (from GameStateResponse's play_history/future_path entries),
        or back to the very start if node_id is None. Re-threads
        last_child along the way so a subsequent plain redo/undo-trick and
        the future-preview both follow this path from now on, not whatever
        was previously active."""
        if node_id is None:
            target = None
        else:
            target = self._nodes_by_id.get(node_id)
            if target is None:
                raise DomainError(f"no such position: {node_id}")

        self._current_node = target
        self.trick_state = target.state if target is not None else self._initial_state

        node = target
        while node is not None:
            parent = node.parent
            if parent is not None:
                parent.last_child = node
            else:
                self._root_last_child = node
            node = parent

    def current_path(self) -> list[PlayNode]:
        """The root-to-current_node chain -- what actually happened to
        reach this exact position."""
        path: list[PlayNode] = []
        node = self._current_node
        while node is not None:
            path.append(node)
            node = node.parent
        path.reverse()
        return path

    def future_preview(self) -> list[PlayNode]:
        """From the current position forward, following last_child -- the
        continuation that was most recently active, shown as a preview of
        what would happen on a plain redo. Empty once you've diverged past
        wherever you are now."""
        path: list[PlayNode] = []
        node = self._current_last_child()
        while node is not None:
            path.append(node)
            node = node.last_child
        return path

    def branch_points(self) -> list[dict]:
        """For every play currently shown in the trick row (the realized
        path plus the future-preview beyond it), finds sibling "play"
        nodes that were tried from that same parent but aren't part of
        this line -- e.g. an old line abandoned by undoing and playing
        something else instead. Game/PlayNode already keeps every such
        branch reachable forever (see PlayNode's own docstring) unless
        explicitly discarded via delete_branch; this is what lets the UI
        surface "this trick also has these variations" instead of only
        ever showing the one currently-active line, the same way a chess
        notation viewer shows abandoned variations alongside the mainline.

        For each sibling found, reconstructs what that trick alternative
        would look like: the shared prefix (same cards as the current
        line, before the divergence), the sibling's own card, then as far
        down the sibling's OWN last_child chain as needed to fill out the
        rest of that trick (up to 4 cards) -- purely for display. Returns
        two different node ids per branch, for two different UI actions:
        `branch_node_id` (the sibling itself -- the branch's own first
        diverging card) both identifies the branch for delete_branch and,
        passed to jump_to_node, resumes it right after that first card,
        with whatever it goes on to do next still there as its own
        future-preview to redo through one card at a time; `jump_node_id`
        (the DEEPEST point ever explored down that branch, not capped at 4
        cards) instead jumps straight to wherever that old line was last
        left off. jump_to_node(branch_node_id) can't be replaced by
        jumping to the position right BEFORE the sibling's card (the
        `beforeNodeId` convention play_history/future_path's own entries
        use): that position is typically shared with the current line too
        (they fork FROM there), and jump_to_node only re-threads last_child
        along the path TO its target, not which of a shared position's
        children counts as "the" future-preview -- landing one card short
        of the actual fork left the wrong branch (whichever was already
        last-active) previewed instead, confirmed directly with a test."""
        play_path = [n for n in self.current_path() + self.future_preview() if n.kind == "play"]

        branches: list[dict] = []
        for position, node in enumerate(play_path):
            trick_index = position // 4
            siblings = node.parent.children if node.parent is not None else self._root_children
            for sibling in siblings:
                if sibling is node or sibling.kind != "play":
                    continue
                alt_cards = [(n.seat, n.card) for n in play_path[trick_index * 4 : position]]
                alt_cards.append((sibling.seat, sibling.card))
                cur = sibling
                while len(alt_cards) < 4 and cur.last_child is not None:
                    cur = cur.last_child
                    if cur.kind == "play":
                        alt_cards.append((cur.seat, cur.card))
                jump_node = sibling
                while jump_node.last_child is not None:
                    jump_node = jump_node.last_child
                branches.append(
                    {
                        "trick_index": trick_index,
                        "alt_cards": alt_cards,
                        "branch_node_id": sibling.id,
                        "jump_node_id": jump_node.id,
                    }
                )
        return branches

    def delete_branch(self, branch_node_id: str) -> None:
        """Permanently discards an abandoned branch (see branch_points) and
        everything ever explored under it -- the one action against this
        tree that isn't "undo"-able the way play/pin actions are (there's
        no sibling left behind to jump back to afterward). Raises if the
        node doesn't exist, or is the current position or an ancestor of
        it -- deleting the trunk you're currently standing on would leave
        current_path() walking through a node no longer in the tree."""
        node = self._nodes_by_id.get(branch_node_id)
        if node is None:
            raise DomainError(f"no such branch: {branch_node_id}")
        check = self._current_node
        while check is not None:
            if check is node:
                raise DomainError("can't delete a branch that's part of the current line")
            check = check.parent

        siblings = node.parent.children if node.parent is not None else self._root_children
        siblings.remove(node)
        if node.parent is not None:
            if node.parent.last_child is node:
                node.parent.last_child = None
        elif self._root_last_child is node:
            self._root_last_child = None

        stack = [node]
        while stack:
            current = stack.pop()
            self._nodes_by_id.pop(current.id, None)
            stack.extend(current.children)

    def build_suggestions_request(self, max_attempts: int | None = None) -> SuggestionsRequest:
        """Snapshots everything needed to compute suggestions for the
        CURRENT position. Deliberately synchronous and cheap (no sampling
        or solving happens here) so it's safe to call from a request
        handler; the returned snapshot is then handed to run_suggestions()
        -- possibly on a background thread -- which never touches this Game
        again, so a later play/undo/redo can't race with it.

        `max_attempts` overrides the sampler's default deal-search budget
        for just this one request (e.g. a "generate more deals" retry after
        an earlier attempt only found some of the requested samples under
        tight constraints); it isn't persisted onto the Game."""
        if self.curplayer not in self.suggestible_seats:
            raise DomainError("suggestions are only available on a suggestible seat's turn")

        predeal = self.trick_state.predeal()
        trump = self.trick_state.contract.denom
        fragments = tuple(
            fragment
            for seat, constraints in self.constraints_by_seat.items()
            for fragment in constraints.compile(seat, trump)
        )
        unknown_seats = self.trick_state.unknown_seats
        cards_played = tuple(card for _, card in self.trick_state.play_history)
        played_by_seat = {
            seat: tuple(card for s, card in self.trick_state.play_history if s is seat)
            for seat in unknown_seats
        }
        return SuggestionsRequest(
            predeal=predeal,
            fragments=fragments,
            num_samples=self.num_samples,
            play_history=cards_played,
            trump=trump,
            first=self.trick_state.opening_leader,
            ns_tricks_won=self.trick_state.ns_tricks_won,
            tricks_needed=self.tricks_needed,
            unknown_seats=unknown_seats,
            max_attempts=max_attempts if max_attempts is not None else DEFAULT_MAX_ATTEMPTS,
            played_by_seat=played_by_seat,
        )

    def get_suggestions(self) -> SuggestionsResult:
        request = self.build_suggestions_request()
        *_, (_, result) = run_suggestions(request, self.sampler, self.solver)
        return result
