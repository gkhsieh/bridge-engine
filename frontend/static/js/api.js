// Thin fetch wrapper for the backend API. All requests/responses use the
// plain ASCII card/seat/strain format the backend defines (e.g. "SA", "W").

const SUIT_SYMBOL = { S: "♠", H: "♥", D: "♦", C: "♣" };
const SUIT_ORDER = ["S", "H", "D", "C"];
const RANK_ORDER = ["A", "K", "Q", "J", "T", "9", "8", "7", "6", "5", "4", "3", "2"];
const SEAT_NAME = { N: "North", E: "East", S: "South", W: "West" };
const SUIT_COLOR_VAR = {
  S: "var(--suit-spades)",
  H: "var(--suit-hearts)",
  D: "var(--suit-diamonds)",
  C: "var(--suit-clubs)",
};

// A native <select>'s hover/selected-option colors are drawn by the OS on
// Windows Chrome/Edge and can't be styled from page CSS at all -- hovering
// always forced the text to black and the selected row got a plain white
// highlight, no matter what CSS was tried. This custom listbox (plain
// button + <li>s, see .custom-select in style.css) is fully CSS-controlled
// and click-driven instead, used for strain/level/opening lead (built
// once in index.html, wired up by setup.js) and the "HCP in [suit]" row's
// suit picker (built fresh per row by buildCustomSelect below, since that
// row is created dynamically and can exist multiple times on the page at
// once). Each one mirrors its value into its own hidden <select> and
// fires a "change" event on it, so every other bit of code that reads/
// sets that element's .value (payload building, snapshotSetupFields,
// readConstraintFields, etc.) keeps working unchanged, unaware any of
// this exists.
//
// IMPORTANT: this must never be wrapped in a real <label> element. A
// <label> forwards a click on any non-form-control descendant to its
// first labelable child -- here, the trigger <button> -- so clicking an
// <li> to select an option ALSO fires a synthetic click on the trigger
// right after, which re-toggles it back open (confirmed with real
// browser automation: the li's handler sets list.hidden = true, then the
// label's implicit forwarding immediately flips it back to false).
// index.html uses a plain <div class="field"> + <span class="field-
// label"> for strain/level/lead instead, which has no such behavior;
// addHcpInSuitRow's "HCP in" caption is a plain <span> for the same
// reason.
function initCustomSelect(container, trigger, list, nativeSelect, { forceDown = false } = {}) {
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

  // Opens upward instead of the default downward (top:100%) whenever the
  // list, at its natural size, would extend past the bottom of the
  // viewport -- checked fresh on every open (not just once at page load)
  // since the same dropdown can sit near the bottom of the page in one
  // context and nowhere near it in another. Measured AFTER unhiding (a
  // hidden element has no real layout box to measure) but before the
  // browser paints, so there's no visible flicker between the default and
  // flipped position. Skipped entirely when forceDown is set -- Simulation
  // mode's contract-row dropdowns and its vulnerability dropdown always
  // open down by design (per feedback: flipping upward read as
  // inconsistent/confusing across a table of rows), relying instead on
  // the page itself having enough bottom padding for the lowest row's
  // list to never need clipping (see .simulation-content's own padding).
  function positionList() {
    if (forceDown) return;
    list.classList.remove("custom-select-list-upward");
    if (list.getBoundingClientRect().bottom > window.innerHeight) {
      list.classList.add("custom-select-list-upward");
    }
  }

  trigger.addEventListener("click", () => {
    const isOpen = !list.hidden;
    if (isOpen) {
      close();
    } else {
      list.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      positionList();
    }
  });

  options.forEach((li) => {
    li.addEventListener("click", () => {
      setValue(li.dataset.value, true);
      close();
      trigger.focus();
    });
  });

  // container.contains(...) instead of a CSS id-selector closest() check --
  // this needs to work for dynamically built instances that have no id.
  document.addEventListener("click", (e) => {
    if (!container.contains(e.target)) close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });

  setValue(nativeSelect.value, false);
  return { setValue };
}

// Builds a complete custom dropdown from scratch -- for a spot like
// addHcpInSuitRow's suit picker where the widget needs to be created
// fresh each time (possibly several at once on the page), unlike strain/
// level/lead's single static instances already in index.html.
// `options`: [{value, text, color?}, ...]. `initialValue`: the option
// value to start selected. Returns {root, nativeSelect} -- `root` (the
// visible trigger+list) and `nativeSelect` (a hidden <select>, the single
// source of truth for .value) are both meant to be inserted into the
// page by the caller; existing code that reads a row's fields via
// `row.querySelector("select")` finds nativeSelect exactly as if it were
// a plain, ordinary <select>.
function buildCustomSelect(options, initialValue, { forceDown = false } = {}) {
  const root = document.createElement("div");
  root.className = "custom-select";

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "custom-select-trigger";
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");

  const list = document.createElement("ul");
  list.className = "custom-select-list";
  list.setAttribute("role", "listbox");
  list.hidden = true;

  const nativeSelect = document.createElement("select");
  nativeSelect.hidden = true;
  nativeSelect.tabIndex = -1;
  nativeSelect.setAttribute("aria-hidden", "true");

  options.forEach((opt) => {
    const li = document.createElement("li");
    li.setAttribute("role", "option");
    li.dataset.value = opt.value;
    li.textContent = opt.text;
    if (opt.color) li.style.color = opt.color;
    list.appendChild(li);

    const nativeOption = document.createElement("option");
    nativeOption.value = opt.value;
    nativeOption.textContent = opt.text;
    nativeSelect.appendChild(nativeOption);
  });

  root.append(trigger, list);
  if (initialValue !== undefined) nativeSelect.value = initialValue;
  const { setValue } = initCustomSelect(root, trigger, list, nativeSelect, { forceDown });

  // Used by Simulation mode's PASS level (disables strain/doubled/declarer
  // for that row, since they're meaningless for a passout) -- a plain
  // disabled <button> already blocks clicks/keyboard activation on its
  // own, no extra listener bookkeeping needed.
  function setDisabled(disabled) {
    trigger.disabled = disabled;
  }

  return { root, nativeSelect, setValue, setDisabled };
}

