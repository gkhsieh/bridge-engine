// Wires up the "Suit Combos" tab: reads North/South's holding in ONE
// suit, runs the ported Free Finesse engine (suit_combo_engine.js)
// entirely client-side -- this is a small combinatorial search over one
// suit's possible splits, not a Monte Carlo simulation, so no backend
// call is needed at all -- and renders the Pareto frontier of lines.
// Reuses olAttachTooltip/olPositionTooltip from opening_lead.js (despite
// the "ol" prefix, those are generic viewport-positioned-tooltip helpers,
// not opening-lead-specific) and olCompareCards-style sorting patterns
// already established there.

const SC_RANKS = "23456789TJQKA";
const SC_LEAD_PLAYER_NAME = { 0: "North", 1: "South" };
// See LineSolver's own comment for why this can be needed at all -- a
// combination with scattered low spot cards on either side can blow up
// the search combinatorially even at a modest total card count.
// A backstop, not the primary mitigation -- LineSolver.expand_all_lines's
// own iteration cap (see its comment) is what normally keeps a fragmented
// combination fast, gracefully, without losing any already-found lines.
// This is only here in case something runs unexpectedly slower than that.
const SC_TIME_BUDGET_MS = 8000;

function scShowWarning(message) {
  const el = document.getElementById("sc-warning");
  if (!message) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = message;
}

function scParseHolding(str) {
  const cleaned = (str || "").trim().toUpperCase();
  if (!cleaned || cleaned === "-") return { cards: new Set(), error: null };
  const cards = new Set();
  for (const ch of cleaned) {
    const rank = SC_RANKS.indexOf(ch);
    if (rank === -1) return { cards: null, error: `"${ch}" isn't a valid rank (use 2-9, T, J, Q, K, A)` };
    if (cards.has(rank)) return { cards: null, error: `${ch} can't appear twice` };
    cards.add(rank);
  }
  return { cards, error: null };
}

// Trick 1's own immediate follow-up, e.g. "56789 -> Q" meaning "if the
// defender plays a low spot card, North follows with the Q". Mirrors what
// the tooltip always showed, just re-derived from the new tree shape.
function scTrick1ResponseLines(sc, tree) {
  return tree.next.branches
    .filter((b) => !b.void)
    .map((branch) => {
      const followUp = branch.next && branch.next.type === "lead" ? sc.group_to_card(branch.next.group) : "(none)";
      return `${sc.group_to_cards(branch.group)} → ${followUp}`;
    });
}

// The RAW tree is combinatorially huge -- every one of a fragmented
// combination's still-live splits branches separately over all
// tricks_total tricks, tens of thousands of nodes by trick 3 even for a
// "simple" combination (confirmed directly: KQT opposite 234, a 3-trick,
// non-fragmented combination, still walks to 300+ distinct paths). Almost
// all of that is noise, though: very often two different defensive
// holdings at the same point lead to the EXACT same continuation (same
// declarer response, and everything downstream of it), so a signature of
// each node's whole subtree lets scEmitLineTreeResponse merge sibling
// branches with an identical signature into one combined condition (e.g.
// "56789" and "J" both leading to the same follow-up collapse into "56789
// or J") -- this is always safe (merged branches are provably
// interchangeable, not just similar) and is what actually keeps the
// rendered tree down near the size of the line's own genuinely distinct
// decision points, matching what the old per-trick prose summarizer used
// to collapse away with "regardless of ..."/"except ...".
function scSubtreeSignature(sc, node, cache) {
  if (node === null) return "-";
  if (cache.has(node)) return cache.get(node);
  const sig =
    node.type === "lead"
      ? `L${node.player}:${node.group}:${scSubtreeSignature(sc, node.next, cache)}`
      : `R[${node.branches
          .map((b) => `${b.void ? "v" : b.group}=${scSubtreeSignature(sc, b.next, cache)}`)
          .join(",")}]`;
  cache.set(node, sig);
  return sig;
}

// Merging alone doesn't bound the tree's SIZE, only its redundancy: the
// raw tree keeps branching through every remaining trick in full detail
// (confirmed directly: KQT opposite 234, a "simple" 3-trick, 3-card
// combination, still produces 300+ distinguishable lines even after
// merging), which is the same combinatorial explosion the engine's own
// comments already flag elsewhere. So rather than the whole remaining
// strategy, the panel only ever shows ONE more decision point past
// wherever "Play it out" currently is -- roughly "what might happen for
// the rest of the current trick" -- and grows back to show the next
// trick's own branching naturally once that trick's actually been played
// and the panel's own starting point has advanced past it.
// SC_LINE_TREE_LINE_BUDGET is just a backstop against a pathologically
// wide (not deep) case.
const SC_MAX_TREE_DEPTH = 1;
const SC_LINE_TREE_LINE_BUDGET = 200;

// A response node's defender seat is never stored on the node itself, but
// it doesn't need to be: check_p1 hands the NS leader's own 0/1 index
// straight to check_p2 as ITS "defender" index, and check_p2 hands `1 -
// player` to check_p3, which passes it through unchanged to check_p4 --
// so a response node's defender always equals the `.player` field of the
// lead node immediately before it (0 = North or North's LHO East, 1 =
// South or South's LHO West; see scRenderPlaySession's own comment on the
// same convention). Callers thread that index down as `defenderIdx`.
// Even after signature-merging, a response node can still have more
// genuinely-distinct branches than are worth spelling out (the old
// per-trick prose summarizer hit this too -- see its own retired comment
// on "the rarer, genuinely different case singled out as the exception"),
// so only the most-supported SC_MAX_TREE_BRANCHES groups (by how many raw
// branches merged into them, a proxy for how common/central that case is)
// get their own line; the rest fold into one "(+K more cases)" note.
const SC_MAX_TREE_BRANCHES = 4;

