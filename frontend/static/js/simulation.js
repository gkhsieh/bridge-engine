// Simulation mode: set constraints on all four hands, generate a batch of
// deals once, then compare up to 6 contracts against that SAME batch. Two
// separable steps -- Generate (a background job, like opening_lead.js's
// analysis) and Analyze contracts (a plain synchronous request, since it
// never re-samples or re-solves anything -- see domain/simulation.py) --
// so changing/re-analyzing contract rows never discards the generated
// deals or shows a new progress bar.
//
// Structured like suit_combo_tab.js for state (a module-level plain
// object, no TableView involvement) but like opening_lead.js for behavior
// (Api.* calls, job/poll). Reuses buildConstraintFields/readConstraintFields
// /the known-cards-row pattern (api.js) verbatim for all 4 seats, unlike
// every other mode which fixes one seat.

const SIM_SEATS = ["N", "E", "S", "W"];
const SIM_MAX_CONTRACT_ROWS = 6;

let simAnalysisId = null;
let simActiveJobId = null;

// --- Generate pane: build the 4 seat fieldsets ---

document.querySelectorAll(".sim-seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "N", "E", "S", or "W"
  const idPrefix = "sim" + seat.toLowerCase();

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

  // "Generate examples" -- same feature/wiring as Opening Lead's own
  // per-seat button (opening_lead.js), generalized from "exclude the other
  // 2 unknown seats' known cards" to "exclude all 3 OTHER seats'", since
  // every seat is symmetric here (no fixed South/declarer). No fixed
  // contract strain exists in this mode, so the `keycards` macro (the only
  // thing a strain context affects) just falls back to its own no-trump
  // default.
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
    const fixed = {};
    SIM_SEATS.filter((s) => s !== seat).forEach((otherSeat) => {
      const otherPrefix = "sim" + otherSeat.toLowerCase();
      const otherKnown =
        parseHandShorthand(document.getElementById(`${otherPrefix}-known-cards`).value, false).cards || new Set();
      fixed[otherSeat] = [...otherKnown];
    });
    Api.generateExamples(seat, constraints, null, [...knownResult.cards], fixed)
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

  const eventsRow = document.createElement("div");
  eventsRow.className = "sim-events-row";
  const eventsLabel = document.createElement("label");
  eventsLabel.textContent = "Events";
  eventsRow.appendChild(eventsLabel);
  const eventsArea = document.createElement("textarea");
  eventsArea.id = `${idPrefix}-events`;
  eventsArea.spellcheck = false;
  eventsArea.placeholder = "one expression per line, e.g.\nspades\nspades>=5";
  const eventsValidateButton = document.createElement("button");
  eventsValidateButton.type = "button";
  eventsValidateButton.className = "validate-button";
  eventsValidateButton.textContent = "Validate";
  const eventsMsg = document.createElement("div");
  eventsMsg.className = "field-error";
  eventsMsg.id = `${idPrefix}-events-msg`;
  // Validates every non-blank line independently (an event is never
  // AND-combined the way the free-text constraints box is) and reports the
  // first failure by line number, or a single "✓ valid" once all pass.
  eventsValidateButton.addEventListener("click", () => {
    const lines = eventsArea.value.split("\n").map((l) => l.trim()).filter((l) => l);
    if (!lines.length) {
      eventsMsg.textContent = "";
      return;
    }
    eventsMsg.style.color = "";
    eventsMsg.textContent = "Validating...";
    Promise.all(lines.map((line) => Api.validateConstraint(seat, line)))
      .then((results) => {
        const firstInvalid = results.findIndex((r) => !r.valid);
        if (firstInvalid === -1) {
          eventsMsg.style.color = "var(--make-high)";
          eventsMsg.textContent = "✓ valid";
        } else {
          eventsMsg.style.color = "var(--red-suit)";
          eventsMsg.textContent = `line ${firstInvalid + 1}: ${results[firstInvalid].error}`;
        }
      })
      .catch((err) => {
        eventsMsg.style.color = "var(--red-suit)";
        eventsMsg.textContent = `couldn't validate: ${err.message}`;
      });
  });
  eventsArea.addEventListener("input", () => {
    eventsMsg.textContent = "";
  });
  eventsRow.append(eventsArea, eventsValidateButton, eventsMsg);
  fieldset.appendChild(eventsRow);

  // Filled in after Generate completes with this seat's OWN event results
  // only (see simRenderEventResults) -- each seat's stats sit right under
  // its own box, rather than one combined list further down the page.
  const eventResults = document.createElement("ul");
  eventResults.className = "sim-seat-event-results";
  eventResults.id = `${idPrefix}-event-results`;
  fieldset.appendChild(eventResults);

  // buildConstraintFields already wired its own "Clear" button (appended as
  // the fieldset's last child at that point, before Generate examples/
  // Events were added above) to clearConstraintFields(idPrefix) -- that
  // function knows nothing about Events (a Simulation-only field), so a
  // second listener on the SAME button clears it too.
  const clearButton = fieldset.querySelector(".clear-button");
  if (clearButton) {
    clearButton.addEventListener("click", () => {
      eventsArea.value = "";
      eventsMsg.textContent = "";
    });
  }
});

