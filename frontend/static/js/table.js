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

function renderHand(containerId, cards, seat, state) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";
  const isMyTurn = state.curplayer === seat && !state.is_complete;
  const legal = new Set(state.current_turn_options);
  sortCards(cards).forEach((cardStr) => {
    const el = renderCardElement(cardStr);
    if (isMyTurn && legal.has(cardStr)) {
      el.classList.add("clickable");
      el.addEventListener("click", () => playCard(seat, cardStr));
    } else {
      el.classList.add("disabled");
    }
    container.appendChild(el);
  });
}

function renderSummary(containerId, knownCards, remaining) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";
  const countLine = document.createElement("div");
  countLine.textContent = `${remaining} card${remaining === 1 ? "" : "s"} remaining`;
  container.appendChild(countLine);
  if (knownCards.length) {
    const wrap = document.createElement("div");
    wrap.className = "known-cards";
    sortCards(knownCards).forEach((c) => wrap.appendChild(renderCardElement(c)));
    container.appendChild(wrap);
  }
}

function renderCenterTrick(state) {
  const container = document.getElementById("center-trick");
  container.innerHTML = "";
  if (state.current_trick.length === 0) {
    const placeholder = document.createElement("span");
    placeholder.textContent = "No cards played to this trick yet";
    placeholder.style.color = "var(--muted)";
    container.appendChild(placeholder);
    return;
  }
  state.current_trick.forEach(({ seat, card }) => {
    const wrap = document.createElement("div");
    wrap.className = "trick-card";
    const tag = document.createElement("span");
    tag.className = "seat-tag";
    tag.textContent = SEAT_NAME[seat];
    wrap.appendChild(tag);
    wrap.appendChild(renderCardElement(card));
    container.appendChild(wrap);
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
  grid.innerHTML = "";
  sortCards(state.current_turn_options).forEach((cardStr) => {
    const el = renderCardElement(cardStr);
    el.classList.add("clickable");
    el.addEventListener("click", () => playCard(state.curplayer, cardStr));
    grid.appendChild(el);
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
  renderBanner(state);
  renderHand("hand-north", state.north_hand, "N", state);
  renderHand("hand-south", state.south_hand, "S", state);
  renderSummary("summary-east", state.east_known, state.east_remaining);
  renderSummary("summary-west", state.west_known, state.west_remaining);
  renderCenterTrick(state);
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