function scEmitLineTreeResponse(sc, node, parentIndent, nextIsOpening, defenderIdx, lines, sigCache, lineLabel) {
  if (node === null || lines.truncated) return;
  const defenderSeat = defenderIdx === 0 ? "East" : "West";
  const indent = parentIndent + 1;
  if (indent > SC_MAX_TREE_DEPTH) {
    lines.push({ indent, text: "(play on to continue)" });
    return;
  }

  // Group branches by their consequence's signature BEFORE emitting, so
  // e.g. "56789" and "J" merge into one "56789 or J" condition whenever
  // they lead to the exact same continuation. Map preserves insertion
  // order, and node.branches is already low-to-high (void last), so a
  // merged group's own labels still read low-to-high.
  const groups = new Map(); // signature -> { labels, next }
  for (const branch of node.branches) {
    const sig = scSubtreeSignature(sc, branch.next, sigCache);
    if (!groups.has(sig)) groups.set(sig, { labels: [], next: branch.next });
    groups.get(sig).labels.push(branch.void ? "shows out" : sc.group_to_cards(branch.group));
  }

  const sorted = [...groups.values()].sort((a, b) => b.labels.length - a.labels.length);
  const shown = sorted.slice(0, SC_MAX_TREE_BRANCHES);
  const omitted = sorted.length - shown.length;

  for (const { labels, next } of shown) {
    if (lines.length >= SC_LINE_TREE_LINE_BUDGET) {
      lines.truncated = true;
      return;
    }
    const cond = `If ${defenderSeat} plays ${labels.join(" or ")}, `;
    if (next && next.type === "lead") {
      const verb = nextIsOpening ? "leads" : "plays";
      lines.push({ indent, text: `${cond}${SC_LEAD_PLAYER_NAME[next.player]} ${verb} ${sc.group_to_card(next.group)}.` });
      scEmitLineTreeResponse(sc, next.next, indent, !nextIsOpening, next.player, lines, sigCache, lineLabel);
    } else if (next === null) {
      // The Line's own tree ends here for this specific historical path --
      // same "concluded" state scRenderLineTreePanel reports for the whole
      // current position (see lineTreeAt's own comment: every split still
      // consistent with this path has already gotten what this Line's
      // vector asks of it), just localized to one branch instead of the
      // whole tree. Confirmed directly this is real, not a truncation bug
      // -- KQT opposite 234's own Line A reaches it by trick 2. Dropping
      // the "If X plays Y" condition here (unlike the other cases) since
      // once concluded, which specific card triggered it isn't the point.
      lines.push({ indent, text: `${lineLabel} has concluded.` });
    } else {
      // No further lead ever follows a response directly in this engine's
      // tree shape, but handled defensively rather than assumed.
      lines.push({ indent, text: cond.trim() });
      scEmitLineTreeResponse(sc, next, indent, nextIsOpening, defenderIdx, lines, sigCache, lineLabel);
    }
  }
  if (omitted > 0) {
    lines.push({ indent, text: `(+${omitted} other case${omitted === 1 ? "" : "s"} for ${defenderSeat}, not shown)` });
  }
}

// `node` is wherever the interactive session currently is (see
// scRenderLineTreePanel) -- a "lead" node (declarer about to play, `isOpening`
// says whether this opens a fresh trick or is NS's own mid-trick partner
// follow) or a "response" node (a defender about to play; `defenderIdx`
// says which one, same 0=East/1=West convention as scEmitLineTreeResponse).
function scLineTreeLines(sc, node, isOpening, defenderIdx, lineLabel) {
  const lines = [];
  lines.truncated = false;
  if (!node) return lines;
  const sigCache = new Map();
  if (node.type === "lead") {
    const verb = isOpening ? "leads" : "plays";
    lines.push({ indent: 0, text: `${SC_LEAD_PLAYER_NAME[node.player]} ${verb} ${sc.group_to_card(node.group)}.` });
    scEmitLineTreeResponse(sc, node.next, 0, !isOpening, node.player, lines, sigCache, lineLabel);
  } else {
    scEmitLineTreeResponse(sc, node, -1, isOpening, defenderIdx, lines, sigCache, lineLabel);
  }
  if (lines.truncated) lines.push({ indent: 0, text: "(too many branches to show in full -- further cases not shown)" });
  return lines;
}

// Turns scLineTreeLines' flat {indent, text} list into a nested <ul>, one
// nested level per indent step -- a standard flat-outline-to-tree
// conversion via a stack of the currently open <ul> at each indent level.
function scBuildLineTreeElement(lines) {
  const root = document.createElement("ul");
  root.className = "sc-line-tree";
  const stack = [{ indent: -1, ul: root }];
  for (const line of lines) {
    while (stack.length > 1 && stack[stack.length - 1].indent >= line.indent) stack.pop();
    const li = document.createElement("li");
    li.textContent = line.text;
    stack[stack.length - 1].ul.appendChild(li);
    const childUl = document.createElement("ul");
    li.appendChild(childUl);
    stack.push({ indent: line.indent, ul: childUl });
  }
  root.querySelectorAll("ul").forEach((ul) => {
    if (!ul.children.length) ul.remove();
  });
  return root;
}

// Always-visible tree for whichever Line is currently selected (same
// selection the "Play it out" dropdown and recommendation follow) --
// scoped to wherever the interactive session currently is (via
// lineTreeAt, same walk scRecommendedPlay uses) rather than the whole
// hand from the start, since the full remaining tree is combinatorially
// huge (see SC_MAX_TREE_DEPTH's own comment) -- it shrinks back down to
// nothing left to show as tricks actually get played.
function scRenderLineTreePanel(session) {
  const row = scLastAnalysis && scLastAnalysis.rows[session.selectedLineIdx];
  document.getElementById("sc-line-tree-heading-line").textContent = scLineLabel(session.selectedLineIdx);
  const container = document.getElementById("sc-line-tree-container");
  container.innerHTML = "";
  if (!row || !row.narrative.tree) return;
  const sc = scLastAnalysis.sc;

  if (session.turn >= 4 * session.seeder.tricks_total) {
    container.textContent = "Hand complete.";
    return;
  }

  const node = lineTreeAt(row.narrative.tree, session.plays, session.turn);
  if (node === null) {
    container.textContent = `Play has departed from ${scLineLabel(session.selectedLineIdx)}.`;
    return;
  }
  if (node === "moot") {
    container.textContent = `${scLineLabel(session.selectedLineIdx)} concluded.`;
    return;
  }

  const lineLabel = scLineLabel(session.selectedLineIdx);
  const position = session.turn % 4;
  const lines =
    position === 0 || position === 2
      ? scLineTreeLines(sc, node, position === 0, undefined, lineLabel)
      : scLineTreeLines(
          sc,
          node,
          position === 3,
          position === 1 ? session.leaderThisTrick : 1 - session.leaderThisTrick,
          lineLabel
        );
  container.appendChild(scBuildLineTreeElement(lines));
}

function scLineLetter(index) {
  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  let label = "";
  let i = index + 1;
  do {
    i -= 1;
    label = letters[i % letters.length] + label;
    i = Math.floor(i / letters.length);
  } while (i);
  return label;
}

function scLineLabel(index) {
  return `Line ${scLineLetter(index)}`;
}

