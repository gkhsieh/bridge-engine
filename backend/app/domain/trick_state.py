"""Owns the single source of truth for an in-progress hand: the master Deal,
the append-only play history (Deal itself clears curtrick each trick and
doesn't retain history), the running NS/EW trick tally, and the ledger of
what's known about the two seats whose hands aren't fully visible.

Which two seats are "known" (dealt/entered at setup, fully visible from the
start) and which two are "unknown" (tracked only via observed plays and
pins) is NOT fixed to North/South -- it's parametrized per game via
`known_seats`. In declaring mode known_seats is (north, south) (South
declares, North is dummy) and unknown_seats is (east, west). In defense
mode known_seats is (south, dummy) where dummy is east or west (whichever
isn't declarer) -- a diagonal pairing, not a partnership -- and
unknown_seats is (north, declarer). See game.py for the seat-role formula
that derives known_seats from a contract's declarer.

The master Deal only ever holds the two known seats' real hands; the two
unknown seats are left empty since their real hands are exactly what we
don't know. Every seat's play still goes through endplay's Deal.play()
uniformly: a known seat plays with from_hand=True (their tracked hand
shrinks and legal_moves()/curhand reflect reality), while an unknown seat
plays with from_hand=False (we record what was observed at the real table
without needing to know their hand -- Deal.play() accepts and tracks the
card in curtrick regardless, and still advances curplayer and resolves
trick winners correctly either way).

The unknown-seat ledger accumulates both cards pinned before play starts
(e.g. a known opening lead) and every card either unknown seat is later
observed playing -- once played, a card is proven to have started there.
`predeal()` turns this ledger straight into the predeal the sampler needs,
which is how "known cards learned during play" narrows future sampling
with no separate mechanism.

The NS/EW trick tally is always computed from the REAL north/south vs.
east/west partnership (deal.first's actual seat), never from known_seats
membership -- those two things only coincide in declaring mode. Getting
this wrong would, in defense mode, miscount a trick won by dummy (on the
declaring side) as belonging to South's (defending) side.
"""
from dataclasses import dataclass, field

from endplay.types import Card, Deal, Denom, Player, Rank

from .contract import Contract
from .errors import IllegalPlayError

