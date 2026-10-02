// Wires up the "Defense" tab's input page. Assumes the opening lead has
// already been made (either via the Opening Lead tab, or because it
// happened in real life) -- so dummy is already tabled, and the two hands
// the user enters are South (their own) and dummy's. Declarer can be East
// or West; since South is always the player and North is always their
// partner, choosing West as declarer flips who's "dummy" (East, not West)
// and who leads trick 1 (North instead of South). Either way, if the
// user already knows what the opening lead was, they can enter it and
// "Start hand" auto-plays it (by North or by South, whichever actually
// led) instead of making them re-enter it as the very first move --
// see dfSyncOpeningLead.
//
// Shares normalizeHandString/parseHandShorthand/intOrDefault/
// buildConstraintFields/readConstraintFields (api.js) and initCustomSelect
// (also api.js) with the other two tabs' setup forms.

const dfContractStrainSelect = initCustomSelect(
  document.getElementById("df-contract-strain-select"),
  document.getElementById("df-contract-strain-trigger"),
  document.getElementById("df-contract-strain-list"),
  document.getElementById("df-contract-strain")
);
const dfContractLevelSelect = initCustomSelect(
  document.getElementById("df-contract-level-select"),
  document.getElementById("df-contract-level-trigger"),
  document.getElementById("df-contract-level-list"),
  document.getElementById("df-contract-level")
);
const dfDeclarerSelect = initCustomSelect(
  document.getElementById("df-declarer-select"),
  document.getElementById("df-declarer-trigger"),
  document.getElementById("df-declarer-list"),
  document.getElementById("df-declarer")
);

addClearHandsButton([
  { input: document.getElementById("df-south-hand"), errorId: "df-south-hand-error" },
  { input: document.getElementById("df-dummy-hand"), errorId: "df-dummy-hand-error" },
]);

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

buildGlobalConstraintsBox(document.getElementById("df-global-constraints-container"), "df-global-constraints");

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
// known-cards value. Only relevant when declarer=W (North leads); when
// declarer=E, South leads and South's hand is already fully known, so
// there's nothing to pin to a ledger at all.
let dfAutoAddedOpeningLeadCard = null;

// The opening-lead field's current, VALIDATED card (regardless of which
// seat actually leads) -- null if empty or invalid. This, not the raw
// input value, is what "Start hand" auto-plays, since it's only ever set
// once the card has already passed validation (declarer=E: must be one of
// South's own cards; declarer=W: any card not already spoken for).
let dfOpeningLeadCard = null;

// The opening lead now applies whichever seat actually made it: North's
// (declarer=W) is pinned to North's known-cards ledger, same as before,
// since North's hand is otherwise unknown; South's (declarer=E) is just
// validated against South's own already-fully-known hand and remembered
// for "Start hand" to auto-play -- there's no ledger to pin it to.
function dfSyncOpeningLead() {
  const openingLeadInput = document.getElementById("df-opening-lead");
  const openingLeadError = document.getElementById("df-opening-lead-error");
  const northKnownInput = document.getElementById("dfn-known-cards");
  const declarer = document.getElementById("df-declarer").value;
  const current = parseHandShorthand(northKnownInput.value, false).cards || new Set();

  if (dfAutoAddedOpeningLeadCard) {
    current.delete(dfAutoAddedOpeningLeadCard);
    dfAutoAddedOpeningLeadCard = null;
  }

  openingLeadError.textContent = "";
  dfOpeningLeadCard = null;
  const raw = openingLeadInput.value.trim();
  if (raw) {
    const parsed = dfParseSingleCard(raw);
    if (parsed.error) {
      openingLeadError.textContent = parsed.error;
    } else if (declarer === "W") {
      current.add(parsed.card);
      dfAutoAddedOpeningLeadCard = parsed.card;
      dfOpeningLeadCard = parsed.card;
    } else {
      const southCards = parseHandShorthand(document.getElementById("df-south-hand").value, false).cards || new Set();
      if (southCards.size && !southCards.has(parsed.card)) {
        openingLeadError.textContent = `${parsed.card} is not in South's hand`;
      } else {
        dfOpeningLeadCard = parsed.card;
      }
    }
  }

  dfSetKnownCards(northKnownInput, current);
}