// Remembers the last analysis so the splits detail can be built lazily
// only once (it can be a lot of rows) without re-running the solver.
let scLastAnalysis = null;

function scRenderResults(sc, lc, lines) {
  const et = expected_tricks(sc, lines);
  const gt = guaranteed_tricks(sc, lines, 0, lc.tricks_total);
  const narratives = line_narratives(sc, lines);

  const rows = lines.map((line, i) => ({
    line,
    expectedTricks: et[i],
    narrative: narratives[i],
  }));
  rows.sort((a, b) => b.expectedTricks - a.expectedTricks);

  const bestExpected = Math.max(...et);
  const EPS = 1e-9;

  const thead = document.getElementById("sc-results-head");
  thead.innerHTML = "";
  const headRow = document.createElement("tr");
  ["", "Recommended play", "Expected tricks"].forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text;
    headRow.appendChild(th);
  });
  gt.forEach((g) => {
    const th = document.createElement("th");
    th.textContent = g.label;
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);

  const tbody = document.getElementById("sc-results-body");
  tbody.innerHTML = "";
  rows.forEach((row, displayIndex) => {
    const originalIndex = lines.indexOf(row.line);
    const tr = document.createElement("tr");

    const labelCell = document.createElement("td");
    labelCell.textContent = scLineLabel(displayIndex);
    tr.appendChild(labelCell);

    const leadCell = document.createElement("td");
    leadCell.className = "ol-set-cell";
    leadCell.textContent = `${row.narrative.leadCard} (${SC_LEAD_PLAYER_NAME[row.narrative.leadPlayer]})`;
    if (row.narrative.tree) {
      // Just a trick-1 glance here -- the full tree (every trick, for
      // whichever Line is selected) is always visible in its own panel
      // below "Play it out", so the tooltip no longer needs to repeat it.
      const trick1 = scTrick1ResponseLines(sc, row.narrative.tree);
      if (trick1.length) {
        const tooltip = document.createElement("div");
        tooltip.className = "ol-tooltip ol-tooltip-js sc-tree-tooltip";
        tooltip.innerHTML = `Trick 1, if the defender plays:<br>${trick1.join("<br>")}`;
        leadCell.appendChild(tooltip);
        olAttachTooltip(leadCell, tooltip);
      }
    }
    tr.appendChild(leadCell);

    const expectedCell = document.createElement("td");
    expectedCell.className = "ol-set-cell";
    expectedCell.textContent = row.expectedTricks.toFixed(2);
    if (row.expectedTricks >= bestExpected - EPS) {
      expectedCell.style.color = "var(--make-high)";
      expectedCell.classList.add("ol-best-set-cell");
    }
    tr.appendChild(expectedCell);

    gt.forEach((g) => {
      const cell = document.createElement("td");
      cell.className = "ol-set-cell";
      const value = g.values[originalIndex];
      cell.textContent = `${(value * 100).toFixed(1)}%`;
      const bestInColumn = Math.max(...g.values);
      if (value >= bestInColumn - EPS) {
        cell.style.color = "var(--make-high)";
        cell.classList.add("ol-best-set-cell");
      }
      tr.appendChild(cell);
    });

    tbody.appendChild(tr);
  });

  scLastAnalysis = { sc, lines, rows };
  document.getElementById("sc-analysis").hidden = false;
  scPopulateLineSelect();
  // "Play it out" is always shown once analysis completes (see
  // UI item 2a) -- a fresh analysis always starts a fresh session, since
  // any in-progress one was for the previous holding.
  scStartPlaySession();
}

// One option per row already computed by scRenderResults (same order the
// results table itself uses) -- just the bare letter, since the field's
// own "Line" caption already says what it is. Rebuilt as a fresh
// custom-select (see api.js's buildCustomSelect) each time analysis
// completes, same widget used for strain/level/opening-lead elsewhere,
// since a native <select>'s dropdown doesn't reliably close on a fast
// double-click.
let scLineSelectApi = null;

function scPopulateLineSelect() {
  const container = document.getElementById("sc-line-select-container");
  container.innerHTML = "";
  const options = scLastAnalysis.rows.map((row, displayIndex) => ({
    value: String(displayIndex),
    text: scLineLetter(displayIndex),
  }));
  const { root, nativeSelect, setValue } = buildCustomSelect(options, "0");
  container.appendChild(root);
  container.appendChild(nativeSelect);
  scLineSelectApi = { nativeSelect, setValue };
  nativeSelect.addEventListener("change", (e) => {
    if (!scPlaySession) return;
    scPlaySession.selectedLineIdx = Number(e.target.value);
    scRenderPlaySession();
  });
}

// Persists across re-renders (session play, undo/redo, a fresh analysis)
// so a sort choice sticks until the user picks another one. "natural" is
// solving order -- the only one with no numeric key of its own, so its
// "sort" is really just direction: asc = as originally listed, desc =
// reversed, letting the user get back to the original order on demand.
let scSplitsSort = { column: "natural", direction: "asc" };

// "prob" and "updated" share the exact same underlying ordering among
// LIVE splits -- "updated" is just "prob" rescaled by a single positive
// constant (see scRenderSplitsDetail's own comment), so sorting by raw
// probability already sorts by updated probability too. The only real
// difference is dead splits: "prob" sorts them in with everyone else (a
// dead split's original probability is still perfectly well-defined),
// while "updated" has no value for them at all (shown as "-"), so they
// always sink to the bottom regardless of direction rather than
// flip-flopping to the top on a "desc" click.
function scSortedSplitIndices(sc, liveIdxSet, rows) {
  const indices = sc.splits.map((_, i) => i);
  const dir = scSplitsSort.direction === "desc" ? -1 : 1;
  if (scSplitsSort.column === "natural") {
    return dir === 1 ? indices : indices.reverse();
  }
  if (scSplitsSort.column === "updated" && liveIdxSet) {
    indices.sort((a, b) => {
      const aLive = liveIdxSet.has(a);
      const bLive = liveIdxSet.has(b);
      if (aLive !== bLive) return aLive ? -1 : 1;
      return aLive ? dir * (sc.prob[a] - sc.prob[b]) : 0;
    });
    return indices;
  }
  if (scSplitsSort.column.startsWith("line:")) {
    // A Line's own trick count is well-defined for every split regardless
    // of live/dead status (it doesn't depend on what's actually been
    // played), so unlike "updated" there's no separate dead-splits rule
    // here -- ordinary numeric sort, same as "prob".
    const line = rows[Number(scSplitsSort.column.slice(5))].line;
    indices.sort((a, b) => dir * (line[a] - line[b]));
    return indices;
  }
  indices.sort((a, b) => dir * (sc.prob[a] - sc.prob[b]));
  return indices;
}

