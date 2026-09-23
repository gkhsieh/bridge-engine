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
    if (row.narrative.responseLines.length) {
      const tooltip = document.createElement("div");
      tooltip.className = "ol-tooltip ol-tooltip-js";
      tooltip.innerHTML = `Trick 1, if the defender plays:<br>${row.narrative.responseLines.join("<br>")}`;
      leadCell.appendChild(tooltip);
      olAttachTooltip(leadCell, tooltip);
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

  const sc = new SuitCombination(northResult.cards, southResult.cards);
  const lc = new LineChecker(sc);
  const ls = new LineSolver(lc);
  const lines = ls.solve();
  scRenderResults(sc, lc, lines);
});
