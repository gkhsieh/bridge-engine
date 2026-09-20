"""Standalone CLI demo of Phase 2: plays a hardcoded deal from the top,
printing suggestions at each North/South decision and recording every card
exactly as an opponent's real play would be recorded.

Run: .venv\\Scripts\\python.exe backend\\scripts\\smoke_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from endplay.dealer import generate_deal
from endplay.types import Deal, Denom, Player

from backend.app.domain.constraints import HcpRange, SeatConstraints
from backend.app.domain.contract import Contract
from backend.app.domain.game import Game

TRUMP = Denom.spades
ON_LEAD = Player.west
CONTRACT = Contract(level=4, denom=TRUMP)


def lowest_legal(deal: Deal):
    hand = deal.curhand
    curtrick = deal.curtrick
    if curtrick:
        led_suit = curtrick[0].suit
        same_suit = sorted((c for c in hand if c.suit == led_suit), key=lambda c: c.rank.value)
        if same_suit:
            return same_suit[0]
    return sorted(hand, key=lambda c: c.rank.value)[0]


def main() -> None:
    full_deal = generate_deal()
    pbn = str(full_deal)
    print(f"Full deal (for reference only — the tool never sees E/W): {pbn}")
    print(f"Contract: {CONTRACT.level}{CONTRACT.denom.name}, opening lead: {ON_LEAD.name}\n")

    reference = Deal(pbn)
    reference.trump = TRUMP
    reference.first = ON_LEAD

    game = Game.setup(
        contract=CONTRACT,
        north_hand=str(reference.north),
        south_hand=str(reference.south),
        on_lead=ON_LEAD,
        east_constraints=SeatConstraints(hcp=HcpRange(min=0, max=37)),
        west_constraints=SeatConstraints(hcp=HcpRange(min=0, max=37)),
        num_samples=200,
    )

    trick_num = 1
    while not game.is_complete:
        seat = game.curplayer
        card = lowest_legal(reference)

        if seat in (Player.north, Player.south):
            print(f"Trick {trick_num}, {seat.name} to play:")
            for s in game.get_suggestions().suggestions:
                print(f"  {s.card}  avg_tricks={s.avg_tricks:.2f}  make%={s.make_pct:.0f}")
            print(f"  -> playing {card}\n")
        else:
            print(f"Trick {trick_num}, {seat.name} plays {card} (observed)\n")

        game.play_card(seat, card)
        reference.play(card)
        if len(game.trick_state.play_history) % 4 == 0:
            trick_num += 1

    print(
        f"Final: NS {game.trick_state.ns_tricks_won} - "
        f"EW {game.trick_state.ew_tricks_won} "
        f"({'made' if game.trick_state.ns_tricks_won >= CONTRACT.tricks_needed else 'went down'})"
    )


if __name__ == "__main__":
    main()