buildGlobalConstraintsBox(document.getElementById("sim-global-constraints-container"), "sim-global-constraints", {
  includeEvents: true,
});

// --- Analyze pane: build the vulnerability dropdown and the 6 contract rows ---

// Always opens downward (forceDown) -- per feedback, flipping upward read
// as inconsistent/confusing here; .simulation-content has enough bottom
// padding that the list never needs to clip or scroll regardless of where
// on the page this sits.
const simVulSelect = initCustomSelect(
  document.getElementById("sim-vul-select"),
  document.getElementById("sim-vul-trigger"),
  document.getElementById("sim-vul-list"),
  document.getElementById("sim-vul"),
  { forceDown: true }
);

// PASS (a passout -- see ContractSpec.is_passout on the backend) is its own
// sentinel level, not 1-7; selecting it disables/clears strain/doubled/
// declarer for that row (see simBuildContractRow).
const SIM_LEVEL_OPTIONS = [
  { value: "", text: "--" },
  ...["1", "2", "3", "4", "5", "6", "7"].map((v) => ({ value: v, text: v })),
  { value: "PASS", text: "PASS" },
];
const SIM_STRAIN_OPTIONS = [
  { value: "", text: "--" },
  { value: "C", text: "♣", color: "var(--suit-clubs)" },
  { value: "D", text: "♦", color: "var(--suit-diamonds)" },
  { value: "H", text: "♥", color: "var(--suit-hearts)" },
  { value: "S", text: "♠", color: "var(--suit-spades)" },
  { value: "NT", text: "NT", color: "var(--strain-nt)" },
];
const SIM_DOUBLED_OPTIONS = [
  { value: "", text: "--" },
  { value: "x", text: "X" },
  { value: "xx", text: "XX" },
];
const SIM_DECLARER_OPTIONS = [
  { value: "", text: "--" },
  { value: "N", text: "N" },
  { value: "E", text: "E" },
  { value: "S", text: "S" },
  { value: "W", text: "W" },
];

function simBuildResultCell(hoverable) {
  const td = document.createElement("td");
  td.className = hoverable ? "sim-result-cell sim-hoverable-cell" : "sim-result-cell";
  td.textContent = "";
  return td;
}

function simBuildContractRow() {
  const tr = document.createElement("tr");

  const level = buildCustomSelect(SIM_LEVEL_OPTIONS, "", { forceDown: true });
  level.root.classList.add("sim-level-select");
  const strain = buildCustomSelect(SIM_STRAIN_OPTIONS, "", { forceDown: true });
  const doubled = buildCustomSelect(SIM_DOUBLED_OPTIONS, "", { forceDown: true });
  const declarer = buildCustomSelect(SIM_DECLARER_OPTIONS, "", { forceDown: true });

  level.nativeSelect.addEventListener("change", () => {
    const isPass = level.nativeSelect.value === "PASS";
    strain.setDisabled(isPass);
    doubled.setDisabled(isPass);
    declarer.setDisabled(isPass);
    if (isPass) {
      strain.setValue("", true);
      doubled.setValue("", true);
      declarer.setValue("", true);
    }
  });

  [level, strain, doubled, declarer].forEach((widget) => {
    const td = document.createElement("td");
    td.appendChild(widget.root);
    td.appendChild(widget.nativeSelect);
    tr.appendChild(td);
  });

  const tricksCell = simBuildResultCell(true);
  const scoreCell = simBuildResultCell(true);
  const madeCell = simBuildResultCell();
  const mpCell = simBuildResultCell();
  const impCell = simBuildResultCell();
  tr.append(tricksCell, scoreCell, madeCell, mpCell, impCell);

  return { tr, level, strain, doubled, declarer, tricksCell, scoreCell, madeCell, mpCell, impCell };
}