// Parses a wire-format card like "SA" into { suit: "S", rank: "A" }.
function parseCard(cardStr) {
  return { suit: cardStr[0], rank: cardStr[1] };
}

// Sorts wire-format card strings by suit (S,H,D,C) then rank (A high).
function sortCards(cards) {
  return [...cards].sort((a, b) => {
    const sa = SUIT_ORDER.indexOf(a[0]);
    const sb = SUIT_ORDER.indexOf(b[0]);
    if (sa !== sb) return sa - sb;
    return RANK_ORDER.indexOf(a[1]) - RANK_ORDER.indexOf(b[1]);
  });
}

// Splits a comma-separated text field (e.g. "4432, any 1xxx") into a list
// of trimmed, non-empty entries.
function parseCommaList(str) {
  return str
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

// Normalizes a hand-shorthand string: trims each of the 4 dot-separated
// suit fields and treats "-" as an explicit empty suit, e.g. "-.AK.-.-".
function normalizeHandString(str) {
  return str
    .trim()
    .split(".")
    .map((f) => (f.trim() === "-" ? "" : f.trim()))
    .join(".");
}

// Parses a PBN-shorthand hand string (spades.hearts.diamonds.clubs) into a
// Set of wire-format card strings. requireFull=true (a real 13-card hand,
// for North/South) enforces exactly 13 unique cards; requireFull=false (a
// partial "known cards so far" hand, for East/West) accepts any count from
// 0 to 13, since an empty suit there means "nothing pinned yet," not void.
function parseHandShorthand(str, requireFull) {
  const normalized = normalizeHandString(str);
  if (requireFull === false && normalized === "") return { cards: new Set() };
  const parts = normalized.split(".");
  if (parts.length !== 4) {
    return { error: "expected 4 suits separated by dots, e.g. AKQ.JT98.765.432" };
  }
  const cards = new Set();
  for (let i = 0; i < 4; i++) {
    const field = parts[i].toUpperCase();
    for (const ch of field) {
      if (!RANK_ORDER.includes(ch)) {
        return { error: `invalid rank '${ch}' in ${SUIT_ORDER[i]} (use A,K,Q,J,T,9-2)` };
      }
      const cardStr = SUIT_ORDER[i] + ch;
      if (cards.has(cardStr)) {
        return { error: `duplicate card ${cardStr}` };
      }
      cards.add(cardStr);
    }
  }
  if (requireFull !== false && cards.size !== 13) {
    return { error: `expected 13 cards, found ${cards.size}` };
  }
  return { cards };
}

// Inverse of parseHandShorthand: formats a list of wire-format cards back
// into the same PBN-style shorthand string used for the hand/known-cards
// input fields, e.g. ["C5", "S2"] -> "2...5".
function cardsToShorthand(cards) {
  const groups = groupBySuit(cards);
  return SUIT_ORDER.map((s) => groups[s].map((c) => c[1]).join("")).join(".");
}

// Sums standard 4-3-2-1 HCP from a PBN-shorthand hand string.
function computeHcp(handStr) {
  const values = { A: 4, K: 3, Q: 2, J: 1 };
  let total = 0;
  for (const ch of handStr) {
    total += values[ch] || 0;
  }
  return total;
}

// Renders a PBN-shorthand hand string (e.g. "AKQJ.T987.654.32") as 5 grid
// cells appended to `container` -- one per suit (symbol + cards, "-" for a
// void, colored per SUIT_COLOR_VAR) plus an HCP cell. `container` is
// expected to be a `.examples-grid` (display:grid, 5 columns) so cells from
// every hand line up into the same columns. Used for "generate examples"
// previews, a different display style from the dotted shorthand used in
// the actual input fields.
function renderExampleHandCells(container, handStr) {
  const parts = normalizeHandString(handStr).split(".");
  SUIT_ORDER.forEach((suit, i) => {
    const cell = document.createElement("span");
    cell.className = "example-cell";
    cell.style.color = SUIT_COLOR_VAR[suit];
    cell.textContent = `${SUIT_SYMBOL[suit]}${parts[i] || "-"}`;
    container.appendChild(cell);
  });
  const hcpCell = document.createElement("span");
  hcpCell.className = "example-cell example-hcp";
  hcpCell.textContent = `${computeHcp(handStr)} HCP`;
  container.appendChild(hcpCell);
}

// Groups wire-format card strings by suit, each sorted high to low, e.g.
// { S: ["SA","SK"], H: [...], D: [...], C: [...] }.
function groupBySuit(cards) {
  const groups = { S: [], H: [], D: [], C: [] };
  sortCards(cards).forEach((c) => groups[c[0]].push(c));
  return groups;
}

// Splits an array into fixed-size chunks, e.g. play history into tricks.
function chunk(arr, size) {
  const out = [];
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
  return out;
}

// Builds a <div class="card"> element for a wire-format card string.
// compact=true hides the suit symbol (for use inside a suit-grouped row
// that already has its own suit label, so cards can stay narrow).
function renderCardElement(cardStr, compact = false) {
  const { suit, rank } = parseCard(cardStr);
  const el = document.createElement("div");
  el.className = "card suit-" + suit.toLowerCase();
  el.dataset.card = cardStr;
  const rankSpan = document.createElement("span");
  rankSpan.className = "rank";
  rankSpan.textContent = rank;
  el.appendChild(rankSpan);
  if (!compact) {
    const suitSpan = document.createElement("span");
    suitSpan.className = "suit";
    suitSpan.textContent = SUIT_SYMBOL[suit];
    el.appendChild(suitSpan);
  }
  return el;
}

function suitName(suit) {
  return { S: "spades", H: "hearts", D: "diamonds", C: "clubs" }[suit];
}

// Falls back to a sane default instead of sending NaN/null when a numeric
// field is left blank or otherwise unparseable.
function intOrDefault(value, fallback) {
  const n = parseInt(value, 10);
  return Number.isNaN(n) ? fallback : n;
}

// onChange (optional): called after this row is added AND after it's
// removed, so a caller can e.g. re-enable an "add" button once a suit frees
// up (there's only one row per suit -- see buildConstraintFields).
function addHcpInSuitRow(container, initial, onChange) {
  const row = document.createElement("div");
  row.className = "hcp-in-suit-row";

  const suitOptions = SUIT_ORDER.map((s) => ({ value: s, text: SUIT_SYMBOL[s], color: SUIT_COLOR_VAR[s] }));
  const { root: suitSelectRoot, nativeSelect: suitSelect } = buildCustomSelect(
    suitOptions,
    initial && initial.suit ? initial.suit : SUIT_ORDER[0]
  );

  const minInput = document.createElement("input");
  minInput.type = "number";
  minInput.min = 0;
  minInput.max = 10;
  minInput.value = initial && initial.min !== undefined ? initial.min : "";
  minInput.placeholder = "0";
  minInput.title = "min HCP";

  const maxInput = document.createElement("input");
  maxInput.type = "number";
  maxInput.min = 0;
  maxInput.max = 10;
  maxInput.value = initial && initial.max !== undefined ? initial.max : "";
  maxInput.placeholder = "10";
  maxInput.title = "max HCP";

  const removeButton = document.createElement("button");
  removeButton.type = "button";
  removeButton.textContent = "✕";
  removeButton.addEventListener("click", () => {
    row.remove();
    if (onChange) onChange();
  });

  // A real <label> (matching the main HCP row's own <span class="range-row-
  // label">) instead of a bare text node -- a bare text node inherited the
  // fieldset's plain default font-size/color instead of the muted caption
  // style the rest of the constraint fields use.
  const label = document.createElement("span");
  label.className = "range-row-label";
  label.textContent = "HCP in";

  row.appendChild(label);
  row.appendChild(suitSelectRoot);
  row.appendChild(suitSelect);
  row.appendChild(minInput);
  row.appendChild(document.createTextNode("to"));
  row.appendChild(maxInput);
  row.appendChild(removeButton);
  container.appendChild(row);
  if (onChange) onChange();
}

// Appends a single small "Clear" button right after the LAST field's
// input (or its enclosing <label>, if any -- these hand fields are all
// `<label>text <input></label>`, and per the dropdown <label>-wrapping
// pitfall elsewhere in this file, a button placed INSIDE a label is best
// avoided even though the actual forwarding behavior that bites custom
// dropdowns doesn't apply to a real nested <button>) that resets every
// field passed in and clears each one's error text -- used for the
// hand-entry fields across all three tabs' setup forms. Takes an array of
// {input, errorId} so declaring/defense's two hand fields share ONE
// button that clears both, instead of a separate button per field
// (confirmed the separate-buttons version was confusing -- clicking one
// looked like it should reset the whole "Hands" fieldset).
function addClearHandsButton(fields) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "clear-button clear-hand-button";
  button.textContent = fields.length > 1 ? "Clear hands" : "Clear";
  button.addEventListener("click", () => {
    fields.forEach(({ input, errorId }) => {
      input.value = "";
      const errorEl = document.getElementById(errorId);
      if (errorEl) errorEl.textContent = "";
    });
  });
  const lastInput = fields[fields.length - 1].input;
  const label = lastInput.closest("label");
  (label || lastInput).insertAdjacentElement("afterend", button);
}

