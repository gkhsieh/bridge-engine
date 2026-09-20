// Renders the 4-seat table and drives the play loop: after every state
// change, North/South's turn triggers a suggestions fetch (badges overlaid
// on their own cards, with a live progress bar while the simulation runs);
// East/West's turn instead shows a plain clickable grid of unaccounted-for
// cards on their own side of the table, for recording what was actually
// played at the real table.

let gameId = null;
let suggestionRequestId = 0; // guards against a stale stream applying badges after a newer play

const SEAT_DIV_ID = { N: "seat-north", E: "seat-east", S: "seat-south", W: "seat-west" };

function renderBanner(state) {
  const el = document.getElementById("contract-banner");
  const strainLabel = state.strain === "NT" ? "NT" : SUIT_SYMBOL[state.strain];
  const turnText = state.is_complete ? "Hand complete" : `${SEAT_NAME[state.curplayer]} to play`;
  el.textContent =
    `${SEAT_NAME[state.declarer]} declares ${state.level}${strainLabel} · ` +
    `${SEAT_NAME[state.on_lead]} led · NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won} · ${turnText}`;
}

// Renders one row per suit into `container` (used by hands, the record
// panels, and the opponent summary lists), calling `decorate(el, cardStr)`
// on each card element so callers can add click handlers / classes without
// duplicating the suit-grouping.
function renderSuitRows(container, cards, decorate) {
  container.innerHTML = "";
  const groups = groupBySuit(cards);
  SUIT_ORDER.forEach((suit) => {
    if (groups[suit].length === 0) return;
    const row = document.createElement("div");
    row.className = "suit-row";
    const label = document.createElement("span");
    label.className = "suit-row-label";
    label.textContent = SUIT_SYMBOL[suit];
    label.style.color = suit === "H" || suit === "D" ? "var(--red-suit)" : "var(--black-suit)";
    row.appendChild(label);
    groups[suit].forEach((cardStr) => {
      const el = renderCardElement(cardStr, true); // compact: the row label already shows the suit
      decorate(el, cardStr);
      row.appendChild(el);
    });
    container.appendChild(row);
  });
}

function renderHand(containerId, cards, seat, state) {
  const container = document.getElementById(containerId);
  const isMyTurn = state.curplayer === seat && !state.is_complete;
  const legal = new Set(state.current_turn_options);
  renderSuitRows(container, cards, (el, cardStr) => {
    if (isMyTurn && legal.has(cardStr)) {
      el.classList.add("clickable");
      el.addEventListener("click", () => playCard(seat, cardStr));
    } else {
      el.classList.add("disabled");
    }
  });
}

// Shows everything known about a defender's hand as a single suit-grouped
// display: cards already played (grayed out, like a spent card in your own
// hand) and cards confirmed but not yet played (highlighted, since they're
// still to come) side by side, rather than two separately-labeled lists.
function renderSummary(containerId, knownUnplayedCards, playedCards, remaining) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";

  const countLine = document.createElement("div");
  countLine.className = "remaining-count";
  countLine.textContent = `${remaining} card${remaining === 1 ? "" : "s"} remaining`;
  container.appendChild(countLine);

  const allKnown = [...playedCards, ...knownUnplayedCards];
  if (allKnown.length) {
    const playedSet = new Set(playedCards);
    const wrap = document.createElement("div");
    wrap.className = "summary-cards";
    renderSuitRows(wrap, allKnown, (el, cardStr) => {
      el.classList.add(playedSet.has(cardStr) ? "disabled" : "pending");
    });
    container.appendChild(wrap);
  }
}

function renderCenterTrick(state) {
  const container = document.getElementById("center-trick");
  container.innerHTML = "";
  const bySeat = {};
  state.current_trick.forEach(({ seat, card }) => {
    bySeat[seat] = card;
  });
  ["N", "E", "S", "W"].forEach((seat) => {
    const slot = document.createElement("div");
    slot.className = `trick-slot trick-slot-${seat}`;
    if (bySeat[seat]) {
      slot.appendChild(renderCardElement(bySeat[seat]));
    }
    container.appendChild(slot);
  });
}

