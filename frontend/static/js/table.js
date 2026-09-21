// Renders the 4-seat table and drives the play loop: after every state
// change, North/South's turn triggers a suggestions fetch (badges overlaid
// on their own cards, with a live progress bar while the simulation runs);
// East/West's turn instead shows a plain clickable grid of unaccounted-for
// cards on their own side of the table, for recording what was actually
// played at the real table.

let gameId = null;
let suggestionRequestId = 0; // guards against a stale stream applying badges after a newer play

// Determines who won a completed trick (a purely local computation --
// nothing on the backend exposes this directly). `trick` is 4 {seat, card}
// entries in play order; `trump` is state.strain ("NT"/"S"/"H"/"D"/"C").
// Any trump beats any non-trump; among cards of the same "relevant" suit
// (trump, or the led suit for a trick with no trump played), higher rank
// wins; a card of neither the led suit nor trump can never win (an
// off-suit discard).
function trickWinnerSeat(trick, trump) {
  const ledSuit = trick[0].card[0];
  function strength(cardStr) {
    const suit = cardStr[0];
    const rank = RANK_ORDER.indexOf(cardStr[1]); // 0 = ace (highest)
    if (trump !== "NT" && suit === trump) return 100 - rank;
    if (suit === ledSuit) return 50 - rank;
    return -1;
  }
  let best = trick[0];
  let bestStrength = strength(best.card);
  for (let i = 1; i < trick.length; i++) {
    const s = strength(trick[i].card);
    if (s > bestStrength) {
      best = trick[i];
      bestStrength = s;
    }
  }
  return best.seat;
}

// Which number decides the "recommended" card highlight -- "tricks" (the
// original behavior) or "make" (highest chance of making the contract).
// lastSuggestions/lastHandContainerId cache the most recent fetch so
// flipping the toggle can re-highlight instantly without re-simulating;
// both are cleared on every renderAll so a stale cache from a previous
// turn's (now-replaced) hand can't be reapplied to the wrong cards.
let highlightCriterion = "tricks";
let lastSuggestions = [];
let lastHandContainerId = null;

function reapplyHighlight() {
  if (!lastHandContainerId) return;
  Suggestions.applyBadges(document.getElementById(lastHandContainerId), lastSuggestions, highlightCriterion);
}

document.querySelectorAll("#highlight-toggle .toggle-option").forEach((button) => {
  button.addEventListener("click", () => {
    if (button.classList.contains("active")) return;
    document.querySelectorAll("#highlight-toggle .toggle-option").forEach((b) => b.classList.remove("active"));
    button.classList.add("active");
    highlightCriterion = button.dataset.value;
    reapplyHighlight();
  });
});

// Set by the Back button so "Start hand" can resume the paused game instead
// of starting a genuinely new one, if the setup form wasn't actually
// touched in the meantime (compared via setup.js's snapshotSetupFields()).
let pausedGameId = null;
let pausedSnapshot = null;

const SEAT_DIV_ID = { N: "seat-north", E: "seat-east", S: "seat-south", W: "seat-west" };

function renderBanner(state) {
  const el = document.getElementById("contract-banner");
  el.innerHTML = "";

  const strainSpan = document.createElement("span");
  strainSpan.textContent = state.strain === "NT" ? "NT" : SUIT_SYMBOL[state.strain];
  strainSpan.style.color = state.strain === "NT" ? "var(--strain-nt)" : SUIT_COLOR_VAR[state.strain];

  const turnText = state.is_complete ? "Hand complete" : `${SEAT_NAME[state.curplayer]} to play`;
  el.append(
    `${SEAT_NAME[state.declarer]} declares ${state.level}`,
    strainSpan,
    ` · ${SEAT_NAME[state.on_lead]} led · NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won} · ${turnText}`
  );
}

