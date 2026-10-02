"""Orchestrates a single hand (declaring or defending) end to end: setup,
recording plays (both suggestible-seat choices and observed unknown-seat
cards), linear undo/redo/jump-to-trick-boundary navigation through what's
actually been played, and computing per-card suggestions via Monte Carlo
double-dummy simulation. See trick_state.py's module docstring for how
"known"/"unknown" seats generalize across declaring and defense mode.

Each Game holds exactly ONE linear history -- diverging mid-hand (undo,
then play something genuinely different) permanently discards whatever
was ahead of that point. Keeping two different lines alive at once is a
job for two separate Games instead (see Game.clone() and the frontend's
"duplicate to new tab" feature) -- this is deliberately simpler than an
earlier version of this file, which kept a full tree of every abandoned
branch reachable forever; that turned out to be more complexity than it
was worth in practice."""
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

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
class Game:
    trick_state: TrickState
    # Keyed by the two unknown seats (trick_state.unknown_seats).
    constraints_by_seat: dict[Player, SeatConstraints] = field(default_factory=dict)
    # A single raw dealer-syntax fragment spanning multiple seats at once
    # (e.g. "hcp(north)+hcp(south)==28"), set once at setup and never edited
    # mid-hand -- unlike constraints_by_seat, every term in this string must
    # already name its own seat explicitly (see constraints.
    # validate_global_constraint), since there's no single implicit seat a
    # cross-seat expression could default to.
    global_constraints: str = ""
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
    # One linear history: _history[i] is the TrickState right after
    # _actions[i] was applied (_actions[0] is always None, for the initial
    # pre-any-action state). _index is the current position. Replaying the
    # exact next action already in _actions (a plain redo) just moves
    # _index forward without touching either list; a genuinely different
    # action truncates both past _index first -- see _advance.
    _history: list[TrickState] = field(default_factory=list, init=False, repr=False)
    _actions: list[Optional[tuple[str, Player, Card]]] = field(default_factory=list, init=False, repr=False)
    _index: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self._history = [self.trick_state.copy()]
        self._actions = [None]
        self._index = 0

    @classmethod
    def setup(
        cls,
        contract: Contract,
        hands: dict[Player, str],
        on_lead: Player,
        constraints_by_seat: dict[Player, SeatConstraints] | None = None,
        known_cards_by_seat: dict[Player, list[Card]] | None = None,
        num_samples: int = DEFAULT_NUM_SAMPLES,
        global_constraints: str = "",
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
            global_constraints=global_constraints,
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
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._index < len(self._history) - 1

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

    def _advance(self, kind: str, seat: Player, card: Card, apply: Callable[[TrickState], None]) -> None:
        """Shared machinery for play_card/add_known_card: if this exact
        action is already the next one recorded in this tab's own history
        (redoing by playing/pinning the same thing again after an undo),
        just step forward onto it -- doesn't touch the history at all, so
        whatever's still further ahead stays intact. Otherwise it's a
        genuine divergence: apply it to a fresh copy of the state,
        permanently discard everything that was previously ahead of here,
        and append the new state as the only future from this point on.
        Diverging like this is the ONE way to lose a line for good -- keep
        it alive first (see Game.clone) if that matters."""
        next_index = self._index + 1
        if next_index < len(self._actions) and self._actions[next_index] == (kind, seat, card):
            self._index = next_index
            self.trick_state = self._history[self._index]
            return
        new_state = self.trick_state.copy()
        apply(new_state)  # raises DomainError on failure; nothing recorded if so
        del self._history[next_index:]
        del self._actions[next_index:]
        self._history.append(new_state)
        self._actions.append((kind, seat, card))
        self._index = next_index
        self.trick_state = new_state

    def add_known_card(self, seat: Player, card: Card) -> None:
        """Pins an additional known card mid-hand (idempotent if already
        pinned to this seat). Recorded in the same history as play_card, so
        pinning a card -- like playing one -- can be undone and redone."""
        self._advance("pin", seat, card, lambda ts: ts.add_known_card(seat, card))

    def remove_known_card(self, seat: Player, card: Card) -> None:
        """Un-pins a previously pinned (not yet played) card -- recorded in
        the history like add_known_card, so it can be undone too."""
        self._advance("unpin", seat, card, lambda ts: ts.remove_known_card(seat, card))

    def play_card(self, seat: Player, card: Card) -> None:
        self._advance("play", seat, card, lambda ts: ts.play(seat, card))

    def undo_card(self) -> None:
        """Reverts the single most recent action -- a played card, or a card
        pinned to a defender's known-card ledger via add_known_card. Unlike
        undo_trick, this doesn't target a play-count at all (a pin doesn't
        change one); it just steps back one position in the history."""
        if self._index == 0:
            raise DomainError("nothing to undo")
        self._index -= 1
        self.trick_state = self._history[self._index]

    def undo_trick(self) -> None:
        """Reverts to the start of the current trick, or the whole previous
        trick if no cards have been played to the current one yet -- or, if
        nothing has been played at all (only pins so far), just the single
        most recent pin, same as undo_card."""
        if self._index == 0:
            raise DomainError("nothing to undo")
        current = len(self.trick_state.play_history)
        if current == 0:
            self.undo_card()
            return
        target_len = ((current - 1) // 4) * 4
        while len(self.trick_state.play_history) > target_len:
            self.undo_card()

    def redo_card(self) -> None:
        """Re-applies the next action already recorded in this tab's own
        history."""
        if self._index >= len(self._history) - 1:
            raise DomainError("nothing to redo")
        self._index += 1
        self.trick_state = self._history[self._index]

    def redo_trick(self) -> None:
        """Re-applies undone plays up to the next trick boundary (or as many
        as are available, if fewer than a full trick were undone)."""
        if self._index >= len(self._history) - 1:
            raise DomainError("nothing to redo")
        current = len(self.trick_state.play_history)
        target_len = ((current // 4) + 1) * 4
        while self._index < len(self._history) - 1 and len(self.trick_state.play_history) < target_len:
            self.redo_card()

    def jump_to_trick_boundary(self, trick_index: int) -> None:
        """Moves directly to the position right before trick `trick_index`'s
        own first card (0 = the very start of the hand) -- used by a
        trick-history chip click. If a card was pinned exactly at this
        boundary, picks the LATEST matching point in the history so that
        pin is kept rather than undone along with it."""
        target_len = trick_index * 4
        match = None
        for i, state in enumerate(self._history):
            if len(state.play_history) == target_len:
                match = i
        if match is None:
            raise DomainError(f"no such trick boundary: {trick_index}")
        self._index = match
        self.trick_state = self._history[self._index]

    def jump_to_latest(self) -> None:
        """Moves directly to the very end of this tab's own recorded
        history -- the furthest point ever reached, whether or not it
        happens to land on a trick boundary. Unlike jump_to_trick_boundary
        (which only ever targets a full-trick-aligned position, since
        that's all a trick-history chip click needs), this is for the ">>"
        chip: after jumping/undoing back to look at an earlier point, it
        returns to wherever play had actually gotten to, even if that's
        mid-trick. A no-op (not an error) if already there, since -- unlike
        undo/redo -- there's no real "nothing to do here" failure mode a
        caller needs to distinguish; it's always a valid position to be
        at."""
        self._index = len(self._history) - 1
        self.trick_state = self._history[self._index]

    def future_cards(self) -> list[tuple[Player, Card]]:
        """Every real card played beyond the current position, in this
        tab's own single recorded future (empty once nothing's redoable) --
        what the trick-history row's dashed "future" chips show. Pins never
        appear here (they don't extend play_history at all)."""
        latest_play_history = self._history[-1].play_history
        return latest_play_history[len(self.trick_state.play_history) :]

    def clone(self) -> "Game":
        """An independent copy of this game at its CURRENT position, for
        "duplicate to new tab": forks everything played so far (including
        this tab's own undo/redo history) into a brand-new Game: playing,
        undoing, or redoing on either copy from here on never affects the
        other. Much simpler than it would have been under the old
        branch-tree model, since there's no tree to rebuild here at all,
        just one array."""
        cloned = Game(
            trick_state=self.trick_state.copy(),
            constraints_by_seat=dict(self.constraints_by_seat),
            global_constraints=self.global_constraints,
            suggestible_seats=self.suggestible_seats,
            num_samples=self.num_samples,
            tricks_needed_override=self.tricks_needed_override,
        )
        cloned._history = [state.copy() for state in self._history]
        cloned._actions = list(self._actions)
        cloned._index = self._index
        return cloned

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
        if self.global_constraints.strip():
            fragments = fragments + (self.global_constraints,)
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
