// Wires up the "Opening Lead" tab: builds the West/East/North constraint
// fieldsets (each with its own known-cards field and "Generate examples"
// preview, mirroring declaring mode's setup form), validates South's hand,
// submits the analysis, polls it to completion, and renders the results
// table. Shares normalizeHandString/parseHandShorthand/intOrDefault/
// buildConstraintFields/readConstraintFields/renderCardElement/
// renderExampleHandCells (api.js) and initCustomSelect (also api.js) with
// the declaring-mode setup form.

const olContractStrainSelect = initCustomSelect(
  document.getElementById("ol-contract-strain-select"),
  document.getElementById("ol-contract-strain-trigger"),
  document.getElementById("ol-contract-strain-list"),
  document.getElementById("ol-contract-strain")
);
const olContractLevelSelect = initCustomSelect(
  document.getElementById("ol-contract-level-select"),
  document.getElementById("ol-contract-level-trigger"),
  document.getElementById("ol-contract-level-list"),
  document.getElementById("ol-contract-level")
);

addClearHandsButton([{ input: document.getElementById("ol-south-hand"), errorId: "ol-south-hand-error" }]);

// North/East/West each get their own idPrefix ("oln"/"ole"/"olw") so their
// field ids never collide with the declaring tab's East/West boxes ("e"/
// "w"), which sit hidden in the same DOM.
document.querySelectorAll(".ol-seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "N", "E", or "W"
  const idPrefix = "ol" + seat.toLowerCase();

  // Filled in once analysis results arrive -- see olRenderSeatStats.
  const statsRow = document.createElement("div");
  statsRow.className = "ol-seat-stats";
  statsRow.id = `${idPrefix}-stats`;
  fieldset.appendChild(statsRow);

  const knownRow = document.createElement("div");
  knownRow.className = "known-cards-row";
  const knownLabel = document.createElement("label");
  knownLabel.textContent = "Known cards";
  const knownInput = document.createElement("input");
  knownInput.type = "text";
  knownInput.id = `${idPrefix}-known-cards`;
  knownInput.autocomplete = "off";
  knownInput.placeholder = "...";
  knownRow.append(knownLabel, knownInput);
  fieldset.appendChild(knownRow);
  const knownError = document.createElement("div");
  knownError.className = "field-error";
  knownError.id = `${idPrefix}-known-cards-error`;
  fieldset.appendChild(knownError);

  buildConstraintFields(fieldset, idPrefix, seat);

  const examplesButton = document.createElement("button");
  examplesButton.type = "button";
  examplesButton.className = "examples-button";
  examplesButton.textContent = "Generate examples";
  const examplesResult = document.createElement("div");
  examplesResult.className = "examples-result";
  examplesButton.addEventListener("click", () => {
    examplesResult.innerHTML = "";
    const knownResult = parseHandShorthand(document.getElementById(`${idPrefix}-known-cards`).value, false);
    if (knownResult.error) {
      const errEl = document.createElement("div");
      errEl.className = "field-error";
      errEl.textContent = knownResult.error;
      examplesResult.appendChild(errEl);
      return;
    }
    examplesResult.textContent = "Generating...";
    examplesButton.disabled = true;
    const constraints = readConstraintFields(idPrefix);
    const strain = document.getElementById("ol-contract-strain").value;
    // South's hand is fully known; the other two unknown seats' own known
    // cards (if any) are excluded too, same reasoning as declaring mode's
    // "other defender" exclusion, just generalized to two others instead
    // of one.
    const southCards = parseHandShorthand(document.getElementById("ol-south-hand").value, false).cards || new Set();
    const fixed = { S: [...southCards] };
    ["N", "E", "W"]
      .filter((s) => s !== seat)
      .forEach((otherSeat) => {
        const otherPrefix = "ol" + otherSeat.toLowerCase();
        const otherKnown =
          parseHandShorthand(document.getElementById(`${otherPrefix}-known-cards`).value, false).cards || new Set();
        fixed[otherSeat] = [...otherKnown];
      });
    Api.generateExamples(seat, constraints, strain, [...knownResult.cards], fixed)
      .then((resp) => {
        examplesResult.innerHTML = "";
        if (resp.warning) {
          const warn = document.createElement("div");
          warn.className = "field-error";
          warn.textContent = resp.warning;
          examplesResult.appendChild(warn);
        }
        if (resp.hands.length) {
          const grid = document.createElement("div");
          grid.className = "examples-grid";
          resp.hands.forEach((hand) => renderExampleHandCells(grid, hand));
          examplesResult.appendChild(grid);
        }
      })
      .catch((err) => {
        examplesResult.innerHTML = "";
        const errEl = document.createElement("div");
        errEl.className = "field-error";
        errEl.textContent = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
        examplesResult.appendChild(errEl);
      })
      .finally(() => {
        examplesButton.disabled = false;
      });
  });
  fieldset.appendChild(examplesButton);
  fieldset.appendChild(examplesResult);
});

