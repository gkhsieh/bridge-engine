# Bridge Engine

A double-dummy bridge analysis tool: play out a hand card-by-card and get
live, double-dummy-solved suggestions for every choice, from three angles,
plus a standalone suit-combination analyzer.

![Bridge Engine screenshot](docs/screenshot.png)

## Modes

- **Declaring** — you hold South and see dummy (North); East/West are
  built from bidding-derived constraints you set (suit lengths, HCP,
  shape, or free-text custom constraints) and sampled via Monte Carlo.
- **Opening Lead** — a standalone tool: given your hand and constraints
  on the other three, ranks every candidate opening lead by average
  tricks and chance of setting the contract.
- **Defense** — you hold South and defend against a declarer to your
  left or right; dummy is tabled and visible, partner and declarer's
  remaining cards are inferred the same way as Declaring mode.
- **Simulation** — a Monte Carlo tool with constraints on all four hands
  plus cross-seat "global" constraints (e.g. `hcp(north)+hcp(south)>=28`).
  Generate a batch of deals once (as many more as you like with
  "Simulate more"), report your own per-hand or global "events" over them,
  then compare up to six contracts on that same batch — average tricks,
  score, make rate, IMPs and matchpoints, with vulnerability and doubled/
  redoubled scoring.
- **Suit Combos** — a standalone suit-combination analyzer: enter what
  the two hands hold in one suit and see every meaningfully-different
  line (not just the single best one), each with its expected tricks and
  chance of running to various trick counts. Solved exactly (an
  exhaustive search over every possible split of the missing cards, not
  a Monte Carlo estimate), adapted from
  [Free Finesse](https://github.com/elkhrt/free-finesse)'s suit-combos
  engine.

Every suggestion in the first three modes is backed by a real double-dummy solve (via
[endplay](https://github.com/dominicprice/endplay), which wraps Bo
Haglund's DDS library) over a batch of sampled deals consistent with
whatever's known and constrained — not a heuristic.

Other things worth knowing about:
- Undo/redo and a chess-notation-style branch history: nothing you've
  tried is ever discarded, and old lines are still one click away.
- A small custom constraint language on top of the usual suit-length/HCP
  boxes — `balanced(15,17)`, `suitlead(H6)`, `hcp>=16 ? shape(any 4432) :
  shape(any 5332)`, and more. See the "Custom constraint syntax
  reference" on any tab for the full list.

## Running it

### Desktop app (Windows)

Download the installer from the
[Releases page](https://github.com/gkhsieh/bridge-engine/releases) and
run it. It installs to Program Files (an admin/UAC prompt is expected —
that's what installing there requires) and adds a Start Menu shortcut and
an entry in "Add or Remove Programs". No Python required.

After that, the app checks GitHub Releases for newer versions on its own;
an "Update available" button appears in the header when one's found.
Clicking it downloads and launches the new installer (another admin/UAC
prompt — same reason as the first install) and closes the app so the
installer can replace it; the updated app relaunches automatically once
that finishes.

### Desktop app (macOS)

Built by [.github/workflows/build-mac.yml](.github/workflows/build-mac.yml)
on a macOS GitHub Actions runner (PyInstaller can't cross-compile, so this
can't be built from Windows) — either attached to a
[Release](https://github.com/gkhsieh/bridge-engine/releases) alongside the
Windows installer, or downloadable as a workflow artifact from the Actions
tab. It's currently **unsigned** (no Apple Developer account yet), so
macOS's Gatekeeper will refuse to open it normally:

1. Unzip/mount and drag `BridgeEngine.app` to Applications (or run it
   from wherever).
2. Double-clicking it will say it "cannot be opened because the developer
   cannot be verified" — instead, **right-click (or Control-click)
   `BridgeEngine.app` and choose Open**, then confirm Open in the dialog
   that follows. This is only needed the first time.
3. If that still refuses, open Terminal and run
   `xattr -cr /path/to/BridgeEngine.app`, then try opening it again.

No self-update on macOS yet — that's a Windows-only feature for now (see
"Desktop app (Windows)" above).

### From source

Requires Python 3.11+.

```
pip install -e .
python run_noreload.py
```

Then open `http://127.0.0.1:8420`. (`run_noreload.py` runs a single
process with no auto-reload; use this rather than `uvicorn --reload` if
you're on Windows, since the reload child process can leave a stale
worker bound to the port.)

### Building the desktop app yourself

```
pip install -e ".[build]"
python -m PyInstaller bridge_engine.spec --noconfirm
```

Output goes to `dist/BridgeEngine/` — a one-dir build (run
`BridgeEngine.exe` inside that folder), which starts faster than a
one-file build and is the more common shape for a Windows desktop app.
This folder is also what the installer packages (below) — it's a
perfectly usable, portable copy on its own if you don't want to install
anything system-wide.

### Building the installer yourself

Requires [Inno Setup](https://www.innosetup.com) (`winget install
JRSoftware.InnoSetup`). Build the app folder above first, then:

```
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

Output: `installer_output\BridgeEngine-Setup-<version>.exe`.

## Tech

FastAPI backend, vanilla JS/HTML/CSS frontend (no build step), packaged
for the desktop via [pywebview](https://pywebview.flowrl.com/) (a native
window instead of a browser tab) and PyInstaller.

## Tests

```
pip install -e ".[dev]"
pytest
```
