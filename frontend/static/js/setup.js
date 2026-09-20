// Builds the East/West constraint fieldsets, validates hand input
// client-side, and submits the setup form.
// (Shared helpers -- normalizeHandString/parseHandShorthand/intOrDefault/
// buildConstraintFields/readConstraintFields -- are defined in api.js so
// table.js's mid-hand "Edit info" panel can reuse them identically.)

// A native <select>'s hover/selected-option colors are drawn by the OS on
// Windows Chrome/Edge and can't be styled from page CSS at all -- hovering
// always forced the text to black and the selected row got a plain white
// highlight, no matter what CSS was tried. This custom listbox (plain
// button + <li>s, see .custom-select in style.css) is fully CSS-controlled
// and click-driven instead, used for strain, level, and opening lead
// alike. Each one mirrors its value into its real, hidden <select> and
// fires a "change" event on it, so every other bit of code that reads/sets
// that element's .value (payload building, snapshotSetupFields, etc.)
// keeps working unchanged.
//
// IMPORTANT: the markup for each of these (see index.html) must NOT be
// wrapped in a real <label> element. A <label> forwards a click on any
// non-form-control descendant to its first labelable child -- here, the
// trigger <button> -- so clicking an <li> to select an option ALSO fires
// a synthetic click on the trigger right after, which re-toggles it back
// open (confirmed with real browser automation: the li's handler sets
// list.hidden = true, then the label's implicit forwarding immediately
// flips it back to false). index.html uses a plain <div class="field">
// + <span class="field-label"> instead, which has no such behavior.
function initCustomSelect(containerId, triggerId, listId, nativeSelectId) {
  const trigger = document.getElementById(triggerId);
  const list = document.getElementById(listId);
  const nativeSelect = document.getElementById(nativeSelectId);
  const options = Array.from(list.querySelectorAll("li"));

  function setValue(value, fireChange) {
    const option = options.find((li) => li.dataset.value === value) || options[0];
    nativeSelect.value = option.dataset.value;
    trigger.textContent = option.textContent;
    trigger.style.color = option.style.color || "";
    options.forEach((li) => li.setAttribute("aria-selected", li === option ? "true" : "false"));
    if (fireChange) nativeSelect.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function close() {
    list.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  }

  trigger.addEventListener("click", () => {
    const isOpen = !list.hidden;
    if (isOpen) {
      close();
    } else {
      list.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
    }
  });

  options.forEach((li) => {
    li.addEventListener("click", () => {
      setValue(li.dataset.value, true);
      close();
      trigger.focus();
    });
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(`#${containerId}`)) close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });

  setValue(nativeSelect.value, false);
}

initCustomSelect("contract-strain-select", "contract-strain-trigger", "contract-strain-list", "contract-strain");
initCustomSelect("contract-level-select", "contract-level-trigger", "contract-level-list", "contract-level");
initCustomSelect("on-lead-select", "on-lead-trigger", "on-lead-list", "on-lead");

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
    const otherKnownCards =
      parseHandShorthand(document.getElementById(`${otherPrefix}-known-cards`).value, false).cards || new Set();
    Api.generateExamples(
      seat, constraints, strain,
      [...knownResult.cards], [...northCards], [...southCards], [...otherKnownCards]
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

// Captures every setup-form field's raw current value (not the parsed
// payload shape -- this is purely for equality comparison, so raw strings/
// booleans are simpler and avoid choking on a field mid-edit that wouldn't
// parse yet). Used by the Back button (table.js) to remember "what the form
// looked like when I left" and by the submit handler below to detect
// whether anything has actually changed since then.
function snapshotSetupFields() {
  const snapshot = {
    north_hand: document.getElementById("north-hand").value,
    south_hand: document.getElementById("south-hand").value,
    level: document.getElementById("contract-level").value,
    strain: document.getElementById("contract-strain").value,
    on_lead: document.getElementById("on-lead").value,
    num_samples: document.getElementById("num-samples").value,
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
    snapshot[`${idPrefix}-balanced`] = document.getElementById(`${idPrefix}-balanced`).checked;
    snapshot[`${idPrefix}-unbalanced`] = document.getElementById(`${idPrefix}-unbalanced`).checked;
    snapshot[`${idPrefix}-freetext`] = document.getElementById(`${idPrefix}-freetext`).value;
  });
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
      .then((state) => TableView.start(resumeGameId, state))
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

  const payload = {
    north_hand: northStr,
    south_hand: southStr,
    level: intOrDefault(document.getElementById("contract-level").value, 4),
    strain: document.getElementById("contract-strain").value,
    on_lead: document.getElementById("on-lead").value,
    num_samples: intOrDefault(document.getElementById("num-samples").value, 1000),
    east_constraints: readConstraintFields("e"),
    west_constraints: readConstraintFields("w"),
    known_east_cards: [...eastKnownResult.cards],
    known_west_cards: [...westKnownResult.cards],
  };

  const startButton = document.getElementById("start-button");
  startButton.disabled = true;
  Api.setupGame(payload)
    .then((state) => TableView.start(state.game_id, state))
    .catch((err) => {
      const detail = err.body && err.body.detail;
      setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail);
    })
    .finally(() => {
      startButton.disabled = false;
    });
});
