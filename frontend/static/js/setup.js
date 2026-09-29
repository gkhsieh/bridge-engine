// Builds the East/West constraint fieldsets, validates hand input
// client-side, and submits the setup form.
// (Shared helpers -- normalizeHandString/parseHandShorthand/intOrDefault/
// buildConstraintFields/readConstraintFields -- are defined in api.js so
// table.js's mid-hand "Edit info" panel can reuse them identically.)

// initCustomSelect/buildCustomSelect now live in api.js (shared with
// addHcpInSuitRow's dynamically-built suit dropdown) -- see the comment
// there for why this exists and the <label>-wrapping pitfall to avoid.
const contractStrainSelect = initCustomSelect(
  document.getElementById("contract-strain-select"),
  document.getElementById("contract-strain-trigger"),
  document.getElementById("contract-strain-list"),
  document.getElementById("contract-strain")
);
const contractLevelSelect = initCustomSelect(
  document.getElementById("contract-level-select"),
  document.getElementById("contract-level-trigger"),
  document.getElementById("contract-level-list"),
  document.getElementById("contract-level")
);
const onLeadSelect = initCustomSelect(
  document.getElementById("on-lead-select"),
  document.getElementById("on-lead-trigger"),
  document.getElementById("on-lead-list"),
  document.getElementById("on-lead")
);

addClearHandsButton([
  { input: document.getElementById("north-hand"), errorId: "north-hand-error" },
  { input: document.getElementById("south-hand"), errorId: "south-hand-error" },
]);

// Set by "Try example" (below), consumed (and cleared) by the next submit:
// { tabName, leadSeat, leadCard } -- names the resulting tab after the
// scenario instead of the default "Tab 1", and/or auto-plays a predealt
// opening lead the same way Defense mode's own example does.
let pendingExample = null;