buildGlobalConstraintsBox(document.getElementById("ol-global-constraints-container"), "ol-global-constraints");

let currentAnalysisId = null;
let currentJobId = null;

function olShowProgress(completed, total) {
  const panel = document.getElementById("ol-progress-panel");
  const label = document.getElementById("ol-progress-label");
  const fill = document.getElementById("ol-progress-fill");
  panel.hidden = false;
  if (completed === null) {
    fill.style.width = "100%";
    fill.classList.add("indeterminate");
    label.textContent = "Searching for consistent deals...";
    return;
  }
  fill.classList.remove("indeterminate");
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0;
  fill.style.width = `${pct}%`;
  label.textContent = `Simulating... ${completed}/${total}`;
}

function olHideProgress() {
  document.getElementById("ol-progress-panel").hidden = true;
}

function olShowWarning(message) {
  const el = document.getElementById("ol-warning");
  if (!message) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = message;
}

const OL_MAX_TRICKS = 13;

// Remembers the last-rendered raw data (untouched by sort) so clicking a
// sortable header can just re-render in a new order without re-fetching.
let olLastLeads = [];
let olLastSampleCount = 0;
let olSortState = { column: "avg_tricks", direction: "desc" }; // matches the backend's own default order

// Positions a .ol-tooltip via the viewport (position:fixed) instead of the
// CSS bottom/top:100% anchor trick .ol-stat-chip still uses -- escapes
// .ol-table-scroll's overflow:auto clipping entirely (a fixed element isn't
// clipped by a scrolling ancestor), and picks whichever side (above/below
// the cell) actually has room, per hover, since a single fixed anchor
// direction clips at whichever end of the table a row happens to be near:
// confirmed directly that opening upward clipped top rows against the
// header, and switching to always-downward then clipped BOTTOM rows
// against the table's own bottom edge instead -- neither fixed direction
// works for every row, so this computes it live.
function olPositionTooltip(cell, tooltip) {
  const cellRect = cell.getBoundingClientRect();
  tooltip.style.left = "0px";
  tooltip.style.top = "0px";
  const tipRect = tooltip.getBoundingClientRect();
  let left = cellRect.left + cellRect.width / 2 - tipRect.width / 2;
  left = Math.max(4, Math.min(left, window.innerWidth - tipRect.width - 4));
  const spaceBelow = window.innerHeight - cellRect.bottom;
  const spaceAbove = cellRect.top;
  const top =
    spaceBelow >= tipRect.height + 8 || spaceBelow >= spaceAbove
      ? cellRect.bottom + 4
      : cellRect.top - tipRect.height - 4;
  tooltip.style.left = `${left}px`;
  tooltip.style.top = `${Math.max(4, top)}px`;
}

function olAttachTooltip(cell, tooltip) {
  cell.addEventListener("mouseenter", () => {
    tooltip.style.display = "block";
    olPositionTooltip(cell, tooltip);
  });
  cell.addEventListener("mouseleave", () => {
    tooltip.style.display = "none";
  });
}