const simContractRows = [];
const simContractRowsBody = document.getElementById("sim-contract-rows");
for (let i = 0; i < SIM_MAX_CONTRACT_ROWS; i++) {
  const row = simBuildContractRow();
  simContractRowsBody.appendChild(row.tr);
  simContractRows.push(row);
}

function simClearResultCells() {
  simContractRows.forEach((row) => {
    // innerHTML (not textContent) on the two hoverable cells -- they may
    // carry a stale tooltip <div> child from a previous analysis that
    // textContent alone wouldn't remove.
    row.tricksCell.innerHTML = "";
    row.scoreCell.innerHTML = "";
    row.madeCell.textContent = "";
    row.mpCell.textContent = "";
    row.impCell.textContent = "";
  });
}

// Builds and attaches a hover tooltip breaking down a Tricks or Score
// average into its full per-outcome distribution -- reuses opening_lead
// .js's olAttachTooltip/.ol-tooltip-js (position:fixed, JS-positioned)
// purely for visual consistency, the same way suit_combo_tab.js already
// borrows it. `kind` is "tricks" or "score": the same outcomeDistribution
// (one entry per distinct double-dummy trick count observed, each with
// its own % and the score IT specifically produces for this contract)
// drives both, since score is a deterministic function of tricks here.
function simAttachOutcomeTooltip(cell, outcomeDistribution, kind) {
  const tooltip = document.createElement("div");
  tooltip.className = "ol-tooltip ol-tooltip-js";
  outcomeDistribution.forEach((entry) => {
    const line = document.createElement("div");
    const pct = entry.pct.toFixed(1);
    if (kind === "tricks") {
      line.textContent = `${entry.tricks} trick${entry.tricks === 1 ? "" : "s"}: ${pct}%`;
    } else {
      line.textContent = `${simFormatScore(entry.score)} (${entry.tricks} trick${entry.tricks === 1 ? "" : "s"}): ${pct}%`;
    }
    tooltip.appendChild(line);
  });
  cell.appendChild(tooltip);
  olAttachTooltip(cell, tooltip);
}

// --- Progress bar / warning banner (shared between Generate and Analyze --
// they never run at once, so one progress panel does for both; Analyze's
// own first-call solving step is the one that can actually take a while,
// see domain/simulation.py's module docstring). ---

// `prefix` picks which panel: "sim" is the deal-generation bar under the
// constraints; "sim-analyze" is the solving bar at the bottom of the
// Analyze contracts pane.
function simShowProgress(completed, total, label, prefix = "sim") {
  const panel = document.getElementById(`${prefix}-progress-panel`);
  const labelEl = document.getElementById(`${prefix}-progress-label`);
  const fill = document.getElementById(`${prefix}-progress-fill`);
  panel.hidden = false;
  if (completed === null) {
    fill.style.width = "100%";
    fill.classList.add("indeterminate");
    labelEl.textContent = prefix === "sim" ? "Searching for consistent deals..." : label;
    return;
  }
  fill.classList.remove("indeterminate");
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0;
  fill.style.width = `${pct}%`;
  labelEl.textContent = `${label || "Simulating..."} ${completed}/${total}`;
}

function simHideProgress(prefix = "sim") {
  document.getElementById(`${prefix}-progress-panel`).hidden = true;
}

function simShowWarning(message) {
  const el = document.getElementById("sim-warning");
  if (!message) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = message;
}

// Renders each seat's own event results into ITS OWN box (right under that
// seat's constraint fieldset, #sim{n,e,s,w}-event-results) and the global
// events into Global Constraints' own box -- per feedback, replacing one
// combined "Event results" panel further down the page. Called with empty
// arrays first (clearing stale results from a previous Generate) then
// again once the new results are in.
// "7.0 seconds", "1 minute and 5.0 seconds", "2 minutes and 5.0 seconds".
// Rounded to a tenth BEFORE splitting off minutes so 59.96s can't come out
// as "0 minutes and 60.0 seconds".
function simFormatDuration(totalSeconds) {
  const rounded = Math.round(totalSeconds * 10) / 10;
  const minutes = Math.floor(rounded / 60);
  const secondsText = `${(rounded - minutes * 60).toFixed(1)} seconds`;
  if (minutes === 0) return secondsText;
  return `${minutes} minute${minutes === 1 ? "" : "s"} and ${secondsText}`;
}