// Renders one row per suit into `container` (used by hands, the record
// panels, and the opponent summary lists), calling `decorate(el, cardStr)`
// on each card element so callers can add click handlers / classes without
// duplicating the suit-grouping. `square: true` (used only for North/South's
// own hands, which carry the suggestion badges) renders a bigger card.
//
// Cards inside a suit-row are ALWAYS rendered compact (renderCardElement's
// 2nd arg hardcoded true below), never parameterized -- the row's own
// suit-row-label already shows the suit, so no card in a suit-row should
// ever repeat it. This was previously toggled by the `square` flag (square
// cards showed their own suit symbol too) and that came back looking
// redundant/cluttered once the cards got bigger; hardcoding it here instead
// of threading a second flag through is what keeps it from quietly
// reappearing if a future variant adds another display mode.
//
// All 4 suits always get a row, even a void one (no cards after it) -- a
// suit's row disappearing entirely once it runs out made the hand's shape
// harder to read at a glance than just showing an empty row for it.
function renderSuitRows(container, cards, decorate, { square = false } = {}) {
  container.innerHTML = "";
  const groups = groupBySuit(cards);
  SUIT_ORDER.forEach((suit) => {
    const row = document.createElement("div");
    row.className = "suit-row" + (square ? " suit-row-square" : "");
    row.dataset.suit = suit;
    const label = document.createElement("span");
    label.className = "suit-row-label";
    label.textContent = SUIT_SYMBOL[suit];
    label.style.color = SUIT_COLOR_VAR[suit];
    row.appendChild(label);
    groups[suit].forEach((cardStr) => {
      const el = renderCardElement(cardStr, true);
      if (square) el.classList.add("card-square");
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
  renderSuitRows(
    container,
    cards,
    (el, cardStr) => {
      if (isMyTurn && legal.has(cardStr)) {
        el.classList.add("clickable");
        el.addEventListener("click", () => playCard(seat, cardStr));
      } else {
        el.classList.add("disabled");
      }
    },
    { square: true }
  );
}

// Maps each card a given seat has played to the (1-indexed) trick number it
// was played on -- shown alongside a defender's already-played cards since
// the order/timing of their discards can matter for reading signals.
function trickNumbersForSeat(playHistory, seat) {
  const map = new Map();
  chunk(playHistory, 4).forEach((trick, idx) => {
    trick.forEach((p) => {
      if (p.seat === seat) map.set(p.card, idx + 1);
    });
  });
  return map;
}

// Shows everything known about a defender's hand as a single suit-grouped
// display: cards already played (grayed out, like a spent card in your own
// hand, and labeled with which trick they were played on) and cards
// confirmed but not yet played (highlighted, since they're still to come)
// side by side, rather than two separately-labeled lists.
function renderSummary(containerId, knownUnplayedCards, playedCards, remaining, trickNumbers) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";

  const countLine = document.createElement("div");
  countLine.className = "remaining-count";
  countLine.textContent = `${remaining} card${remaining === 1 ? "" : "s"} remaining`;
  container.appendChild(countLine);

  // Always rendered, even with nothing known/played yet (an empty
  // renderSuitRows call still produces all 4 void suit-label rows) --
  // otherwise this seat's box was shorter than one that DOES have
  // known/played cards, and since the odds-of-holding panel below is
  // positioned at top:100% of this seat specifically (see .seat-west/
  // .seat-east's position:relative comment in style.css), a height
  // mismatch between West's and East's boxes misaligned their two odds
  // panels against each other.
  const allKnown = [...playedCards, ...knownUnplayedCards];
  const playedSet = new Set(playedCards);
  const wrap = document.createElement("div");
  wrap.className = "summary-cards";
  renderSuitRows(wrap, allKnown, (el, cardStr) => {
    if (playedSet.has(cardStr)) {
      el.classList.add("disabled");
      const trickNum = trickNumbers.get(cardStr);
      if (trickNum) {
        const label = document.createElement("div");
        label.className = "trick-num";
        label.textContent = `(${trickNum})`;
        el.appendChild(label);
      }
    } else {
      el.classList.add("pending");
    }
  });
  container.appendChild(wrap);
}

// Shows the current (still-building) trick, same as before -- except once
// a trick completes, the backend's own curtrick clears immediately (it
// doesn't retain history), so without this the center square would blank
// out the instant the 4th card lands. Instead, this keeps the just-
// completed trick showing (winner highlighted, thicker green border) until
// the first card of the NEXT trick actually appears in current_trick --
// derived entirely from state (a full 4-card group with nothing yet
// building on top of it), not from any separately-tracked frontend memory,
// so it also does the right thing after an undo/jump that lands exactly on
// a trick boundary.
function renderCenterTrick(state) {
  const container = document.getElementById("center-trick");
  container.innerHTML = "";

  let trick = state.current_trick;
  let winnerSeat = null;
  if (trick.length === 0 && state.play_history.length > 0 && state.play_history.length % 4 === 0) {
    trick = state.play_history.slice(-4);
    winnerSeat = trickWinnerSeat(trick, state.strain);
  }

  const bySeat = {};
  trick.forEach(({ seat, card }) => {
    bySeat[seat] = card;
  });
  ["N", "E", "S", "W"].forEach((seat) => {
    const slot = document.createElement("div");
    slot.className = `trick-slot trick-slot-${seat}`;
    if (bySeat[seat]) {
      const cardEl = renderCardElement(bySeat[seat]);
      if (seat === winnerSeat) cardEl.classList.add("trick-winner");
      slot.appendChild(cardEl);
    }
    container.appendChild(slot);
  });
}

// Builds one trick chip. `trick` is 4 {node_id, seat, card} entries.
// isFuture styles it grayed-out and clicking still jumps there (a
// multi-step redo into that branch) -- jumping never discards anything, so
// this is always safe to click regardless of past/future. beforeNodeId is
// the node to jump to on click: the position right BEFORE this trick's
// first card (null for the very first trick), not after its last card --
// per feedback, clicking a trick should let you replay it, not just look
// back at the position right after it finished.
function buildTrickChip(trick, trickNumber, isFuture, beforeNodeId, trump) {
  const chip = document.createElement("div");
  chip.className = "trick-chip" + (isFuture ? " trick-chip-future" : "");
  chip.textContent = String(trickNumber);

  const winnerSeat = trickWinnerSeat(trick, trump);
  const popover = document.createElement("div");
  popover.className = "trick-popover";
  const grid = document.createElement("div");
  grid.className = "trick-popover-grid";
  trick.forEach(({ seat, card }) => {
    const slot = document.createElement("div");
    slot.className = `trick-slot trick-slot-${seat}`;
    const cardEl = renderCardElement(card);
    if (seat === winnerSeat) cardEl.classList.add("trick-winner");
    slot.appendChild(cardEl);
    grid.appendChild(slot);
  });
  popover.appendChild(grid);
  chip.appendChild(popover);

  chip.addEventListener("click", () => jumpToNode(beforeNodeId));

  return chip;
}

function renderTricksRow(state) {
  const container = document.getElementById("tricks-row");
  container.innerHTML = "";
  const pastTricks = chunk(state.play_history, 4).filter((t) => t.length === 4);
  const futureTricks = chunk(state.future_path || [], 4).filter((t) => t.length === 4);
  const allTricks = [...pastTricks, ...futureTricks];

  allTricks.forEach((trick, idx) => {
    const isFuture = idx >= pastTricks.length;
    const beforeNodeId = idx === 0 ? null : allTricks[idx - 1][3].node_id;
    container.appendChild(buildTrickChip(trick, idx + 1, isFuture, beforeNodeId, state.strain));
  });
}

// Jumps straight to any position in the action tree -- clicking a trick
// chip (past or future). Doesn't allow autoplay to immediately fire
// afterward: a manual jump is "let me look at this position," not "make a
// new move."
function jumpToNode(nodeId) {
  suggestionRequestId++;
  Api.jumpToNode(gameId, nodeId)
    .then((state) => renderAndMaybeSuggest(state, false))
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't jump there: ${detail}`);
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
  if (!state.is_complete) {
    banner.hidden = true;
    return;
  }
  banner.hidden = false;
  const declarerIsNS = state.declarer === "N" || state.declarer === "S";
  const made = declarerIsNS
    ? state.ns_tricks_won >= state.tricks_needed
    : state.ew_tricks_won >= state.tricks_needed;
  banner.textContent = made
    ? `Contract made! NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won}`
    : `Down. NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won}`;
}

const BOOSTED_MAX_ATTEMPTS = 1_000_000;

function showSampleWarning(message) {
  const el = document.getElementById("sample-warning");
  if (!message) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.textContent = message;
}

// Always-available "Simulate more" control (not just when a warning is
// shown) -- lets the user accumulate a bigger, more accurate combined
// sample even when the requested count was already fully met, for more
// precise expected-tricks/make-%/holding-odds numbers.
function showSimulationInfo(sampleCount, onSimulateMore) {
  const el = document.getElementById("simulation-info");
  const label = document.getElementById("simulation-count-label");
  const button = document.getElementById("simulate-more-button");
  el.hidden = false;
  label.textContent = `Based on ${sampleCount} sample${sampleCount === 1 ? "" : "s"}`;
  button.onclick = onSimulateMore;
}

function hideSimulationInfo() {
  document.getElementById("simulation-info").hidden = true;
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
  document.getElementById("undo-card-button").disabled = !state.can_undo;
  document.getElementById("undo-trick-button").disabled = !state.can_undo;
  document.getElementById("redo-card-button").disabled = !state.can_redo;
  document.getElementById("redo-trick-button").disabled = !state.can_redo;
}

function updateTricksNeededInput(state) {
  const input = document.getElementById("tricks-needed-input");
  // Don't stomp on the value while the user is actively editing it.
  if (document.activeElement !== input) {
    input.value = state.tricks_needed;
  }
}

// Renders, under a defender's seat, the odds (from the same Monte Carlo
// samples used for the trick suggestions) of each still-uncertain card
// being in THIS seat's hand specifically -- pctKey picks which side of each
// holdings entry ("west_pct" or "east_pct") this panel shows. Uses the same
// card icon + colored percentage badge as the expected-tricks/make-%
// display on North/South's own hand, for a consistent look.
function renderHoldingProbabilities(containerId, holdings, pctKey) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";
  if (!holdings.length) {
    container.hidden = true;
    return;
  }
  container.hidden = false;

  const title = document.createElement("div");
  title.className = "odds-title";
  title.textContent = "Odds of holding each card";
  container.appendChild(title);

  const wrap = document.createElement("div");
  const byCard = new Map(holdings.map((h) => [h.card, h]));
  renderSuitRows(
    wrap,
    holdings.map((h) => h.card),
    (el, cardStr) => {
      const pct = byCard.get(cardStr)[pctKey];
      const badge = document.createElement("div");
      badge.className = "odds-badge";
      badge.style.background = Suggestions.colorForMakePct(pct);
      badge.textContent = `${Math.round(pct)}%`;
      el.appendChild(badge);
    },
    { square: true }
  );
  container.appendChild(wrap);
}

function hideOddsPanels() {
  document.getElementById("odds-west").hidden = true;
  document.getElementById("odds-east").hidden = true;
}

// Injects an expected-remaining-count badge right after each suit's
// symbol in a hand-summary panel (#summary-west/#summary-east), once
// simulation results are available -- sideKey picks which half of each
// SuitLengthStatsModel entry applies ("west" or "east"). Badges are
// cleared and rebuilt each call; renderSummary's own renderSuitRows call
// already clears them on every fresh render (it rebuilds the row
// structure from scratch), so this only needs to add them back once
// fresh stats arrive from fetchSuggestions -- no separate cleanup here
// needed for the "position changed, stats are now stale" case.
function updateSuitExpectedCounts(containerId, suitStats, sideKey) {
  const container = document.getElementById(containerId);
  // Without this, calling this again (e.g. after "Simulate more") appended
  // a second badge right after the label instead of replacing the first --
  // reported as "gets reposted instead of updated."
  container.querySelectorAll(".suit-expected-count").forEach((el) => el.remove());
  const bySuit = new Map(suitStats.map((s) => [s.suit, s]));
  container.querySelectorAll(".suit-row[data-suit]").forEach((row) => {
    const stat = bySuit.get(row.dataset.suit);
    if (!stat) return;
    const expected = sideKey === "west" ? stat.west_expected : stat.east_expected;
    const distribution = sideKey === "west" ? stat.west_distribution : stat.east_distribution;

    const badge = document.createElement("span");
    badge.className = "suit-expected-count";
    badge.textContent = expected.toFixed(2);

    // Same CSS-only :hover-reveal pattern as .trick-chip's history
    // popover, but with pointer-events:none on the popover itself: it's
    // stacked directly above other suit rows, and without this, moving
    // the mouse onto the (visually overlapping) popover kept it
    // "hovered" instead of letting hover pass through to whatever row is
    // actually underneath -- confirmed directly, this was reported as
    // "the popup doesn't disappear when moving to a different row."
    const popover = document.createElement("div");
    popover.className = "suit-expected-popover";
    Object.keys(distribution)
      .map(Number)
      .sort((a, b) => a - b)
      .forEach((length) => {
        const line = document.createElement("div");
        line.textContent = `${length} card${length === 1 ? "" : "s"}: ${distribution[length].toFixed(1)}%`;
        popover.appendChild(line);
      });
    badge.appendChild(popover);

    row.querySelector(".suit-row-label").after(badge);
  });
}

// Sizes the compass's West/East columns to the widest suit row actually on
// screen right now (summary, odds, or record-card grid) -- uncapped, so no
// card is ever squished or forced to scroll to fit. West and East always
// get the SAME width (the max of both sides), so they stay symmetric even
// when their content differs; .compass-wrapper (a flex container around
// .compass) keeps the whole compass horizontally centered on the page even
// when it's wide enough to exceed the viewport, instead of the excess
// spilling out to just one side the way plain block/grid overflow would.
function updateCompassColumnWidth() {
  const containerIds = [
    "summary-west", "summary-east",
    "odds-west", "odds-east",
    "record-grid-west", "record-grid-east",
  ];
  let maxWidth = 0;
  containerIds.forEach((id) => {
    const el = document.getElementById(id);
    // offsetParent is null both when the element itself is hidden and when
    // an ancestor is (e.g. record-grid-west's own .hidden is never set --
    // only its parent .record-panel's is -- so checking el.hidden alone
    // would still measure stale leftover content from the last time it was
    // active).
    if (!el || el.offsetParent === null) return;
    el.querySelectorAll(".suit-row").forEach((row) => {
      maxWidth = Math.max(maxWidth, row.scrollWidth);
    });
  });
  const columnWidth = Math.max(130, maxWidth + 24);
  document.querySelector(".compass").style.setProperty("--seat-column-width", `${columnWidth}px`);
}

function renderAll(state) {
  const eastPlayed = state.play_history.filter((p) => p.seat === "E").map((p) => p.card);
  const westPlayed = state.play_history.filter((p) => p.seat === "W").map((p) => p.card);

  renderBanner(state);
  renderHand("hand-north", state.north_hand, "N", state);
  renderHand("hand-south", state.south_hand, "S", state);
  renderSummary(
    "summary-east", state.east_known, eastPlayed, state.east_remaining,
    trickNumbersForSeat(state.play_history, "E")
  );
  renderSummary(
    "summary-west", state.west_known, westPlayed, state.west_remaining,
    trickNumbersForSeat(state.play_history, "W")
  );
  hideOddsPanels(); // re-populated by fetchSuggestions when it's N/S's turn
  lastSuggestions = [];
  lastHandContainerId = null;
  renderCenterTrick(state);
  renderTricksRow(state);
  renderRecordPanel(state);
  renderResult(state);
  updateHistoryButtons(state);
  updateTricksNeededInput(state);

  Object.values(SEAT_DIV_ID).forEach((id) => document.getElementById(id).classList.remove("on-turn"));
  if (!state.is_complete) {
    document.getElementById(SEAT_DIV_ID[state.curplayer]).classList.add("on-turn");
  }
  updateCompassColumnWidth();
}

function fetchSuggestions(handContainerId, maxAttempts, accumulate) {
  const requestId = ++suggestionRequestId;
  const stillCurrent = () => requestId === suggestionRequestId;
  // Cleared immediately, not left showing until the new result arrives --
  // "Simulate more" calls this directly (not through renderAndMaybeSuggest,
  // which already clears it for a fresh play), so without this the old
  // "no deals satisfied..." warning stayed on screen for the whole rerun
  // even once the underlying issue was gone.
  showSampleWarning(null);

  Api.pollSuggestions(
    gameId,
    (completed, total) => showProgress(completed, total),
    (suggestions, warning, holdingProbabilities, sampleCount, suitLengthStats) => {
      hideProgress();
      lastSuggestions = suggestions;
      lastHandContainerId = handContainerId;
      Suggestions.applyBadges(document.getElementById(handContainerId), suggestions, highlightCriterion);
      showSampleWarning(warning);
      renderHoldingProbabilities("odds-west", holdingProbabilities || [], "west_pct");
      renderHoldingProbabilities("odds-east", holdingProbabilities || [], "east_pct");
      updateSuitExpectedCounts("summary-west", suitLengthStats || [], "west");
      updateSuitExpectedCounts("summary-east", suitLengthStats || [], "east");
      showSimulationInfo(sampleCount, () => fetchSuggestions(handContainerId, BOOSTED_MAX_ATTEMPTS, true));
      updateCompassColumnWidth(); // the odds panels just appeared/changed, possibly widening the widest row
    },
    (err) => {
      hideProgress();
      console.error("failed to fetch suggestions", err);
    },
    stillCurrent,
    maxAttempts,
    accumulate
  );
}

let autoplaySingletons = true; // matches the checkbox's default-checked state in index.html

// allowAutoplay=false is used after undo/redo: landing back on a forced
// position (the same one that triggered an autoplay in the first place)
// shouldn't immediately autoplay it again -- that would make undoing an
// autoplayed card a no-op. Autoplay only fires for genuinely new positions
// reached by playing a card (or by turning the checkbox on).
function renderAndMaybeSuggest(state, allowAutoplay = true) {
  renderAll(state);
  showSampleWarning(null);
  hideProgress();
  hideSimulationInfo(); // re-shown by fetchSuggestions once the new fetch completes

  if (allowAutoplay && !state.is_complete && autoplaySingletons && state.current_turn_options.length === 1) {
    // Forced play (a true singleton, or the only card still possible given
    // what's known/played) -- no decision to make, so skip straight to
    // playing it rather than running a simulation (or waiting for a manual
    // click) for a choice that isn't actually a choice.
    playCard(state.curplayer, state.current_turn_options[0]);
    return;
  }

  if (state.is_complete || (state.curplayer !== "N" && state.curplayer !== "S")) return;

  const handContainerId = state.curplayer === "N" ? "hand-north" : "hand-south";
  fetchSuggestions(handContainerId);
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
    .then((state) => renderAndMaybeSuggest(state, false))
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't do that: ${detail}`);
    });
}