// Renders the "every possible split" table -- one column per Line (A, B,
// ...), and, once an interactive session exists, dims rows for splits no
// longer consistent with what's actually been played (session.liveSplits).
function scRenderSplitsDetail() {
  if (!scLastAnalysis) return;
  const { sc, rows } = scLastAnalysis;
  const liveIdxSet = scPlaySession ? new Set(scPlaySession.liveSplits.map((s) => s.idx)) : null;
  const liveCount = scPlaySession ? scPlaySession.liveSplits.length : sc.splits.length;
  document.getElementById("sc-splits-heading").textContent = `Possible splits (${liveCount}/${sc.splits.length})`;

  // Once play has ruled some splits out, each survivor's own ORIGINAL
  // probability no longer sums to 100% across just the live rows -- e.g.
  // 3 splits at 33.3% each, one eliminated, leaves 2 at 50% apiece, not
  // 33.3%. "Updated probability" renormalizes each live split's share of
  // just the live splits' own total probability mass, so the column
  // always reads as "how likely is this NOW, given what's happened."
  const liveProbTotal = liveIdxSet
    ? sc.splits.reduce((sum, _, idx) => (liveIdxSet.has(idx) ? sum + sc.prob[idx] : sum), 0)
    : null;

  const SORT_DEFAULT_DIRECTION = { natural: "asc", prob: "desc", updated: "desc" };
  function sortableTh(text, column) {
    const el = document.createElement("th");
    el.className = "ol-sortable-th";
    const label = document.createElement("span");
    label.textContent = text;
    el.appendChild(label);
    if (scSplitsSort.column === column) {
      const arrow = document.createElement("span");
      arrow.className = "ol-sort-arrow";
      arrow.textContent = scSplitsSort.direction === "asc" ? " ▲" : " ▼";
      el.appendChild(arrow);
    }
    el.addEventListener("click", () => {
      if (scSplitsSort.column === column) {
        scSplitsSort.direction = scSplitsSort.direction === "asc" ? "desc" : "asc";
      } else {
        scSplitsSort = { column, direction: SORT_DEFAULT_DIRECTION[column] || "desc" };
      }
      scRenderSplitsDetail();
    });
    return el;
  }

  const thead = document.getElementById("sc-splits-head");
  thead.innerHTML = "";
  const headRow = document.createElement("tr");
  headRow.append(sortableTh("Split (West - East)", "natural"), sortableTh("Probability", "prob"), sortableTh("Updated probability", "updated"));
  rows.forEach((row, displayIndex) => {
    headRow.appendChild(sortableTh(scLineLabel(displayIndex), `line:${displayIndex}`));
  });
  thead.appendChild(headRow);

  const tbody = document.getElementById("sc-splits-body");
  tbody.innerHTML = "";
  scSortedSplitIndices(sc, liveIdxSet, rows).forEach((splitIndex) => {
    const split = sc.splits[splitIndex];
    const tr = document.createElement("tr");
    const isLive = !liveIdxSet || liveIdxSet.has(splitIndex);
    if (!isLive) tr.classList.add("sc-split-row-dead");
    const splitCell = document.createElement("td");
    splitCell.textContent = sc.split_to_display_string(split);
    tr.appendChild(splitCell);

    const probCell = document.createElement("td");
    probCell.className = "ol-freq-cell";
    probCell.textContent = `${(sc.prob[splitIndex] * 100).toFixed(2)}%`;
    tr.appendChild(probCell);

    const updatedCell = document.createElement("td");
    updatedCell.className = "ol-freq-cell";
    updatedCell.textContent =
      liveProbTotal === null ? `${(sc.prob[splitIndex] * 100).toFixed(2)}%` : isLive ? `${((sc.prob[splitIndex] / liveProbTotal) * 100).toFixed(2)}%` : "-";
    tr.appendChild(updatedCell);

    rows.forEach((row) => {
      const cell = document.createElement("td");
      cell.textContent = row.line[splitIndex];
      tr.appendChild(cell);
    });

    tbody.appendChild(tr);
  });
}

document.getElementById("suit-combo-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("sc-setup-error");
  const northError = document.getElementById("sc-north-error");
  const southError = document.getElementById("sc-south-error");
  setupError.textContent = "";
  northError.textContent = "";
  southError.textContent = "";
  document.getElementById("sc-analysis").hidden = true;

  const northResult = scParseHolding(document.getElementById("sc-north").value);
  const southResult = scParseHolding(document.getElementById("sc-south").value);

  let hasError = false;
  if (northResult.error) {
    northError.textContent = northResult.error;
    hasError = true;
  }
  if (southResult.error) {
    southError.textContent = southResult.error;
    hasError = true;
  }
  if (!hasError) {
    const overlap = [...northResult.cards].filter((c) => southResult.cards.has(c));
    if (overlap.length) {
      setupError.textContent = `${overlap.map((c) => SC_RANKS[c]).join(", ")} can't be held by both hands`;
      hasError = true;
    }
  }
  if (!hasError && northResult.cards.size + southResult.cards.size === 0) {
    setupError.textContent = "Enter at least one card, for North or South";
    hasError = true;
  }
  if (!hasError && northResult.cards.size + southResult.cards.size > 13) {
    setupError.textContent = "A single suit only has 13 cards total";
    hasError = true;
  }
  if (hasError) return;

  // A pathological combination (see LineSolver's own comment -- scattered
  // low spot cards on either side blow up the search) can take seconds
  // even with the time budget below, which would otherwise freeze the tab
  // with no feedback at all (this is a plain synchronous computation, no
  // backend call). Deferred one tick so the "Analyzing..." label actually
  // paints before the blocking work starts.
  const analyzeButton = document.getElementById("sc-analyze-button");
  const analyzingLabel = document.getElementById("sc-analyzing-label");
  document.getElementById("sc-analysis").hidden = true;
  scShowWarning(null);
  analyzeButton.disabled = true;
  analyzingLabel.hidden = false;

  setTimeout(() => {
    const sc = new SuitCombination(northResult.cards, southResult.cards);
    const lc = new LineChecker(sc);
    const ls = new LineSolver(lc, sc, SC_TIME_BUDGET_MS);
    const lines = ls.solve();
    // The lines shown are always genuine -- every one is individually
    // verified against LineChecker.feasible() before it's ever surfaced
    // (see LineSolver.check_line). `truncated`/`aborted` only mean the
    // full Pareto frontier LineSolver's own goal-scan searches over might
    // not be completely exhaustive for a heavily fragmented combination --
    // the displayed lines themselves are unaffected either way.
    if (ls.truncated) {
      scShowWarning(
        "This combination is fragmented, so a full search of every possible line wasn't completed. " +
          "A marginally better one for some goal might exist."
      );
    } else if (ls.aborted) {
      scShowWarning(
        `This combination was too complex to fully analyze within ${SC_TIME_BUDGET_MS / 1000}s -- ` +
          `the line(s) below are genuine, but there may be a better one for some goal not found.`
      );
    }
    scRenderResults(sc, lc, lines);
    analyzeButton.disabled = false;
    analyzingLabel.hidden = true;
  }, 10);
});