// Builds the full set of structured constraint fields (suit-length grid,
// HCP range, repeatable HCP-in-suit rows, free-text box with live
// validation) into `container`, used identically by the setup form and the
// mid-hand "Edit info" panel. `idPrefix` namespaces element ids so both can
// exist on the page at once; `seat` ("E"/"W") is needed for the free-text
// validate call; `initial` (optional) pre-populates from an existing
// SeatConstraintsModel-shaped object instead of starting blank/default.
function buildConstraintFields(container, idPrefix, seat, initial) {
  // One shared grid (suit lengths + the overall HCP range) so their label/
  // min/"to"/max columns all line up pixel-for-pixel -- two separate grids
  // (even with identical grid-template-columns) size their "auto" columns
  // independently and can drift out of alignment with each other.
  const rangeGrid = document.createElement("div");
  rangeGrid.className = "constraint-range-grid";

  function addRangeRow(labelText, labelColor, minInput, maxInput) {
    const label = document.createElement("span");
    label.className = "range-row-label";
    label.textContent = labelText;
    if (labelColor) label.style.color = labelColor;
    const to = document.createElement("span");
    to.className = "range-row-to";
    to.textContent = "to";
    rangeGrid.append(label, minInput, to, maxInput);
  }

  SUIT_ORDER.forEach((suit) => {
    const rng = initial && initial.suit_lengths && initial.suit_lengths[suit];
    const minInput = document.createElement("input");
    minInput.type = "number";
    minInput.min = 0;
    minInput.max = 13;
    minInput.value = rng ? rng.min : "";
    minInput.placeholder = "0";
    minInput.id = `${idPrefix}-suit-${suit}-min`;
    minInput.title = `min ${suitName(suit)}`;

    const maxInput = document.createElement("input");
    maxInput.type = "number";
    maxInput.min = 0;
    maxInput.max = 13;
    maxInput.value = rng ? rng.max : "";
    maxInput.placeholder = "13";
    maxInput.id = `${idPrefix}-suit-${suit}-max`;
    maxInput.title = `max ${suitName(suit)}`;

    addRangeRow(SUIT_SYMBOL[suit], SUIT_COLOR_VAR[suit], minInput, maxInput);
  });

  // 0/37 is both the field's own "nothing set" default AND a value someone
  // could type on purpose, and the backend has no way to tell those apart
  // once round-tripped -- so, same convention as suit lengths' 0/13
  // (which sidestep this by omitting the suit entirely instead), treat an
  // exact 0 min / 37 max from `initial` as "not set" and leave the field
  // blank for the placeholder to show, rather than filling in the literal
  // number every time the edit-info panel is (re)opened.
  const hcpMin = document.createElement("input");
  hcpMin.type = "number";
  hcpMin.min = 0;
  hcpMin.max = 37;
  hcpMin.value = initial && initial.hcp.min !== 0 ? initial.hcp.min : "";
  hcpMin.placeholder = "0";
  hcpMin.id = `${idPrefix}-hcp-min`;
  const hcpMax = document.createElement("input");
  hcpMax.type = "number";
  hcpMax.min = 0;
  hcpMax.max = 37;
  hcpMax.value = initial && initial.hcp.max !== 37 ? initial.hcp.max : "";
  hcpMax.placeholder = "37";
  hcpMax.id = `${idPrefix}-hcp-max`;
  addRangeRow("HCP", null, hcpMin, hcpMax);

  container.appendChild(rangeGrid);

  const hcpInSuitContainer = document.createElement("div");
  hcpInSuitContainer.id = `${idPrefix}-hcp-in-suit-rows`;
  container.appendChild(hcpInSuitContainer);

  const addRowButton = document.createElement("button");
  addRowButton.type = "button";
  addRowButton.className = "add-row-button";
  addRowButton.id = `${idPrefix}-add-hcp-row`;
  addRowButton.textContent = "+ HCP in a suit";

  // One row per suit, max -- there's no benefit to a 5th "HCP in a suit"
  // row, and each new row defaults to a suit not already used instead of
  // always defaulting to spades (which the user just has to change anyway).
  function nextUnusedHcpSuit() {
    const used = new Set(
      Array.from(hcpInSuitContainer.querySelectorAll(".hcp-in-suit-row select")).map((s) => s.value)
    );
    return SUIT_ORDER.find((s) => !used.has(s)) || SUIT_ORDER[0];
  }
  function refreshHcpAddButton() {
    addRowButton.disabled =
      hcpInSuitContainer.querySelectorAll(".hcp-in-suit-row").length >= SUIT_ORDER.length;
  }
  addRowButton.addEventListener("click", () => {
    addHcpInSuitRow(hcpInSuitContainer, { suit: nextUnusedHcpSuit() }, refreshHcpAddButton);
  });

  if (initial) {
    initial.hcp_in_suit.forEach((rng) => addHcpInSuitRow(hcpInSuitContainer, rng, refreshHcpAddButton));
  }
  refreshHcpAddButton();
  container.appendChild(addRowButton);

  const shapeRow = document.createElement("div");
  shapeRow.className = "shape-fields-row";
  const shapeLabel = document.createElement("label");
  shapeLabel.textContent = "Exact shape(s)";
  const shapeInput = document.createElement("input");
  shapeInput.type = "text";
  shapeInput.id = `${idPrefix}-shapes`;
  shapeInput.autocomplete = "off";
  shapeInput.placeholder = "e.g. 4432, any 1xxx";
  if (initial && initial.shapes) shapeInput.value = initial.shapes.join(", ");
  shapeRow.append(shapeLabel, shapeInput);
  container.appendChild(shapeRow);

  const excludeShapeRow = document.createElement("div");
  excludeShapeRow.className = "shape-fields-row";
  const excludeShapeLabel = document.createElement("label");
  excludeShapeLabel.textContent = "Exclude shape(s)";
  const excludeShapeInput = document.createElement("input");
  excludeShapeInput.type = "text";
  excludeShapeInput.id = `${idPrefix}-exclude-shapes`;
  excludeShapeInput.autocomplete = "off";
  excludeShapeInput.placeholder = "e.g. any 4333";
  if (initial && initial.exclude_shapes) excludeShapeInput.value = initial.exclude_shapes.join(", ");
  excludeShapeRow.append(excludeShapeLabel, excludeShapeInput);
  container.appendChild(excludeShapeRow);

  const freeTextRow = document.createElement("div");
  freeTextRow.className = "free-text-row";
  const freeTextLabel = document.createElement("label");
  freeTextLabel.textContent = "Custom constraints";
  freeTextRow.appendChild(freeTextLabel);
  const freeTextArea = document.createElement("textarea");
  freeTextArea.id = `${idPrefix}-freetext`;
  freeTextArea.spellcheck = false; // this is code, not prose -- browser spellcheck just adds noise
  freeTextArea.placeholder =
    "e.g. balanced(15,17), keycards>=3, hascard(SK), aces+kings>=3";
  if (initial) freeTextArea.value = initial.free_text;
  const validateButton = document.createElement("button");
  validateButton.type = "button";
  validateButton.className = "validate-button";
  validateButton.textContent = "Validate";
  const msgEl = document.createElement("div");
  msgEl.className = "field-error";
  msgEl.id = `${idPrefix}-freetext-msg`;
  validateButton.addEventListener("click", () => {
    const text = freeTextArea.value.trim();
    if (!text) {
      msgEl.textContent = "";
      return;
    }
    Api.validateConstraint(seat, text)
      .then((resp) => {
        msgEl.style.color = resp.valid ? "var(--make-high)" : "var(--red-suit)";
        msgEl.textContent = resp.valid ? "✓ valid" : resp.error;
      })
      .catch((err) => {
        msgEl.style.color = "var(--red-suit)";
        msgEl.textContent = `couldn't validate: ${err.message}`;
      });
  });
  // The "✓ valid"/error message reflects whatever was last actually
  // checked, not necessarily what's in the box right now -- clear it as
  // soon as the text changes so a stale "✓ valid" can't linger over an
  // edit that was never itself validated.
  freeTextArea.addEventListener("input", () => {
    msgEl.textContent = "";
  });
  freeTextRow.append(freeTextArea, validateButton, msgEl);
  container.appendChild(freeTextRow);

  const clearButton = document.createElement("button");
  clearButton.type = "button";
  clearButton.className = "clear-button";
  clearButton.textContent = "Clear";
  clearButton.addEventListener("click", () => clearConstraintFields(idPrefix));
  container.appendChild(clearButton);
}