function simRenderEventResults(events, globalEvents) {
  SIM_SEATS.forEach((seat) => {
    const idPrefix = "sim" + seat.toLowerCase();
    const container = document.getElementById(`${idPrefix}-event-results`);
    container.innerHTML = "";
    events
      .filter((e) => e.seat === seat)
      .forEach((e) => {
        const li = document.createElement("li");
        const value = e.is_boolean ? `${(e.value * 100).toFixed(1)}%` : e.value.toFixed(2);
        li.textContent = `${e.expression} = ${value}`;
        container.appendChild(li);
      });
  });

  const globalContainer = document.getElementById("sim-global-constraints-event-results");
  globalContainer.innerHTML = "";
  (globalEvents || []).forEach((e) => {
    const li = document.createElement("li");
    const value = e.is_boolean ? `${(e.value * 100).toFixed(1)}%` : e.value.toFixed(2);
    li.textContent = `${e.expression} = ${value}`;
    globalContainer.appendChild(li);
  });
}

// --- Generate form submit ---

document.getElementById("simulation-generate-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("sim-setup-error");
  setupError.textContent = "";

  const knownResults = {};
  let hasError = false;
  SIM_SEATS.forEach((seat) => {
    const idPrefix = "sim" + seat.toLowerCase();
    const errorEl = document.getElementById(`${idPrefix}-known-cards-error`);
    errorEl.textContent = "";
    const result = parseHandShorthand(document.getElementById(`${idPrefix}-known-cards`).value, false);
    if (result.error) {
      errorEl.textContent = result.error;
      hasError = true;
    }
    knownResults[seat] = result;
  });

  if (!hasError) {
    const seen = new Set();
    for (const seat of SIM_SEATS) {
      const cards = knownResults[seat].cards || new Set();
      const clash = [...cards].filter((c) => seen.has(c));
      if (clash.length) {
        setupError.textContent = `${clash.join(", ")} assigned to more than one seat`;
        hasError = true;
        break;
      }
      cards.forEach((c) => seen.add(c));
    }
  }
  if (hasError) return;

  const knownCards = {};
  const constraints = {};
  const events = {};
  SIM_SEATS.forEach((seat) => {
    const idPrefix = "sim" + seat.toLowerCase();
    knownCards[seat] = [...knownResults[seat].cards];
    constraints[seat] = readConstraintFields(idPrefix);
    const lines = document.getElementById(`${idPrefix}-events`).value.split("\n").map((l) => l.trim()).filter((l) => l);
    if (lines.length) events[seat] = lines;
  });

  const maxAttempts = intOrDefault(document.getElementById("sim-max-attempts").value, 10000000);
  const globalEventsLines = document
    .getElementById("sim-global-constraints-events")
    .value.split("\n")
    .map((l) => l.trim())
    .filter((l) => l);

  const payload = {
    known_cards: knownCards,
    constraints,
    events,
    num_samples: intOrDefault(document.getElementById("sim-num-samples").value, 500),
    max_attempts: maxAttempts,
    global_constraints: document.getElementById("sim-global-constraints").value,
    global_events: globalEventsLines,
  };

  document.getElementById("sim-generate-results").hidden = true;
  simShowWarning(null);
  simClearResultCells();
  simRenderEventResults([], []); // clear stale results from a previous Generate
  document.getElementById("sim-analyze-button").disabled = true;
  document.getElementById("sim-analyze-hint").textContent = "Generate deals first.";
  simAnalysisId = null;
  simActiveJobId = null;

  simRunGenerationJob(() => Api.simulationGenerate(payload), maxAttempts, false);
});

