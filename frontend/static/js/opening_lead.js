// Wires up the "Opening Lead" tab: builds the North/East/West constraint
// fieldsets, validates South's hand, submits the analysis, polls it to
// completion, and renders the 13-row results table. Shares
// normalizeHandString/parseHandShorthand/intOrDefault/buildConstraintFields/
// readConstraintFields/renderCardElement (api.js) and initCustomSelect
// (also api.js) with the declaring-mode setup form.

initCustomSelect(
  document.getElementById("ol-contract-strain-select"),
  document.getElementById("ol-contract-strain-trigger"),
  document.getElementById("ol-contract-strain-list"),
  document.getElementById("ol-contract-strain")
);
initCustomSelect(
  document.getElementById("ol-contract-level-select"),
  document.getElementById("ol-contract-level-trigger"),
  document.getElementById("ol-contract-level-list"),
  document.getElementById("ol-contract-level")
);
initCustomSelect(
  document.getElementById("ol-declarer-select"),
  document.getElementById("ol-declarer-trigger"),
  document.getElementById("ol-declarer-list"),
  document.getElementById("ol-declarer")
);

// North/East/West each get their own idPrefix ("oln"/"ole"/"olw") so their
// field ids never collide with the declaring tab's East/West boxes ("e"/
// "w"), which sit hidden in the same DOM. No "known cards" field here --
// unlike declaring mode, nothing is known yet at this point (no lead has
// been made, no dummy shown), so there's nothing to pin.
document.querySelectorAll(".ol-seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "N", "E", or "W"
  const idPrefix = "ol" + seat.toLowerCase();
  buildConstraintFields(fieldset, idPrefix, seat);
});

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

// Renders one lead's frequency distribution as a hover popover attached to
// its card element -- exact same CSS-only :hover-reveal mechanism as
// Suggestions.applyBadges' per-card popover (.card .card-trick-popover in
// style.css), just built directly here since this table has its own
// avg-tricks/set% columns already and doesn't need the corner badges too.
function olBuildLeadCell(lead) {
  const cardEl = renderCardElement(lead.card);
  const popover = document.createElement("div");
  popover.className = "card-trick-popover";
  Object.keys(lead.trick_distribution || {})
    .map(Number)
    .sort((a, b) => b - a)
    .forEach((tricks) => {
      const pct = lead.trick_distribution[tricks];
      const line = document.createElement("div");
      line.textContent = `${tricks} trick${tricks === 1 ? "" : "s"}: ${pct.toFixed(1)}%`;
      popover.appendChild(line);
    });
  cardEl.appendChild(popover);
  return cardEl;
}

function olRenderResults(leads, sampleCount) {
  const body = document.getElementById("ol-results-body");
  body.innerHTML = "";
  const bestTricks = leads.length ? Math.max(...leads.map((l) => l.avg_tricks)) : 0;
  const EPS = 1e-9;
  leads.forEach((lead) => {
    const row = document.createElement("tr");
    if (lead.avg_tricks >= bestTricks - EPS) row.classList.add("ol-best-row");

    const leadCell = document.createElement("td");
    leadCell.appendChild(olBuildLeadCell(lead));
    row.appendChild(leadCell);

    const tricksCell = document.createElement("td");
    tricksCell.textContent = lead.avg_tricks.toFixed(2);
    row.appendChild(tricksCell);

    const setCell = document.createElement("td");
    setCell.textContent = `${lead.make_pct.toFixed(1)}%`;
    setCell.style.color = Suggestions.colorForMakePct(lead.make_pct);
    setCell.style.fontWeight = "700";
    row.appendChild(setCell);

    body.appendChild(row);
  });
  document.getElementById("ol-results").hidden = false;
  document.getElementById("ol-simulation-count-label").textContent =
    `Based on ${sampleCount} sample${sampleCount === 1 ? "" : "s"}`;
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
    (leads, warning, sampleCount) => {
      olHideProgress();
      olShowWarning(warning);
      olRenderResults(leads, sampleCount);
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

  const payload = {
    south_hand: southStr,
    level: intOrDefault(document.getElementById("ol-contract-level").value, 3),
    strain: document.getElementById("ol-contract-strain").value,
    declarer: document.getElementById("ol-declarer").value,
    north_constraints: readConstraintFields("oln"),
    east_constraints: readConstraintFields("ole"),
    west_constraints: readConstraintFields("olw"),
    num_samples: intOrDefault(document.getElementById("ol-num-samples").value, 1000),
  };

  document.getElementById("ol-results").hidden = true;
  olShowWarning(null);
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