// Resets every field buildConstraintFields builds, plus the known-cards
// row/error and "Generate examples" result each caller adds around it --
// all three tabs name those with the same idPrefix convention, so this one
// function works for all of them. Used by the "Clear" button above.
function clearConstraintFields(idPrefix) {
  SUIT_ORDER.forEach((s) => {
    document.getElementById(`${idPrefix}-suit-${s}-min`).value = "";
    document.getElementById(`${idPrefix}-suit-${s}-max`).value = "";
  });
  document.getElementById(`${idPrefix}-hcp-min`).value = "";
  document.getElementById(`${idPrefix}-hcp-max`).value = "";
  document.getElementById(`${idPrefix}-hcp-in-suit-rows`).innerHTML = "";
  const addRowButton = document.getElementById(`${idPrefix}-add-hcp-row`);
  if (addRowButton) addRowButton.disabled = false;
  document.getElementById(`${idPrefix}-shapes`).value = "";
  document.getElementById(`${idPrefix}-exclude-shapes`).value = "";
  document.getElementById(`${idPrefix}-freetext`).value = "";
  const freetextMsg = document.getElementById(`${idPrefix}-freetext-msg`);
  if (freetextMsg) freetextMsg.textContent = "";
  const knownInput = document.getElementById(`${idPrefix}-known-cards`);
  if (knownInput) knownInput.value = "";
  const knownError = document.getElementById(`${idPrefix}-known-cards-error`);
  if (knownError) knownError.textContent = "";
  const hcpRows = document.getElementById(`${idPrefix}-hcp-in-suit-rows`);
  const fieldset = hcpRows.closest("fieldset");
  const examplesResult = fieldset && fieldset.querySelector(".examples-result");
  if (examplesResult) examplesResult.innerHTML = "";
}

