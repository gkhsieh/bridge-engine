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

// A genuine exhaustive tree explodes combinatorially (every still-live
// split branches separately, not just the spot-card groups already
// collapsed into one label) -- tens of thousands of nodes even for a
// simple 3-card combination by trick 3, and a truly pathological
// combination (see LineSolver's own comment on scattered low spot cards)
// could make walking it just as slow as solving it. So rather than render
// the whole tree, this walks every path down to `targetTrick`'s own lead
// only, tagging each with the sequence of defender cards shown at the
// tricks before it, then the caller collapses identical outcomes into one
// line ("regardless of trick 1") and only spells out the distinction when
// the recommended lead actually differs by context. Bails out past
// SC_COLLECT_LEAF_BUDGET leaves so a pathological combination degrades to
// "too complex to summarize" instead of hanging the tab.
const SC_COLLECT_LEAF_BUDGET = 4000;

function scCollectTrickLeads(sc, node, position, trickNum, targetTrick, labelsSoFar, out, budget) {
  if (out.truncated || node === null) return;
  if (node.type === "lead") {
    if (trickNum === targetTrick && position === 1) {
      if (out.length >= budget.remaining) {
        out.truncated = true;
        return;
      }
      out.push({ labels: labelsSoFar, player: node.player, card: sc.group_to_card(node.group) });
      return;
    }
    scCollectTrickLeads(sc, node.next, position === 1 ? 2 : 4, trickNum, targetTrick, labelsSoFar, out, budget);
    return;
  }
  for (const branch of node.branches) {
    if (out.truncated) return;
    const label = branch.void ? "shows out" : sc.group_to_cards(branch.group);
    const labels = trickNum < targetTrick ? [...labelsSoFar, label] : labelsSoFar;
    if (position === 2) {
      if (branch.next && branch.next.type === "lead") {
        scCollectTrickLeads(sc, branch.next, 3, trickNum, targetTrick, labels, out, budget);
      } else {
        scCollectTrickLeads(sc, branch.next, 4, trickNum, targetTrick, labels, out, budget);
      }
    } else {
      scCollectTrickLeads(sc, branch.next, 1, trickNum + 1, targetTrick, labels, out, budget);
    }
  }
}

// Produces one human-readable line for `targetTrick`'s recommended lead,
// collapsing away context that doesn't actually change the recommendation
// -- this is what lets "trick 2, regardless of trick 1" collapse to a
// single sentence instead of listing every split that reaches it. Groups
// by the OUTCOME (which card gets led) first, not by context: several
// different trick-1 outcomes can easily agree on the same trick-2 lead
// (e.g. any honor showing up leads to the same continuation), and without
// grouping by outcome first, those would print as separate, redundant
// lines instead of collapsing into one "regardless of ..." statement with
// the rarer, genuinely different case singled out as the exception.
const SC_MAX_EXCEPTION_GROUPS = 3;

function scSummarizeTrick(sc, tree, targetTrick) {
  const out = [];
  out.truncated = false;
  scCollectTrickLeads(sc, tree, 1, 1, targetTrick, [], out, { remaining: SC_COLLECT_LEAF_BUDGET });
  if (out.truncated) return "(too many variations to summarize this trick)";
  if (!out.length) return null;

  const byOutcome = new Map(); // "player:card" -> { player, card, contexts: Set }
  out.forEach((l) => {
    const key = `${l.player}:${l.card}`;
    if (!byOutcome.has(key)) byOutcome.set(key, { player: l.player, card: l.card, contexts: new Set() });
    byOutcome.get(key).contexts.add(l.labels.join(" then ") || "(any)");
  });
  const groups = [...byOutcome.values()].sort((a, b) => b.contexts.size - a.contexts.size);

  if (groups.length === 1) {
    const context = targetTrick === 2 ? "trick 1" : "earlier tricks";
    return `Trick ${targetTrick}: ${SC_LEAD_PLAYER_NAME[groups[0].player]} leads ${groups[0].card}, regardless of ${context}.`;
  }

  const [main, ...rest] = groups;
  const shown = rest.slice(0, SC_MAX_EXCEPTION_GROUPS);
  const omittedGroups = rest.length - shown.length;
  const exceptions = shown
    .map((g) => {
      const contexts = [...g.contexts];
      const shownContexts = contexts.slice(0, SC_MAX_EXCEPTION_GROUPS);
      const omittedContexts = contexts.length - shownContexts.length;
      const suffix = omittedContexts > 0 ? ` (or ${omittedContexts} other case${omittedContexts === 1 ? "" : "s"})` : "";
      return `${SC_LEAD_PLAYER_NAME[g.player]} leads ${g.card} if the defense went ${shownContexts.join(" or ")}${suffix}`;
    })
    .join("; ");
  const omittedGroupsText = omittedGroups > 0 ? ` (and ${omittedGroups} other case${omittedGroups === 1 ? "" : "s"})` : "";
  return (
    `Trick ${targetTrick}: ${SC_LEAD_PLAYER_NAME[main.player]} leads ${main.card}, ` +
    `except ${exceptions}${omittedGroupsText}.`
  );
}

