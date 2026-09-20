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

2. **North and South must always be centered**, in every viewport size,
   including one narrower than the compass itself. Center via `margin: 0
   auto` on `.compass` — a plain block-level element's margin:auto
   naturally falls back to left-alignment (never negative overflow) when
   the element is wider than its container, so this handles the
   too-narrow case for free.
   - Do **not** use flexbox `justify-content: center` on a wrapper for
     this. It centers by pushing overflow equally in both directions,
     and on a viewport narrower than the compass this pushes the left
     side into negative page coordinates — a page can never scroll to
     negative X, so that content becomes permanently unreachable. This
     was the root cause of "West is cut off on my second monitor."
   - Do **not** use `justify-content: safe center` either, even though
     it looks like the fix (`safe` falls back to start-alignment exactly
     when centering would overflow inaccessibly). Flexbox support for
     `safe`/`unsafe` alignment keywords is not reliably universal, and
     it caused a real regression of "North/South aren't centered" on a
     normal-width screen.
   - Verify any change here at both a normal/wide viewport (compass
     should be centered) **and** a narrow one, e.g. 1024×700 (every
     seat's box should render at a non-negative x). See "Verification"
     below.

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

## Dropdowns

8. **Never wrap a custom dropdown (or any of its structure) in a real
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

9. Custom dropdown backgrounds are **white** (`--select-bg`, currently
   equal to `--panel`), not gray — the user changed their mind on gray
   after initially asking for it.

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