// Fills the form with a premade holding -- just populates the fields,
// doesn't submit.
document.getElementById("sc-try-example-button").addEventListener("click", () => {
  document.getElementById("sc-north").value = "AQT9";
  document.getElementById("sc-south").value = "432";
  document.getElementById("sc-north-error").textContent = "";
  document.getElementById("sc-south-error").textContent = "";
  document.getElementById("sc-setup-error").textContent = "";
});

// ===== Interactive "play it out" mode =====
//
// Lets the user click through a hand trick by trick -- including entering
// what the defense plays, since there's no hidden "real" opponent here,
// the user is exploring -- with undo/redo (a full state snapshot per
// move, see scPushHistory) and a recommendation at every declarer
// decision that follows whichever Line is currently selected (see
// scRecommendedPlay/lineTreeAt), not a live-recomputed "best" candidate.
// Reuses renderCardElement (api.js) for the card rendering, giving each
// candidate a synthetic "S<rank>" card id -- the suit itself is
// meaningless here (a suit combination is suit-agnostic), it's just what
// that helper needs to key off of.

let scPlaySession = null;

// LineSeeder.evaluate_candidates still needs a real valueFn for a
// declarer decision point (position 0/2) even though the interactive view
// no longer surfaces per-candidate stats from it -- its own internal
// recursion (p2_/p4_'s combine_) uses it to decide the adversarial
// defense's continuation within each candidate, which is required for
// evaluate_candidates to run at all, not just for scoring afterward.
function scPlayValueFn(sc) {
  return (idx, tricks) => sc.prob[idx] * tricks;
}

function scCurrentStart(session) {
  return {
    turn: session.turn,
    playedNs: session.playedNs,
    playedEw: session.playedEw,
    plays: session.plays,
    liveSplits: session.liveSplits,
  };
}

// sc.group_to_cards(group) slices using the group's OUTSTANDING count
// (SuitCombination.groups[group][2]) -- correct for a defender's group
// (see scRenderDefenderOptions), but a North/South group's own size lives
// at groups[group][player] instead ([2] is 0 there, since a group is
// homogeneous to exactly one owner), so this recomputes the same
// cumulative offset but slices by the right length for the OWNING side.
function scOwnGroupCards(sc, group, player) {
  let c = 0;
  for (let g = 0; g < group; ++g) c += sc.groups[g][0] + sc.groups[g][1] + sc.groups[g][2];
  return "23456789TJQKA".slice(c, c + sc.groups[group][player]);
}

function scStartPlaySession() {
  if (!scLastAnalysis) return;
  const sc = scLastAnalysis.sc;
  const seeder = new LineSeeder(sc);
  const previousLineIdx = scPlaySession ? scPlaySession.selectedLineIdx : 0;
  scPlaySession = {
    sc,
    seeder,
    turn: 0,
    playedNs: [new Array(seeder.num_groups).fill(0), new Array(seeder.num_groups).fill(0)],
    playedEw: [new Array(seeder.num_groups).fill(0), new Array(seeder.num_groups).fill(0)],
    plays: new Array(4 * seeder.tricks_total).fill(-1),
    liveSplits: sc.splits.map((tc, idx) => ({ idx, ew: [tc[0], tc[1]] })),
    nsTricksWon: 0,
    leaderThisTrick: null,
    trickCards: [],
    // One entry per COMPLETED trick, `{cards, winnerSeat}` -- see
    // scMaybeCompleteTrick/scRenderTrickHistory. Only ever grows via a
    // fresh trick actually completing, so unlike Declaring mode's
    // persistent-tree branching (table.js's buildTrickChip), every entry
    // here is always in the past relative to the CURRENT session.turn --
    // undo/redo simply swap the whole session snapshot, snapshot-truncating
    // this right along with everything else, so there's no separate
    // "abandoned branch"/"future" state left over to render.
    tricksHistory: [],
    // Specific ranks already shown as played (declarer or defender), used
    // ONLY to decide which cards still display as "remaining" within a
    // group (a physical card, once played, is never offered again --
    // playedNs/playedEw's own COUNTS are what the engine itself reasons
    // about, since cards within a group are DD-equivalent for solving
    // purposes, but the display must still track the actual rank, not
    // just how many have been played, or an already-played rank can
    // reappear as a live option -- confirmed directly: after West played
    // the K from a {Q,K} group, count-based slicing offered East the K
    // again immediately, since it assumed the LOWEST remaining rank was
    // consumed regardless of which one was actually clicked).
    consumedRanks: new Set(),
    // Which row of scLastAnalysis.rows (same order/labels as the results
    // table and the Line dropdown) the "recommended" highlight follows --
    // see scRecommendedPlay. Kept across a Reset click, reset to the top
    // line ("Line A") on a fresh analysis.
    selectedLineIdx: previousLineIdx < scLastAnalysis.rows.length ? previousLineIdx : 0,
  };
  // Undo/redo: a full snapshot per move (see scSnapshotSession) rather
  // than trying to reverse each move's own effects -- this state is small
  // (a handful of short arrays plus a Set) and a fragmented combination
  // never has more than a few dozen tricks worth of moves, so the extra
  // memory is negligible next to the simplicity of "restore a snapshot"
  // over "write an inverse for every mutation site."
  scPlaySession.history = [scSnapshotSession(scPlaySession)];
  scPlaySession.historyIndex = 0;
  if (scLineSelectApi) scLineSelectApi.setValue(String(scPlaySession.selectedLineIdx), false);
  scRenderPlaySession();
}

