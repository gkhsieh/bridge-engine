"""Owns the single source of truth for an in-progress hand: the master Deal,
the append-only play history (Deal itself clears curtrick each trick and
doesn't retain history), the running NS/EW trick tally, and the East/West
known-card ledger.

The master Deal only ever holds North/South's real known hands; East/West
are left empty since their real hands are exactly what we don't know. Every
seat's play still goes through endplay's Deal.play() uniformly: North/South
plays pass from_hand=True (their tracked hand shrinks and legal_moves()/
curhand reflect reality), while East/West plays pass from_hand=False (we
record what was observed at the real table without needing to know their
hand — Deal.play() accepts and tracks the card in curtrick regardless, and
still advances curplayer and resolves trick winners correctly either way).

The East/West ledger accumulates both cards pinned before play starts (e.g.
a known opening lead) and every card either seat is later observed playing
— once played, a card is proven to have started there. `predeal()` turns
this ledger straight into the predeal the sampler needs, which is how
"known cards learned during play" narrows future sampling with no separate
mechanism.
"""
from dataclasses import dataclass, field

from endplay.types import Card, Deal, Denom, Player, Rank

from .contract import Contract
from .errors import IllegalPlayError

_KNOWN_HAND_SEATS = (Player.north, Player.south)
_SUITS = (Denom.spades, Denom.hearts, Denom.diamonds, Denom.clubs)
_ALL_CARDS = [Card(rank=r, suit=s) for s in _SUITS for r in Rank]


def hand_string(cards: set[Card]) -> str:
    """Renders a set of cards as a PBN-style partial-hand string, e.g. a
    hand holding only the 5 and 2 of clubs becomes "...52". Public so
    routes_constraints.py's "generate examples" preview can pin known cards
    into its own predeal the same way predeal() does here."""
    by_suit: dict[Denom, list[Rank]] = {s: [] for s in _SUITS}
    for card in cards:
        by_suit[card.suit].append(card.rank)
    suit_strings = (
        "".join(rank.name[1:] for rank in sorted(by_suit[suit], key=lambda r: r.value, reverse=True))
        for suit in _SUITS
    )
    return ".".join(suit_strings)


