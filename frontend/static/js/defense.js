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
document.querySelectorAll(".df-seat-constraints").forEach((fieldset) => {
  const seat = fieldset.dataset.seat; // "E" (declarer) or "N" (partner)
  const idPrefix = seat === "E" ? "dfd" : "dfn";
  buildConstraintFields(fieldset, idPrefix, seat);
});

// Remembers whatever was last typed in the opening-lead field so it can
// reappear if the user swaps declarer away and back, instead of being
// lost the moment the field is disabled.
let dfRememberedOpeningLead = "";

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
}

document.getElementById("df-declarer").addEventListener("change", (e) => {
  dfApplyDeclarer(e.target.value);
});

document.getElementById("defense-form").addEventListener("submit", (e) => {
  e.preventDefault();
  // Not wired up yet -- this round is just the input page.
});