function olCardWithSymbol(cardStr) {
  return `${SUIT_SYMBOL[cardStr[0]]}${cardStr[1]}`;
}

function olCompareCards(a, b) {
  const sa = SUIT_ORDER.indexOf(a[0]);
  const sb = SUIT_ORDER.indexOf(b[0]);
  if (sa !== sb) return sa - sb;
  return RANK_ORDER.indexOf(a[1]) - RANK_ORDER.indexOf(b[1]);
}

const OL_SORT_COMPARATORS = {
  lead: (a, b) => olCompareCards(a.card, b.card),
  avg_tricks: (a, b) => a.avg_tricks - b.avg_tricks,
  make_pct: (a, b) => a.make_pct - b.make_pct,
};

function olSortedLeads(leads) {
  const compare = OL_SORT_COMPARATORS[olSortState.column];
  const sorted = [...leads].sort(compare);
  return olSortState.direction === "asc" ? sorted : sorted.reverse();
}

function olBuildResultsHeader() {
  const thead = document.getElementById("ol-results-head");
  thead.innerHTML = "";

  function th(text, rowSpan, colSpan) {
    const el = document.createElement("th");
    el.textContent = text;
    if (rowSpan) el.rowSpan = rowSpan;
    if (colSpan) el.colSpan = colSpan;
    return el;
  }

  // Ascending is the more useful default first-click direction for "Lead"
  // (spades-to-clubs, ace-to-two), descending for the two numeric columns
  // (best leads first) -- matches how each column already reads.
  const SORT_DEFAULT_DIRECTION = { lead: "asc", avg_tricks: "desc", make_pct: "desc" };

  function sortableTh(text, column, rowSpan) {
    const el = th("", rowSpan);
    el.className = "ol-sortable-th";
    const label = document.createElement("span");
    label.textContent = text;
    el.appendChild(label);
    if (olSortState.column === column) {
      const arrow = document.createElement("span");
      arrow.className = "ol-sort-arrow";
      arrow.textContent = olSortState.direction === "asc" ? " ▲" : " ▼";
      el.appendChild(arrow);
    }
    el.addEventListener("click", () => {
      if (olSortState.column === column) {
        olSortState.direction = olSortState.direction === "asc" ? "desc" : "asc";
      } else {
        olSortState = { column, direction: SORT_DEFAULT_DIRECTION[column] };
      }
      olRenderResults(olLastLeads, olLastSampleCount);
    });
    return el;
  }

  const row1 = document.createElement("tr");
  row1.append(
    sortableTh("Lead", "lead", 2),
    sortableTh("Avg. defense tricks", "avg_tricks", 2),
    sortableTh("Set %", "make_pct", 2),
    th("Frequency of Tricks Taken", 1, OL_MAX_TRICKS + 1)
  );
  thead.appendChild(row1);

  const row2 = document.createElement("tr");
  for (let i = 0; i <= OL_MAX_TRICKS; i++) {
    row2.appendChild(th(String(i)));
  }
  thead.appendChild(row2);
}