// Starts a Generate (isMore=false) or "Simulate more" (isMore=true) job via
// `start`, then polls it to completion. Both end the same way: the label and
// per-box event results describe ALL deals generated so far (for "more", the
// backend has already appended the new deals and recomputed everything).
function simRunGenerationJob(start, maxAttempts, isMore) {
  const setupError = document.getElementById("sim-setup-error");
  const generateButton = document.getElementById("sim-generate-button");
  const moreButton = document.getElementById("sim-more-button");
  const analyzeButton = document.getElementById("sim-analyze-button");
  generateButton.disabled = true;
  moreButton.disabled = true;

  const finish = () => {
    simHideProgress();
    generateButton.disabled = false;
    moreButton.disabled = false;
  };
  const fail = (err) => {
    finish();
    // The earlier deals are untouched after a failed "more", so Analyze stays usable.
    if (isMore) analyzeButton.disabled = false;
    const detail = err.body && err.body.detail;
    setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
  };

  start()
    .then((resp) => {
      if (!isMore) simAnalysisId = resp.analysis_id;
      const thisJobId = resp.job_id;
      simActiveJobId = thisJobId;
      Api.pollSimulationGenerate(
        simAnalysisId,
        thisJobId,
        (completed, total) => simShowProgress(completed, total, "Deals found:"),
        (sampleCount, warning, events, globalEvents, attempts, elapsedSeconds) => {
          finish();
          if (simActiveJobId !== thisJobId) return;
          simShowWarning(warning);
          const took = elapsedSeconds == null ? "" : ` (${simFormatDuration(elapsedSeconds)})`;
          document.getElementById("sim-sample-count-label").textContent =
            `${sampleCount} deals generated out of ${(attempts || maxAttempts).toLocaleString("en-US")} attempts${took}`;
          simRenderEventResults(events, globalEvents);
          document.getElementById("sim-generate-results").hidden = false;
          // Any contract stats on screen were computed from the smaller deal set.
          if (isMore) simClearResultCells();
          analyzeButton.disabled = false;
          document.getElementById("sim-analyze-hint").textContent = "";
        },
        (err) => {
          if (simActiveJobId !== thisJobId) return finish();
          fail(err);
        },
        () => simActiveJobId === thisJobId
      );
    })
    .catch(fail);
}

document.getElementById("sim-more-button").addEventListener("click", () => {
  if (!simAnalysisId) return;
  document.getElementById("sim-setup-error").textContent = "";
  simShowWarning(null);
  document.getElementById("sim-analyze-button").disabled = true;
  const maxAttempts = intOrDefault(document.getElementById("sim-max-attempts").value, 10000000);
  const numSamples = intOrDefault(document.getElementById("sim-num-samples").value, 500);
  simRunGenerationJob(
    () => Api.simulationGenerateMore(simAnalysisId, { num_samples: numSamples, max_attempts: maxAttempts }),
    maxAttempts,
    true
  );
});

// --- Analyze contracts ---

function simFormatScore(score) {
  const rounded = Math.round(score * 10) / 10;
  return rounded > 0 ? `+${rounded}` : `${rounded}`;
}

function simFormatImp(imp) {
  if (imp === null || imp === undefined) return "--";
  const rounded = Math.round(imp * 100) / 100;
  return rounded > 0 ? `+${rounded.toFixed(2)}` : rounded.toFixed(2);
}

function simFormatMp(mp) {
  if (mp === null || mp === undefined) return "--";
  return `${mp.toFixed(1)}%`;
}

let simActiveAnalyzeJobId = null;