function dfApplyDeclarer(declarer) {
  const dummyLabel = document.getElementById("df-dummy-label");
  const declarerLegend = document.getElementById("df-declarer-constraints-legend");

  if (declarer === "W") {
    dummyLabel.textContent = "East (dummy)";
    declarerLegend.textContent = "West constraints (declarer)";
  } else {
    dummyLabel.textContent = "West (dummy)";
    declarerLegend.textContent = "East constraints (declarer)";
  }
  dfSyncOpeningLead();
}

document.getElementById("df-declarer").addEventListener("change", (e) => {
  dfApplyDeclarer(e.target.value);
});

// The Opening Lead tab only ever covers South-on-lead hands (its own
// backend schema literally only supports declarer="E" -- see
// OpeningLeadAnalyzeRequest), so copying its East/North constraint boxes
// only lines up with Defense's own East/North boxes when declarer is also
// East here. Left enabled regardless, though -- East and West are mirror
// images of the same hand (just swap which side is dummy), and a user
// simming from their partner's perspective may still want South's hand
// and the opening lead pulled across even with West as declarer; only the
// constraint copy is skipped in that case.
document.getElementById("df-copy-from-opening-lead-button").addEventListener("click", () => {
  // Start from a blank Defense form (per feedback), so nothing from an
  // earlier hand/import lingers underneath what's brought across -- fields
  // Opening Lead has nothing for (e.g. dummy's hand) end up empty too.
  ["df-south-hand", "df-dummy-hand", "df-opening-lead"].forEach((id) => {
    document.getElementById(id).value = "";
    document.getElementById(`${id}-error`).textContent = "";
  });
  clearConstraintFields("dfd");
  clearConstraintFields("dfn");
  document.getElementById("df-global-constraints").value = "";
  document.getElementById("df-global-constraints-msg").textContent = "";

  const olSouthHand = document.getElementById("ol-south-hand").value;
  if (olSouthHand.trim()) {
    document.getElementById("df-south-hand").value = olSouthHand;
  }
  if (document.getElementById("df-declarer").value === "E") {
    copyConstraintFields("ole", "dfd");
    copyConstraintFields("oln", "dfn");
    document.getElementById("df-global-constraints").value = document.getElementById("ol-global-constraints").value;
  }
  // Auto-fill the opening lead with whichever card Opening Lead's own
  // analysis found gives the defense the best chance of setting the
  // contract (highest "Set %"), if that analysis has actually been run.
  if (olLastLeads.length) {
    const best = olLastLeads.reduce((a, b) => (b.make_pct > a.make_pct ? b : a));
    document.getElementById("df-opening-lead").value = best.card;
  }
  // The partner (North) box's known cards may have just changed, which
  // feeds the opening-lead field's own known-cards ledger -- keep them in
  // sync rather than leaving a stale auto-added entry behind.
  dfSyncOpeningLead();
});

document.getElementById("df-opening-lead").addEventListener("change", dfSyncOpeningLead);
// South's hand affects the declarer=E validation ("must be one of South's
// own cards"), so re-check the opening lead if South's hand is edited
// afterward too, not just when the opening-lead field itself changes.
document.getElementById("df-south-hand").addEventListener("change", dfSyncOpeningLead);

// Set by table.js's Back button so "Start hand" can resume the paused
// defense game instead of starting a genuinely new one, if this form
// wasn't actually touched in the meantime -- mirrors setup.js's own
// pausedGameId/pausedSnapshot, kept as a separate pair (see the comment on
// table.js's back-button handler for why: each tab must only ever resume
// its own kind of game).
let dfPausedGameId = null;
let dfPausedSnapshot = null;

// Set by "Try example" (below), consumed (and cleared) by the next submit
// -- names the resulting tab after the scenario instead of the default
// "Tab 1".
let dfPendingExampleTabName = null;