function olRenderResults(leads, sampleCount) {
  olLastLeads = leads;
  olLastSampleCount = sampleCount;
  olBuildResultsHeader();
  const body = document.getElementById("ol-results-body");
  body.innerHTML = "";
  const bestTricks = leads.length ? Math.max(...leads.map((l) => l.avg_tricks)) : 0;
  const bestSetPct = leads.length ? Math.max(...leads.map((l) => l.make_pct)) : 0;
  const EPS = 1e-9;

  olSortedLeads(leads).forEach((lead) => {
    const row = document.createElement("tr");
    const dist = lead.trick_distribution || {};

    const leadCell = document.createElement("td");
    const leadCardsWrap = document.createElement("div");
    leadCardsWrap.className = "ol-lead-cards";
    (lead.equivalent_cards && lead.equivalent_cards.length ? lead.equivalent_cards : [lead.card]).forEach(
      (cardStr) => leadCardsWrap.appendChild(renderCardElement(cardStr))
    );
    leadCell.appendChild(leadCardsWrap);
    row.appendChild(leadCell);

    // Only the number itself is highlighted (not the whole row, which read
    // as if every column in that row were "the best") -- green for the
    // single best avg. tricks, red for every other row, plus the same
    // yellow best-cell box Set % uses, per feedback.
    const tricksCell = document.createElement("td");
    tricksCell.className = "ol-set-cell"; // shares the tooltip-anchor/hover-reveal styling
    tricksCell.textContent = lead.avg_tricks.toFixed(2);
    tricksCell.style.fontWeight = "700";
    const isBestTricks = lead.avg_tricks >= bestTricks - EPS;
    tricksCell.style.color = isBestTricks ? "var(--make-high)" : "var(--make-low)";
    if (isBestTricks) tricksCell.classList.add("ol-best-set-cell");
    const tricksTooltip = document.createElement("div");
    tricksTooltip.className = "ol-tooltip ol-tooltip-js";
    Object.keys(dist)
      .map(Number)
      .sort((a, b) => b - a)
      .forEach((tricks) => {
        const line = document.createElement("div");
        line.textContent = `${tricks} trick${tricks === 1 ? "" : "s"}: ${dist[tricks].toFixed(1)}%`;
        tricksTooltip.appendChild(line);
      });
    tricksCell.appendChild(tricksTooltip);
    olAttachTooltip(tricksCell, tricksTooltip);
    row.appendChild(tricksCell);

    const setCell = document.createElement("td");
    setCell.className = "ol-set-cell";
    setCell.textContent = `${lead.make_pct.toFixed(2)}%`;
    setCell.style.fontWeight = "700";
    if (lead.make_pct >= bestSetPct - EPS) {
      setCell.style.color = "var(--make-high)";
      setCell.classList.add("ol-best-set-cell");
    } else {
      setCell.style.color = Suggestions.colorForMakePct(lead.make_pct);
    }
    // Same instant-hover x/n mechanism as the frequency-of-tricks-taken
    // cells (sample_count-weighted merging makes this exact, not just an
    // approximation -- see merge_utils.py).
    const setCount = Math.round((lead.make_pct / 100) * sampleCount);
    const setTooltip = document.createElement("div");
    setTooltip.className = "ol-tooltip ol-tooltip-js";
    setTooltip.textContent = `${setCount}/${sampleCount}`;
    setCell.appendChild(setTooltip);
    olAttachTooltip(setCell, setTooltip);
    row.appendChild(setCell);

    for (let tricks = 0; tricks <= OL_MAX_TRICKS; tricks++) {
      const cell = document.createElement("td");
      cell.className = "ol-freq-cell";
      const rawPct = dist[tricks];
      if (rawPct) {
        cell.textContent = `${rawPct.toFixed(1)}%`;
      }
      // sample_count-weighted merging (see merge_utils.py) makes this exact
      // up to floating-point rounding, not just an approximation.
      const count = Math.round(((rawPct || 0) / 100) * sampleCount);
      const tooltip = document.createElement("div");
      tooltip.className = "ol-tooltip ol-tooltip-js";
      tooltip.textContent = `${count}/${sampleCount}`;
      cell.appendChild(tooltip);
      olAttachTooltip(cell, tooltip);
      row.appendChild(cell);
    }

    body.appendChild(row);
  });
  document.getElementById("ol-results").hidden = false;
  document.getElementById("ol-simulation-count-label").textContent =
    `Based on ${sampleCount} sample${sampleCount === 1 ? "" : "s"}`;
}

