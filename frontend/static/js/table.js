// Renders the 4-seat table and drives the play loop. Which two (fixed)
// geographic seats play the "known" role (a real, clickable hand -- own
// cards, with suggestion badges only if that seat is also suggestible) vs
// the "unknown" role (a plain clickable grid of unaccounted-for cards, for
// recording what was actually played at the real table) is DATA-DRIVEN per
// game via state.known_hands/state.unknown_known_cards -- not hardcoded to
// N/S vs E/W. Declaring mode: known = {N,S}, both suggestible. Defense
// mode: known = {S, dummy} (dummy is E or W), only S is suggestible --
// declarer chooses dummy's card, not South. See trick_state.py's module
// docstring for the same generalization on the backend.

function seatSuffix(seat) {
  return SEAT_NAME[seat].toLowerCase();
}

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
// The current game's two unknown seats, refreshed every renderAll -- used
// by fetchSuggestions to know which odds/summary panels to populate
// without needing the full state passed through.
let lastUnknownSeats = [];

// Mirrors game.Game.setup's own seat-role formula: suggestions only ever
// run for South when someone else declares (a defender never chooses
// dummy's card -- declarer does), or for both known seats when South
// declares (declarer plays both their own hand and dummy's).
function suggestibleSeatsOf(state) {
  return state.declarer === "S" ? Object.keys(state.known_hands) : ["S"];
}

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

// Builds a single round chip: `cards` is up to 4 {seat, card} entries (a
// completed trick always has exactly 4; a branch's alt_cards can have
// fewer if the abandoned line was cut short right after diverging -- see
// Game.branch_points). Shared by the real trick chips and the branch-
// alternate chips below, since both need the identical number label,
// hover-reveal card popover, and click-to-jump behavior. `winnerSeatOverride`
// (optional) skips trickWinnerSeat's own card-string parsing entirely --
// needed by a caller (e.g. Suit Combos' single-suit trick history) whose
// cards all share one cosmetic placeholder suit letter and can include a
// void, neither of which trickWinnerSeat's real led-suit/trump logic
// was written to handle.
function buildOneChip(cards, label, isFuture, trump, onClick, extraClass, winnerSeatOverride) {
  const chip = document.createElement("div");
  chip.className = "trick-chip" + (isFuture ? " trick-chip-future" : "") + (extraClass ? ` ${extraClass}` : "");
  chip.textContent = label;

  const winnerSeat = winnerSeatOverride !== undefined ? winnerSeatOverride : cards.length === 4 ? trickWinnerSeat(cards, trump) : null;
  const popover = document.createElement("div");
  popover.className = "trick-popover";
  const grid = document.createElement("div");
  grid.className = "trick-popover-grid";
  cards.forEach(({ seat, card }) => {
    const slot = document.createElement("div");
    slot.className = `trick-slot trick-slot-${seat}`;
    const cardEl = renderCardElement(card);
    if (seat === winnerSeat) cardEl.classList.add("trick-winner");
    slot.appendChild(cardEl);
    grid.appendChild(slot);
  });
  popover.appendChild(grid);
  chip.appendChild(popover);

  chip.addEventListener("click", onClick);
  return chip;
}

// Closes the currently-open branch context menu (right-click "Delete this
// branch"), if any -- called both when opening a new one (only one open
// at a time) and on any outside click, mirroring the project's other
// click-to-dismiss popups (e.g. custom-select's own listbox).
let openBranchContextMenu = null;
function closeBranchContextMenu() {
  if (openBranchContextMenu) {
    openBranchContextMenu.remove();
    openBranchContextMenu = null;
  }
}
document.addEventListener("click", closeBranchContextMenu);
document.addEventListener("scroll", closeBranchContextMenu, true);

function showBranchContextMenu(x, y, onDelete) {
  closeBranchContextMenu();
  const menu = document.createElement("div");
  menu.className = "branch-context-menu";
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  const deleteItem = document.createElement("button");
  deleteItem.type = "button";
  deleteItem.className = "branch-context-menu-item";
  deleteItem.textContent = "Delete this branch";
  deleteItem.addEventListener("click", (e) => {
    e.stopPropagation();
    closeBranchContextMenu();
    onDelete();
  });
  menu.appendChild(deleteItem);
  document.body.appendChild(menu);
  openBranchContextMenu = menu;
}