function scSnapshotSession(session) {
  return {
    turn: session.turn,
    playedNs: [session.playedNs[0].slice(), session.playedNs[1].slice()],
    playedEw: [session.playedEw[0].slice(), session.playedEw[1].slice()],
    plays: session.plays.slice(),
    liveSplits: session.liveSplits.slice(),
    nsTricksWon: session.nsTricksWon,
    leaderThisTrick: session.leaderThisTrick,
    trickCards: session.trickCards.map((tc) => ({ ...tc })),
    consumedRanks: new Set(session.consumedRanks),
    tricksHistory: session.tricksHistory.map((t) => ({ cards: t.cards.map((tc) => ({ ...tc })), winnerSeat: t.winnerSeat })),
  };
}

function scRestoreSnapshot(session, snap) {
  session.turn = snap.turn;
  session.playedNs = [snap.playedNs[0].slice(), snap.playedNs[1].slice()];
  session.playedEw = [snap.playedEw[0].slice(), snap.playedEw[1].slice()];
  session.plays = snap.plays.slice();
  session.liveSplits = snap.liveSplits.slice();
  session.nsTricksWon = snap.nsTricksWon;
  session.leaderThisTrick = snap.leaderThisTrick;
  session.trickCards = snap.trickCards.map((tc) => ({ ...tc }));
  session.consumedRanks = new Set(snap.consumedRanks);
  session.tricksHistory = snap.tricksHistory.map((t) => ({ cards: t.cards.map((tc) => ({ ...tc })), winnerSeat: t.winnerSeat }));
}

// Jumps to the position right BEFORE historyIndex's own recorded turn --
// used by a trick-history chip click (see scRenderTrickHistory) to let
// the user replay from that trick, not just look back at it. A plain
// index into session.history, unlike scUndo/scRedo's always-adjacent
// step, since a chip can be many moves away in either direction.
function scJumpToHistoryIndex(session, idx) {
  if (idx < 0 || idx >= session.history.length) return;
  session.historyIndex = idx;
  scRestoreSnapshot(session, session.history[idx]);
  scRenderPlaySession();
}

// Called once per actual move (declarer card, defender card, or an
// automatic void skip) -- NOT for merely changing the selected Line,
// which doesn't affect game state. Truncates any redo-able future first,
// same as a normal undo history.
function scPushHistory(session) {
  session.history = session.history.slice(0, session.historyIndex + 1);
  session.history.push(scSnapshotSession(session));
  session.historyIndex = session.history.length - 1;
}

function scUndo() {
  const session = scPlaySession;
  if (!session || session.historyIndex <= 0) return;
  session.historyIndex--;
  scRestoreSnapshot(session, session.history[session.historyIndex]);
  scRenderPlaySession();
}

function scRedo() {
  const session = scPlaySession;
  if (!session || session.historyIndex >= session.history.length - 1) return;
  session.historyIndex++;
  scRestoreSnapshot(session, session.history[session.historyIndex]);
  scRenderPlaySession();
}

// The largest trick-boundary (a multiple of 4) strictly before `turn` --
// e.g. 6 (mid-trick 2) and 8 (right at trick 3's own boundary) both go to
// 4, since both cases mean "undo back to before the last full trick you
// were working on." Shared by the Undo trick button and a trick-history
// chip's own "jump to before this trick" (scRenderTrickHistory already
// computes idx*4 directly, an equivalent special case of this same rule).
function scTrickBoundaryBack(turn) {
  return Math.max(0, Math.floor((turn - 1) / 4) * 4);
}

// The smallest trick-boundary strictly after `turn`, capped at maxTurn
// (session.history's own last recorded turn -- Redo trick can't jump past
// what redo history actually has).
function scTrickBoundaryForward(turn, maxTurn) {
  return Math.min(maxTurn, (Math.floor(turn / 4) + 1) * 4);
}

function scUndoTrick() {
  const session = scPlaySession;
  if (!session) return;
  scJumpToHistoryIndex(session, scTrickBoundaryBack(session.turn));
}

function scRedoTrick() {
  const session = scPlaySession;
  if (!session) return;
  scJumpToHistoryIndex(session, scTrickBoundaryForward(session.turn, session.history.length - 1));
}

document.getElementById("sc-play-undo-button").addEventListener("click", scUndo);
document.getElementById("sc-play-redo-button").addEventListener("click", scRedo);
document.getElementById("sc-play-undo-trick-button").addEventListener("click", scUndoTrick);
document.getElementById("sc-play-redo-trick-button").addEventListener("click", scRedoTrick);

// Walks the currently-selected Line's own tree (line_narratives' output,
// same shape LineTree builds) down exactly what's been played so far --
// see lineTreeAt's own comment. Returns `{player, group}` for the ONE
// card that Line recommends next, or null if it's declarer's turn but
// the Line has no opinion here (the user's play has departed from every
// branch that Line's own tree anticipated), or if it isn't a declarer
// decision point at all.
// Returns `{player, group}` for the one card the selected Line
// recommends, `{moot: true}` if that Line no longer tracks anything for
// the splits still consistent with this path -- NOT that its headline
// goal is guaranteed, see lineTreeAt's own comment -- or `null` if it's a
// genuine off-tree position (or not a declarer decision point at all).
function scRecommendedPlay(session) {
  if (session.turn % 4 !== 0 && session.turn % 4 !== 2) return null;
  const row = scLastAnalysis.rows[session.selectedLineIdx];
  if (!row || !row.narrative.tree) return null;
  const node = lineTreeAt(row.narrative.tree, session.plays, session.turn);
  if (node === "moot") return { moot: true };
  if (!node || node.type !== "lead") return null;
  return { player: node.player, group: node.group };
}

// Called after every play (declarer or defender) -- if that just completed
// a trick's 4th card, scores it (same is_ns_trick comparison LineSeeder's
// own p5_ uses -- higher group index is a higher card; -1, a void
// discard, always loses) and resets the trick display for the next one.
function scMaybeCompleteTrick(session) {
  if (session.turn % 4 !== 0) return;
  const i = session.turn - 4;
  const p = session.plays;
  const isNsTrick = (p[i + 0] > p[i + 1] && p[i + 0] > p[i + 3]) || (p[i + 2] > p[i + 1] && p[i + 2] > p[i + 3]);
  if (isNsTrick) session.nsTricksWon++;
  // Same higher-group-index-wins comparison as isNsTrick above, just
  // picking out WHICH of the 4 seats it was (a void's -1 can never be the
  // max unless everyone somehow played void, which bridge rules preclude)
  // -- for scRenderTrickHistory's hover-popover winner highlight.
  let winnerOffset = 0;
  for (let k = 1; k < 4; ++k) if (p[i + k] > p[i + winnerOffset]) winnerOffset = k;
  session.tricksHistory.push({
    cards: session.trickCards.map((tc) => ({ ...tc })),
    winnerSeat: session.trickCards[winnerOffset].seat,
  });
  session.trickCards = [];
  session.leaderThisTrick = null;
}