document.getElementById("autoplay-singletons-checkbox").addEventListener("change", (e) => {
  autoplaySingletons = e.target.checked;
  if (autoplaySingletons) {
    Api.getState(gameId).then(renderAndMaybeSuggest);
  }
});

document.getElementById("undo-card-button").addEventListener("click", () => runHistoryAction(Api.undoCard));
document.getElementById("undo-trick-button").addEventListener("click", () => runHistoryAction(Api.undoTrick));
document.getElementById("redo-card-button").addEventListener("click", () => runHistoryAction(Api.redoCard));
document.getElementById("redo-trick-button").addEventListener("click", () => runHistoryAction(Api.redoTrick));

document.getElementById("tricks-needed-input").addEventListener("change", (e) => {
  const value = intOrDefault(e.target.value, null);
  suggestionRequestId++; // the make% for in-flight suggestions is now stale
  Api.setTricksNeeded(gameId, value)
    .then(renderAndMaybeSuggest)
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't update tricks needed: ${detail}`);
    });
});

// --- Mid-hand info editing: tighten a defender's constraints or pin a
// newly-inferred known card without restarting the hand. ---

function buildEditInfoPanel(seat, panel) {
  panel.innerHTML = "";
  const idPrefix = `edit-${seat.toLowerCase()}`;
  const loading = document.createElement("div");
  loading.textContent = "Loading current constraints...";
  panel.appendChild(loading);

  Api.getSeatInfo(gameId, seat)
    .then((info) => {
      panel.innerHTML = "";

      // Same fields as the setup form (suit lengths, HCP range, HCP-in-suit
      // rows, free text), pre-populated with what's already set for this
      // seat instead of starting blank -- namespaced under "edit-<seat>" so
      // these ids don't collide with the setup form's own "e"/"w" fields,
      // which stay in the DOM (just hidden) once a hand is underway.
      buildConstraintFields(panel, idPrefix, seat, info);

      const knownRow = document.createElement("div");
      knownRow.className = "known-cards-row";
      const knownLabel = document.createElement("label");
      knownLabel.textContent = "Known cards";
      const knownInput = document.createElement("input");
      knownInput.type = "text";
      knownInput.autocomplete = "off";
      knownInput.placeholder = "...";
      // Pre-filled with everything already pinned to this seat (kept in
      // sync with the setup form's own "known cards" field -- both read the
      // same ledger via GET .../seats/{seat}/info). Add more cards to pin
      // them too; existing ones can't be removed from here. Left blank
      // (for the placeholder to show) when nothing's pinned yet --
      // cardsToShorthand([]) returns "..." (one empty suit field per dot),
      // which was showing up as a literal typed-in value instead.
      if (info.known_cards.length) {
        knownInput.value = cardsToShorthand(info.known_cards);
      }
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
        const constraints = readConstraintFields(idPrefix);
        Api.updateSeatInfo(gameId, seat, constraints, [...knownResult.cards])
          .then((state) => {
            panel.hidden = true;
            renderAndMaybeSuggest(state);
          })
          .catch((err) => {
            const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
            errorEl.textContent = detail;
          });
      });
      panel.appendChild(saveButton);
    })
    .catch((err) => {
      panel.innerHTML = "";
      const errorEl = document.createElement("div");
      errorEl.className = "field-error";
      errorEl.textContent = `couldn't load current info: ${err.message}`;
      panel.appendChild(errorEl);
    });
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