// Builds a "Global constraints" box: ONE free-text textarea (no per-seat
// structure) for an expression spanning multiple seats at once, e.g.
// "hcp(north)+hcp(south)==28" -- every function call in it must name its
// own seat explicitly as its OWN first argument (there's no single implicit
// seat a cross-seat expression could default to, unlike each per-seat
// box's own free-text field). Used identically by all four modes that have
// per-seat constraint boxes (Declaring, Opening Lead, Defense, Simulation);
// `idPrefix` should be a mode-specific id (e.g. "ol-global-constraints")
// since all four forms coexist in the page at once. `includeEvents` (only
// Simulation mode passes true) additionally builds an Events sub-section,
// same shape/purpose as each seat box's own Events field -- reporting
// stats post-generation rather than filtering -- since only Simulation has
// the batch-generate step that reporting depends on.
function buildGlobalConstraintsBox(container, idPrefix, { includeEvents = false } = {}) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "global-constraints-fieldset";
  const legend = document.createElement("legend");
  legend.textContent = "Global constraints";
  fieldset.appendChild(legend);

  const hint = document.createElement("p");
  hint.className = "hint";
  hint.textContent = "Cross-seat expressions. In functions, the seat must be named explicitly as the first parameter.";
  fieldset.appendChild(hint);

  const textarea = document.createElement("textarea");
  textarea.id = idPrefix;
  textarea.spellcheck = false;
  textarea.placeholder = "e.g. hcp(north)+hcp(south)==28";
  fieldset.appendChild(textarea);

  const validateButton = document.createElement("button");
  validateButton.type = "button";
  validateButton.className = "validate-button";
  validateButton.textContent = "Validate";
  const msgEl = document.createElement("div");
  msgEl.className = "field-error";
  msgEl.id = `${idPrefix}-msg`;
  validateButton.addEventListener("click", () => {
    const text = textarea.value.trim();
    if (!text) {
      msgEl.textContent = "";
      return;
    }
    Api.validateGlobalConstraint(text)
      .then((resp) => {
        msgEl.style.color = resp.valid ? "var(--make-high)" : "var(--red-suit)";
        msgEl.textContent = resp.valid ? "✓ valid" : resp.error;
      })
      .catch((err) => {
        msgEl.style.color = "var(--red-suit)";
        msgEl.textContent = `couldn't validate: ${err.message}`;
      });
  });
  textarea.addEventListener("input", () => {
    msgEl.textContent = "";
  });
  fieldset.append(textarea, validateButton, msgEl);

  // Sits between the constraints textarea and Events (when present) and
  // clears both -- same "Clear wipes Events too" behavior as each seat box.
  let clearEvents = () => {};
  const clearButton = document.createElement("button");
  clearButton.type = "button";
  clearButton.className = "clear-button";
  clearButton.textContent = "Clear";
  clearButton.addEventListener("click", () => {
    textarea.value = "";
    msgEl.textContent = "";
    clearEvents();
  });
  fieldset.appendChild(clearButton);

  if (includeEvents) {
    const eventsRow = document.createElement("div");
    eventsRow.className = "sim-events-row";
    const eventsLabel = document.createElement("label");
    eventsLabel.textContent = "Events";
    eventsRow.appendChild(eventsLabel);
    const eventsArea = document.createElement("textarea");
    eventsArea.id = `${idPrefix}-events`;
    eventsArea.spellcheck = false;
    eventsArea.placeholder = "one expression per line, e.g.\nhcp(north)+hcp(south)";
    const eventsValidateButton = document.createElement("button");
    eventsValidateButton.type = "button";
    eventsValidateButton.className = "validate-button";
    eventsValidateButton.textContent = "Validate";
    const eventsMsg = document.createElement("div");
    eventsMsg.className = "field-error";
    eventsMsg.id = `${idPrefix}-events-msg`;
    eventsValidateButton.addEventListener("click", () => {
      const lines = eventsArea.value.split("\n").map((l) => l.trim()).filter((l) => l);
      if (!lines.length) {
        eventsMsg.textContent = "";
        return;
      }
      eventsMsg.style.color = "";
      eventsMsg.textContent = "Validating...";
      Promise.all(lines.map((line) => Api.validateGlobalConstraint(line)))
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
    clearEvents = () => {
      eventsArea.value = "";
      eventsMsg.textContent = "";
    };

    const eventResults = document.createElement("ul");
    eventResults.className = "sim-seat-event-results";
    eventResults.id = `${idPrefix}-event-results`;
    fieldset.appendChild(eventResults);
  }

  container.appendChild(fieldset);
}

// Copies every field buildConstraintFields builds (plus known-cards) from
// one box to another, keyed by their idPrefix -- e.g. the Opening Lead
// tab's East/North boxes into the Defense tab's declarer/partner boxes.
// Both boxes must already exist (built by buildConstraintFields). A blank
// field on the FROM side leaves the TO side's own value untouched instead
// of blanking it out -- per feedback, an Opening Lead box left entirely
// empty (no analysis run yet) shouldn't wipe out constraints the user had
// already typed into the Defense box directly.
function copyConstraintFields(fromPrefix, toPrefix) {
  const copyIfSet = (fromId, toId) => {
    const value = document.getElementById(fromId).value;
    if (value.trim()) document.getElementById(toId).value = value;
  };

  SUIT_ORDER.forEach((s) => {
    copyIfSet(`${fromPrefix}-suit-${s}-min`, `${toPrefix}-suit-${s}-min`);
    copyIfSet(`${fromPrefix}-suit-${s}-max`, `${toPrefix}-suit-${s}-max`);
  });
  copyIfSet(`${fromPrefix}-hcp-min`, `${toPrefix}-hcp-min`);
  copyIfSet(`${fromPrefix}-hcp-max`, `${toPrefix}-hcp-max`);

  const fromHcpRows = document.querySelectorAll(`#${fromPrefix}-hcp-in-suit-rows .hcp-in-suit-row`);
  if (fromHcpRows.length) {
    const toContainer = document.getElementById(`${toPrefix}-hcp-in-suit-rows`);
    toContainer.innerHTML = "";
    const toAddButton = document.getElementById(`${toPrefix}-add-hcp-row`);
    function refreshToAddButton() {
      if (toAddButton) {
        toAddButton.disabled = toContainer.querySelectorAll(".hcp-in-suit-row").length >= SUIT_ORDER.length;
      }
    }
    fromHcpRows.forEach((row) => {
      const select = row.querySelector("select");
      const inputs = row.querySelectorAll("input");
      addHcpInSuitRow(toContainer, { suit: select.value, min: inputs[0].value, max: inputs[1].value }, refreshToAddButton);
    });
    refreshToAddButton();
  }

  copyIfSet(`${fromPrefix}-shapes`, `${toPrefix}-shapes`);
  copyIfSet(`${fromPrefix}-exclude-shapes`, `${toPrefix}-exclude-shapes`);
  if (document.getElementById(`${fromPrefix}-freetext`).value.trim()) {
    copyIfSet(`${fromPrefix}-freetext`, `${toPrefix}-freetext`);
    const toMsg = document.getElementById(`${toPrefix}-freetext-msg`);
    if (toMsg) toMsg.textContent = "";
  }

  const toKnown = document.getElementById(`${toPrefix}-known-cards`);
  const fromKnown = document.getElementById(`${fromPrefix}-known-cards`);
  if (toKnown && fromKnown && fromKnown.value.trim()) {
    toKnown.value = fromKnown.value;
    const toKnownError = document.getElementById(`${toPrefix}-known-cards-error`);
    if (toKnownError) toKnownError.textContent = "";
  }
}

// Reads back the fields built by buildConstraintFields() into a
// SeatConstraintsModel-shaped object.
function readConstraintFields(idPrefix) {
  const suit_lengths = {};
  SUIT_ORDER.forEach((s) => {
    const min = intOrDefault(document.getElementById(`${idPrefix}-suit-${s}-min`).value, 0);
    const max = intOrDefault(document.getElementById(`${idPrefix}-suit-${s}-max`).value, 13);
    if (min !== 0 || max !== 13) {
      suit_lengths[s] = { min, max };
    }
  });
  const hcp = {
    min: intOrDefault(document.getElementById(`${idPrefix}-hcp-min`).value, 0),
    max: intOrDefault(document.getElementById(`${idPrefix}-hcp-max`).value, 37),
  };
  const hcp_in_suit = [];
  document.querySelectorAll(`#${idPrefix}-hcp-in-suit-rows .hcp-in-suit-row`).forEach((row) => {
    const select = row.querySelector("select");
    const inputs = row.querySelectorAll("input");
    hcp_in_suit.push({
      suit: select.value,
      min: intOrDefault(inputs[0].value, 0),
      max: intOrDefault(inputs[1].value, 10),
    });
  });
  const shapes = parseCommaList(document.getElementById(`${idPrefix}-shapes`).value);
  const exclude_shapes = parseCommaList(document.getElementById(`${idPrefix}-exclude-shapes`).value);
  const free_text = document.getElementById(`${idPrefix}-freetext`).value.trim();
  return { suit_lengths, hcp, hcp_in_suit, shapes, exclude_shapes, free_text };
}

const Api = (() => {
  async function request(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(path, opts);
    let data = null;
    try {
      data = await resp.json();
    } catch (e) {
      data = null;
    }
    if (!resp.ok) {
      const err = new Error(`${method} ${path} failed (${resp.status})`);
      err.status = resp.status;
      err.body = data;
      throw err;
    }
    return data;
  }

  // Starts the simulation job and polls it to completion using plain JSON
  // fetches (the same proven request pattern as every other endpoint,
  // rather than a streamed response body). Calls onProgress(completed,
  // total) as the background job reports progress and
  // onDone(suggestions, warning, holdingProbabilities, sampleCount) once
  // finished. shouldContinue() is checked before each poll so a stale
  // request (e.g. after a new card was played) stops cleanly instead of
  // polling forever. maxAttempts (optional) raises the deal-search budget
  // above the server's default. accumulate (optional) merges this batch's
  // results into the previous batch for the same position (weighted by
  // sample count) instead of replacing them -- "simulate more".
  async function pollSuggestions(gameId, onProgress, onDone, onError, shouldContinue, maxAttempts, accumulate) {
    try {
      const startOpts = { method: "POST" };
      if (maxAttempts || accumulate) {
        startOpts.headers = { "Content-Type": "application/json" };
        startOpts.body = JSON.stringify({ max_attempts: maxAttempts || null, accumulate: !!accumulate });
      }
      const startResp = await fetch(`/api/game/${gameId}/suggestions/start`, startOpts);
      if (!startResp.ok) {
        const body = await startResp.json().catch(() => null);
        const detail = body && body.detail ? body.detail : `${startResp.status}`;
        onError(new Error(`couldn't start suggestions: ${detail}`));
        return;
      }
      const { job_id: jobId } = await startResp.json();

      const poll = async () => {
        if (!shouldContinue()) return;
        const resp = await fetch(`/api/game/${gameId}/suggestions/poll/${jobId}`);
        if (!resp.ok) {
          onError(new Error(`polling suggestions failed (${resp.status})`));
          return;
        }
        const body = await resp.json();
        if (!shouldContinue()) return;
        if (body.status === "sampling") {
          // Searching for deals consistent with the constraints, before the
          // simulation itself has started -- can take a while under tight
          // constraints, so this is reported distinctly from 0 progress.
          onProgress(null, null);
          setTimeout(poll, 120);
        } else if (body.status === "running") {
          onProgress(body.completed, body.total);
          setTimeout(poll, 120);
        } else if (body.status === "done") {
          onDone(
            body.suggestions, body.warning, body.holding_probabilities || [],
            body.sample_count || 0, body.suit_length_stats || []
          );
        } else if (body.status === "cancelled") {
          // Superseded by a later play/undo/redo/tricks-needed change on
          // the server before it finished -- shouldContinue() should
          // already have caught this locally, but treat it as a quiet
          // no-op rather than an error either way.
        } else {
          onError(new Error(body.message || "suggestions failed"));
        }
      };
      poll();
    } catch (err) {
      onError(err);
    }
  }

  // Same polling shape/reasoning as pollSuggestions, for the stateless
  // opening-lead analyzer: onDone(leads, warning, sampleCount, suitStats,
  // hcpStats).
  async function pollOpeningLead(analysisId, jobId, onProgress, onDone, onError, shouldContinue) {
    try {
      const poll = async () => {
        if (!shouldContinue()) return;
        const resp = await fetch(`/api/opening-lead/${analysisId}/poll/${jobId}`);
        if (!resp.ok) {
          onError(new Error(`polling opening-lead analysis failed (${resp.status})`));
          return;
        }
        const body = await resp.json();
        if (!shouldContinue()) return;
        if (body.status === "sampling") {
          onProgress(null, null);
          setTimeout(poll, 120);
        } else if (body.status === "running") {
          onProgress(body.completed, body.total);
          setTimeout(poll, 120);
        } else if (body.status === "done") {
          onDone(
            body.leads, body.warning, body.sample_count || 0,
            body.suit_stats || [], body.hcp_stats || [],
            body.holding_impacts || [], body.optimal_set_card || null, body.optimal_tricks_card || null
          );
        } else if (body.status === "cancelled") {
          // superseded by a later "simulate more" call; quiet no-op
        } else {
          onError(new Error(body.message || "opening-lead analysis failed"));
        }
      };
      poll();
    } catch (err) {
      onError(err);
    }
  }

  // Same polling shape/reasoning as pollOpeningLead, for Simulation mode's
  // Generate step: onDone(sampleCount, warning, events). Generate itself
  // never solves anything double-dummy (see domain/simulation.py's module
  // docstring), so this is always fast -- the slow step is Analyze
  // contracts, polled separately below.
  async function pollSimulationGenerate(analysisId, jobId, onProgress, onDone, onError, shouldContinue) {
    try {
      const poll = async () => {
        if (!shouldContinue()) return;
        const resp = await fetch(`/api/simulation/${analysisId}/poll/${jobId}`);
        if (!resp.ok) {
          onError(new Error(`polling simulation generate failed (${resp.status})`));
          return;
        }
        const body = await resp.json();
        if (!shouldContinue()) return;
        if (body.status === "sampling") {
          onProgress(null, null);
          setTimeout(poll, 120);
        } else if (body.status === "running") {
          onProgress(body.completed, body.total);
          setTimeout(poll, 120);
        } else if (body.status === "done") {
          onDone(body.sample_count || 0, body.warning, body.events || [], body.global_events || [], body.attempts, body.elapsed_seconds);
        } else if (body.status === "cancelled") {
          // superseded by a later Generate call; quiet no-op
        } else {
          onError(new Error(body.message || "simulation generate failed"));
        }
      };
      poll();
    } catch (err) {
      onError(err);
    }
  }

  // Polls Simulation mode's Analyze contracts job: onDone(rows). The FIRST
  // analyze call for a given analysis actually solves every generated
  // deal's double-dummy table (status "solving"/"running", with progress --
  // the genuinely slow step, deliberately deferred out of Generate, see
  // domain/simulation.py); a LATER call (different contract rows, same
  // analysis) reuses the cached tables server-side and finishes almost
  // immediately, going through the same status shape either way.
  async function pollAnalyzeContracts(analysisId, jobId, onProgress, onDone, onError, shouldContinue) {
    try {
      const poll = async () => {
        if (!shouldContinue()) return;
        const resp = await fetch(`/api/simulation/${analysisId}/analyze-poll/${jobId}`);
        if (!resp.ok) {
          onError(new Error(`polling contract analysis failed (${resp.status})`));
          return;
        }
        const body = await resp.json();
        if (!shouldContinue()) return;
        if (body.status === "solving" || body.status === "running") {
          onProgress(body.completed, body.total);
          setTimeout(poll, 120);
        } else if (body.status === "done") {
          onDone(body.rows || []);
        } else if (body.status === "cancelled") {
          // superseded by a later Analyze contracts click; quiet no-op
        } else {
          onError(new Error(body.message || "contract analysis failed"));
        }
      };
      poll();
    } catch (err) {
      onError(err);
    }
  }

  return {
    validateConstraint: (seat, text) =>
      request("POST", "/api/constraints/validate", { seat, text }),
    validateGlobalConstraint: (text) => request("POST", "/api/constraints/validate-global", { text }),

    analyzeOpeningLead: (payload) => request("POST", "/api/opening-lead/analyze", payload),
    simulateMoreOpeningLead: (analysisId, maxAttempts) =>
      request("POST", `/api/opening-lead/${analysisId}/simulate-more`, { max_attempts: maxAttempts || null }),
    pollOpeningLead,

    setupGame: (payload) => request("POST", "/api/game/setup", payload),

    getState: (gameId) => request("GET", `/api/game/${gameId}/state`),

    playCard: (gameId, seat, card) =>
      request("POST", `/api/game/${gameId}/play`, { seat, card }),

    pollSuggestions,

    undoCard: (gameId) => request("POST", `/api/game/${gameId}/undo`, { scope: "card" }),
    undoTrick: (gameId) => request("POST", `/api/game/${gameId}/undo`, { scope: "trick" }),
    redoCard: (gameId) => request("POST", `/api/game/${gameId}/redo`, { scope: "card" }),
    redoTrick: (gameId) => request("POST", `/api/game/${gameId}/redo`, { scope: "trick" }),

    // 0 goes back to the very start of the hand. A jump never discards
    // anything -- unlike diverging with a play, it just moves within this
    // tab's own already-recorded history.
    jumpToTrick: (gameId, trickIndex) => request("POST", `/api/game/${gameId}/jump`, { trick_index: trickIndex }),

    // Jumps to the furthest point this tab has ever reached, even if that's
    // mid-trick (unlike jumpToTrick, which only ever targets a full-trick
    // boundary) -- the ">>" chip at the end of the trick-history row.
    jumpToLatest: (gameId) => request("POST", `/api/game/${gameId}/jump-latest`),

    // "Duplicate to new tab": clones this game (deal, everything played so
    // far, and its own undo/redo history) into a brand-new, independent
    // game_id -- returns that new game's own full state.
    forkGame: (gameId) => request("POST", `/api/game/${gameId}/fork`),

    // Frees a closed tab's game slot. A no-op, not an error, if already gone.
    closeGame: (gameId) => request("POST", `/api/game/${gameId}/close`),

    updateSeatInfo: (gameId, seat, constraints, knownCards) =>
      request("POST", `/api/game/${gameId}/seats/${seat}/info`, { constraints, known_cards: knownCards }),

    getSeatInfo: (gameId, seat) => request("GET", `/api/game/${gameId}/seats/${seat}/info`),

    setTricksNeeded: (gameId, tricksNeeded) =>
      request("POST", `/api/game/${gameId}/tricks-needed`, { tricks_needed: tricksNeeded }),

    // fixedCards: {seatChar: [cards]} -- cards already fixed to OTHER seats
    // (not `seat` itself), excluded from the generated examples. See
    // schemas.GenerateExamplesRequest.fixed_cards.
    generateExamples: (seat, constraints, strain, knownCards, fixedCards) =>
      request("POST", "/api/constraints/examples", {
        seat,
        constraints,
        strain,
        known_cards: knownCards,
        fixed_cards: fixedCards,
      }),

    simulationGenerate: (payload) => request("POST", "/api/simulation/generate", payload),
    simulationGenerateMore: (analysisId, payload) =>
      request("POST", `/api/simulation/${analysisId}/generate-more`, payload),
    pollSimulationGenerate,
    startAnalyzeContracts: (analysisId, payload) =>
      request("POST", `/api/simulation/${analysisId}/analyze-contracts`, payload),
    pollAnalyzeContracts,

    checkForUpdate: () => request("GET", "/api/update/check"),
    installUpdate: (downloadUrl) => request("POST", "/api/update/install", { download_url: downloadUrl }),
  };
})();
