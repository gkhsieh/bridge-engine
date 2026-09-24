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
  document.getElementById("sc-splits-heading").textContent = `Possible splits (${sc.splits.length})`;
  document.getElementById("sc-analysis").hidden = false;
  scPopulateLineSelect();
  // "Play it out" is always shown once analysis completes (see
  // UI item 2a) -- a fresh analysis always starts a fresh session, since
  // any in-progress one was for the previous holding.
  scStartPlaySession();
}

// One <option> per row already computed by scRenderResults (same order,
// same "Line A/B/C..." labels the results table itself uses).
function scPopulateLineSelect() {
  const select = document.getElementById("sc-line-select");
  select.innerHTML = "";
  scLastAnalysis.rows.forEach((row, displayIndex) => {
    const option = document.createElement("option");
    option.value = String(displayIndex);
    option.textContent = scLineLabel(displayIndex);
    select.appendChild(option);
  });
  select.value = "0";
}

// Renders the "every possible split" table -- one column per Line (A, B,
// ...), and, once an interactive session exists, dims rows for splits no
// longer consistent with what's actually been played (session.liveSplits).
function scRenderSplitsDetail() {
  if (!scLastAnalysis) return;
  const { sc, rows } = scLastAnalysis;
  const liveIdxSet = scPlaySession ? new Set(scPlaySession.liveSplits.map((s) => s.idx)) : null;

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
    if (liveIdxSet && !liveIdxSet.has(splitIndex)) tr.classList.add("sc-split-row-dead");
    const splitCell = document.createElement("td");
    splitCell.textContent = sc.split_to_display_string(split);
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
  const select = document.getElementById("sc-line-select");
  if (select.options.length) select.value = String(scPlaySession.selectedLineIdx);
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

document.getElementById("sc-play-undo-button").addEventListener("click", scUndo);
document.getElementById("sc-play-redo-button").addEventListener("click", scRedo);

document.getElementById("sc-line-select").addEventListener("change", (e) => {
  if (!scPlaySession) return;
  scPlaySession.selectedLineIdx = Number(e.target.value);
  scRenderPlaySession();
});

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

// A short note appended to the turn label once the SELECTED Line no
// longer tracks anything for this path (see lineTreeAt's own comment) --
// without this, the recommendation simply disappearing partway through a
// hand that still has tricks left to play reads as a bug, not as "this
// Line doesn't care which of these you play."
function scLineMootSuffix(session) {
  const recommended = scRecommendedPlay(session);
  return recommended && recommended.moot ? ` (${scLineLabel(session.selectedLineIdx)} doesn't need anything more here -- play any card)` : "";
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

function scRenderPlaySession() {
  const session = scPlaySession;
  const { sc, seeder } = session;

  document.getElementById("sc-play-tricks").textContent = `North/South tricks: ${session.nsTricksWon}`;
  scRenderCenterTrick(session);
  scRenderSplitsDetail();
  document.getElementById("sc-play-undo-button").disabled = session.historyIndex <= 0;
  document.getElementById("sc-play-redo-button").disabled = session.historyIndex >= session.history.length - 1;

  const westPanel = document.getElementById("sc-play-defender-options-west");
  const eastPanel = document.getElementById("sc-play-defender-options-east");
  const summaryPanel = document.getElementById("sc-play-summary");
  const turnLabel = document.getElementById("sc-play-turn-label");

  if (session.turn >= 4 * seeder.tricks_total) {
    westPanel.innerHTML = "";
    eastPanel.innerHTML = "";
    turnLabel.textContent = "";
    summaryPanel.hidden = false;
    summaryPanel.textContent = `Hand complete -- North/South won ${session.nsTricksWon} of ${seeder.tricks_total} relevant tricks.`;
    scRenderDeclarerHand("north", session, null);
    scRenderDeclarerHand("south", session, null);
    scUpdateCompassColumnWidth();
    return;
  }
  summaryPanel.hidden = true;

  const position = session.turn % 4;
  const valueFn = scPlayValueFn(sc);
  const start = scCurrentStart(session);

  if (position === 0) {
    westPanel.innerHTML = "";
    eastPanel.innerHTML = "";
    turnLabel.textContent = "Lead a card from either hand:" + scLineMootSuffix(session);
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
    turnLabel.textContent = `${player === 0 ? "North" : "South"} plays:` + scLineMootSuffix(session);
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