document.getElementById("sim-analyze-button").addEventListener("click", () => {
  const errorEl = document.getElementById("sim-analyze-error");
  errorEl.textContent = "";
  if (!simAnalysisId) {
    errorEl.textContent = "Generate deals first.";
    return;
  }

  // A row counts as "filled" on its own if it's PASS (strain/doubled/
  // declarer are meaningless and disabled for it); otherwise it needs
  // level+strain+declarer all set.
  const filledRows = simContractRows.filter((row) => {
    const level = row.level.nativeSelect.value;
    if (level === "PASS") return true;
    return level && row.strain.nativeSelect.value && row.declarer.nativeSelect.value;
  });
  if (!filledRows.length) {
    errorEl.textContent = "Enter at least one contract (level, strain, and declarer).";
    return;
  }
  if (filledRows.every((row) => row.level.nativeSelect.value === "PASS")) {
    errorEl.textContent = "Enter at least one real contract (level, strain, and declarer).";
    return;
  }

  simClearResultCells();

  const contracts = filledRows.map((row) => {
    const level = row.level.nativeSelect.value;
    if (level === "PASS") return { level: 0 };
    return {
      level: parseInt(level, 10),
      strain: row.strain.nativeSelect.value,
      doubled: row.doubled.nativeSelect.value,
      declarer: row.declarer.nativeSelect.value,
    };
  });

  const analyzeButton = document.getElementById("sim-analyze-button");
  analyzeButton.disabled = true;
  const thisAnalysisId = simAnalysisId;

  Api.startAnalyzeContracts(thisAnalysisId, { contracts, vulnerability: document.getElementById("sim-vul").value })
    .then((resp) => {
      const thisJobId = resp.job_id;
      simActiveAnalyzeJobId = thisJobId;
      Api.pollAnalyzeContracts(
        thisAnalysisId,
        thisJobId,
        (completed, total) => simShowProgress(completed, total, "Solving deals...", "sim-analyze"),
        (rows) => {
          simHideProgress("sim-analyze");
          analyzeButton.disabled = false;
          if (simActiveAnalyzeJobId !== thisJobId) return;
          rows.forEach((result, i) => {
            const row = filledRows[i];
            row.tricksCell.textContent = result.avg_tricks.toFixed(2);
            row.scoreCell.textContent = simFormatScore(result.avg_score);
            row.madeCell.textContent = `${(result.make_rate * 100).toFixed(1)}%`;
            row.mpCell.textContent = simFormatMp(result.avg_mp);
            row.impCell.textContent = simFormatImp(result.avg_imp);
            const dist = result.outcome_distribution || [];
            simAttachOutcomeTooltip(row.tricksCell, dist, "tricks");
            simAttachOutcomeTooltip(row.scoreCell, dist, "score");
          });
        },
        (err) => {
          simHideProgress("sim-analyze");
          analyzeButton.disabled = false;
          if (simActiveAnalyzeJobId !== thisJobId) return;
          const detail = err.body && err.body.detail;
          errorEl.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
        },
        () => simActiveAnalyzeJobId === thisJobId
      );
    })
    .catch((err) => {
      analyzeButton.disabled = false;
      const detail = err.body && err.body.detail;
      errorEl.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
    });
});

// --- Try example ---

document.getElementById("sim-try-example-button").addEventListener("click", () => {
  document.getElementById("sim-setup-error").textContent = "";
  SIM_SEATS.forEach((seat) => {
    const idPrefix = "sim" + seat.toLowerCase();
    clearConstraintFields(idPrefix);
    document.getElementById(`${idPrefix}-known-cards`).value = "";
    document.getElementById(`${idPrefix}-known-cards-error`).textContent = "";
    document.getElementById(`${idPrefix}-events`).value = "";
  });
  // South: at most 3 spades, 3 hearts, 4 diamonds; 6+ clubs; 11-13 HCP.
  document.getElementById("sims-suit-S-max").value = "3";
  document.getElementById("sims-suit-H-max").value = "3";
  document.getElementById("sims-suit-D-max").value = "4";
  document.getElementById("sims-suit-C-min").value = "6";
  document.getElementById("sims-hcp-min").value = "11";
  document.getElementById("sims-hcp-max").value = "13";
  document.getElementById("sims-events").value = "clubs==6\nshape(any 1xxx + any 0xxx)";

  document.getElementById("simn-hcp-min").value = "15";
  document.getElementById("simn-hcp-max").value = "17";
  document.getElementById("simn-freetext").value = "balanced";
  document.getElementById("simn-events").value = "clubs==2";

  document.getElementById("sim-global-constraints").value = "hcp(north)+hcp(south)>=28 and (keycards(north,clubs)+keycards(south,clubs)==5 or keycards(north,clubs)+keycards(south,clubs)==4 and (hascard(north,qc) or hascard(south,qc)))";
  document.getElementById("sim-global-constraints-msg").textContent = "";
  document.getElementById("sim-global-constraints-events").value = "";
  document.getElementById("sim-global-constraints-events-msg").textContent = "";

  simContractRows[0].level.setValue("3", true);
  simContractRows[0].strain.setValue("NT", true);
  simContractRows[0].declarer.setValue("N", true);
  simContractRows[1].level.setValue("6", true);
  simContractRows[1].strain.setValue("C", true);
  simContractRows[1].declarer.setValue("N", true);
});