document.querySelectorAll(".seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "E" or "W"
  const idPrefix = seat.toLowerCase();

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
    const strain = document.getElementById("contract-strain").value;
    // Non-strict: North/South may still be mid-edit or empty at this point,
    // in which case there's simply nothing to exclude yet.
    const northCards = parseHandShorthand(document.getElementById("north-hand").value, false).cards || new Set();
    const southCards = parseHandShorthand(document.getElementById("south-hand").value, false).cards || new Set();
    const otherPrefix = idPrefix === "w" ? "e" : "w";
    const otherSeatChar = idPrefix === "w" ? "E" : "W";
    const otherKnownCards =
      parseHandShorthand(document.getElementById(`${otherPrefix}-known-cards`).value, false).cards || new Set();
    Api.generateExamples(
      seat, constraints, strain,
      [...knownResult.cards],
      { N: [...northCards], S: [...southCards], [otherSeatChar]: [...otherKnownCards] }
    )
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

buildGlobalConstraintsBox(document.getElementById("global-constraints-container"), "global-constraints");

// Captures every setup-form field's raw current value (not the parsed
// payload shape -- this is purely for equality comparison, so raw strings/
// booleans are simpler and avoid choking on a field mid-edit that wouldn't
// parse yet). Used by the Back button (table.js) to remember "what the form
// looked like when I left" and by the submit handler below to detect
// whether anything has actually changed since then. Deliberately excludes
// num-samples: it's a sampling-budget preference, not part of the hand
// itself (it doesn't even change anything for a RESUMED game -- num_samples
// is baked into the Game object at creation, with no way to update it after
// the fact -- see Game.num_samples), so editing it alone shouldn't trigger
// "this will delete all tabs" and a fresh Tab 1 the way an actual hand-
// defining change (hands, contract, constraints) should.
function snapshotSetupFields() {
  const snapshot = {
    north_hand: document.getElementById("north-hand").value,
    south_hand: document.getElementById("south-hand").value,
    level: document.getElementById("contract-level").value,
    strain: document.getElementById("contract-strain").value,
    on_lead: document.getElementById("on-lead").value,
  };
  ["e", "w"].forEach((idPrefix) => {
    snapshot[`${idPrefix}-known-cards`] = document.getElementById(`${idPrefix}-known-cards`).value;
    SUIT_ORDER.forEach((s) => {
      snapshot[`${idPrefix}-suit-${s}-min`] = document.getElementById(`${idPrefix}-suit-${s}-min`).value;
      snapshot[`${idPrefix}-suit-${s}-max`] = document.getElementById(`${idPrefix}-suit-${s}-max`).value;
    });
    snapshot[`${idPrefix}-hcp-min`] = document.getElementById(`${idPrefix}-hcp-min`).value;
    snapshot[`${idPrefix}-hcp-max`] = document.getElementById(`${idPrefix}-hcp-max`).value;
    snapshot[`${idPrefix}-hcp-in-suit`] = Array.from(
      document.querySelectorAll(`#${idPrefix}-hcp-in-suit-rows .hcp-in-suit-row`)
    ).map((row) => {
      const select = row.querySelector("select");
      const inputs = row.querySelectorAll("input");
      return [select.value, inputs[0].value, inputs[1].value];
    });
    snapshot[`${idPrefix}-shapes`] = document.getElementById(`${idPrefix}-shapes`).value;
    snapshot[`${idPrefix}-exclude-shapes`] = document.getElementById(`${idPrefix}-exclude-shapes`).value;
    snapshot[`${idPrefix}-freetext`] = document.getElementById(`${idPrefix}-freetext`).value;
  });
  snapshot.global_constraints = document.getElementById("global-constraints").value;
  return snapshot;
}

document.getElementById("setup-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("setup-error");

  // Resume the paused game instead of starting a genuinely new one if
  // nothing on this form has actually changed since "Back" was clicked --
  // Back only leaves the play, it doesn't discard it.
  if (pausedGameId && pausedSnapshot && JSON.stringify(snapshotSetupFields()) === JSON.stringify(pausedSnapshot)) {
    const resumeGameId = pausedGameId;
    const startButton = document.getElementById("start-button");
    startButton.disabled = true;
    Api.getState(resumeGameId)
      .then((state) => TableView.resume("declaring", resumeGameId, state))
      .catch((err) => {
        const detail = err.body && err.body.detail;
        setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
      })
      .finally(() => {
        startButton.disabled = false;
      });
    return;
  }

  const northError = document.getElementById("north-hand-error");
  const southError = document.getElementById("south-hand-error");
  setupError.textContent = "";
  northError.textContent = "";
  southError.textContent = "";

  const northStr = normalizeHandString(document.getElementById("north-hand").value);
  const southStr = normalizeHandString(document.getElementById("south-hand").value);
  const northResult = parseHandShorthand(northStr, true);
  const southResult = parseHandShorthand(southStr, true);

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
      setupError.textContent = `North and South can't both hold ${overlap.join(", ")}`;
      hasError = true;
    }
  }

  const eastKnownError = document.getElementById("e-known-cards-error");
  const westKnownError = document.getElementById("w-known-cards-error");
  eastKnownError.textContent = "";
  westKnownError.textContent = "";
  const eastKnownResult = parseHandShorthand(document.getElementById("e-known-cards").value, false);
  const westKnownResult = parseHandShorthand(document.getElementById("w-known-cards").value, false);
  if (eastKnownResult.error) {
    eastKnownError.textContent = eastKnownResult.error;
    hasError = true;
  }
  if (westKnownResult.error) {
    westKnownError.textContent = westKnownResult.error;
    hasError = true;
  }
  if (!hasError) {
    const allKnown = [...eastKnownResult.cards, ...westKnownResult.cards];
    const clashesWithHand = allKnown.filter((c) => northResult.cards.has(c) || southResult.cards.has(c));
    if (clashesWithHand.length) {
      setupError.textContent = `${clashesWithHand.join(", ")} already in North/South's hand`;
      hasError = true;
    }
    const clashBetweenDefenders = [...eastKnownResult.cards].filter((c) => westKnownResult.cards.has(c));
    if (clashBetweenDefenders.length) {
      setupError.textContent = `East and West can't both hold ${clashBetweenDefenders.join(", ")}`;
      hasError = true;
    }
  }
  if (hasError) return;

  // Getting here means the form differs from whatever was paused (the
  // unchanged case already returned above) -- starting this new hand
  // discards every one of DECLARING's own open tabs (never defense's), so
  // confirm before throwing them away.
  if (TableView.getTabGameIds("declaring").length > 0 && !confirm("This will delete all tabs. Continue?")) return;

  const payload = {
    declarer: "S",
    hands: { N: northStr, S: southStr },
    level: intOrDefault(document.getElementById("contract-level").value, 4),
    strain: document.getElementById("contract-strain").value,
    on_lead: document.getElementById("on-lead").value,
    num_samples: intOrDefault(document.getElementById("num-samples").value, 1000),
    constraints: { E: readConstraintFields("e"), W: readConstraintFields("w") },
    known_cards: { E: [...eastKnownResult.cards], W: [...westKnownResult.cards] },
    global_constraints: document.getElementById("global-constraints").value,
  };

  const example = pendingExample;
  pendingExample = null;

  const startButton = document.getElementById("start-button");
  startButton.disabled = true;
  Api.setupGame(payload)
    .then((state) => (example && example.leadCard ? Api.playCard(state.game_id, example.leadSeat, example.leadCard) : state))
    .then((state) => TableView.startFresh("declaring", state.game_id, state, example && example.tabName))
    .catch((err) => {
      const detail = err.body && err.body.detail;
      setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail);
    })
    .finally(() => {
      startButton.disabled = false;
    });
});

// Fills the form with a premade hand/contract/constraint scenario -- just
// populates the fields, doesn't submit, so the user can look it over (or
// tweak it) before clicking "Start hand" themselves.
document.getElementById("try-example-button").addEventListener("click", () => {
  document.getElementById("north-hand").value = "432.432.Q432.KQJ";
  document.getElementById("south-hand").value = "AQJ.QJ9876.5.A32";
  document.getElementById("north-hand-error").textContent = "";
  document.getElementById("south-hand-error").textContent = "";
  document.getElementById("setup-error").textContent = "";
  contractLevelSelect.setValue("4", true);
  contractStrainSelect.setValue("H", true);
  onLeadSelect.setValue("W", true);
  clearConstraintFields("e");
  clearConstraintFields("w");
  document.getElementById("w-freetext").value =
    "not(spades>=5 and hcp>=8 or weak2(spades) or takeout(hearts) or balanced(15,18) and stopper(hearts))";
  document.getElementById("w-known-cards").value = "..JT.";
  document.getElementById("e-known-cards").value = "..AK.";
  document.getElementById("global-constraints").value = "";
  document.getElementById("global-constraints-msg").textContent = "";
  pendingExample = { tabName: "Bridge Master 3-A5", leadSeat: "W", leadCard: "DJ" };
  // Highlight by make chance for this scenario specifically -- the whole
  // point of a "find the line" example -- without overwriting whatever
  // criterion the user has actually chosen as their own preference.
  setHighlightCriterionTemporarily("make");
});