// suitStats: [{seat, suit, expected, distribution}], hcpStats: [{seat,
// expected, distribution}] -- see domain/opening_lead.py's
// SeatSuitStats/SeatHcpStats. Fills each of the three constraint boxes'
// "expected suit counts and HCP" summary, with the exact distribution
// as a hover popover per chip (same instant-hover mechanism as the
// results table's frequency cells).
function olRenderSeatStats(suitStats, hcpStats) {
  ["N", "E", "W"].forEach((seat) => {
    const container = document.getElementById(`ol${seat.toLowerCase()}-stats`);
    if (!container) return;
    container.innerHTML = "";

    function addChip(text, color, distribution, formatLine) {
      const chip = document.createElement("span");
      chip.className = "ol-stat-chip";
      if (color) chip.style.color = color;
      chip.textContent = text;
      const tooltip = document.createElement("div");
      tooltip.className = "ol-tooltip";
      Object.keys(distribution)
        .map(Number)
        .sort((a, b) => b - a)
        .forEach((value) => {
          const line = document.createElement("div");
          line.textContent = formatLine(value, distribution[value]);
          tooltip.appendChild(line);
        });
      chip.appendChild(tooltip);
      container.appendChild(chip);
    }

    SUIT_ORDER.forEach((suit) => {
      const stat = suitStats.find((s) => s.seat === seat && s.suit === suit);
      if (!stat) return;
      addChip(
        `${SUIT_SYMBOL[suit]}${stat.expected.toFixed(1)}`,
        SUIT_COLOR_VAR[suit],
        stat.distribution,
        (length, pct) => `${length} card${length === 1 ? "" : "s"}: ${pct.toFixed(1)}%`
      );
    });

    const hcpStat = hcpStats.find((h) => h.seat === seat);
    if (hcpStat) {
      addChip(
        `${hcpStat.expected.toFixed(1)} HCP`,
        null,
        hcpStat.distribution,
        (points, pct) => `${points} HCP: ${pct.toFixed(1)}%`
      );
    }
  });
}

// Diverging green<->red heatmap for holding_impacts, anchored on this app's
// own --make-high/--make-low tokens (not a fresh palette) so it reads as the
// same "good/bad %" language already used everywhere else (badges, Set %).
// Scaled per-analysis (by the largest |delta| actually seen this run, not a
// fixed constant) so whichever holdings matter most for THIS hand always
// show at full saturation, rather than everything looking pale on a hand
// where no single card swings the result by much.
function olHexToRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
}
// Read live (not cached at load time) so this correctly tracks whichever
// theme is active right now -- --bg/--make-high/--make-low all get
// redefined under dark mode (see style.css's :root[data-theme="dark"]),
// and a stale light-mode hex baked in at script load would keep blending
// this heatmap toward a pale-cream neutral even after switching to dark.
function olCssColor(varName) {
  return olHexToRgb(getComputedStyle(document.documentElement).getPropertyValue(varName).trim());
}

function olColorForDelta(delta, maxAbsDelta) {
  if (delta === null || delta === undefined || !maxAbsDelta) return null;
  const t = Math.min(1, Math.abs(delta) / maxAbsDelta);
  const neutral = olCssColor("--bg");
  const end = olCssColor(delta >= 0 ? "--make-high" : "--make-low");
  const r = Math.round(neutral.r + (end.r - neutral.r) * t);
  const g = Math.round(neutral.g + (end.g - neutral.g) * t);
  const b = Math.round(neutral.b + (end.b - neutral.b) * t);
  return `rgb(${r}, ${g}, ${b})`;
}

const OL_IMPACT_SEATS = ["N", "E", "W"];
// Per feedback: label each seat by its role relative to the opening leader
// (South), not just its geographic name -- North is South's partner, East
// is the declarer (this tool only covers South-on-lead / East-declares),
// West is dummy.
const OL_IMPACT_SEAT_NAME = { N: "North (partner)", E: "East (declarer)", W: "West (dummy)" };