document.getElementById("back-button").addEventListener("click", () => {
  const endedGameId = gameId;
  // Once the hand is actually complete, every card either defender held
  // has been played -- so their full, final hand (everything revealed by
  // play, which includes anything pinned mid-hand via Edit Info, not just
  // what was typed at setup) is exactly their entries in play_history.
  // Carrying that into the setup form's known-cards fields matters because
  // North/South's hands and the constraints are already left untouched
  // across "Back" (for replaying the same scenario to try a different
  // line). If the hand ISN'T complete yet (Back now works at any point,
  // not just at the end), there's no full reveal to carry forward, so the
  // originally-typed known-cards are left alone rather than being wiped
  // out with an empty/partial one.
  Api.getState(endedGameId)
    .then((state) => {
      if (!state.is_complete) return;
      const eastCards = state.play_history.filter((p) => p.seat === "E").map((p) => p.card);
      const westCards = state.play_history.filter((p) => p.seat === "W").map((p) => p.card);
      document.getElementById("e-known-cards").value = cardsToShorthand(eastCards);
      document.getElementById("w-known-cards").value = cardsToShorthand(westCards);
    })
    .catch((err) => console.error("couldn't carry known cards into the new hand form", err))
    .finally(() => {
      // Remember this game and exactly what the setup form looks like right
      // now, so "Start hand" can resume it instead of starting a genuinely
      // new one if nothing here actually gets changed -- Back only leaves
      // the play, it doesn't discard it.
      pausedGameId = endedGameId;
      pausedSnapshot = snapshotSetupFields();
      document.getElementById("table-view").hidden = true;
      document.getElementById("setup-view").hidden = false;
      gameId = null;
    });
});