// `rank` is whichever specific card the user actually clicked (cards
// within a group are DD-equivalent, so any of them has the identical
// effect on the group's own play count, but the trick display should
// still show the physical card that was clicked, not an arbitrary
// always-lowest-in-group stand-in).
function scPlayDeclarerCard(group, player, rank) {
  const session = scPlaySession;
  session.playedNs[player][group]++;
  session.consumedRanks.add(rank);
  session.plays[session.turn] = group;
  session.trickCards.push({ label: player === 0 ? "North" : "South", seat: player === 0 ? "N" : "S", card: rank });
  if (session.turn % 4 === 0) session.leaderThisTrick = player;
  session.turn++;
  scMaybeCompleteTrick(session);
  scPushHistory(session);
  scRenderPlaySession();
}

function scPlayDefenderCard(group, player, legalForSplits, rank) {
  const session = scPlaySession;
  if (group !== -1) {
    // A shared outstanding group is ONE pool of cards either defender can
    // draw from -- indexing by this player's own play count alone let
    // West and East both be offered/shown the same physical card (bug:
    // "led the A and played the 6 from both defenders" on JT543 opposite
    // A2) -- only the GROUP's combined play count (below) matters for
    // legality; `rank` (whichever card was actually clicked) is purely
    // for the trick display.
    session.playedEw[player][group]++;
    session.consumedRanks.add(rank);
  }
  session.plays[session.turn] = group;
  session.trickCards.push({ label: player === 0 ? "East" : "West", seat: player === 0 ? "E" : "W", card: group === -1 ? "(void)" : rank });
  session.liveSplits = legalForSplits;
  session.turn++;
  scMaybeCompleteTrick(session);
  scPushHistory(session);
  scRenderPlaySession();
}

// Renders one seat's remaining cards, highest rank first (left-to-right).
// `candidates` (from LineSeeder.evaluate_candidates), when given, makes
// them clickable; null renders the hand read-only (not this seat's turn,
// or the hand is complete). The "recommended" highlight follows whichever
// GROUP the currently SELECTED LINE names (scRecommendedPlay) -- every
// still-remaining card in that group is equally recommended (they're
// DD-equivalent), not just one of them.
function scRenderDeclarerHand(seatKey, session, candidates) {
  const sc = session.sc;
  const player = seatKey === "north" ? 0 : 1;
  const container = document.getElementById(`sc-play-cards-${seatKey}`);
  container.innerHTML = "";
  const byGroup = new Map();
  if (candidates) candidates.forEach((c) => byGroup.set(c.group, c));
  const recommended = candidates ? scRecommendedPlay(session) : null;

  for (let g = sc.groups.length - 1; g >= 0; --g) {
    if (sc.groups[g][player] === 0) continue; // not this player's group at all
    const remaining = scRemainingRanks(scOwnGroupCards(sc, g, player), session.consumedRanks);
    for (const rank of remaining) {
      const el = renderCardElement("S" + rank, true);
      el.classList.add("card-square");
      if (byGroup.has(g)) {
        el.classList.add("clickable");
        el.addEventListener("click", () => scPlayDeclarerCard(g, player, rank));
        // Once the selected Line no longer tracks anything for this path
        // (see lineTreeAt's own comment), every legal card is equally
        // fine -- highlight all of them, not none.
        const matchesRecommendedGroup = recommended && recommended.player === player && recommended.group === g;
        if ((recommended && recommended.moot) || matchesRecommendedGroup) {
          el.classList.add("recommended");
        }
      } else {
        el.classList.add("disabled");
      }
      container.appendChild(el);
    }
  }
}

// Ranks still available in a group (highest-first, for display), given
// the set of specific ranks already recorded as played this hand -- see
// consumedRanks' own comment for why this can't just be a numeric slice.
function scRemainingRanks(allRanksAscending, consumedRanks) {
  return allRanksAscending
    .split("")
    .filter((rank) => !consumedRanks.has(rank))
    .reverse();
}

// Defender candidates carry no recommendation (there's nothing to
// recommend -- the interactive user is recording what the defense
// actually shows, not choosing on its behalf), just which groups are
// legal given what's still live, plus a void option when applicable.
// Highest rank first (left-to-right), and rendered into WHICHEVER seat
// (west/east) is actually on turn -- the other seat's own container is
// left empty by the caller. A shared outstanding group's remaining ranks
// exclude whatever's already been recorded as played by EITHER defender
// (see scPlayDefenderCard's/consumedRanks' own comments on the same bug).
function scRenderDefenderOptions(session, candidates, player, seatKey) {
  const sc = session.sc;
  const container = document.getElementById(`sc-play-defender-options-${seatKey}`);
  container.innerHTML = "";
  candidates
    .slice()
    .reverse()
    .forEach((c) => {
    if (c.group === -1) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sc-play-defender-btn";
      btn.textContent = "-";
      btn.addEventListener("click", () => scPlayDefenderCard(-1, player, c.legalFor));
      container.appendChild(btn);
      return;
    }
    const remaining = scRemainingRanks(sc.group_to_cards(c.group), session.consumedRanks);
    for (const rank of remaining) {
      const el = renderCardElement("S" + rank, true);
      el.classList.add("card-square", "clickable");
      el.addEventListener("click", () => scPlayDefenderCard(c.group, player, c.legalFor, rank));
      container.appendChild(el);
    }
  });
}

// Played-this-trick cards shown in the center of the compass, one square
// per seat (N/E/S/W) -- mirrors Declaring mode's own center-trick pattern
// (table.js/.center-trick): a seat's slot is empty until that seat has
// played this trick, cleared for everyone at the start of the next one.
function scRenderCenterTrick(session) {
  const bySeat = new Map(session.trickCards.map((tc) => [tc.seat, tc]));
  ["N", "E", "S", "W"].forEach((seat) => {
    const slot = document.getElementById(`sc-trick-slot-${seat}`);
    slot.innerHTML = "";
    const tc = bySeat.get(seat);
    if (tc && tc.card !== "(void)") {
      // Sized to match .trick-slot (27x36, same as Declaring mode's own
      // center trick) -- NOT .card-square (60x60, used for the clickable
      // hand/defender cards), which would overflow the slot and break the
      // compass's own grid sizing. compact=true (no suit symbol): unlike
      // Declaring mode, the suit here is a meaningless placeholder (a
      // suit combination is suit-agnostic), so showing a spade symbol on
      // every card would just be noise.
      slot.appendChild(renderCardElement("S" + tc.card, true));
    }
  });
}

