// Builds the East/West constraint fieldsets, validates hand input
// client-side, and submits the setup form.

function normalizeHandString(str) {
  return str
    .trim()
    .split(".")
    .map((f) => (f.trim() === "-" ? "" : f.trim()))
    .join(".");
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

function parseHandString(str) {
  const parts = str.split(".");
  if (parts.length !== 4) {
    return { error: "expected 4 suits separated by dots, e.g. AKQ.JT98.765.432" };
  }
  const suits = ["S", "H", "D", "C"];
  const cards = new Set();
  for (let i = 0; i < 4; i++) {
    const field = parts[i].toUpperCase();
    for (const ch of field) {
      if (!RANK_ORDER.includes(ch)) {
        return { error: `invalid rank '${ch}' in ${suitName(suits[i])}` };
      }
      const cardStr = suits[i] + ch;
      if (cards.has(cardStr)) {
        return { error: `duplicate card ${cardStr}` };
      }
      cards.add(cardStr);
    }
  }
  if (cards.size !== 13) {
    return { error: `expected 13 cards, found ${cards.size}` };
  }
  return { cards };
}

function addHcpInSuitRow(container) {
  const row = document.createElement("div");
  row.className = "hcp-in-suit-row";

  const suitSelect = document.createElement("select");
  ["S", "H", "D", "C"].forEach((s) => {
    const opt = document.createElement("option");
    opt.value = s;
    opt.textContent = SUIT_SYMBOL[s];
    suitSelect.appendChild(opt);
  });

  const minInput = document.createElement("input");
  minInput.type = "number";
  minInput.min = 0;
  minInput.max = 10;
  minInput.value = 0;
  minInput.title = "min HCP";

  const maxInput = document.createElement("input");
  maxInput.type = "number";
  maxInput.min = 0;
  maxInput.max = 10;
  maxInput.value = 10;
  maxInput.title = "max HCP";

  const removeButton = document.createElement("button");
  removeButton.type = "button";
  removeButton.textContent = "✕";
  removeButton.addEventListener("click", () => row.remove());

  row.appendChild(document.createTextNode("HCP in"));
  row.appendChild(suitSelect);
  row.appendChild(minInput);
  row.appendChild(document.createTextNode("to"));
  row.appendChild(maxInput);
  row.appendChild(removeButton);
  container.appendChild(row);
}

function buildConstraintFieldset(fieldset, seat) {
  const seatLower = seat.toLowerCase();

  const knownRow = document.createElement("div");
  knownRow.className = "known-cards-row";
  const knownLabel = document.createElement("label");
  knownLabel.textContent = "Known cards";
  const knownInput = document.createElement("input");
  knownInput.type = "text";
  knownInput.id = `${seatLower}-known-cards`;
  knownInput.placeholder = "e.g. C2 (the opening lead, if known)";
  knownRow.append(knownLabel, knownInput);
  fieldset.appendChild(knownRow);
  const knownError = document.createElement("div");
  knownError.className = "field-error";
  knownError.id = `${seatLower}-known-cards-error`;
  fieldset.appendChild(knownError);

  const suitGrid = document.createElement("div");
  suitGrid.className = "suit-length-grid";
  ["S", "H", "D", "C"].forEach((suit) => {
    const label = document.createElement("span");
    label.className = "suit-symbol";
    label.textContent = SUIT_SYMBOL[suit];
    label.style.color = suit === "H" || suit === "D" ? "var(--red-suit)" : "var(--black-suit)";

    const minInput = document.createElement("input");
    minInput.type = "number";
    minInput.min = 0;
    minInput.max = 13;
    minInput.value = 0;
    minInput.id = `${seatLower}-suit-${suit}-min`;
    minInput.title = `min ${suitName(suit)}`;

    const maxInput = document.createElement("input");
    maxInput.type = "number";
    maxInput.min = 0;
    maxInput.max = 13;
    maxInput.value = 13;
    maxInput.id = `${seatLower}-suit-${suit}-max`;
    maxInput.title = `max ${suitName(suit)}`;

    suitGrid.appendChild(label);
    suitGrid.appendChild(minInput);
    suitGrid.appendChild(maxInput);
  });
  fieldset.appendChild(suitGrid);

  const hcpRow = document.createElement("div");
  hcpRow.className = "hcp-range-row";
  const hcpLabel = document.createElement("label");
  hcpLabel.textContent = "HCP";
  const hcpMin = document.createElement("input");
  hcpMin.type = "number";
  hcpMin.min = 0;
  hcpMin.max = 37;
  hcpMin.value = 0;
  hcpMin.id = `${seatLower}-hcp-min`;
  const hcpMax = document.createElement("input");
  hcpMax.type = "number";
  hcpMax.min = 0;
  hcpMax.max = 37;
  hcpMax.value = 37;
  hcpMax.id = `${seatLower}-hcp-max`;
  hcpRow.appendChild(hcpLabel);
  hcpRow.appendChild(hcpMin);
  hcpRow.appendChild(document.createTextNode("to"));
  hcpRow.appendChild(hcpMax);
  fieldset.appendChild(hcpRow);

  const hcpInSuitContainer = document.createElement("div");
  hcpInSuitContainer.id = `${seatLower}-hcp-in-suit-rows`;
  fieldset.appendChild(hcpInSuitContainer);

  const addRowButton = document.createElement("button");
  addRowButton.type = "button";
  addRowButton.className = "add-row-button";
  addRowButton.textContent = "+ HCP in a suit";
  addRowButton.addEventListener("click", () => addHcpInSuitRow(hcpInSuitContainer));
  fieldset.appendChild(addRowButton);

  const freeTextRow = document.createElement("div");
  freeTextRow.className = "free-text-row";
  const freeTextArea = document.createElement("textarea");
  freeTextArea.id = `${seatLower}-freetext`;
  freeTextArea.placeholder = "e.g. hearts==1 or hearts>=4";
  const validateButton = document.createElement("button");
  validateButton.type = "button";
  validateButton.className = "validate-button";
  validateButton.textContent = "Validate";
  const msgEl = document.createElement("div");
  msgEl.className = "field-error";
  msgEl.id = `${seatLower}-freetext-msg`;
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
  freeTextRow.appendChild(freeTextArea);
  freeTextRow.appendChild(validateButton);
  freeTextRow.appendChild(msgEl);
  fieldset.appendChild(freeTextRow);
}

// Parses a space/comma-separated list of card codes like "S2 HT, C4" into
// wire-format strings, or returns {error} if any token isn't a valid card.
function parseKnownCards(text) {
  const tokens = text.toUpperCase().split(/[\s,]+/).filter(Boolean);
  const invalid = tokens.filter((c) => !/^[SHDC][2-9TJQKA]$/.test(c));
  if (invalid.length) {
    return { error: `invalid card(s): ${invalid.join(", ")}` };
  }
  const duplicates = tokens.filter((c, i) => tokens.indexOf(c) !== i);
  if (duplicates.length) {
    return { error: `duplicate card(s): ${[...new Set(duplicates)].join(", ")}` };
  }
  return { cards: tokens };
}

function readSeatConstraints(seat) {
  const seatLower = seat.toLowerCase();
  const suit_lengths = {};
  ["S", "H", "D", "C"].forEach((s) => {
    const min = intOrDefault(document.getElementById(`${seatLower}-suit-${s}-min`).value, 0);
    const max = intOrDefault(document.getElementById(`${seatLower}-suit-${s}-max`).value, 13);
    if (min !== 0 || max !== 13) {
      suit_lengths[s] = { min, max };
    }
  });
  const hcp = {
    min: intOrDefault(document.getElementById(`${seatLower}-hcp-min`).value, 0),
    max: intOrDefault(document.getElementById(`${seatLower}-hcp-max`).value, 37),
  };
  const hcp_in_suit = [];
  document.querySelectorAll(`#${seatLower}-hcp-in-suit-rows .hcp-in-suit-row`).forEach((row) => {
    const select = row.querySelector("select");
    const inputs = row.querySelectorAll("input");
    hcp_in_suit.push({
      suit: select.value,
      min: intOrDefault(inputs[0].value, 0),
      max: intOrDefault(inputs[1].value, 10),
    });
  });
  const free_text = document.getElementById(`${seatLower}-freetext`).value.trim();
  return { suit_lengths, hcp, hcp_in_suit, free_text };
}

document.querySelectorAll(".seat-constraints").forEach((fieldset) => {
  buildConstraintFieldset(fieldset, fieldset.dataset.seat);
});

document.getElementById("setup-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const setupError = document.getElementById("setup-error");
  const northError = document.getElementById("north-hand-error");
  const southError = document.getElementById("south-hand-error");
  setupError.textContent = "";
  northError.textContent = "";
  southError.textContent = "";

  const northStr = normalizeHandString(document.getElementById("north-hand").value);
  const southStr = normalizeHandString(document.getElementById("south-hand").value);
  const northResult = parseHandString(northStr);
  const southResult = parseHandString(southStr);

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
  const eastKnownResult = parseKnownCards(document.getElementById("e-known-cards").value);
  const westKnownResult = parseKnownCards(document.getElementById("w-known-cards").value);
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
    const clashBetweenDefenders = eastKnownResult.cards.filter((c) => westKnownResult.cards.includes(c));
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
    num_samples: intOrDefault(document.getElementById("num-samples").value, 500),
    east_constraints: readSeatConstraints("E"),
    west_constraints: readSeatConstraints("W"),
    known_east_cards: eastKnownResult.cards,
    known_west_cards: westKnownResult.cards,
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