// Builds one trick's whole column: the real chip on top, plus one row per
// abandoned branch from that trick (an old line left behind by undoing
// and playing something else instead -- see Game.branch_points) stacked
// directly under it. An earlier version marked a branch with a small
// corner dot/badge on the real chip instead, and later a plain second
// chip with the same "7" label as the original; per feedback neither was
// quite it -- this labels each branch distinctly ("7a", "7b", ...) so
// they're tellable apart at a glance, not just by stacking order, adds a
// small "L" companion chip that jumps straight to the LATEST card played
// down that branch (jump_node_id) instead of just resuming it from the
// fork, and makes each branch chip right-clickable to permanently
// discard it (see deleteBranch/showBranchContextMenu) instead of leaving
// every explored line reachable forever with no way to prune it.
//
// `trick` is the real trick's 4 {node_id, seat, card} entries. isFuture
// styles the real chip grayed-out and clicking still jumps there (a
// multi-step redo into that branch) -- jumping never discards anything, so
// this is always safe to click regardless of past/future. beforeNodeId is
// the node to jump to on click: the position right BEFORE this trick's
// first card (null for the very first trick), not after its last card --
// per feedback, clicking a trick should let you replay it, not just look
// back at the position right after it finished. branches: this trick's
// entries from state.branch_points (possibly several -- more than one old
// line can fork from the same trick), each {alt_cards, branch_node_id,
// jump_node_id}. A branch chip's own click jumps to branch_node_id, not
// the equivalent-of-beforeNodeId position -- that position is typically
// shared with the current line too (they fork FROM there), and jumping
// there can't make the abandoned branch (rather than whatever's currently
// active) the one previewed going forward; branch_node_id lands one card
// into the branch instead, which pins it unambiguously (see
// Game.branch_points for the full reasoning).
function buildTrickChip(trick, trickNumber, isFuture, beforeNodeId, trump, branches) {
  const column = document.createElement("div");
  column.className = "trick-chip-column";

  column.appendChild(
    buildOneChip(trick, String(trickNumber), isFuture, trump, () => jumpToNode(beforeNodeId))
  );

  (branches || []).forEach((branch, index) => {
    const label = branches.length > 1 ? `${trickNumber}${String.fromCharCode(97 + index)}` : String(trickNumber);
    const branchChip = buildOneChip(
      branch.alt_cards,
      label,
      true,
      trump,
      (e) => {
        e.stopPropagation();
        jumpToNode(branch.branch_node_id);
      },
      "trick-chip-branch"
    );
    branchChip.title = "Click to resume this abandoned line; right-click to delete it";
    branchChip.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      e.stopPropagation();
      showBranchContextMenu(e.clientX, e.clientY, () => deleteBranch(branch.branch_node_id));
    });

    const latestChip = document.createElement("button");
    latestChip.type = "button";
    latestChip.className = "trick-chip trick-chip-latest";
    latestChip.textContent = "L";
    latestChip.title = "Jump to the latest card played down this branch";
    latestChip.addEventListener("click", (e) => {
      e.stopPropagation();
      jumpToNode(branch.jump_node_id);
    });

    const row = document.createElement("div");
    row.className = "trick-chip-branch-row";
    row.appendChild(branchChip);
    row.appendChild(latestChip);
    column.appendChild(row);
  });

  return column;
}