// One chip per COMPLETED trick (see session.tricksHistory's own comment
// for why there's no "future"/branch-alternate chip here unlike Declaring
// mode's buildTrickChip) -- click to jump back and replay from right
// before that trick's first card, hover to see all 4 cards (a void's
// seat just has no card to show). Reuses table.js's buildOneChip (and
// its CSS) directly: a winnerSeatOverride is passed since these cards all
// share one cosmetic placeholder suit letter (see scRenderCenterTrick's
// own comment) and can include a void, neither of which buildOneChip's
// default trickWinnerSeat card-string parsing was written to handle.
function scRenderTrickHistory(session) {
  const container = document.getElementById("sc-tricks-row");
  container.innerHTML = "";
  session.tricksHistory.forEach((trick, idx) => {
    const popoverCards = trick.cards.filter((tc) => tc.card !== "(void)").map((tc) => ({ seat: tc.seat, card: "S" + tc.card }));
    container.appendChild(
      buildOneChip(popoverCards, String(idx + 1), false, null, () => scJumpToHistoryIndex(session, idx * 4), undefined, trick.winnerSeat, true)
    );
  });
  // ">>" -- see table.js's buildJumpToLatestChip for why this exists:
  // each numbered chip above only ever jumps to the START of that trick,
  // so there was previously no way back to the true latest position
  // (possibly mid-trick) short of clicking Redo repeatedly.
  const atLatest = session.historyIndex >= session.history.length - 1;
  container.appendChild(buildJumpToLatestChip(atLatest, () => scJumpToHistoryIndex(session, session.history.length - 1)));
}

function scRenderPlaySession() {
  const session = scPlaySession;
  const { sc, seeder } = session;

  document.getElementById("sc-play-tricks").textContent = `NS ${session.nsTricksWon} – EW ${session.tricksHistory.length - session.nsTricksWon}`;
  scRenderCenterTrick(session);
  scRenderTrickHistory(session);
  scRenderSplitsDetail();
  scRenderLineTreePanel(session);
  document.getElementById("sc-play-undo-button").disabled = session.historyIndex <= 0;
  document.getElementById("sc-play-redo-button").disabled = session.historyIndex >= session.history.length - 1;
  document.getElementById("sc-play-undo-trick-button").disabled = scTrickBoundaryBack(session.turn) === session.historyIndex;
  document.getElementById("sc-play-redo-trick-button").disabled =
    scTrickBoundaryForward(session.turn, session.history.length - 1) === session.historyIndex;

  const westPanel = document.getElementById("sc-play-defender-options-west");
  const eastPanel = document.getElementById("sc-play-defender-options-east");
  const turnLabel = document.getElementById("sc-play-turn-label");

  if (session.turn >= 4 * seeder.tricks_total) {
    westPanel.innerHTML = "";
    eastPanel.innerHTML = "";
    turnLabel.textContent = "";
    scRenderDeclarerHand("north", session, null);
    scRenderDeclarerHand("south", session, null);
    scUpdateCompassColumnWidth();
    return;
  }

  const position = session.turn % 4;
  const valueFn = scPlayValueFn(sc);
  const start = scCurrentStart(session);

  if (position === 0) {
    westPanel.innerHTML = "";
    eastPanel.innerHTML = "";
    turnLabel.textContent = "Lead a card from either hand:";
    const candidates = seeder.evaluate_candidates(0, session.liveSplits, session.turn, null, valueFn, start);
    scRenderDeclarerHand("north", session, candidates.filter((c) => c.player === 0));
    scRenderDeclarerHand("south", session, candidates.filter((c) => c.player === 1));
  } else if (position === 2) {
    westPanel.innerHTML = "";
    eastPanel.innerHTML = "";
    const player = 1 - session.leaderThisTrick;
    const candidates = seeder.evaluate_candidates(2, session.liveSplits, session.turn, player, valueFn, start);
    if (candidates === null) {
      // That hand is void of this suit -- nothing to choose, so don't
      // make the user click a no-op; record it and move straight on.
      session.plays[session.turn] = -1;
      session.trickCards.push({ label: player === 0 ? "North" : "South", seat: player === 0 ? "N" : "S", card: "(void)" });
      session.turn++;
      scMaybeCompleteTrick(session);
      scPushHistory(session);
      scRenderPlaySession();
      return;
    }
    turnLabel.textContent = `${player === 0 ? "North" : "South"} plays:`;
    scRenderDeclarerHand(player === 0 ? "north" : "south", session, candidates);
    scRenderDeclarerHand(player === 0 ? "south" : "north", session, null);
  } else {
    // player 0 = East (right of North/South), player 1 = West (left) --
    // see SuitCombination.splits' own [eastCounts, westCounts] convention.
    const player = position === 1 ? session.leaderThisTrick : 1 - session.leaderThisTrick;
    const seatKey = player === 0 ? "east" : "west";
    const candidates = seeder.evaluate_candidates(position, session.liveSplits, session.turn, player, null, start);
    (seatKey === "west" ? eastPanel : westPanel).innerHTML = "";
    turnLabel.textContent = `${seatKey === "west" ? "West" : "East"} plays:`;
    scRenderDefenderOptions(session, candidates, player, seatKey);
    scRenderDeclarerHand("north", session, null);
    scRenderDeclarerHand("south", session, null);
  }
  scUpdateCompassColumnWidth();
}

// Keeps West's and East's compass columns the SAME width regardless of
// whose turn it actually is (see .sc-compass's own CSS comment for why
// unequal columns visibly shift North/South sideways) -- the shared width
// is whichever side's defender-options row currently needs more room, so
// it shrinks back down once neither side has a wide row on screen. Safe
// to grow arbitrarily wide now that .sc-compass-wrapper breaks out of
// #setup-view's own max-width (see its own CSS comment) -- a wide value
// here no longer risks flipping the compass from centered to
// left-aligned the way it did before that fix.
function scUpdateCompassColumnWidth() {
  const west = document.getElementById("sc-play-defender-options-west");
  const east = document.getElementById("sc-play-defender-options-east");
  const columnWidth = Math.max(110, west.scrollWidth, east.scrollWidth);
  document.querySelector(".sc-compass").style.setProperty("--sc-seat-column-width", `${columnWidth}px`);
}

document.getElementById("sc-play-reset-button").addEventListener("click", scStartPlaySession);