// Generic renderer shared by the IMPs (set%-best lead) and MPs
// (avg_tricks-best lead) holding-sensitivity tables -- same data
// (holdingImpacts: [{seat, card, holding_pct, conditional_set_pct,
// conditional_avg_tricks}], one entry per (seat, card) pair, one row per
// literal card, deliberately NOT grouped by DD-equivalence the way South's
// own candidate leads are -- per feedback, partner holding the king vs. the
// queen of a suit are genuinely different information here), just a
// different metric and baseline per table. `getValue(hi)` pulls the raw
// conditional metric (a %, or an avg-tricks count) out of one holdingImpact
// entry; `metricPhrase(value, blind, sign, delta)` builds that table's
// specific tooltip sentence.
function olRenderHoldingSensitivityTable(opts) {
  const { sectionId, headId, bodyId, labelId, holdingImpacts, optimalCard, blindValue, getValue, metricPhrase } = opts;
  const section = document.getElementById(sectionId);
  const label = document.getElementById(labelId);
  if (!holdingImpacts || !holdingImpacts.length || !optimalCard || blindValue === null) {
    section.hidden = true;
    return;
  }
  label.textContent = olCardWithSymbol(optimalCard);

  // Group the flat (seat, card) list into one row per card.
  const byCard = new Map();
  holdingImpacts.forEach((hi) => {
    if (!byCard.has(hi.card)) {
      byCard.set(hi.card, { card: hi.card, bySeat: {} });
    }
    byCard.get(hi.card).bySeat[hi.seat] = hi;
  });

  const rows = [...byCard.values()].sort((a, b) => olCompareCards(a.card, b.card));

  let maxAbsDelta = 0;
  rows.forEach((row) => {
    OL_IMPACT_SEATS.forEach((seat) => {
      const hi = row.bySeat[seat];
      const value = hi ? getValue(hi) : null;
      if (value === null || value === undefined) return;
      maxAbsDelta = Math.max(maxAbsDelta, Math.abs(value - blindValue));
    });
  });

  const thead = document.getElementById(headId);
  thead.innerHTML = "";
  const headRow = document.createElement("tr");
  const cardTh = document.createElement("th");
  cardTh.textContent = "Unknown card";
  headRow.appendChild(cardTh);
  OL_IMPACT_SEATS.forEach((seat) => {
    const th = document.createElement("th");
    th.textContent = OL_IMPACT_SEAT_NAME[seat];
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);

  const tbody = document.getElementById(bodyId);
  tbody.innerHTML = "";
  rows.forEach((row) => {
    const tr = document.createElement("tr");
    const cardCell = document.createElement("td");
    const cardsWrap = document.createElement("div");
    cardsWrap.className = "ol-lead-cards";
    cardsWrap.appendChild(renderCardElement(row.card));
    cardCell.appendChild(cardsWrap);
    tr.appendChild(cardCell);

    OL_IMPACT_SEATS.forEach((seat) => {
      const cell = document.createElement("td");
      cell.className = "ol-set-cell";
      const hi = row.bySeat[seat];
      if (!hi) {
        tr.appendChild(cell);
        return;
      }
      cell.textContent = `${hi.holding_pct.toFixed(1)}%`;
      const value = getValue(hi);
      const delta = value !== null && value !== undefined ? value - blindValue : null;
      const color = olColorForDelta(delta, maxAbsDelta);
      if (color) cell.style.background = color;

      const tooltip = document.createElement("div");
      tooltip.className = "ol-tooltip ol-tooltip-js";
      const holdingSentence = `${OL_IMPACT_SEAT_NAME[seat]} holds this card ${hi.holding_pct.toFixed(1)}% of the time.`;
      if (delta !== null) {
        const sign = delta >= 0 ? "+" : "";
        tooltip.textContent = `${holdingSentence} ${metricPhrase(value, blindValue, sign, delta)}`;
      } else {
        tooltip.textContent = `${holdingSentence} No sampled deals had this holding -- not enough data to show an effect.`;
      }
      cell.appendChild(tooltip);
      olAttachTooltip(cell, tooltip);
      tr.appendChild(cell);
    });

    tbody.appendChild(tr);
  });

  section.hidden = false;
}

function olRunPoll(analysisId, jobId) {
  currentAnalysisId = analysisId;
  currentJobId = jobId;
  const analyzeButton = document.getElementById("ol-analyze-button");
  const simulateMoreButton = document.getElementById("ol-simulate-more-button");
  analyzeButton.disabled = true;
  simulateMoreButton.disabled = true;

  Api.pollOpeningLead(
    analysisId,
    jobId,
    olShowProgress,
    (leads, warning, sampleCount, suitStats, hcpStats, holdingImpacts, optimalSetCard, optimalTricksCard) => {
      olHideProgress();
      olShowWarning(warning);
      olRenderResults(leads, sampleCount);
      olRenderSeatStats(suitStats, hcpStats);

      const optimalSetLead = leads.find((l) => l.card === optimalSetCard);
      olRenderHoldingSensitivityTable({
        sectionId: "ol-holding-impacts-set-section",
        headId: "ol-holding-impacts-set-head",
        bodyId: "ol-holding-impacts-set-body",
        labelId: "ol-optimal-set-card-label",
        holdingImpacts,
        optimalCard: optimalSetCard,
        blindValue: optimalSetLead ? optimalSetLead.make_pct : null,
        getValue: (hi) => hi.conditional_set_pct,
        metricPhrase: (value, blind, sign, delta) =>
          `Chance to set on the ${olCardWithSymbol(optimalSetCard)} lead: ${value.toFixed(1)}% ` +
          `(blind: ${blind.toFixed(1)}%, ${sign}${delta.toFixed(1)})`,
      });

      const optimalTricksLead = leads.find((l) => l.card === optimalTricksCard);
      olRenderHoldingSensitivityTable({
        sectionId: "ol-holding-impacts-tricks-section",
        headId: "ol-holding-impacts-tricks-head",
        bodyId: "ol-holding-impacts-tricks-body",
        labelId: "ol-optimal-tricks-card-label",
        holdingImpacts,
        optimalCard: optimalTricksCard,
        blindValue: optimalTricksLead ? optimalTricksLead.avg_tricks : null,
        getValue: (hi) => hi.conditional_avg_tricks,
        metricPhrase: (value, blind, sign, delta) =>
          `Avg. defensive tricks on the ${olCardWithSymbol(optimalTricksCard)} lead: ${value.toFixed(2)} ` +
          `(blind: ${blind.toFixed(2)}, ${sign}${delta.toFixed(2)})`,
      });

      analyzeButton.disabled = false;
      simulateMoreButton.disabled = false;
    },
    (err) => {
      olHideProgress();
      document.getElementById("ol-setup-error").textContent = err.message;
      analyzeButton.disabled = false;
      simulateMoreButton.disabled = false;
    },
    () => currentJobId === jobId
  );
}

document.getElementById("ol-simulate-more-button").addEventListener("click", () => {
  if (!currentAnalysisId) return;
  const setupError = document.getElementById("ol-setup-error");
  setupError.textContent = "";
  Api.simulateMoreOpeningLead(currentAnalysisId)
    .then((resp) => olRunPoll(currentAnalysisId, resp.job_id))
    .catch((err) => {
      const detail = err.body && err.body.detail;
      setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
    });
});

document.getElementById("opening-lead-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("ol-setup-error");
  const southError = document.getElementById("ol-south-hand-error");
  setupError.textContent = "";
  southError.textContent = "";

  const southStr = normalizeHandString(document.getElementById("ol-south-hand").value);
  const southResult = parseHandShorthand(southStr, true);
  if (southResult.error) {
    southError.textContent = southResult.error;
    return;
  }

  const nKnownError = document.getElementById("oln-known-cards-error");
  const eKnownError = document.getElementById("ole-known-cards-error");
  const wKnownError = document.getElementById("olw-known-cards-error");
  nKnownError.textContent = "";
  eKnownError.textContent = "";
  wKnownError.textContent = "";
  const nKnownResult = parseHandShorthand(document.getElementById("oln-known-cards").value, false);
  const eKnownResult = parseHandShorthand(document.getElementById("ole-known-cards").value, false);
  const wKnownResult = parseHandShorthand(document.getElementById("olw-known-cards").value, false);

  let hasError = false;
  if (nKnownResult.error) {
    nKnownError.textContent = nKnownResult.error;
    hasError = true;
  }
  if (eKnownResult.error) {
    eKnownError.textContent = eKnownResult.error;
    hasError = true;
  }
  if (wKnownResult.error) {
    wKnownError.textContent = wKnownResult.error;
    hasError = true;
  }
  if (!hasError) {
    const allKnown = [...nKnownResult.cards, ...eKnownResult.cards, ...wKnownResult.cards];
    const clashesWithSouth = allKnown.filter((c) => southResult.cards.has(c));
    if (clashesWithSouth.length) {
      setupError.textContent = `${clashesWithSouth.join(", ")} already in South's hand`;
      hasError = true;
    }
  }
  if (!hasError) {
    const seatSets = [
      ["North", nKnownResult.cards],
      ["East", eKnownResult.cards],
      ["West", wKnownResult.cards],
    ];
    outer: for (let i = 0; i < seatSets.length && !hasError; i++) {
      for (let j = i + 1; j < seatSets.length; j++) {
        const clash = [...seatSets[i][1]].filter((c) => seatSets[j][1].has(c));
        if (clash.length) {
          setupError.textContent = `${seatSets[i][0]} and ${seatSets[j][0]} can't both hold ${clash.join(", ")}`;
          hasError = true;
          break outer;
        }
      }
    }
  }
  if (hasError) return;

  const payload = {
    south_hand: southStr,
    level: intOrDefault(document.getElementById("ol-contract-level").value, 3),
    strain: document.getElementById("ol-contract-strain").value,
    declarer: "E", // this tool only covers South-on-lead (East as declarer)
    north_constraints: readConstraintFields("oln"),
    east_constraints: readConstraintFields("ole"),
    west_constraints: readConstraintFields("olw"),
    north_known_cards: [...nKnownResult.cards],
    east_known_cards: [...eKnownResult.cards],
    west_known_cards: [...wKnownResult.cards],
    num_samples: intOrDefault(document.getElementById("ol-num-samples").value, 1000),
    global_constraints: document.getElementById("ol-global-constraints").value,
  };

  document.getElementById("ol-results").hidden = true;
  olShowWarning(null);
  olRenderSeatStats([], []); // clear stale stats from a previous hand
  currentJobId = null; // invalidate any in-flight poll from a previous run

  const analyzeButton = document.getElementById("ol-analyze-button");
  analyzeButton.disabled = true;
  Api.analyzeOpeningLead(payload)
    .then((resp) => olRunPoll(resp.analysis_id, resp.job_id))
    .catch((err) => {
      const detail = err.body && err.body.detail;
      setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
      analyzeButton.disabled = false;
    });
});

// Fills the form with a premade hand/contract/constraint scenario -- just
// populates the fields, doesn't submit.
document.getElementById("ol-try-example-button").addEventListener("click", () => {
  document.getElementById("ol-south-hand").value = "9654.865.6.AQT84";
  document.getElementById("ol-south-hand-error").textContent = "";
  document.getElementById("ol-setup-error").textContent = "";
  olContractLevelSelect.setValue("3", true);
  olContractStrainSelect.setValue("NT", true);
  clearConstraintFields("oln");
  clearConstraintFields("ole");
  clearConstraintFields("olw");
  document.getElementById("olw-freetext").value =
    "(bal(10,15) or semibal(10,15)) and not(shape(any 6xxx) and hcp>=12) and ((hearts<4 and spades<4) or shape(any 4333))";
  document.getElementById("ole-freetext").value = "bal(15,17)";
  document.getElementById("ol-global-constraints").value = "";
  document.getElementById("ol-global-constraints-msg").textContent = "";
});