// Captures every field's raw current value, same reasoning/shape as
// setup.js's snapshotSetupFields() -- used purely for equality comparison
// against a fresh snapshot to detect "did anything actually change since
// Back was clicked". Deliberately excludes num-samples -- see setup.js's
// own snapshotSetupFields comment for why.
function dfSnapshotSetupFields() {
  const snapshot = {
    south_hand: document.getElementById("df-south-hand").value,
    dummy_hand: document.getElementById("df-dummy-hand").value,
    level: document.getElementById("df-contract-level").value,
    strain: document.getElementById("df-contract-strain").value,
    declarer: document.getElementById("df-declarer").value,
    opening_lead: document.getElementById("df-opening-lead").value,
  };
  ["dfd", "dfn"].forEach((idPrefix) => {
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
  snapshot.global_constraints = document.getElementById("df-global-constraints").value;
  return snapshot;
}

// Builds the Game.setup payload and starts a live defense-mode hand,
// mirroring setup.js's declaring-mode submit handler. The declarer's own
// constraint/known-cards fields are always namespaced "dfd" regardless of
// whether declarer is actually East or West (see the comment on the
// .df-seat-constraints loop above) -- mapped here to whichever seat char
// is the real declarer. dfn's fields map straight to "N".
document.getElementById("defense-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("df-setup-error");

  // Resume the paused game instead of starting a genuinely new one if
  // nothing on this form has actually changed since "Back" was clicked --
  // Back only leaves the play, it doesn't discard it.
  if (dfPausedGameId && dfPausedSnapshot && JSON.stringify(dfSnapshotSetupFields()) === JSON.stringify(dfPausedSnapshot)) {
    const resumeGameId = dfPausedGameId;
    const startButton = document.getElementById("df-start-button");
    startButton.disabled = true;
    Api.getState(resumeGameId)
      .then((state) => TableView.resume("defense", resumeGameId, state))
      .catch((err) => {
        const detail = err.body && err.body.detail;
        setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail) || err.message;
      })
      .finally(() => {
        startButton.disabled = false;
      });
    return;
  }

  const southError = document.getElementById("df-south-hand-error");
  const dummyError = document.getElementById("df-dummy-hand-error");
  setupError.textContent = "";
  southError.textContent = "";
  dummyError.textContent = "";

  const declarer = document.getElementById("df-declarer").value; // "E" or "W"
  const dummySeat = declarer === "E" ? "W" : "E";
  const onLead = declarer === "E" ? "S" : "N"; // declarer's LHO leads trick 1

  const southStr = normalizeHandString(document.getElementById("df-south-hand").value);
  const dummyStr = normalizeHandString(document.getElementById("df-dummy-hand").value);
  const southResult = parseHandShorthand(southStr, true);
  const dummyResult = parseHandShorthand(dummyStr, true);

  let hasError = false;
  if (southResult.error) {
    southError.textContent = southResult.error;
    hasError = true;
  }
  if (dummyResult.error) {
    dummyError.textContent = dummyResult.error;
    hasError = true;
  }
  if (!hasError) {
    const overlap = [...southResult.cards].filter((c) => dummyResult.cards.has(c));
    if (overlap.length) {
      setupError.textContent = `South and dummy can't both hold ${overlap.join(", ")}`;
      hasError = true;
    }
  }

  const declarerKnownError = document.getElementById("dfd-known-cards-error");
  const northKnownError = document.getElementById("dfn-known-cards-error");
  declarerKnownError.textContent = "";
  northKnownError.textContent = "";
  const declarerKnownResult = parseHandShorthand(document.getElementById("dfd-known-cards").value, false);
  const northKnownResult = parseHandShorthand(document.getElementById("dfn-known-cards").value, false);
  if (declarerKnownResult.error) {
    declarerKnownError.textContent = declarerKnownResult.error;
    hasError = true;
  }
  if (northKnownResult.error) {
    northKnownError.textContent = northKnownResult.error;
    hasError = true;
  }
  if (!hasError) {
    const allKnown = [...declarerKnownResult.cards, ...northKnownResult.cards];
    const clashesWithHand = allKnown.filter((c) => southResult.cards.has(c) || dummyResult.cards.has(c));
    if (clashesWithHand.length) {
      setupError.textContent = `${clashesWithHand.join(", ")} already in South/dummy's hand`;
      hasError = true;
    }
    const clashBetweenUnknowns = [...declarerKnownResult.cards].filter((c) => northKnownResult.cards.has(c));
    if (clashBetweenUnknowns.length) {
      setupError.textContent = `Declarer and North can't both hold ${clashBetweenUnknowns.join(", ")}`;
      hasError = true;
    }
  }
  if (hasError) return;

  // Getting here means the form differs from whatever was paused (the
  // unchanged case already returned above) -- starting this new hand
  // discards every one of DEFENSE's own open tabs (never declaring's), so
  // confirm before throwing them away.
  if (TableView.getTabGameIds("defense").length > 0 && !confirm("This will delete all tabs. Continue?")) return;

  const payload = {
    declarer,
    hands: { S: southStr, [dummySeat]: dummyStr },
    level: intOrDefault(document.getElementById("df-contract-level").value, 3),
    strain: document.getElementById("df-contract-strain").value,
    on_lead: onLead,
    num_samples: intOrDefault(document.getElementById("df-num-samples").value, 1000),
    constraints: { [declarer]: readConstraintFields("dfd"), N: readConstraintFields("dfn") },
    known_cards: { [declarer]: [...declarerKnownResult.cards], N: [...northKnownResult.cards] },
    global_constraints: document.getElementById("df-global-constraints").value,
  };

  const exampleTabName = dfPendingExampleTabName;
  dfPendingExampleTabName = null;

  const startButton = document.getElementById("df-start-button");
  startButton.disabled = true;
  Api.setupGame(payload)
    .then((state) => {
      // The opening lead is already known (whoever actually made it), so
      // play it automatically instead of making the user immediately
      // re-enter it on the very first turn -- via North's record panel
      // when West declares, or by re-clicking it in South's own hand when
      // East declares. dfOpeningLeadCard (not the raw input field) is used
      // since it's only ever set to a card that already passed validation
      // (declarer=W: not already spoken for; declarer=E: one of South's
      // own cards).
      if (dfOpeningLeadCard && (onLead === "N" || onLead === "S")) {
        return Api.playCard(state.game_id, onLead, dfOpeningLeadCard);
      }
      return state;
    })
    .then((state) => TableView.startFresh("defense", state.game_id, state, exampleTabName))
    .catch((err) => {
      const detail = err.body && err.body.detail;
      setupError.textContent = typeof detail === "string" ? detail : JSON.stringify(detail);
    })
    .finally(() => {
      startButton.disabled = false;
    });
});

