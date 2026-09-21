// Wires up the "Defense" tab's input page. Assumes the opening lead has
// already been made (either via the Opening Lead tab, or because partner
// led in real life) -- so dummy is already tabled, and the two hands the
// user enters are South (their own) and dummy's. Declarer can be East or
// West; since South is always the player and North is always their
// partner, choosing West as declarer flips who's "dummy" (East, not West)
// and who the opening lead came from (North, not South -- South can't
// have led when West is on their right), which is why swapping declarer
// swaps labels and toggles the opening-lead field. "Start hand" is wired
// but intentionally a no-op for now -- this round is just the input page.
//
// Shares normalizeHandString/parseHandShorthand/intOrDefault/
// buildConstraintFields/readConstraintFields (api.js) and initCustomSelect
// (also api.js) with the other two tabs' setup forms.

initCustomSelect(
  document.getElementById("df-contract-strain-select"),
  document.getElementById("df-contract-strain-trigger"),
  document.getElementById("df-contract-strain-list"),
  document.getElementById("df-contract-strain")
);
initCustomSelect(
  document.getElementById("df-contract-level-select"),
  document.getElementById("df-contract-level-trigger"),
  document.getElementById("df-contract-level-list"),
  document.getElementById("df-contract-level")
);
initCustomSelect(
  document.getElementById("df-declarer-select"),
  document.getElementById("df-declarer-trigger"),
  document.getElementById("df-declarer-list"),
  document.getElementById("df-declarer")
);

// The declarer's own constraint box always validates its free text as
// seat "E" internally -- harmless, since a constraint string's syntax
// validity doesn't depend on which seat name gets substituted into it
// (see substitute_seat), so this never needs to track the current
// declarer choice. Only the box's LABEL (legend text) changes when the
// declarer swaps; the field ids underneath stay fixed the whole time.
// Dummy's real seat is likewise always internally "W" (the complement of
// declarer's fixed "E") regardless of which seat is actually shown as
// dummy right now -- only used below for "Generate examples"' fixed_cards.
document.querySelectorAll(".df-seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "E" (declarer) or "N" (partner)
  const idPrefix = seat === "E" ? "dfd" : "dfn";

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
    const strain = document.getElementById("df-contract-strain").value;
    // South and dummy are both fully known (dummy's already tabled at
    // this point) -- excluded from every generated example the same way
    // declaring mode excludes its own two known real hands. The OTHER
    // unknown seat's own known-cards (if any) are excluded too.
    const southCards = parseHandShorthand(document.getElementById("df-south-hand").value, false).cards || new Set();
    const dummyCards = parseHandShorthand(document.getElementById("df-dummy-hand").value, false).cards || new Set();
    const otherSeat = seat === "E" ? "N" : "E";
    const otherPrefix = seat === "E" ? "dfn" : "dfd";
    const otherKnown =
      parseHandShorthand(document.getElementById(`${otherPrefix}-known-cards`).value, false).cards || new Set();
    const fixed = { S: [...southCards], W: [...dummyCards], [otherSeat]: [...otherKnown] };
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

// Remembers whatever was last typed in the opening-lead field so it can
// reappear if the user swaps declarer away and back, instead of being
// lost the moment the field is disabled.
let dfRememberedOpeningLead = "";

// Accepts a single card in either order ("DK" or "KD") and returns the
// canonical suit-then-rank wire format ("DK") this app uses everywhere
// else (renderCardElement, parseHandShorthand's own output, etc.), or an
// error message. Mirrors the backend's own _normalize_card_token, which
// does the same thing for hascard() card tokens in the constraint DSL.
function dfParseSingleCard(str) {
  const s = str.trim().toUpperCase();
  if (s.length !== 2) return { error: "expected a 2-character card like DK or KD" };
  const [a, b] = s;
  if (SUIT_ORDER.includes(a) && RANK_ORDER.includes(b)) return { card: a + b };
  if (SUIT_ORDER.includes(b) && RANK_ORDER.includes(a)) return { card: b + a };
  return { error: `invalid card '${str}'` };
}

// cardsToShorthand([]) renders as "...", a literal (if empty-looking)
// value rather than nothing -- same pitfall UI_REQUIREMENTS.md #11
// documents for the HCP/known-cards fields, so an empty set must clear
// the field outright instead of being run through cardsToShorthand.
function dfSetKnownCards(inputEl, cardsSet) {
  inputEl.value = cardsSet.size ? cardsToShorthand([...cardsSet]) : "";
}

// Whichever card this function itself last added to North's known cards
// (not anything the user typed there directly), so it can be cleanly
// removed/replaced on the next call without disturbing a manually-entered
// known-cards value.
let dfAutoAddedOpeningLeadCard = null;

function dfSyncOpeningLeadToNorthKnownCards() {
  const openingLeadInput = document.getElementById("df-opening-lead");
  const openingLeadError = document.getElementById("df-opening-lead-error");
  const northKnownInput = document.getElementById("dfn-known-cards");
  const current = parseHandShorthand(northKnownInput.value, false).cards || new Set();

  if (dfAutoAddedOpeningLeadCard) {
    current.delete(dfAutoAddedOpeningLeadCard);
    dfAutoAddedOpeningLeadCard = null;
  }

  openingLeadError.textContent = "";
  const raw = openingLeadInput.value.trim();
  if (raw) {
    const parsed = dfParseSingleCard(raw);
    if (parsed.error) {
      openingLeadError.textContent = parsed.error;
    } else {
      current.add(parsed.card);
      dfAutoAddedOpeningLeadCard = parsed.card;
    }
  }

  dfSetKnownCards(northKnownInput, current);
}

function dfApplyDeclarer(declarer) {
  const dummyLabel = document.getElementById("df-dummy-label");
  const declarerLegend = document.getElementById("df-declarer-constraints-legend");
  const openingLeadInput = document.getElementById("df-opening-lead");

  if (declarer === "W") {
    dummyLabel.textContent = "East (dummy)";
    declarerLegend.textContent = "West constraints (declarer)";
    openingLeadInput.disabled = false;
    if (!openingLeadInput.value) openingLeadInput.value = dfRememberedOpeningLead;
  } else {
    dummyLabel.textContent = "West (dummy)";
    declarerLegend.textContent = "East constraints (declarer)";
    dfRememberedOpeningLead = openingLeadInput.value;
    openingLeadInput.value = "";
    openingLeadInput.disabled = true;
  }
  dfSyncOpeningLeadToNorthKnownCards();
}

document.getElementById("df-declarer").addEventListener("change", (e) => {
  dfApplyDeclarer(e.target.value);
});

document.getElementById("df-opening-lead").addEventListener("change", dfSyncOpeningLeadToNorthKnownCards);

document.getElementById("defense-form").addEventListener("submit", (e) => {
  e.preventDefault();
  // Not wired up yet -- this round is just the input page.
});