_ALL_SEATS = (Player.north, Player.east, Player.south, Player.west)
_NS_PARTNERSHIP = (Player.north, Player.south)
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
    deal: Deal  # master deal: the two known seats' real hands set, the two unknown seats left empty
    known_seats: tuple[Player, Player]
    opening_leader: Player  # trick-1 leader; deal.first mutates as tricks complete, this doesn't
    original_hands: dict[Player, str]  # each known seat's full starting hand; predeal() needs it as deal.<seat> shrinks
    play_history: list[tuple[Player, Card]] = field(default_factory=list)
    ns_tricks_won: int = 0
    ew_tricks_won: int = 0
    known_by_seat: dict[Player, set[Card]] = field(default_factory=dict)  # keyed by the two unknown seats

    @classmethod
    def new(
        cls,
        contract: Contract,
        known_seats: tuple[Player, Player],
        hands: dict[Player, str],
        on_lead: Player,
    ) -> "TrickState":
        deal = Deal()
        for seat in known_seats:
            setattr(deal, seat.name, hands[seat])
        deal.trump = contract.denom
        deal.first = on_lead
        unknown_seats = tuple(s for s in _ALL_SEATS if s not in known_seats)
        return cls(
            contract=contract,
            deal=deal,
            known_seats=known_seats,
            opening_leader=on_lead,
            original_hands={seat: str(getattr(deal, seat.name)) for seat in known_seats},
            known_by_seat={seat: set() for seat in unknown_seats},
        )

    @property
    def unknown_seats(self) -> tuple[Player, ...]:
        return tuple(s for s in _ALL_SEATS if s not in self.known_seats)

    def copy(self) -> "TrickState":
        """An independent snapshot, for undo/redo history."""
        return TrickState(
            contract=self.contract,
            deal=self.deal.copy(),
            known_seats=self.known_seats,
            opening_leader=self.opening_leader,
            original_hands=dict(self.original_hands),
            play_history=list(self.play_history),
            ns_tricks_won=self.ns_tricks_won,
            ew_tricks_won=self.ew_tricks_won,
            known_by_seat={seat: set(cards) for seat, cards in self.known_by_seat.items()},
        )

    @property
    def curplayer(self) -> Player:
        return self.deal.curplayer

    @property
    def is_complete(self) -> bool:
        return len(self.play_history) == 52

    def legal_options(self) -> list[Card]:
        """Real legal moves for a known seat. For an unknown seat (whose
        real hand we don't track, so we can't check follow-suit legality
        for them): cards not yet accounted for anywhere, PLUS any card
        already pinned specifically to the seat on play (e.g. a known
        opening lead, a card pinned via mid-hand info, or one inferred
        from a discard elsewhere) that hasn't been played yet -- those are
        confirmed theirs and still need to be selectable when it's
        actually their turn to play them.

        Follow-suit legality is checked directly rather than via endplay's
        Deal.legal_moves(), which calls into the DDS engine and requires a
        complete 52-card deal -- the master deal here deliberately leaves
        the two unknown seats empty, so that call would fail."""
        if self.curplayer in self.known_seats:
            return self._known_seat_legal_moves(self.curplayer)

        my_ledger = self.known_by_seat[self.curplayer]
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
            # OTHER unknown seat -- confirmed directly: this let a card get
            # "played" by the wrong seat, which corrupts predeal() (the
            # same card ends up owed to two seats) and can leave the other
            # unknown seat with too few legal options on a later trick.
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
                # suit only. Without this, a seat known to be the only
                # possible holder of a suit could still be offered an
                # off-suit card here, which then corrupts predeal() (the
                # same card ends up owed to two different seats) and DDS
                # chokes on the resulting sample downstream.
                pool = {c for c in pool if c.suit == led_suit}
        return list(pool)

    def _is_known_seat_card(self, card: Card) -> bool:
        """True if `card` belongs to either known seat, whether or not it's
        already been played -- checking only self.deal.<seat> would miss an
        already-played card (removed the moment it's played with
        from_hand=True) and let it be wrongly pinned to an unknown seat's
        ledger too."""
        if any(card in getattr(self.deal, seat.name) for seat in self.known_seats):
            return True
        return any(s in self.known_seats and c == card for s, c in self.play_history)

    def _known_seat_legal_moves(self, seat: Player) -> list[Card]:
        hand = getattr(self.deal, seat.name)
        curtrick = self.deal.curtrick
        if not curtrick:
            return list(hand)
        led_suit = curtrick[0].suit
        same_suit = [c for c in hand if c.suit == led_suit]
        return same_suit if same_suit else list(hand)

    def _unaccounted_cards(self) -> list[Card]:
        accounted = {card for _, card in self.play_history}
        for seat in self.known_seats:
            accounted |= set(getattr(self.deal, seat.name))
        for cards in self.known_by_seat.values():
            accounted |= cards
        return [c for c in _ALL_CARDS if c not in accounted]

    def add_known_card(self, seat: Player, card: Card) -> None:
        """Pins a card to one of the two unknown seats, either before play
        starts (e.g. a known opening lead or a card revealed by a bidding
        convention) or mid-hand as the user infers more. Idempotent if
        already pinned to this seat."""
        if seat not in self.unknown_seats:
            raise IllegalPlayError("only the two unknown seats' cards can be pinned to the ledger")
        if self._is_known_seat_card(card):
            raise IllegalPlayError(f"{card} is already known to be in a known seat's hand")
        other_seat = next(s for s in self.unknown_seats if s is not seat)
        other_ledger = self.known_by_seat[other_seat]
        if card in other_ledger:
            raise IllegalPlayError(f"{card} is already known to belong to a different seat")
        played_by = next((s for s, c in self.play_history if c == card), None)
        if played_by is not None and played_by is not seat:
            raise IllegalPlayError(f"{card} was already played by {played_by.name}")
        ledger = self.known_by_seat[seat]
        if card not in ledger and len(ledger) >= 13:
            raise IllegalPlayError(f"{seat.name} already has 13 known cards; can't pin another")
        ledger.add(card)
        self._infer_full_hand_known(seat)

    def remove_known_card(self, seat: Player, card: Card) -> None:
        """Un-pins a card that was pinned to one of the two unknown seats --
        the opposite of add_known_card. A card the seat has actually PLAYED
        can't be removed (it's a fact of the hand now, not an assumption)."""
        if seat not in self.unknown_seats:
            raise IllegalPlayError("only the two unknown seats' cards can be pinned to the ledger")
        if any(s is seat and c == card for s, c in self.play_history):
            raise IllegalPlayError(f"{card} was already played by {seat.name}; it can't be un-pinned")
        ledger = self.known_by_seat[seat]
        if card not in ledger:
            raise IllegalPlayError(f"{card} isn't pinned to {seat.name}")
        ledger.discard(card)

    def predeal(self) -> Deal:
        """The two known seats' full real hands plus everything
        known/observed for the two unknown seats so far -- what the
        sampler builds its samples on top of.

        Uses the original full hands, not deal.<seat>, which shrink as a
        known seat actually plays its cards (from_hand=True)."""
        predeal = Deal()
        for seat in self.known_seats:
            setattr(predeal, seat.name, self.original_hands[seat])
        for seat in self.unknown_seats:
            setattr(predeal, seat.name, hand_string(self.known_by_seat[seat]))
        return predeal

    def play(self, seat: Player, card: Card) -> None:
        if seat != self.curplayer:
            raise IllegalPlayError(f"it is {self.curplayer.name}'s turn, not {seat.name}'s")
        if any(card == played for _, played in self.play_history):
            raise IllegalPlayError(f"{card} has already been played")

        is_known_seat = seat in self.known_seats
        if is_known_seat:
            if card not in self._known_seat_legal_moves(seat):
                raise IllegalPlayError(f"{card} is not a legal play for {seat.name}")
        else:
            if self._is_known_seat_card(card):
                raise IllegalPlayError(f"{card} is already known to be in a known seat's hand")
            other_seat = next(s for s in self.unknown_seats if s is not seat)
            other_ledger = self.known_by_seat[other_seat]
            if card in other_ledger:
                raise IllegalPlayError(f"{card} is already known to belong to a different seat")

        led_suit = self.deal.curtrick[0].suit if self.deal.curtrick else None
        trick_completes = len(self.deal.curtrick) == 3
        self.deal.play(card, from_hand=is_known_seat)
        self.play_history.append((seat, card))

        if not is_known_seat:
            ledger = self.known_by_seat[seat]
            ledger.add(card)
            if led_suit is not None and card.suit != led_suit:
                # A defender who doesn't follow suit is void in the led suit
                # (they couldn't have discarded/ruffed otherwise) -- every
                # remaining unaccounted card of that suit must belong to the
                # other unknown seat.
                self._infer_void(seat, led_suit)
            # Playing a card shrinks this seat's remaining count without
            # necessarily pinning anything new -- if their already-known,
            # still-unplayed cards now account for their ENTIRE remaining
            # hand, every other still-unaccounted card must belong to the
            # other unknown seat (nowhere else for it to be).
            self._infer_full_hand_known(seat)

        if trick_completes:
            if self.deal.first in _NS_PARTNERSHIP:
                self.ns_tricks_won += 1
            else:
                self.ew_tricks_won += 1

    def _infer_void(self, void_seat: Player, suit: Denom) -> None:
        other_seat = next(s for s in self.unknown_seats if s is not void_seat)
        for card in [c for c in self._unaccounted_cards() if c.suit == suit]:
            self.add_known_card(other_seat, card)

    def _infer_full_hand_known(self, seat: Player) -> None:
        """If `seat`'s entire remaining (unplayed) hand is already known --
        pinned-but-unplayed cards for this seat number at least as many as
        they have left to play -- every other still-unaccounted card must
        belong to the OTHER unknown seat; there's nowhere else for it to
        be. Same reasoning as _infer_void (a proven-empty possibility set
        forces the rest to the other seat), just triggered by "the whole
        hand is now known" instead of "a discard proved a suit void".

        Calls add_known_card for the other seat, which calls this right
        back for that seat -- safe, bounded recursion: each call either
        pins at least one new card (shrinking _unaccounted_cards, which
        the next level's loop iterates) or, once nothing is left
        unaccounted, iterates zero times and returns immediately."""
        ledger = self.known_by_seat[seat]
        already_played = {c for _, c in self.play_history}
        unplayed_known = len(ledger - already_played)
        played_by_seat = sum(1 for s, _ in self.play_history if s is seat)
        remaining = 13 - played_by_seat
        if unplayed_known < remaining:
            return
        other_seat = next(s for s in self.unknown_seats if s is not seat)
        for card in self._unaccounted_cards():
            self.add_known_card(other_seat, card)
