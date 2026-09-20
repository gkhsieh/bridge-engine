// Renders the 4-seat table and drives the play loop: after every state
// change, North/South's turn triggers a suggestions fetch (badges overlaid
// on their own cards); East/West's turn instead shows a plain clickable
// grid of unaccounted-for cards, for recording what was actually played at
// the real table.

let gameId = null;

const SEAT_DIV_ID = { N: "seat-north", E: "seat-east", S: "seat-south", W: "seat-west" };

function renderBanner(state) {
  const el = document.getElementById("contract-banner");
  const strainLabel = state.strain === "NT" ? "NT" : SUIT_SYMBOL[state.strain];
  const turnText = state.is_complete ? "Hand complete" : `${SEAT_NAME[state.curplayer]} to play`;
  el.textContent =
    `${SEAT_NAME[state.declarer]} declares ${state.level}${strainLabel} · ` +
    `${SEAT_NAME[state.on_lead]} led · NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won} · ${turnText}`;
}

// Renders one row per suit into `container` (used by hands and the record
// panel), calling `decorate(el, cardStr)` on each card element so callers
// can add click handlers / classes without duplicating the suit-grouping.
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
      const el = renderCardElement(cardStr);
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

function renderSummary(containerId, knownUnplayedCards, playedCards, remaining) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";

  const countLine = document.createElement("div");
  countLine.className = "remaining-count";
  countLine.textContent = `${remaining} card${remaining === 1 ? "" : "s"} remaining`;
  container.appendChild(countLine);

  if (playedCards.length) {
    const label = document.createElement("div");
    label.className = "summary-label";
    label.textContent = "Already played:";
    container.appendChild(label);
    const wrap = document.createElement("div");
    wrap.className = "known-cards";
    sortCards(playedCards).forEach((c) => {
      const el = renderCardElement(c);
      el.classList.add("disabled");
      wrap.appendChild(el);
    });
    container.appendChild(wrap);
  }

  if (knownUnplayedCards.length) {
    const label = document.createElement("div");
    label.className = "summary-label";
    label.textContent = "Known, not yet played:";
    container.appendChild(label);
    const wrap = document.createElement("div");
    wrap.className = "known-cards";
    sortCards(knownUnplayedCards).forEach((c) => wrap.appendChild(renderCardElement(c)));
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
    trick.forEach(({ seat, card }) => {
      const row = document.createElement("div");
      row.className = "trick-popover-row";
      const tag = document.createElement("span");
      tag.className = "seat-tag";
      tag.textContent = SEAT_NAME[seat];
      row.appendChild(tag);
      row.appendChild(renderCardElement(card));
      popover.appendChild(row);
    });
    chip.appendChild(popover);
    container.appendChild(chip);
  });
}

function renderRecordPanel(state) {
  const panel = document.getElementById("record-panel");
  const title = document.getElementById("record-panel-title");
  const grid = document.getElementById("record-grid");
  if (state.is_complete || (state.curplayer !== "E" && state.curplayer !== "W")) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  title.textContent = `Record ${SEAT_NAME[state.curplayer]}'s card`;
  renderSuitRows(grid, state.current_turn_options, (el, cardStr) => {
    el.classList.add("clickable");
    el.addEventListener("click", () => playCard(state.curplayer, cardStr));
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

  Object.values(SEAT_DIV_ID).forEach((id) => document.getElementById(id).classList.remove("on-turn"));
  if (!state.is_complete) {
    document.getElementById(SEAT_DIV_ID[state.curplayer]).classList.add("on-turn");
  }
}

function renderAndMaybeSuggest(state) {
  renderAll(state);
  showSampleWarning(null);
  if (!state.is_complete && (state.curplayer === "N" || state.curplayer === "S")) {
    const handContainerId = state.curplayer === "N" ? "hand-north" : "hand-south";
    Api.getSuggestions(gameId)
      .then((resp) => {
        Suggestions.applyBadges(document.getElementById(handContainerId), resp.suggestions);
        showSampleWarning(resp.warning);
      })
      .catch((err) => console.error("failed to fetch suggestions", err));
  }
}

function playCard(seat, card) {
  Api.playCard(gameId, seat, card)
    .then(renderAndMaybeSuggest)
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't play that card: ${detail}`);
    });
}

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