function renderTricksRow(state) {
  const container = document.getElementById("tricks-row");
  container.innerHTML = "";
  const tricks = chunk(state.play_history, 4).filter((t) => t.length === 4);
  tricks.forEach((trick, idx) => {
    const chip = document.createElement("div");
    chip.className = "trick-chip";
    chip.textContent = String(idx + 1);

    const popover = document.createElement("div");
    popover.className = "trick-popover";
    const grid = document.createElement("div");
    grid.className = "trick-popover-grid";
    trick.forEach(({ seat, card }, cardIdx) => {
      const slot = document.createElement("div");
      slot.className = `trick-slot trick-slot-${seat}`;
      const cardEl = renderCardElement(card);
      if (cardIdx === 0) cardEl.classList.add("trick-leader");
      slot.appendChild(cardEl);
      grid.appendChild(slot);
    });
    popover.appendChild(grid);
    chip.appendChild(popover);
    container.appendChild(chip);
  });
}

function renderRecordPanel(state) {
  const panelIds = { W: "record-panel-west", E: "record-panel-east" };
  const gridIds = { W: "record-grid-west", E: "record-grid-east" };

  ["W", "E"].forEach((seat) => {
    const panel = document.getElementById(panelIds[seat]);
    const isActive = !state.is_complete && state.curplayer === seat;
    panel.hidden = !isActive;
    if (isActive) {
      renderSuitRows(document.getElementById(gridIds[seat]), state.current_turn_options, (el, cardStr) => {
        el.classList.add("clickable");
        el.addEventListener("click", () => playCard(seat, cardStr));
      });
    }
  });
}

function renderResult(state) {
  const banner = document.getElementById("result-banner");
  const newHandButton = document.getElementById("new-hand-button");
  if (!state.is_complete) {
    banner.hidden = true;
    newHandButton.hidden = true;
    return;
  }
  banner.hidden = false;
  newHandButton.hidden = false;
  const tricksNeeded = state.level + 6;
  const declarerIsNS = state.declarer === "N" || state.declarer === "S";
  const made = declarerIsNS
    ? state.ns_tricks_won >= tricksNeeded
    : state.ew_tricks_won >= tricksNeeded;
  banner.textContent = made
    ? `Contract made! NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won}`
    : `Down. NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won}`;
}

function showSampleWarning(message) {
  const el = document.getElementById("sample-warning");
  if (!message) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = message;
}

function showProgress(completed, total) {
  const panel = document.getElementById("progress-panel");
  const label = document.getElementById("progress-label");
  const fill = document.getElementById("progress-fill");
  panel.hidden = false;
  if (completed === null) {
    // Still searching for deals consistent with the constraints -- can take
    // a while under tight constraints, shown distinctly from 0 simulated.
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

function hideProgress() {
  document.getElementById("progress-panel").hidden = true;
}

function updateHistoryButtons(state) {
  // The backend rejects an impossible undo/redo with a 409 anyway, but
  // disabling obviously-invalid actions avoids a round trip and a popup.
  document.getElementById("undo-card-button").disabled = state.play_history.length === 0;
  document.getElementById("undo-trick-button").disabled = state.play_history.length === 0;
}

function renderAll(state) {
  const eastPlayed = state.play_history.filter((p) => p.seat === "E").map((p) => p.card);
  const westPlayed = state.play_history.filter((p) => p.seat === "W").map((p) => p.card);

  renderBanner(state);
  renderHand("hand-north", state.north_hand, "N", state);
  renderHand("hand-south", state.south_hand, "S", state);
  renderSummary("summary-east", state.east_known, eastPlayed, state.east_remaining);
  renderSummary("summary-west", state.west_known, westPlayed, state.west_remaining);
  renderCenterTrick(state);
  renderTricksRow(state);
  renderRecordPanel(state);
  renderResult(state);
  updateHistoryButtons(state);

  Object.values(SEAT_DIV_ID).forEach((id) => document.getElementById(id).classList.remove("on-turn"));
  if (!state.is_complete) {
    document.getElementById(SEAT_DIV_ID[state.curplayer]).classList.add("on-turn");
  }
}

function renderAndMaybeSuggest(state) {
  renderAll(state);
  showSampleWarning(null);
  hideProgress();

  if (state.is_complete || (state.curplayer !== "N" && state.curplayer !== "S")) return;

  const handContainerId = state.curplayer === "N" ? "hand-north" : "hand-south";
  const requestId = ++suggestionRequestId;
  const stillCurrent = () => requestId === suggestionRequestId;

  Api.pollSuggestions(
    gameId,
    (completed, total) => showProgress(completed, total),
    (suggestions, warning) => {
      hideProgress();
      Suggestions.applyBadges(document.getElementById(handContainerId), suggestions);
      showSampleWarning(warning);
    },
    (err) => {
      hideProgress();
      console.error("failed to fetch suggestions", err);
    },
    stillCurrent
  );
}

function playCard(seat, card) {
  suggestionRequestId++; // invalidate any suggestions stream still in flight
  Api.playCard(gameId, seat, card)
    .then(renderAndMaybeSuggest)
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't play that card: ${detail}`);
    });
}