function renderTricksRow(state) {
  const container = document.getElementById("tricks-row");
  container.innerHTML = "";
  const pastTricks = chunk(state.play_history, 4).filter((t) => t.length === 4);
  const futureTricks = chunk(state.future_path || [], 4).filter((t) => t.length === 4);
  const allTricks = [...pastTricks, ...futureTricks];

  const branchesByTrick = new Map();
  (state.branch_points || []).forEach((b) => {
    if (!branchesByTrick.has(b.trick_index)) branchesByTrick.set(b.trick_index, []);
    branchesByTrick.get(b.trick_index).push(b);
  });

  allTricks.forEach((trick, idx) => {
    const isFuture = idx >= pastTricks.length;
    const beforeNodeId = idx === 0 ? null : allTricks[idx - 1][3].node_id;
    container.appendChild(
      buildTrickChip(trick, idx + 1, isFuture, beforeNodeId, state.strain, branchesByTrick.get(idx))
    );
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

// Permanently discards one abandoned branch (see the branch-context-menu
// comment on buildTrickChip) -- unlike jumpToNode, this can genuinely
// fail in a way the user should hear about beyond "couldn't jump there"
// (e.g. it raced with some other action and the branch is now the current
// line), so it gets its own confirmation-then-request flow rather than
// reusing jumpToNode's.
function deleteBranch(nodeId) {
  if (!confirm("Delete this abandoned line? This can't be undone.")) return;
  suggestionRequestId++;
  Api.deleteBranch(gameId, nodeId)
    .then((state) => renderAndMaybeSuggest(state, false))
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't delete that branch: ${detail}`);
    });
}

function renderRecordPanel(state) {
  Object.keys(state.unknown_known_cards).forEach((seat) => {
    const panel = document.getElementById(`record-panel-${seatSuffix(seat)}`);
    const isActive = !state.is_complete && state.curplayer === seat;
    panel.hidden = !isActive;
    if (isActive) {
      renderSuitRows(document.getElementById(`record-grid-${seatSuffix(seat)}`), state.current_turn_options, (el, cardStr) => {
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
  // tricks_needed is always the target for the North/South partnership
  // specifically (see Game.tricks_needed): the contract's own make target
  // when N/S declares, or the defense's set target when E/W declares --
  // either way, "did NS reach it" is the one comparison that matters.
  const declarerIsNS = state.declarer === "N" || state.declarer === "S";
  const nsReachedTarget = state.ns_tricks_won >= state.tricks_needed;
  const scoreText = `NS ${state.ns_tricks_won} – EW ${state.ew_tricks_won}`;
  if (declarerIsNS) {
    banner.textContent = nsReachedTarget ? `Contract made! ${scoreText}` : `Down. ${scoreText}`;
  } else {
    banner.textContent = nsReachedTarget
      ? `Contract defeated! ${scoreText}`
      : `Contract made by declarer. ${scoreText}`;
  }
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

// Renders, under an unknown seat, the odds (from the same Monte Carlo
// samples used for the trick suggestions) of each still-uncertain card
// being in THIS seat's hand specifically -- `seat` picks which entry of
// each holding's pct_by_seat this panel shows. Uses the same card icon +
// colored percentage badge as the expected-tricks/make-% display on the
// known seats' own hands, for a consistent look.
function renderHoldingProbabilities(containerId, holdings, seat) {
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
      const pct = byCard.get(cardStr).pct_by_seat[seat];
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
  // South never plays the unknown role (see renderAll), so it has no
  // odds-panel element at all -- only N/E/W do.
  ["N", "E", "W"].forEach((seat) => {
    document.getElementById(`odds-${seatSuffix(seat)}`).hidden = true;
  });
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
function updateSuitExpectedCounts(containerId, suitStats, seat) {
  const container = document.getElementById(containerId);
  // Without this, calling this again (e.g. after "Simulate more") appended
  // a second badge right after the label instead of replacing the first --
  // reported as "gets reposted instead of updated."
  container.querySelectorAll(".suit-expected-count").forEach((el) => el.remove());
  const bySuit = new Map(suitStats.map((s) => [s.suit, s]));
  container.querySelectorAll(".suit-row[data-suit]").forEach((row) => {
    const stat = bySuit.get(row.dataset.suit);
    if (!stat) return;
    const expected = stat.expected_by_seat[seat];
    const distribution = stat.distribution_by_seat[seat] || {};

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
  // North's own summary/odds/record panels (when it's playing the unknown
  // role in defense mode) are deliberately NOT included here -- they have
  // no mirrored column to stay symmetric with (see the .seat-north CSS
  // comment), so they just size to their own content instead of feeding
  // --seat-column-width. hand-west/hand-east are included alongside their
  // seat's summary/odds/record variants since either one of West/East can
  // now be playing the "hand" (dummy) role instead, whose suit rows must
  // be sized in exactly the same way to avoid squishing.
  const containerIds = [
    "hand-west", "hand-east",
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
  const compass = document.querySelector(".compass");
  // Set on :root (document.documentElement), not .compass itself -- North's
  // odds panel (--seat-column-width, --north-odds-max-height) now lives
  // inside .history-controls, OUTSIDE the compass entirely (see the
  // .history-controls > .odds-panel CSS comment), so a var set on .compass
  // wouldn't be visible to it at all (CSS custom properties only inherit
  // to descendants of the element they're set on) -- confirmed directly
  // this silently fell back to each property's own default instead of the
  // real computed value. :root is an ancestor of both, so every var set
  // here stays visible to .compass's own descendants too.
  const root = document.documentElement;
  root.style.setProperty("--seat-column-width", `${columnWidth}px`);

  // North's odds/record panels (see the .seat-north CSS comment) are
  // capped to the compass's actual middle (1fr) grid track, so they never
  // spill sideways into West/East's boxes however wide --seat-column-width
  // just grew. Computed from the grid's own column math (total width minus
  // the two side columns and their gaps) rather than measuring center-
  // trick's own element -- center-trick sizes to its own (small) content
  // via justify-items:center and does NOT necessarily fill the full middle
  // track (which also holds North's and South's own, often wider, content
  // sharing the same grid column), so measuring it directly underestimated
  // the real available width and made the panel needlessly narrow/tall.
  const compassRect = compass.getBoundingClientRect();
  const columnGap = 32; // .compass's own `gap: 12px 32px`
  const middleWidth = compassRect.width - 2 * columnWidth - 2 * columnGap;
  root.style.setProperty("--north-panel-max-width", `${Math.max(160, middleWidth)}px`);

  // North's odds panel lives inside .history-controls (see the
  // .history-controls > .odds-panel CSS comment for why), but starts its
  // TOP a row higher, aligned with .highlight-control instead -- per
  // feedback, starting at .history-controls' own top left just enough
  // slack that the last suit row needed a scroll to reach, when the
  // .highlight-control row directly above is otherwise just empty space
  // above the buttons. --north-odds-top-offset shifts the panel up by
  // exactly the gap between the two rows' own top edges (however tall
  // .highlight-control happens to be, not a fixed guess), and the height
  // cap below is measured from that same higher starting point so the
  // no-overlap guarantee against the compass's West/East row still holds.
  const highlightRect = document.querySelector(".highlight-control").getBoundingClientRect();
  const controlsRect = document.querySelector(".history-controls").getBoundingClientRect();
  const topOffset = Math.max(0, controlsRect.top - highlightRect.top);
  root.style.setProperty("--north-odds-top-offset", `${topOffset}px`);

  // Caps how tall North's odds panel can grow before it would start
  // covering the compass's own West/East row below it. West's and East's
  // seat boxes share the same grid row, so either one's top edge is the
  // relevant boundary regardless of which side the panel is shifted
  // toward. Computed from actual page layout rather than a fixed guess,
  // since that gap depends on the page's own content above the compass.
  // Since the panel's WIDTH is already capped and wrapped (never overflows
  // sideways), overflow-y:auto here is safe -- it only ever scrolls
  // vertically in the rare case content doesn't fit the available gap,
  // never horizontally. No Math.max floor here: a floor can only force the
  // panel PAST the real available gap, breaking the no-overlap guarantee
  // on a short gap instead of just looking cramped.
  const sideRowTop = document.getElementById("seat-west").getBoundingClientRect().top;
  const oddsMargin = 12;
  const oddsMaxHeight = Math.max(0, sideRowTop - highlightRect.top - oddsMargin);
  root.style.setProperty("--north-odds-max-height", `${oddsMaxHeight}px`);
}

// South's label never changes ("South (you)", set once in index.html).
// North/East/West can each play either the known (dummy) or unknown
// (partner/declarer) role depending on the current game, so their labels
// are recomputed every render from state.dummy/state.declarer.
function updateSeatLabel(seat, state) {
  const el = document.getElementById(`seat-label-${seatSuffix(seat)}`);
  if (seat === state.dummy) {
    el.textContent = `${SEAT_NAME[seat]} (dummy)`;
  } else if (seat === state.declarer) {
    el.textContent = `${SEAT_NAME[seat]} (declarer)`;
  } else if (seat === "N") {
    el.textContent = "North (partner)"; // North, unknown: South's real teammate in defense mode
  } else {
    el.textContent = SEAT_NAME[seat]; // a plain unknown opponent (declaring mode's E/W)
  }
}

// "make_pct" is always the % chance South's own side (North/South) reaches
// its target -- in declaring mode that's making the contract, but in
// defense mode South's side is defending, so the same number means the
// chance of SETTING it instead. The toggle button's label follows suit so
// it's never shown as "make chance" while actually meaning the opposite.
function updateHighlightToggleLabel(state) {
  const declarerIsNS = state.declarer === "N" || state.declarer === "S";
  document.getElementById("highlight-toggle-make").textContent = declarerIsNS ? "make chance" : "set chance";
}

// North's odds panel anchors to whichever side DUMMY is on (opposite the
// declarer) -- see the CSS comment on .odds-panel-side-west/-east. In
// declaring mode dummy is North itself, so this class is simply never
// applied (North never shows its own odds panel then).
function updateOddsNorthSide(state) {
  const el = document.getElementById("odds-north");
  el.classList.remove("odds-panel-side-west", "odds-panel-side-east");
  if (state.dummy === "W") el.classList.add("odds-panel-side-west");
  else if (state.dummy === "E") el.classList.add("odds-panel-side-east");
}

function renderAll(state) {
  const knownSeats = new Set(Object.keys(state.known_hands));
  lastUnknownSeats = Object.keys(state.unknown_known_cards);

  renderBanner(state);
  updateHighlightToggleLabel(state);
  updateOddsNorthSide(state);

  // South is always the known, real hand -- rendered directly, never
  // toggled against a summary role the way N/E/W are (they can each play
  // either role depending on the current mode/declarer). Only the label
  // varies: when East declares, South is on lead for trick 1 (East's LHO)
  // instead of just defending on the side -- called out explicitly since
  // it's easy to miss that South leads at all in that case.
  document.getElementById("seat-label-south").textContent =
    state.declarer === "E" ? "South (you, opening leader)" : "South (you)";
  renderHand("hand-south", state.known_hands.S, "S", state);

  ["N", "E", "W"].forEach((seat) => {
    updateSeatLabel(seat, state);
    const isKnown = knownSeats.has(seat);
    const handDiv = document.getElementById(`hand-${seatSuffix(seat)}`);
    const summaryDiv = document.getElementById(`summary-${seatSuffix(seat)}`);
    const editWrap = document.querySelector(`#seat-${seatSuffix(seat)} .edit-info-wrap`);
    handDiv.hidden = !isKnown;
    summaryDiv.hidden = isKnown;
    if (editWrap) editWrap.hidden = isKnown;
    if (isKnown) {
      renderHand(`hand-${seatSuffix(seat)}`, state.known_hands[seat], seat, state);
    } else {
      const played = state.play_history.filter((p) => p.seat === seat).map((p) => p.card);
      renderSummary(
        `summary-${seatSuffix(seat)}`,
        state.unknown_known_cards[seat],
        played,
        state.unknown_remaining[seat],
        trickNumbersForSeat(state.play_history, seat)
      );
    }
  });

  hideOddsPanels(); // re-populated by fetchSuggestions when it's a suggestible seat's turn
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
      lastUnknownSeats.forEach((seat) => {
        renderHoldingProbabilities(`odds-${seatSuffix(seat)}`, holdingProbabilities || [], seat);
        updateSuitExpectedCounts(`summary-${seatSuffix(seat)}`, suitLengthStats || [], seat);
      });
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

// Read from the checkbox's own current DOM state, not hardcoded -- settings.js
// (loaded before this file) may have already restored a persisted
// unchecked preference by the time this line runs, and hardcoding true
// here would silently ignore that (box visibly unchecked, but autoplay
// still active until the user toggles it once).
let autoplayForced = document.getElementById("autoplay-singletons-checkbox").checked;

// True iff every currently-legal option is the same suit and their ranks
// form one unbroken run (e.g. ["CJ","CT","C9"] -- J,T,9 touching, nothing
// live between them) -- includes the trivial length-1 case (a true
// singleton). A gap (e.g. ["CK","CJ","C9"], missing Q and T) means there's
// a real decision to make -- which of those missing honors is still live
// affects which of K/J/9 is actually right to play -- so this deliberately
// does NOT try to check whether the gap cards have themselves already been
// played elsewhere; it only ever autoplays when nothing could possibly
// distinguish the options, never as a "probably fine" guess.
function allOptionsEqual(cardStrs) {
  if (cardStrs.length === 0) return false;
  const suit = cardStrs[0][0];
  if (!cardStrs.every((c) => c[0] === suit)) return false;
  const positions = cardStrs.map((c) => RANK_ORDER.indexOf(c[1])).sort((a, b) => a - b);
  for (let i = 1; i < positions.length; i++) {
    if (positions[i] - positions[i - 1] !== 1) return false;
  }
  return true;
}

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

  if (allowAutoplay && !state.is_complete && autoplayForced && allOptionsEqual(state.current_turn_options)) {
    // Forced play (a true singleton, or every remaining legal card is an
    // "equal" with nothing live between them) -- no real decision to make,
    // so skip straight to playing the lowest of them rather than running a
    // simulation (or waiting for a manual click) for a choice that isn't
    // actually a choice.
    const lowest = state.current_turn_options.reduce((worst, c) =>
      RANK_ORDER.indexOf(c[1]) > RANK_ORDER.indexOf(worst[1]) ? c : worst
    );
    playCard(state.curplayer, lowest);
    return;
  }

  if (state.is_complete || !suggestibleSeatsOf(state).includes(state.curplayer)) return;

  const handContainerId = `hand-${seatSuffix(state.curplayer)}`;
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
  autoplayForced = e.target.checked;
  if (!autoplayForced) return;
  // Only re-render (and thus only re-fetch suggestions) if turning this on
  // actually has something to do right now -- per feedback, simply
  // checking the box was needlessly re-running the simulation even when
  // the current position isn't a forced one at all, discarding whatever
  // suggestions were already showing for no reason.
  Api.getState(gameId).then((state) => {
    if (!state.is_complete && allOptionsEqual(state.current_turn_options)) {
      renderAndMaybeSuggest(state);
    }
  });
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
  ["N", "edit-info-toggle-north", "edit-info-panel-north"],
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
      // Declaring mode (setup.js) and defense mode (defense.js) each keep
      // their own paused-game/snapshot pair -- pausedGameId/pausedSnapshot
      // for declaring, dfPausedGameId/dfPausedSnapshot for defense -- so
      // each tab's own "Start hand" only ever resumes a game that actually
      // came from that same tab. Without this split, leaving a single
      // shared pausedGameId pointing at a just-ended defense game would let
      // the DECLARING tab's own "Start hand" silently "resume" it instead
      // of starting a new declaring hand, if the (unrelated) declaring form
      // happened to be untouched -- and vice versa.
      if (state.declarer === "S") {
        if (state.is_complete) {
          const eastCards = state.play_history.filter((p) => p.seat === "E").map((p) => p.card);
          const westCards = state.play_history.filter((p) => p.seat === "W").map((p) => p.card);
          document.getElementById("e-known-cards").value = cardsToShorthand(eastCards);
          document.getElementById("w-known-cards").value = cardsToShorthand(westCards);
        }
        // Remember this game and exactly what the setup form looks like
        // right now, so "Start hand" can resume it instead of starting a
        // genuinely new one if nothing here actually gets changed -- Back
        // only leaves the play, it doesn't discard it.
        pausedGameId = endedGameId;
        pausedSnapshot = snapshotSetupFields();
      } else {
        dfPausedGameId = endedGameId;
        dfPausedSnapshot = dfSnapshotSetupFields();
      }
    })
    .catch((err) => console.error("couldn't carry known cards into the new hand form", err))
    .finally(() => {
      document.getElementById("table-view").hidden = true;
      document.getElementById("setup-view").hidden = false;
      gameId = null;
    });
});
