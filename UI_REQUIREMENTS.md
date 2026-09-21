# UI requirements

Hard-won constraints from user feedback, several of which have been broken
and re-broken across rounds while fixing something else. **Read this before
making any CSS/layout change to frontend/**, and check the change against
every item below, not just the one you're working on. When the user
establishes a new constraint, add it here in the same round.

If a fix risks conflicting with an existing item, say so and ask, rather
than silently trading one regression for another.

## Layout invariants

1. **Cards are never compacted, squished, or forced to scroll to be seen.**
   Not in a hand, not in an odds-of-holding panel, not in the record-a-card
   grid. Column widths are computed dynamically (`updateCompassColumnWidth`
   in table.js) from actual on-screen content specifically so this never
   needs a cap or a scrollbar.

2. **North and South must always be centered relative to West/East/the
   compass itself**, and the whole table should additionally be centered
   on the page whenever it fits. Two things have to both be true, and two
   different bugs came from getting only one right:
   - `.compass` needs `width: max-content` **before** `margin: 0 auto`.
     A grid container's `width: auto` fills its parent's available width
     regardless of what its own tracks need — if the tracks (fixed-px
     West/East columns + center) need more than that, they simply
     overflow the box rather than growing it, so `margin: auto` on a
     wrong-sized box centers a box that doesn't reflect where the
     content actually renders (verified directly: North measured
     off-center even though the box itself was centered on the page).
     `width: max-content` makes the box size itself to what the grid
     tracks actually need first, so `margin: auto` then has a correctly-
     sized box to center — and, via the ordinary over-constrained-auto-
     margins rule any block element already follows, safely falls back
     to left alignment (never negative overflow) when the viewport is
     narrower than that.
   - `main`'s width must not be capped tighter than the compass typically
     needs. This used to be `max-width: 1000px` on `main` itself, which
     made the compass overflow (and therefore fall back to left-aligned
     instead of page-centered) for any hand whose dynamically-sized
     columns needed much more than ~400px a side — not a rare "small
     monitor" case, just a moderately uneven hand, which is common. The
     1000px cap now applies to `#setup-view` only; `#table-view` gets the
     page's full available width, so the compass only needs to fall back
     to left-alignment in a genuinely-too-narrow case, not routinely.
   - On a viewport too narrow for the whole table (the safe-fallback
     case), the compass will NOT be centered on the page — North/South
     will still be correctly centered relative to West/East, which is
     what actually matters, but the table as a block sits left-aligned
     and reachable via normal rightward scroll instead. This is an
     accepted trade-off, not a bug: you cannot center something wider
     than its container without hiding half of it.
   - Do **not** use flexbox `justify-content: center` (or `safe center`)
     on a wrapper around `.compass` for this. A flex item's own size
     already reflects its content (so this class of bug doesn't apply to
     it), but plain `center` still pushes overflow into negative page
     coordinates on a too-narrow viewport, and `safe center`'s cross-
     browser flexbox support is not reliably universal — both were tried
     and reverted.
   - Verify any change here at both a normal/wide viewport (compass and
     North/South should be page-centered) **and** a narrow one, e.g.
     1024×700 (every seat's box should render at a non-negative x, and
     North should still be centered relative to West/East even if the
     whole table isn't centered on the page). See "Verification" below.

3. **North/South suit rows are left-aligned as a straight column**, not
   each row independently centered — independent centering made rows of
   different lengths drift to different horizontal positions (a
   "pyramid" look). The block as a whole is still centered as a unit via
   `.compass`'s `justify-items: center`, which needs no separate
   per-row centering.

4. **A void suit still shows its label with a reserved row's worth of
   height** — it never collapses or disappears. Applies to hands, the
   odds-of-holding panel, and the record-a-card grid alike
   (`.suit-row`/`.suit-row-square`'s `min-height`).

5. **West/East's odds-of-holding and record-a-card panels must never
   shift South's row** when they appear/disappear (they're mutually
   exclusive and toggle on nearly every play). They're `position:
   absolute` against their own seat, which is `position: relative`.

6. **`.seat-west`/`.seat-east` use `justify-self: stretch`**, overriding
   `.compass`'s own `justify-items: center` — without this, the
   absolutely-positioned panels above (whose `left:0;right:0` resolves
   against the seat, their positioned ancestor) get squeezed into
   whatever narrower width the seat's own label/summary content needs,
   instead of the full column width already computed for them.

7. **A seat with nothing known/played yet must still render its (empty)
   suit-row structure**, not skip it — otherwise that seat's box is
   shorter than one that does have known/played cards, and since the
   odds panel is positioned against its own seat independently, a height
   mismatch visibly misaligns West's and East's odds panels against each
   other.

8. **`.suit-row` needs `width: max-content`.** Without it, this caused a
   genuine runaway bug ("things keep shifting right as cards get
   played"): a flex container's default width fills its parent
   regardless of its children's actual size (same rule as #2's grid
   case) — and inside West/East's stretched summary/odds/record panels,
   that parent's width IS `--seat-column-width`. Since
   `updateCompassColumnWidth` measures exactly this row's `scrollWidth`
   to decide what `--seat-column-width` should be, without
   `max-content` the row was reporting back the column's own current
   width (plus nothing new), which the function then added its fixed
   +24px to and reapplied — feeding the column's output back into its
   own next input, forever, on every single render, regardless of
   actual content. Confirmed directly: the row's own rect grew a fixed
   ~24px on every call while its children's combined width barely
   changed. Any row/box you measure to auto-size something must never
   itself be sized FROM the thing you're computing — always size such
   boxes to their own content (`max-content`/`fit-content`) before
   measuring them, the same lesson as #2's compass-centering bug.

9. **Setup-form "one box" fieldsets (hands, contract, seat constraints)
   across all three tabs share one fixed width (`--seat-box-width`,
   350px) — they are not `1fr`-flexible.** A `1fr` grid column doesn't
   override its own implicit `min-width: auto`, so a column whose
   content grows (a "Generate examples" result) gets forced wider than
   its fair share, unevenly — confirmed directly: generating examples
   in all three of Opening Lead's boxes left them at 337px/345px/322px
   instead of equal, overflowing the row's own capped width by ~44px
   (visibly, North's box expanded to the right). Fixed with a shared
   fixed width plus `display: flex` (no min-content-vs-`fr` tension to
   begin with) on the row, sized to its own content via
   `width: max-content` + `margin: 0 auto` (same technique as #2's
   `.compass`). Each row of boxes is its own flex container (hands+
   contract in `.setup-grid`, seat-constraints boxes in a separate
   `.constraints-row` below it) rather than one container holding a
   whole tab's boxes together — needed specifically so a tab with 3
   constraint boxes (Opening Lead) doesn't change how many boxes-per-
   line a DIFFERENT tab's 2-box row gets, since `flex-wrap` breaks lines
   by available width, not by which boxes were meant to be grouped.
   `#setup-view`'s own cap was widened from 1000px to 1120px to fit
   Opening Lead's 3-box row without wrapping early.

## North's odds/record panels (defense mode)

Since defense mode made North able to play the unknown role too (not just
West/East), North's own overflow panels needed different treatment than
West/East's, because North sits centered directly above South in the same
grid column, with real interactive content on every side (South's
clickable hand below, the undo/redo/autoplay controls above, West/East's
boxes to the sides) -- unlike West/East, which only risk a rare, harmless
overlap into empty page margin or a non-interactive moment below.
Confirmed directly, in this order:
1. An uncapped odds-panel width (matching West/East's own approach)
   routinely overlapped East's/West's box text, not rarely -- North's
   ledger starts most/all suits fairly evenly populated, so this wasn't
   an edge case the way a single long suit is for West/East.
2. Capping the width via a JS-computed `--north-panel-max-width` (see
   `updateCompassColumnWidth` in `table.js`) and letting `.suit-row` wrap
   (safe: `.card` already has `flex-shrink:0`, so wrapping never squishes
   a card) fixed that, but made the panel tall enough to reach South's
   hand below -- opening it downward like West/East's own panels do isn't
   safe for North specifically, since North is horizontally centered
   right over South's clickable cards, not off to the side over empty
   margin.
3. Tried opening the **odds panel** (informational only, no clickable
   content) **upward** instead (`bottom:100%`) with `pointer-events:none`,
   capped to the gap between the page header and the compass -- this
   *looked* like a generous ~200px+ of room, but that gap is almost
   entirely eaten by the autoplay/highlight/history control rows sitting
   in between; confirmed directly there's only ~15px of genuinely free
   space above the compass on a real page. Capping to the true gap made
   the panel an unreadable sliver on basically every hand; not capping to
   it (or flooring the height, an earlier attempt) made it silently cover
   those control rows instead -- `pointer-events:none` kept them
   clickable through the panel, but didn't stop the panel from visually
   covering them, and also made any content that overflowed the height
   cap permanently unscrollable (can't scroll what you can't click into).
   Both are real bugs, not a rare/wide-hand edge case.
4. Tried opening **downward** instead (the ordinary `top:100%`, same as
   every other seat's odds panel), capped to the compass's own middle-row
   gap (North's bottom edge to South's top edge). This avoided South's
   hand as intended, but shifted sideways (via
   `.odds-panel-side-west`/`-east`) it landed exactly on top of whichever
   of West/East is playing **dummy** -- confirmed directly this fully
   covered a real, visible dummy hand, not an empty summary/margin the way
   West/East's own odds panels safely overlap below. North's odds panel is
   about the *other*, unknown seat, but its only two prior anchor points
   (above/below North's own box) both put it on top of some seat's real,
   currently-relevant content -- there's no direction from North itself
   that's actually safe.
5. Moved it out of `.seat-north` entirely, into `.history-controls` (the
   undo/redo button row) as a plain sibling of the four buttons,
   positioned absolutely (so it can't affect their centering) and shifted
   to whichever side dummy is on: right of "Redo trick" when dummy is
   East, left of "Undo card" when dummy is West. That row is centered in a
   much wider page, leaving open margins on both sides that nothing else
   ever uses -- the only place on this page with real, reliably-empty
   space. `.history-controls` itself had to change from a full-width
   centered flex row to a `width:max-content` one (mirroring `.compass`'s
   own pattern) for this to work at all: a full-width row centers its
   children without shrinking its own box, so the panel's
   `left:100%`/`right:100%` anchor landed at the page's own edge instead of
   next to the visible buttons -- confirmed directly it rendered almost
   entirely off the right side of a 2560px-wide viewport. The relevant CSS
   custom properties (`--seat-column-width` etc., computed in
   `updateCompassColumnWidth`) also had to move from being set on
   `.compass` to `:root`, since custom properties only inherit to
   descendants of the element they're set on and the panel is no longer a
   descendant of `.compass` -- confirmed this silently fell back to each
   property's own unhelpful default instead of erroring.
6. Height/top are capped to the gap between `.highlight-control`'s own top
   (one row above the buttons, not `.history-controls`' own top) and the
   compass's West/East row below, computed live -- starting at
   `.history-controls`' own top left just enough less room that the last
   suit row needed a scroll to reach, when `.highlight-control` right
   above it is otherwise empty space; per feedback, align with that row
   instead. `overflow-y:auto` stays as the release valve for the rare case
   content still doesn't fit.
7. The **record panel** (the only way to record North's actual play --
   must always be reliably clickable) stayed inside `.seat-north`, opening
   downward (`top:100%`) uncapped, same as West/East's own record-panel:
   confirmed opening it upward could push it entirely above the viewport,
   unclickable. This is safe uncapped because whichever OTHER seat's hand
   it might visually overlap is never itself clickable at that exact
   moment (only one seat is ever interactive at a time) -- unlike the odds
   panel, which shows exactly while a real hand elsewhere is clickable, so
   it can't rely on that same excuse.

**Rule:** North's odds-panel and record-panel are NOT positioned the same
way any more -- the odds panel lives in `.history-controls` (beside the
undo/redo buttons, height-capped, scrollable), the record panel stays in
`.seat-north` (below North's own box, uncapped). Don't "fix" this into
matching without re-confirming both directly with Playwright: North's own
seat box has no direction that's safe for an odds panel specifically to
open in.

## CSS overflow gotcha (has caused 3 separate bugs so far)

Setting **only** `overflow-x` or **only** `overflow-y` on an element that
must not clip in the other direction is a trap: per the CSS overflow spec,
if one axis is non-`visible`, the other's *used* value computes to `auto`
too, even if you explicitly wrote `visible` for it. This has bitten:
- `.suit-row`'s old `overflow-x: auto` clipped a hovered card's lifted top
  edge (the "safety net" scrollbar nobody asked for).
- The odds/record panels' `overflow-y: auto` silently added horizontal
  scrollbars to wide suit rows inside them.
- Nearly reintroduced via `.compass-wrapper`'s overflow, which would have
  clipped the (absolutely-positioned, vertically-overflowing-by-design)
  odds/record panels.

**Rule: don't set an `overflow-*` property at all unless you mean for
both axes to potentially clip/scroll.** If you need scrolling in one
direction only, reconsider the layout instead (e.g. the margin:auto
fallback in #2) rather than reaching for `overflow-x`/`overflow-y` alone.

## `[hidden]` gotcha: an author `display` rule always wins

Any class rule that sets `display` (e.g. `display: flex` for a row
layout) **always overrides `[hidden]`'s UA-stylesheet `display: none`**,
regardless of selector specificity -- author-origin rules beat user-agent
rules outright, so even `.foo[hidden]` losing a specificity tiebreak to
plain `.foo` isn't the mechanism here; plain `.foo { display: flex }`
alone is already enough to always beat `[hidden]`. Confirmed directly:
`.warning-banner`/`.simulation-info` both do `el.hidden = true` in JS,
`el.hidden` read back `true`, and `getComputedStyle(el).display` still
reported `flex` -- so a warning banner toggled "hidden" on a rerun
stayed fully visible. Fixed with an explicit `.warning-banner[hidden] {
display: none; }` (and the same for `.simulation-info`).

**Rule: any class that sets `display` AND is toggled via the `hidden`
attribute/property needs its own explicit `.the-class[hidden] { display:
none; }` rule.** Before adding `display` to a class, check whether
anything ever sets `.hidden`/`hidden` on an element with that class --
`.custom-select-list`, `.odds-panel`, `.record-panel`, `.progress-panel`,
and `.result-banner` were all checked and don't set `display` at all, so
they're unaffected; `.warning-banner` and `.simulation-info` did and
needed the fix. Worth a quick audit of every `display`-setting rule
whenever a new hide/show toggle is added anywhere. The setup view's
`.tab-panel` (Declaring/Opening Lead/Defense tabs, toggled via `hidden` in
tabs.js) and `.ol-results` were both deliberately given NO `display` rule
at all specifically to sidestep this -- checked and confirmed both still
correctly disappear via the UA default.

## Dropdowns

9. **Never wrap a custom dropdown (or any of its structure) in a real
   `<label>` element** — a `<label>` auto-forwards a click on any
   non-form-control descendant to its first labelable child (here, the
   trigger `<button>`), so clicking an option to select it ALSO fires a
   synthetic click on the trigger right after, silently re-opening it a
   moment after it correctly closed. This is why strain/level/opening
   lead use a plain `<div class="field">` + `<span class="field-label">`
   caption in index.html, and why `addHcpInSuitRow`'s "HCP in" caption is
   a plain `<span>`, not a `<label>`. Applies to any future dropdown too,
   static or dynamically built (`buildCustomSelect` in api.js).
   Verify close-on-select with real browser automation (see below) —
   this exact bug survived two rounds of pure code-review-based
   "fixes" that looked correct on paper.

10. Custom dropdown backgrounds are **white** (`--select-bg`, currently
    equal to `--panel`), not gray — the user changed their mind on gray
    after initially asking for it.

## Constraint fields (setup form + mid-hand "Edit info" panel)

11. **A numeric field's "no constraint" default (0 for a min, 13/37/10
    for the various maxes) must render as placeholder text, never as a
    real `.value`.** The setup form gets this right by simply never
    setting `.value` when there's no `initial` to populate from. The
    mid-hand "Edit info" panel populates every field from an `initial`
    fetched from the backend, which always returns concrete numbers
    (0/37 for an unset HCP range, etc. — there's no separate "unset"
    signal once round-tripped), so it must explicitly treat exactly
    that default value as "not set" and leave the field blank instead
    of filling in the literal number every time the panel is opened.
    Suit lengths already dodge this a different way (an unconstrained
    suit is omitted from the payload entirely, so its `initial` entry is
    simply absent) — HCP does not have that luxury since it's a single
    always-present field, so its default has to be special-cased
    explicitly. The known-cards field has the same shape of bug: don't
    set `.value` to a formatter's output (e.g. `cardsToShorthand([])`)
    without checking there's actually something to show first, or an
    empty result can render as a literal value instead of the
    placeholder.

## Verification

Static code review has repeatedly missed real bugs in this codebase
(the dropdown-close bug survived two rounds of "looks correct" review).
For any layout or interactive-widget change, verify with Playwright
(installed in `.venv`, not a project dependency) against a real running
server instead of reasoning from source alone:
- Interaction bugs (dropdowns, toggles, hover reveals): click through the
  actual sequence and assert on real DOM state (`el.is_visible()`,
  bounding rects), not just that the code "should" do the right thing.
- Layout bugs: check bounding rects at both a normal viewport and a
  narrow one (e.g. `viewport={"width": 1024, "height": 700}`) — several
  bugs here only showed up when the compass was wider than the viewport.
- Use `stop_server.ps1` to make sure you're testing against a single,
  freshly-started server and not an orphaned process serving stale code
  (`Stop-Process` on a launcher's PID does not reliably kill the actual
  worker on Windows, confirmed directly).
