from endplay.dealer import generate_deal
from endplay.types import Card, Deal, Denom, Player

from backend.app.domain.constraints import SeatConstraints
from backend.app.domain.contract import Contract
from backend.app.domain.game import Game

TRUMP = Denom.spades
ON_LEAD = Player.west
NUM_SAMPLES = 20  # small for test speed; unconstrained sampling is always cheap


def _lowest_legal(deal: Deal) -> Card:
    """A simple deterministic 'AI': follow suit with the lowest card if
    possible, else discard the lowest card of any suit."""
    hand = deal.curhand
    curtrick = deal.curtrick
    if curtrick:
        led_suit = curtrick[0].suit
        same_suit = sorted((c for c in hand if c.suit == led_suit), key=lambda c: c.rank.value)
        if same_suit:
            return same_suit[0]
    return sorted(hand, key=lambda c: c.rank.value)[0]


def _build_reference_play(pbn: str) -> tuple[list[tuple[Player, Card]], int, int]:
    """Plays out a full, fully-known deal with the same deterministic
    strategy on all four hands, returning the exact play order plus the
    resulting NS/EW trick tally as ground truth to check Game against."""
    deal = Deal(pbn)
    deal.trump = TRUMP
    deal.first = ON_LEAD
    sequence: list[tuple[Player, Card]] = []
    ns_tricks = ew_tricks = 0
    for _ in range(52):
        seat = deal.curplayer
        card = _lowest_legal(deal)
        trick_completes = len(deal.curtrick) == 3
        sequence.append((seat, card))
        deal.play(card)
        if trick_completes:
            if deal.first in (Player.north, Player.south):
                ns_tricks += 1
            else:
                ew_tricks += 1
    return sequence, ns_tricks, ew_tricks


def test_full_hand_playthrough_matches_ground_truth():
    reference_deal = generate_deal(seed=20240115)
    north_hand = str(reference_deal.north)
    south_hand = str(reference_deal.south)
    pbn = str(reference_deal)

    sequence, expected_ns, expected_ew = _build_reference_play(pbn)

    game = Game.setup(
        contract=Contract(level=1, denom=TRUMP),
        north_hand=north_hand,
        south_hand=south_hand,
        on_lead=ON_LEAD,
        east_constraints=SeatConstraints(),
        west_constraints=SeatConstraints(),
        num_samples=NUM_SAMPLES,
    )

    suggestion_checks = 0
    for seat, card in sequence:
        if game.curplayer in (Player.north, Player.south):
            suggestions = game.get_suggestions().suggestions
            assert suggestions, "expected at least one suggested card"
            for s in suggestions:
                assert 0 <= s.avg_tricks <= 13
                assert 0 <= s.make_pct <= 100
            assert card in [s.card for s in suggestions], (
                "the card about to be played should be among the suggested "
                "legal options"
            )
            suggestion_checks += 1
        game.play_card(seat, card)

    assert suggestion_checks == 26  # North and South each play exactly 13 cards
    assert game.is_complete
    assert game.trick_state.ns_tricks_won == expected_ns
    assert game.trick_state.ew_tricks_won == expected_ew
    assert game.trick_state.ns_tricks_won + game.trick_state.ew_tricks_won == 13