// Fills the form with a premade hand/contract/constraint scenario -- just
// populates the fields, doesn't submit. Order matters here: the predealt
// North known-card and the declarer selection must both be in place BEFORE
// the opening-lead field's change event fires, since dfSyncOpeningLead
// reads both of those (the declarer, to know which seat's ledger to pin
// the lead card to; North's existing known cards, so the predeal isn't
// clobbered by the auto-added lead card).
document.getElementById("df-try-example-button").addEventListener("click", () => {
  document.getElementById("df-south-hand").value = "A2.Q432.A32.K432";
  document.getElementById("df-dummy-hand").value = "543.65.KQJT98.A5";
  document.getElementById("df-south-hand-error").textContent = "";
  document.getElementById("df-dummy-hand-error").textContent = "";
  document.getElementById("df-setup-error").textContent = "";
  document.getElementById("df-opening-lead").value = "";
  document.getElementById("df-opening-lead-error").textContent = "";
  clearConstraintFields("dfd");
  clearConstraintFields("dfn");

  dfDeclarerSelect.setValue("W", true); // updates dummy/declarer labels and re-syncs the (currently empty) opening lead
  dfContractLevelSelect.setValue("3", true);
  dfContractStrainSelect.setValue("NT", true);

  document.getElementById("dfn-known-cards").value = "T...";
  document.getElementById("df-opening-lead").value = "SJ";
  document.getElementById("df-opening-lead").dispatchEvent(new Event("change", { bubbles: true }));

  document.getElementById("dfd-freetext").value = "bal(15,17)";
  document.getElementById("df-global-constraints").value = "";
  document.getElementById("df-global-constraints-msg").textContent = "";
  dfPendingExampleTabName = "Merrimac coup";
  // Highlight by set chance for this scenario specifically -- without
  // overwriting whatever criterion the user has actually chosen as their
  // own preference. Same underlying "make" value as Declaring's own
  // example; the toggle's own label just reads "set chance" here since
  // South's side is defending.
  setHighlightCriterionTemporarily("make");
});
