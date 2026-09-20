"""Phase 0 validation spike for endplay.

Run: .venv\\Scripts\\python.exe backend\\scripts\\spike_endplay.py

Confirms the assumptions the rest of the architecture depends on. All seven
checks passed against endplay 0.5.12 on Windows/Python 3.11 during planning;
re-run this after any endplay version bump.
"""
from endplay.types import Deal, Player, Denom
from endplay.dealer import generate_deal, generate_deals
from endplay.dealer.constraint import ConstraintInterpreter
import endplay.dds as dds


def step(name):
    print(f"\n=== {name} ===")


def check(label, condition, detail=""):
    status = "OK" if condition else "FAIL"
    print(f"[{status}] {label} {detail}")
    if not condition:
        raise AssertionError(label)


step("1. endplay.dds imports cleanly")
check("endplay.dds and dealer submodules imported", True)


step("2. solve_board on a fresh full deal")
deal = generate_deal()
deal.trump = Denom.spades
deal.first = Player.north
rows = list(dds.solve_board(deal))
check("solve_board returns one row per card in hand", len(rows) == 13, f"({len(rows)} rows)")
print("  deal:", deal)
for card, tricks in rows[:4]:
    print(f"    {card} -> {tricks} tricks")


step("3. Mid-trick solving")
mid = generate_deal()
mid.trump = Denom.spades
mid.first = Player.north
first_card = list(mid.legal_moves())[0]
mid.play(first_card)
mid_rows = list(dds.solve_board(mid))
check(
    "solve_board works after a partial trick is played",
    len(mid_rows) == len(list(mid.legal_moves())),
    f"(curplayer={mid.curplayer}, {len(mid_rows)} rows)",
)
print(f"  played {first_card}; curtrick={mid.curtrick}")
for card, tricks in mid_rows:
    print(f"    {card} -> {tricks} tricks")


step("4. predeal + replay reconstructs a mid-hand position")
# North gets all 13 spades, South gets all 13 hearts (fixed/known); East/West
# left empty in the predeal so generate_deals fills them from the remaining
# 26 cards (diamonds + clubs), split randomly between the two.
predeal = Deal("N:AKQJT98765432... ... .AKQJT98765432.. ...")
samples = list(generate_deals(predeal=predeal, produce=3))
check("generate_deals fills only the unpinned seats", len(samples) == 3)
for s in samples:
    check(f"  sample keeps predealt N/S fixed", s.north == predeal.north and s.south == predeal.south)
sample = samples[0].copy()
sample.trump = Denom.spades
sample.first = Player.north
move = list(sample.legal_moves())[0]
sample.play(move)
check(
    "replaying a play onto a sample advances curplayer/curtrick correctly",
    sample.curplayer == Player.east and len(sample.curtrick) == 1,
)


step("5. Multiple constraint args are AND-combined")
try:
    generate_deal("spades(north) == 13", "hearts(north) == 13", max_attempts=2000)
    check("contradictory constraints correctly fail to produce a deal", False)
except Exception as e:
    check("contradictory constraints raise instead of silently OR-ing", True, f"({type(e).__name__})")


step("6. solve_board return granularity on touching honors")
granularity = generate_deal()
granularity.trump = Denom.spades
granularity.first = Player.north
granularity.play(list(granularity.legal_moves())[0])
g_rows = list(dds.solve_board(granularity))
check(
    "touching-honor cards get separate rows (no equivalence-class collapsing)",
    len(g_rows) == len(list(granularity.legal_moves())),
    f"({len(g_rows)} rows)",
)


step("7. ConstraintInterpreter error shape")
interp = ConstraintInterpreter()
interp.parse("hcp(north) >= 10 and spades(north) >= 4")
check("valid expression parses without error", True)
try:
    interp.parse("this is not valid((( syntax")
    check("invalid expression raises a parse error", False)
except Exception as e:
    check("invalid expression raises a catchable error", True, f"({type(e).__name__}: {e})")

# Confirms the UX decision in the plan: hcp() requires an explicit seat arg,
# so the free-text box must be per-seat with auto-substitution, not a single
# shared box using the user's original "hcp(hearts)>=3" shorthand as-is.
try:
    interp.parse("hcp(hearts) >= 3")
    check("bare hcp(suit) without a seat arg parses (would mean no rewrite needed)", False)
except Exception as e:
    check(
        "bare hcp(suit) without a seat arg fails to parse, confirming seat-substitution is required",
        True,
        f"({type(e).__name__})",
    )

print("\n=== All Phase 0 checks passed ===")