function scLineLabel(index) {
  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  let label = "";
  let i = index + 1;
  do {
    i -= 1;
    label = letters[i % letters.length] + label;
    i = Math.floor(i / letters.length);
  } while (i);
  return `Line ${label}`;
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
      const parts = [];
      const trick1 = scTrick1ResponseLines(sc, row.narrative.tree);
      if (trick1.length) parts.push(`Trick 1, if the defender plays:<br>${trick1.join("<br>")}`);
      for (let t = 2; t <= lc.tricks_total; ++t) {
        const summary = scSummarizeTrick(sc, row.narrative.tree, t);
        if (summary) parts.push(summary);
      }
      if (parts.length) {
        const tooltip = document.createElement("div");
        tooltip.className = "ol-tooltip ol-tooltip-js sc-tree-tooltip";
        tooltip.innerHTML = parts.join("<br><br>");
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
  document.getElementById("sc-results-summary").textContent =
    `${sc.groups.reduce((n, g) => n + g[2], 0)} outstanding card${sc.groups.reduce((n, g) => n + g[2], 0) === 1 ? "" : "s"}, ` +
    `${sc.splits.length} possible split${sc.splits.length === 1 ? "" : "s"}, ${lines.length} line${lines.length === 1 ? "" : "s"} to compare.`;
  document.getElementById("sc-results").hidden = false;
  scRenderSplitsDetail();
}

function scRenderSplitsDetail() {
  if (!scLastAnalysis) return;
  const { sc, rows } = scLastAnalysis;

  const thead = document.getElementById("sc-splits-head");
  thead.innerHTML = "";
  const headRow = document.createElement("tr");
  ["Split (West - East)", "Probability"].forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text;
    headRow.appendChild(th);
  });
  rows.forEach((row, displayIndex) => {
    const th = document.createElement("th");
    th.textContent = scLineLabel(displayIndex);
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);

  const tbody = document.getElementById("sc-splits-body");
  tbody.innerHTML = "";
  sc.splits.forEach((split, splitIndex) => {
    const tr = document.createElement("tr");
    const splitCell = document.createElement("td");
    splitCell.textContent = sc.split_to_string(split);
    tr.appendChild(splitCell);

    const probCell = document.createElement("td");
    probCell.className = "ol-freq-cell";
    probCell.textContent = `${(sc.prob[splitIndex] * 100).toFixed(2)}%`;
    tr.appendChild(probCell);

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
  document.getElementById("sc-results").hidden = true;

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

  // A pathological combination (see SuitCombination's/LineSolver's own
  // comments -- scattered low spot cards on either side blow up the
  // search) can take seconds even with the time budget below, which would
  // otherwise freeze the tab with no feedback at all (this is a plain
  // synchronous computation, no backend call). Deferred one tick so the
  // "Analyzing..." label actually paints before the blocking work starts.
  const analyzeButton = document.getElementById("sc-analyze-button");
  const analyzingLabel = document.getElementById("sc-analyzing-label");
  document.getElementById("sc-results").hidden = true;
  scShowWarning(null);
  analyzeButton.disabled = true;
  analyzingLabel.hidden = false;

  setTimeout(() => {
    const sc = new SuitCombination(northResult.cards, southResult.cards);
    const lc = new LineChecker(sc);
    const ls = new LineSolver(lc, sc, SC_TIME_BUDGET_MS);
    const lines = ls.solve();
    // The lines shown are always genuine (every one is individually
    // verified against LineChecker.feasible() before it's ever surfaced --
    // see LineSolver.check_line) regardless of which of these fires.
    // `truncated` is the expected, bounded outcome for a heavily
    // fragmented combination (see LineSolver.expand_all_lines): the
    // meaningful lines (best expected tricks, best chance of each trick
    // count) are found directly, not guessed, and only a long tail of
    // marginal extra variants might be cut off. `aborted` (the time
    // budget) is a backstop for anything unexpectedly slower than that.
    if (ls.truncated) {
      scShowWarning(
        "This combination is unusually fragmented -- the line(s) below are genuine and cover the best " +
          "expected-tricks and best-chance-of-each-trick-count lines, but a few additional marginal " +
          "variants may not be shown."
      );
    } else if (ls.aborted) {
      scShowWarning(
        `This combination was too complex to fully analyze within ${SC_TIME_BUDGET_MS / 1000}s -- ` +
          `the line(s) below are genuine, but there may be other equally-good or better lines not shown.`
      );
    }
    scRenderResults(sc, lc, lines);
    analyzeButton.disabled = false;
    analyzingLabel.hidden = true;
  }, 10);
});