@dataclass
class TrickState:
    contract: Contract
    deal: Deal  # master deal: N/S real hands set, E/W left empty
    opening_leader: Player  # trick-1 leader; deal.first mutates as tricks complete, this doesn't
    original_north_hand: str  # deal.north shrinks as North actually plays; predeal() needs the full hand
    original_south_hand: str
    play_history: list[tuple[Player, Card]] = field(default_factory=list)
    ns_tricks_won: int = 0
    ew_tricks_won: int = 0
    known_east: set[Card] = field(default_factory=set)
    known_west: set[Card] = field(default_factory=set)

    @classmethod
    def new(
        cls,
        contract: Contract,
        north_hand: str,
        south_hand: str,
        on_lead: Player,
    ) -> "TrickState":
        deal = Deal()
        deal.north = north_hand
        deal.south = south_hand
        deal.trump = contract.denom
        deal.first = on_lead
        return cls(
            contract=contract,
            deal=deal,
            opening_leader=on_lead,
            original_north_hand=str(deal.north),
            original_south_hand=str(deal.south),
        )

    def copy(self) -> "TrickState":
        """An independent snapshot, for undo/redo history."""
        return TrickState(
            contract=self.contract,
            deal=self.deal.copy(),
            opening_leader=self.opening_leader,
            original_north_hand=self.original_north_hand,
            original_south_hand=self.original_south_hand,
            play_history=list(self.play_history),
            ns_tricks_won=self.ns_tricks_won,
            ew_tricks_won=self.ew_tricks_won,
            known_east=set(self.known_east),
            known_west=set(self.known_west),
        )

    @property
    def curplayer(self) -> Player:
        return self.deal.curplayer

    @property
    def is_complete(self) -> bool:
        return len(self.play_history) == 52

    def legal_options(self) -> list[Card]:
        """Real legal moves for North/South. For East/West (whose real hand
        we don't track, so we can't check follow-suit legality for them):
        cards not yet accounted for anywhere, PLUS any card already pinned
        specifically to the seat on play (e.g. a known opening lead, a card
        pinned via mid-hand info, or one inferred from a discard elsewhere)
        that hasn't been played yet — those are confirmed theirs and still
        need to be selectable when it's actually their turn to play them.

        Follow-suit legality is checked directly rather than via endplay's
        Deal.legal_moves(), which calls into the DDS engine and requires a
        complete 52-card deal — the master deal here deliberately leaves
        East/West empty, so that call would fail."""
        if self.curplayer in _KNOWN_HAND_SEATS:
            return self._known_seat_legal_moves(self.curplayer)

        my_ledger = self.known_west if self.curplayer is Player.west else self.known_east
        already_played = {c for _, c in self.play_history}
        my_unplayed_known = my_ledger - already_played
        my_played_count = sum(1 for s, _ in self.play_history if s is self.curplayer)
        my_remaining_count = 13 - my_played_count

        if len(my_unplayed_known) >= my_remaining_count:
            # This seat's entire remaining hand is already known (pinned at
            # setup, via mid-hand info, or inferred from an earlier void) --
            # there's nothing else they could possibly hold, whether or not
            # they're leading this trick. Without this, a defender known to
            # hold e.g. only two diamonds could still be offered an
            # unrelated unaccounted heart that actually belongs to the
            # OTHER defender -- confirmed directly: this let a card get
            # "played" by the wrong seat, which corrupts predeal() (the
            # same card ends up owed to two seats) and can leave the other
            # defender with too few legal options on a later trick.
            pool = set(my_unplayed_known)
        else:
            pool = set(self._unaccounted_cards()) | my_unplayed_known

        curtrick = self.deal.curtrick
        if curtrick:
            led_suit = curtrick[0].suit
            pinned_of_led_suit = {c for c in my_unplayed_known if c.suit == led_suit}
            if pinned_of_led_suit:
                # A card of the led suit is already pinned to this seat
                # specifically (e.g. via a void inference from an earlier
                # discard elsewhere in the trick), so they're proven to hold
                # the suit and must follow it -- restrict to cards of that
                # suit only. Without this, a defender known to be the only
                # possible holder of a suit could still be offered an
                # off-suit card here, which then corrupts predeal() (the
                # same card ends up owed to two different seats) and DDS
                # chokes on the resulting sample downstream.
                pool = {c for c in pool if c.suit == led_suit}
        return list(pool)

    def _is_north_south_card(self, card: Card) -> bool:
        """True if `card` belongs to North or South, whether or not it's
        already been played -- self.deal.north/south alone only reflects
        what's still *remaining* in hand (from_hand=True removes a card the
        moment it's played), so checking only those would miss an
        already-played N/S card and let it be wrongly pinned to a
        defender's ledger too."""
        if card in self.deal.north or card in self.deal.south:
            return True
        return any(s in _KNOWN_HAND_SEATS and c == card for s, c in self.play_history)

    def _known_seat_legal_moves(self, seat: Player) -> list[Card]:
        hand = self.deal.north if seat is Player.north else self.deal.south
        curtrick = self.deal.curtrick
        if not curtrick:
            return list(hand)
        led_suit = curtrick[0].suit
        same_suit = [c for c in hand if c.suit == led_suit]
        return same_suit if same_suit else list(hand)

    def _unaccounted_cards(self) -> list[Card]:
        accounted = (
            {card for _, card in self.play_history}
            | set(self.deal.north)
            | set(self.deal.south)
            | self.known_east
            | self.known_west
        )
        return [c for c in _ALL_CARDS if c not in accounted]

    def add_known_card(self, seat: Player, card: Card) -> None:
        """Pins a card to East/West, either before play starts (e.g. a known
        opening lead or a card revealed by a bidding convention) or mid-hand
        as the user infers more. Idempotent if already pinned to this seat."""
        if seat not in (Player.east, Player.west):
            raise IllegalPlayError("only East/West cards can be pinned to the ledger")
        if self._is_north_south_card(card):
            raise IllegalPlayError(f"{card} is already known to be in North/South's hand")
        other_ledger = self.known_west if seat is Player.east else self.known_east
        if card in other_ledger:
            raise IllegalPlayError(f"{card} is already known to belong to a different seat")
        played_by = next((s for s, c in self.play_history if c == card), None)
        if played_by is not None and played_by is not seat:
            raise IllegalPlayError(f"{card} was already played by {played_by.name}")
        ledger = self.known_east if seat is Player.east else self.known_west
        if card not in ledger and len(ledger) >= 13:
            raise IllegalPlayError(f"{seat.name} already has 13 known cards; can't pin another")
        ledger.add(card)
        self._infer_full_hand_known(seat)

    def predeal(self) -> Deal:
        """North/South's full real hands plus everything known/observed for
        East/West so far — what the sampler builds its samples on top of.

        Uses the original full hands, not self.deal.north/south, which
        shrink as North/South actually play their cards (from_hand=True)."""
        predeal = Deal()
        predeal.north = self.original_north_hand
        predeal.south = self.original_south_hand
        predeal.east = hand_string(self.known_east)
        predeal.west = hand_string(self.known_west)
        return predeal

    def play(self, seat: Player, card: Card) -> None:
        if seat != self.curplayer:
            raise IllegalPlayError(f"it is {self.curplayer.name}'s turn, not {seat.name}'s")
        if any(card == played for _, played in self.play_history):
            raise IllegalPlayError(f"{card} has already been played")

        is_known_seat = seat in _KNOWN_HAND_SEATS
        if is_known_seat:
            if card not in self._known_seat_legal_moves(seat):
                raise IllegalPlayError(f"{card} is not a legal play for {seat.name}")
        else:
            if self._is_north_south_card(card):
                raise IllegalPlayError(f"{card} is already known to be in North/South's hand")
            other_ledger = self.known_west if seat is Player.east else self.known_east
            if card in other_ledger:
                raise IllegalPlayError(f"{card} is already known to belong to a different seat")

        led_suit = self.deal.curtrick[0].suit if self.deal.curtrick else None
        trick_completes = len(self.deal.curtrick) == 3
        self.deal.play(card, from_hand=is_known_seat)
        self.play_history.append((seat, card))

        if not is_known_seat:
            ledger = self.known_east if seat is Player.east else self.known_west
            ledger.add(card)
            if led_suit is not None and card.suit != led_suit:
                # A defender who doesn't follow suit is void in the led suit
                # (they couldn't have discarded/ruffed otherwise) -- every
                # remaining unaccounted card of that suit must belong to the
                # other defender.
                self._infer_void(seat, led_suit)
            # Playing a card shrinks this seat's remaining count without
            # necessarily pinning anything new -- if their already-known,
            # still-unplayed cards now account for their ENTIRE remaining
            # hand, every other still-unaccounted card must belong to the
            # other defender (nowhere else for it to be).
            self._infer_full_hand_known(seat)

        if trick_completes:
            if self.deal.first in _KNOWN_HAND_SEATS:
                self.ns_tricks_won += 1
            else:
                self.ew_tricks_won += 1

    def _infer_void(self, void_seat: Player, suit: Denom) -> None:
        other_seat = Player.west if void_seat is Player.east else Player.east
        for card in [c for c in self._unaccounted_cards() if c.suit == suit]:
            self.add_known_card(other_seat, card)

    def _infer_full_hand_known(self, seat: Player) -> None:
        """If `seat`'s entire remaining (unplayed) hand is already known --
        pinned-but-unplayed cards for this seat number at least as many as
        they have left to play -- every other still-unaccounted card must
        belong to the OTHER defender; there's nowhere else for it to be.
        Same reasoning as _infer_void (a proven-empty possibility set
        forces the rest to the other seat), just triggered by "the whole
        hand is now known" instead of "a discard proved a suit void".

        Calls add_known_card for the other seat, which calls this right
        back for that seat -- safe, bounded recursion: each call either
        pins at least one new card (shrinking _unaccounted_cards, which
        the next level's loop iterates) or, once nothing is left
        unaccounted, iterates zero times and returns immediately."""
        ledger = self.known_west if seat is Player.west else self.known_east
        already_played = {c for _, c in self.play_history}
        unplayed_known = len(ledger - already_played)
        played_by_seat = sum(1 for s, _ in self.play_history if s is seat)
        remaining = 13 - played_by_seat
        if unplayed_known < remaining:
            return
        other_seat = Player.west if seat is Player.east else Player.east
        for card in self._unaccounted_cards():
            self.add_known_card(other_seat, card)