function runHistoryAction(action) {
  suggestionRequestId++;
  action(gameId)
    .then(renderAndMaybeSuggest)
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't do that: ${detail}`);
    });
}

document.getElementById("undo-card-button").addEventListener("click", () => runHistoryAction(Api.undoCard));
document.getElementById("undo-trick-button").addEventListener("click", () => runHistoryAction(Api.undoTrick));
document.getElementById("redo-card-button").addEventListener("click", () => runHistoryAction(Api.redoCard));
document.getElementById("redo-trick-button").addEventListener("click", () => runHistoryAction(Api.redoTrick));

// --- Mid-hand info editing: tighten a defender's constraints or pin a
// newly-inferred known card without restarting the hand. ---

function buildEditInfoPanel(seat, panel) {
  panel.innerHTML = "";

  const hcpRow = document.createElement("div");
  hcpRow.className = "hcp-range-row";
  const hcpLabel = document.createElement("label");
  hcpLabel.textContent = "HCP";
  const hcpMin = document.createElement("input");
  hcpMin.type = "number";
  hcpMin.min = 0;
  hcpMin.max = 37;
  hcpMin.value = 0;
  const hcpMax = document.createElement("input");
  hcpMax.type = "number";
  hcpMax.min = 0;
  hcpMax.max = 37;
  hcpMax.value = 37;
  hcpRow.append(hcpLabel, hcpMin, document.createTextNode("to"), hcpMax);
  panel.appendChild(hcpRow);

  const freeTextRow = document.createElement("div");
  freeTextRow.className = "free-text-row";
  const freeText = document.createElement("textarea");
  freeText.placeholder = "e.g. hearts>=4 (replaces this seat's existing free-text constraint)";
  freeTextRow.appendChild(freeText);
  panel.appendChild(freeTextRow);

  const knownRow = document.createElement("div");
  knownRow.className = "known-cards-row";
  const knownLabel = document.createElement("label");
  knownLabel.textContent = "Pin known card(s)";
  const knownInput = document.createElement("input");
  knownInput.type = "text";
  knownInput.autocomplete = "off";
  knownInput.placeholder = "same shorthand as the hands, e.g. ...2 for just the 2 of clubs";
  knownRow.append(knownLabel, knownInput);
  panel.appendChild(knownRow);

  const errorEl = document.createElement("div");
  errorEl.className = "field-error";
  panel.appendChild(errorEl);

  const saveButton = document.createElement("button");
  saveButton.type = "button";
  saveButton.className = "validate-button";
  saveButton.textContent = "Save";
  saveButton.addEventListener("click", () => {
    errorEl.textContent = "";
    const knownResult = parseHandShorthand(knownInput.value, false);
    if (knownResult.error) {
      errorEl.textContent = knownResult.error;
      return;
    }
    const constraints = {
      hcp: { min: intOrDefault(hcpMin.value, 0), max: intOrDefault(hcpMax.value, 37) },
      free_text: freeText.value.trim(),
    };
    Api.updateSeatInfo(gameId, seat, constraints, [...knownResult.cards])
      .then((state) => {
        panel.hidden = true;
        renderAll(state);
      })
      .catch((err) => {
        const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
        errorEl.textContent = detail;
      });
  });
  panel.appendChild(saveButton);
}

[
  ["W", "edit-info-toggle-west", "edit-info-panel-west"],
  ["E", "edit-info-toggle-east", "edit-info-panel-east"],
].forEach(([seat, toggleId, panelId]) => {
  const toggleButton = document.getElementById(toggleId);
  const panel = document.getElementById(panelId);
  toggleButton.addEventListener("click", () => {
    if (panel.hidden) {
      buildEditInfoPanel(seat, panel);
      panel.hidden = false;
    } else {
      panel.hidden = true;
    }
  });
});

const TableView = {
  start(id, state) {
    gameId = id;
    document.getElementById("setup-view").hidden = true;
    document.getElementById("table-view").hidden = false;
    renderAndMaybeSuggest(state);
  },
};

document.getElementById("new-hand-button").addEventListener("click", () => {
  document.getElementById("table-view").hidden = true;
  document.getElementById("setup-view").hidden = false;
  gameId = null;
});
