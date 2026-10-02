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

// --- Tabs: replaces the old branch-tree undo/redo (jump-to-any-node,
// abandoned-branch chips) as the way to keep two different lines of the
// same hand alive at once. Each tab is a fully independent backend Game
// (its own game_id, forked via Api.forkGame) -- undo/redo/play on one tab
// never affects another. Switching tabs re-fetches and re-renders that
// tab's own state exactly like a fresh game start.
//
// Declaring and Defense each get their OWN independent tab set -- starting
// a fresh hand in one mode (TableView.startFresh) only ever resets THAT
// mode's own tabs, never the other's, and switching modes/resuming after
// Back (TableView.resume) just shows whichever set belongs to the mode
// being entered. `currentMode` tracks which set is "live" (rendered in
// #hand-tabs-bar / operated on by the tab functions below) at any moment.
const MAX_TABS = 10;
function newTabModeState() {
  // tabs: [{gameId, number, name, maxColumnWidth}] -- number is fixed at
  // creation order and never reused; name is null until the user renames
  // it (double-click), in which case the tab shows `name` instead of
  // "Tab N". maxColumnWidth is this tab's own latched --seat-column-width
  // floor (see updateCompassColumnWidth) -- kept per-tab, not global, so
  // switching to a tab with genuinely narrower content doesn't inherit a
  // wider one's leftover floor.
  // closedStack: same shape, most-recently-closed last -- reopenable via
  // reopenClosedTab, capped at MAX_TABS (beyond that the oldest entry's
  // backend game is actually freed, not just hidden). selected/
  // selectionAnchor: transient multi-select state (Shift+click a range) --
  // never persisted, cleared by any action that changes the tab count or
  // order (indices would otherwise go stale).
  return { tabs: [], activeIndex: 0, nextNumber: 1, closedStack: [], selected: new Set(), selectionAnchor: null };
}
const tabState = { declaring: newTabModeState(), defense: newTabModeState() };
let currentMode = null; // "declaring" | "defense" -- whichever mode #table-view is currently showing

function currentTabs() {
  return tabState[currentMode];
}

function tabLabel(tab) {
  return tab.name || `Tab ${tab.number}`;
}

// Extends/replaces the selection to the inclusive range between `anchor`
// and `index` (Shift+click) -- same convention as a file manager's
// multi-select, not a browser's own tab strip (which has no such
// feature): the range is purely a selection for bulk actions (currently
// just "close"), it does NOT switch which tab's position is displayed.
function selectTabRange(anchor, index) {
  const state = currentTabs();
  const [lo, hi] = anchor <= index ? [anchor, index] : [index, anchor];
  state.selected = new Set();
  for (let i = lo; i <= hi; i++) state.selected.add(i);
  renderTabBar();
}

let dragSourceIndex = null;

// Moves one tab to another position in the SAME mode's tab list (plain
// HTML5 drag-and-drop between .hand-tab buttons). Tracks the active tab
// by object reference (not index) across the splice so it stays the
// active one wherever it ends up; clears any multi-select, since a
// reorder invalidates whatever indices it referred to.
function reorderTab(from, to) {
  const state = currentTabs();
  if (from === to) return;
  const activeTab = state.tabs[state.activeIndex];
  const [moved] = state.tabs.splice(from, 1);
  state.tabs.splice(to, 0, moved);
  state.activeIndex = state.tabs.indexOf(activeTab);
  state.selected.clear();
  state.selectionAnchor = null;
  renderTabBar();
}

// Closes several tabs at once -- clicking any SELECTED tab's × when more
// than one is selected closes the whole selection, same as closeTab (one
// at a time, still capped-eviction via closedStack) just batched. Always
// leaves at least one tab open, even if the whole tab set was selected.
function closeTabs(indices) {
  const state = currentTabs();
  const uniqueSorted = [...new Set(indices)].sort((a, b) => a - b);
  const toClose = uniqueSorted.length >= state.tabs.length ? uniqueSorted.slice(1) : uniqueSorted;
  if (!toClose.length) return;

  const activeTab = state.tabs[state.activeIndex];
  const closingActive = toClose.includes(state.activeIndex);
  const firstClosedIndex = toClose[0];

  for (let i = toClose.length - 1; i >= 0; i--) {
    const [closed] = state.tabs.splice(toClose[i], 1);
    state.closedStack.push(closed);
  }
  while (state.closedStack.length > MAX_TABS) {
    Api.closeGame(state.closedStack.shift().gameId).catch(() => {});
  }
  state.selected.clear();
  state.selectionAnchor = null;

  if (!closingActive) {
    state.activeIndex = state.tabs.indexOf(activeTab);
    renderTabBar();
    return;
  }
  state.activeIndex = Math.min(firstClosedIndex, state.tabs.length - 1);
  gameId = state.tabs[state.activeIndex].gameId;
  suggestionRequestId++;
  Api.getState(gameId).then((s) => {
    renderTabBar();
    renderAndMaybeSuggest(s, false, false);
  });
}

function renderTabBar() {
  const state = currentTabs();
  const bar = document.getElementById("hand-tabs-bar");
  bar.innerHTML = "";
  state.tabs.forEach((tab, index) => {
    const tabEl = document.createElement("button");
    tabEl.type = "button";
    tabEl.className =
      "hand-tab" + (index === state.activeIndex ? " active" : "") + (state.selected.has(index) ? " selected" : "");
    tabEl.draggable = true;
    const labelSpan = document.createElement("span");
    labelSpan.className = "hand-tab-label";
    labelSpan.textContent = tabLabel(tab);
    tabEl.appendChild(labelSpan);
    tabEl.addEventListener("click", (e) => {
      if (e.shiftKey) {
        const anchor = state.selectionAnchor !== null ? state.selectionAnchor : state.activeIndex;
        state.selectionAnchor = anchor;
        selectTabRange(anchor, index);
        return;
      }
      const hadSelection = state.selected.size > 0;
      state.selected.clear();
      state.selectionAnchor = index;
      if (index === state.activeIndex) {
        if (hadSelection) renderTabBar();
        return;
      }
      switchToTab(index);
    });
    tabEl.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      startRenamingTab(index);
    });
    tabEl.addEventListener("dragstart", (e) => {
      dragSourceIndex = index;
      e.dataTransfer.effectAllowed = "move";
    });
    tabEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
    });
    tabEl.addEventListener("drop", (e) => {
      e.preventDefault();
      if (dragSourceIndex === null) return;
      const from = dragSourceIndex;
      dragSourceIndex = null;
      reorderTab(from, index);
    });
    if (state.tabs.length > 1) {
      const closeBtn = document.createElement("span");
      closeBtn.className = "hand-tab-close";
      closeBtn.textContent = "×";
      closeBtn.title = "Close this tab";
      closeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (state.selected.has(index) && state.selected.size > 1) closeTabs([...state.selected]);
        else closeTab(index);
      });
      tabEl.appendChild(closeBtn);
    }
    bar.appendChild(tabEl);
  });

  const duplicateButton = document.createElement("button");
  duplicateButton.type = "button";
  duplicateButton.className = "hand-tab-duplicate";
  duplicateButton.textContent = "+ Duplicate";
  duplicateButton.disabled = state.tabs.length >= MAX_TABS;
  duplicateButton.title = duplicateButton.disabled ? `Limit of ${MAX_TABS} tabs reached` : "Duplicate this tab's exact position into a new one";
  duplicateButton.addEventListener("click", duplicateTab);
  bar.appendChild(duplicateButton);
}

// Swaps a tab's label span for a text input, pre-filled with its current
// name (or blank, to type a fresh one over the default "Tab N"). Commits
// on blur or Enter, cancels on Escape; silently ignored if the trimmed
// result is empty (keeps whatever name/default it already had).
function startRenamingTab(index) {
  const state = currentTabs();
  const tab = state.tabs[index];
  const bar = document.getElementById("hand-tabs-bar");
  const tabEl = bar.querySelectorAll(".hand-tab")[index];
  const labelSpan = tabEl.querySelector(".hand-tab-label");
  const input = document.createElement("input");
  input.type = "text";
  input.className = "hand-tab-rename-input";
  input.maxLength = 20;
  input.value = tab.name || "";
  input.placeholder = `Tab ${tab.number}`;
  labelSpan.replaceWith(input);
  input.focus();
  input.select();

  let done = false;
  function commit() {
    if (done) return;
    done = true;
    const trimmed = input.value.trim().slice(0, 20);
    if (trimmed) tab.name = trimmed;
    renderTabBar();
  }
  function cancel() {
    if (done) return;
    done = true;
    renderTabBar();
  }
  input.addEventListener("blur", commit);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancel();
    }
  });
}

function resetTabs(mode, id, name) {
  currentMode = mode;
  tabState[mode] = {
    ...newTabModeState(),
    tabs: [{ gameId: id, number: 1, name: name || null, maxColumnWidth: 0 }],
    nextNumber: 2,
  };
  renderTabBar();
}

function switchToTab(index) {
  const state = currentTabs();
  if (index === state.activeIndex) return;
  suggestionRequestId++;
  Api.getState(state.tabs[index].gameId)
    .then((s) => {
      state.activeIndex = index;
      gameId = state.tabs[index].gameId;
      renderTabBar();
      renderAndMaybeSuggest(s, false, false);
    })
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't switch to that tab: ${detail}`);
    });
}

function duplicateTab() {
  const state = currentTabs();
  if (state.tabs.length >= MAX_TABS) return;
  // Inherits the source tab's own latched column-width floor (an exact
  // position fork should look visually identical right away, not narrower
  // until its own suggestions happen to repopulate it).
  const sourceMaxColumnWidth = state.tabs[state.activeIndex].maxColumnWidth || 0;
  suggestionRequestId++;
  Api.forkGame(gameId)
    .then((s) => {
      state.tabs.push({ gameId: s.game_id, number: state.nextNumber++, name: null, maxColumnWidth: sourceMaxColumnWidth });
      state.activeIndex = state.tabs.length - 1;
      gameId = s.game_id;
      renderTabBar();
      renderAndMaybeSuggest(s, false, false);
    })
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't duplicate this tab: ${detail}`);
    });
}

// A no-op if this is the last remaining tab -- there's always at least
// one. Moved to closedStack (capped at MAX_TABS -- see reopenClosedTab)
// rather than immediately freed on the backend, so Ctrl+Shift+T-style
// "reopen closed tab" can restore it exactly, undo/redo history and all;
// only actually evicted once the stack itself overflows. Just the
// single-tab case of closeTabs.
function closeTab(index) {
  if (currentTabs().tabs.length <= 1) return;
  closeTabs([index]);
}

// Restores the most recently closed tab (this mode's own -- closedStack
// is per-mode), appended at the end and made active, same as reopening a
// browser tab. A no-op if nothing's been closed, or if already at the cap.
function reopenClosedTab() {
  const state = currentTabs();
  if (!state.closedStack.length || state.tabs.length >= MAX_TABS) return;
  const restored = state.closedStack.pop();
  state.tabs.push(restored);
  state.activeIndex = state.tabs.length - 1;
  gameId = restored.gameId;
  suggestionRequestId++;
  Api.getState(gameId)
    .then((s) => {
      renderTabBar();
      renderAndMaybeSuggest(s, false, false);
    })
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't reopen that tab: ${detail}`);
    });
}

function switchToAdjacentTab(delta) {
  const state = currentTabs();
  if (state.tabs.length <= 1) return;
  const next = (state.activeIndex + delta + state.tabs.length) % state.tabs.length;
  switchToTab(next);
}

// Permanently frees every one of THIS mode's tabs (open and closed) --
// called when starting a genuinely new hand in this same mode. Never
// touches the other mode's own tab set.
function closeAllTabsSilently(mode) {
  const state = tabState[mode];
  [...state.tabs, ...state.closedStack].forEach((tab) => Api.closeGame(tab.gameId).catch(() => {}));
  tabState[mode] = newTabModeState();
}

// Keyboard shortcuts for tab management: Ctrl+T (new/duplicate tab),
// Ctrl+W (close current tab), Ctrl+Shift+T (reopen last closed),
// Ctrl+Tab/Ctrl+Shift+Tab (next/previous tab), and a digit key -- either
// bare (1-9, 0) or Ctrl+ (1-9, 0) -- jumps straight to that tab, 1 is the
// first, 0 the 10th. Ctrl+T/W/Shift+T/Tab are all shortcuts a REAL
// browser tab reserves for its own tab strip -- intercepted before any
// page JS ever sees the keydown -- so they can only ever fire in the
// packaged desktop app's own pywebview/WebView2 window (desktop_app.py),
// which has no browser tab strip of its own to reserve them for; in an
// ordinary browser tab this listener is simply never reached for those
// keys (Ctrl+1-9/0 specifically are ALSO reserved there, for the
// browser's own "jump to tab N"/zoom-reset, so the bare-digit form is
// the one actually usable in an ordinary browser tab). Skipped entirely
// while a text field/textarea/select/contenteditable has focus (so it
// never hijacks ordinary typing, e.g. into a constraints field) and
// while #table-view itself isn't showing (no tabs to act on outside a
// hand).
function isTypingTarget(el) {
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

// `key` is 1-9 or 0 (0 = the 10th tab) -- switches to it if that many
// tabs exist, otherwise does nothing (no error, just no-op).
function switchToTabByDigit(key) {
  const index = key === "0" ? 9 : Number(key) - 1;
  if (index < currentTabs().tabs.length) switchToTab(index);
}

document.addEventListener("keydown", (e) => {
  if (e.altKey || e.metaKey) return;
  if (isTypingTarget(document.activeElement)) return;
  if (document.getElementById("table-view").hidden) return;

  if (/^[0-9]$/.test(e.key)) {
    e.preventDefault();
    switchToTabByDigit(e.key);
    return;
  }
  if (!e.ctrlKey) return;

  const key = e.key.toLowerCase();
  if (key === "t") {
    e.preventDefault();
    if (e.shiftKey) reopenClosedTab();
    else duplicateTab();
    return;
  }
  if (key === "w") {
    e.preventDefault();
    closeTab(currentTabs().activeIndex);
    return;
  }
  if (e.key === "Tab") {
    e.preventDefault();
    switchToAdjacentTab(e.shiftKey ? -1 : 1);
  }
});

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
// Reads whichever button settings.js already marked `.active` (a general
// preference persisted across sessions -- see settings.js's own comment
// on why it can't just call .click() at its own, earlier point in script
// load order), falling back to "tricks" if nothing was ever saved.
let highlightCriterion = document.querySelector("#highlight-toggle .toggle-option.active").dataset.value;
let lastSuggestions = [];
let lastHandContainerId = null;
// The current game's two unknown seats, refreshed every renderAll -- used
// by fetchSuggestions to know which odds/summary panels to populate
// without needing the full state passed through.
let lastUnknownSeats = [];

// Caches the last COMPLETED suggestion result per game_id (one entry per
// tab, since each tab is its own game_id) -- so switching back to a tab
// redisplays what was already computed for its current position instead
// of re-running the simulation. Deleted the moment that tab's OWN
// position actually changes (a real play/undo/redo/jump), since a cached
// result only ever describes one specific position; the fetch that
// follows repopulates it once done. A cache miss (a brand-new tab, or one
// whose earlier fetch was abandoned by switching away before it
// finished) just falls back to an ordinary fetch.
const suggestionCacheByGame = new Map();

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
    try {
      localStorage.setItem("bridge-engine:highlight-toggle", highlightCriterion);
    } catch (e) {
      // private window, disabled storage, etc. -- fine to just not persist
    }
    reapplyHighlight();
  });
});

// Sets the highlight criterion (and the toggle's own visual state)
// WITHOUT persisting it as the user's general preference the way actually
// clicking the toggle does -- used by each setup form's "Try example"
// button, which wants that specific scenario to highlight by make/set
// chance (the most relevant criterion for "can you find the line that
// makes/sets this contract") regardless of whatever criterion the user has
// generally chosen, without silently overwriting that stored preference
// out from under them.
function setHighlightCriterionTemporarily(value) {
  document.querySelectorAll("#highlight-toggle .toggle-option").forEach((b) => {
    b.classList.toggle("active", b.dataset.value === value);
  });
  highlightCriterion = value;
  reapplyHighlight();
}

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

// Builds a single trick chip: `cards` is always exactly 4 {seat, card}
// entries here (renderTricksRow already filters out any trailing partial
// chunk), in play order -- cards[0] is whoever led, marked with a small
// dot beside their card. `winnerSeatOverride` (optional) skips
// trickWinnerSeat's own card-string parsing entirely -- needed by a
// caller (e.g. Suit Combos' single-suit trick history) whose cards all
// share one cosmetic placeholder suit letter and can include a void,
// neither of which trickWinnerSeat's real led-suit/trump logic was
// written to handle. `compact` (also for Suit Combos) hides the suit
// symbol, matching its live center-trick's own compact card rendering --
// the suit there is a meaningless placeholder, so showing it would just
// be noise.
function buildOneChip(cards, label, isFuture, trump, onClick, extraClass, winnerSeatOverride, compact) {
  const chip = document.createElement("div");
  chip.className = "trick-chip" + (isFuture ? " trick-chip-future" : "") + (extraClass ? ` ${extraClass}` : "");
  chip.textContent = label;

  const winnerSeat = winnerSeatOverride !== undefined ? winnerSeatOverride : cards.length === 4 ? trickWinnerSeat(cards, trump) : null;
  const popover = document.createElement("div");
  popover.className = "trick-popover";
  const grid = document.createElement("div");
  grid.className = "trick-popover-grid";
  cards.forEach(({ seat, card }, index) => {
    const slot = document.createElement("div");
    slot.className = `trick-slot trick-slot-${seat}`;
    const cardEl = renderCardElement(card, compact);
    if (seat === winnerSeat) cardEl.classList.add("trick-winner");
    slot.appendChild(cardEl);
    if (index === 0) {
      const leaderDot = document.createElement("span");
      leaderDot.className = "trick-leader-dot";
      leaderDot.title = "Led this trick";
      slot.appendChild(leaderDot);
    }
    grid.appendChild(slot);
  });
  popover.appendChild(grid);
  chip.appendChild(popover);

  chip.addEventListener("click", onClick);
  return chip;
}

// One chip per trick (past, solid; future -- redo-reachable in this tab's
// own recorded history -- dashed) -- click to jump back/forward and
// replay from right before that trick's first card. No abandoned-branch
// chips underneath any more (see the module-level tab-bar comment above
// TableView): diverging with a different card now just discards the old
// line outright, and keeping two different lines alive at once is what
// "duplicate to new tab" is for instead.
function renderTricksRow(state) {
  const container = document.getElementById("tricks-row");
  container.innerHTML = "";
  const pastTricks = chunk(state.play_history, 4).filter((t) => t.length === 4);
  const futureTricks = chunk(state.future_path || [], 4).filter((t) => t.length === 4);
  const allTricks = [...pastTricks, ...futureTricks];

  allTricks.forEach((trick, idx) => {
    const isFuture = idx >= pastTricks.length;
    container.appendChild(buildOneChip(trick, String(idx + 1), isFuture, state.strain, () => jumpToTrick(idx)));
  });

  container.appendChild(buildJumpToLatestChip(!state.can_redo, jumpToLatest));
}

// The ">>" chip -- unlike the numbered chips (each built from a real
// trick's own cards, with a hover popover previewing them), this has no
// single trick to preview, so it's a much plainer element that just
// shares the numbered chips' own sizing/border for a consistent row.
// Disabled (not omitted) when there's nothing to jump to, matching how
// the Redo buttons handle the same "already at the latest position"
// case, rather than popping in/out of the row. Shared with Suit Combos'
// own trick-history row (suit_combo_tab.js's scRenderTrickHistory), which
// has the identical "chips only ever jump to a trick's own start" gap --
// onClick is passed in rather than hardcoded since the two modes jump via
// entirely different mechanisms (a backend call here, a plain client-side
// history-index restore there).
function buildJumpToLatestChip(disabled, onClick) {
  const chip = document.createElement("div");
  chip.className = "trick-chip jump-latest-chip" + (disabled ? " jump-latest-chip-disabled" : "");
  chip.textContent = ">>";
  chip.title = "Jump to the latest position";
  if (!disabled) chip.addEventListener("click", onClick);
  return chip;
}

// Jumps to the position right before trick `trickIndex`'s own first card --
// clicking a trick chip (past or future). Doesn't allow autoplay to
// immediately fire afterward: a manual jump is "let me look at this
// position," not "make a new move."
function jumpToTrick(trickIndex) {
  suggestionRequestId++;
  Api.jumpToTrick(gameId, trickIndex)
    .then((state) => renderAndMaybeSuggest(state, false))
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't jump there: ${detail}`);
    });
}

// Jumps to the furthest point this tab has ever reached -- the ">>" chip
// at the end of the trick-history row. Unlike jumpToTrick's numbered
// chips (each of which only ever targets the START of some trick, past
// or future), this reaches the true latest position even if it's
// mid-trick, e.g. after undoing a single card rather than a whole trick.
// Per-chip clicking a completed trick's own number jumps to BEFORE it,
// not after -- there was previously no way back to "wherever I actually
// was" short of clicking Redo repeatedly.
function jumpToLatest() {
  suggestionRequestId++;
  Api.jumpToLatest(gameId)
    .then((state) => renderAndMaybeSuggest(state, false))
    .catch((err) => {
      const detail = err.body && err.body.detail ? JSON.stringify(err.body.detail) : err.message;
      alert(`Couldn't jump there: ${detail}`);
    });
}

function renderRecordPanel(state) {
  // Iterates N/E/W unconditionally -- same seat list as hideOddsPanels
  // (South never has a record-panel element at all, since it's always the
  // real/known hand in every mode) -- not just
  // Object.keys(state.unknown_known_cards), which seat(s) are "unknown"
  // differs between Declaring (E/W) and Defense (declarer + partner, e.g.
  // W/N when West declares), and even within Defense depends on who's
  // actually declaring. A seat that WAS unknown and mid-recording in a
  // previous hand but isn't unknown at all in this one (e.g. East as
  // Declaring's own defender vs. Defense's tabled dummy) would otherwise
  // never get its stale, still-visible panel hidden here, since the old
  // per-unknown-seat-only loop simply never touched it again -- confirmed
  // directly: starting Defense's "Merrimac coup" example right after
  // leaving a Declaring hand mid-way through recording East's card left
  // "Record East's card" permanently stuck on screen over East's own
  // (fully known, tabled) dummy hand.
  ["N", "E", "W"].forEach((seat) => {
    const panel = document.getElementById(`record-panel-${seatSuffix(seat)}`);
    const isActive = !state.is_complete && state.curplayer === seat && seat in state.unknown_known_cards;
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
  const contentWidth = Math.max(130, maxWidth + 24);
  // Latched to the widest this SAME tab has ever needed, not just whatever
  // happens to be on screen this instant -- otherwise the column visibly
  // snapped narrower the moment the odds-of-holding panel disappeared
  // (e.g. right after undoing back to a non-suggestible seat's turn) and
  // could later snap wide again, a jarring flash confirmed directly via
  // instrumentation (479px -> 278px in one frame on undo). Growing is still
  // instant (a wider panel appearing should size up immediately); only
  // shrinking back down is suppressed, and only for the rest of this
  // specific tab's own life -- a genuinely different tab (or a fresh hand)
  // starts its own floor from scratch via resetTabs/duplicateTab.
  const activeTab = currentMode && tabState[currentMode].tabs[tabState[currentMode].activeIndex];
  let columnWidth = contentWidth;
  if (activeTab) {
    activeTab.maxColumnWidth = Math.max(activeTab.maxColumnWidth || 0, contentWidth);
    columnWidth = activeTab.maxColumnWidth;
  }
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

  hideOddsPanels(); // re-populated by applySuggestionResult when it's a suggestible seat's turn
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

// Applies an already-computed suggestion result to the UI -- shared by a
// fresh fetch's own onDone and by redisplaying a cached one on tab
// switch, so both end up looking identical.
function applySuggestionResult({ suggestions, warning, holdingProbabilities, sampleCount, suitLengthStats, handContainerId }) {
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
}

function fetchSuggestions(handContainerId, maxAttempts, accumulate) {
  const requestId = ++suggestionRequestId;
  const stillCurrent = () => requestId === suggestionRequestId;
  const fetchedGameId = gameId; // captured now -- gameId itself may move on before this resolves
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
      const result = { suggestions, warning, holdingProbabilities, sampleCount, suitLengthStats, handContainerId };
      suggestionCacheByGame.set(fetchedGameId, result);
      applySuggestionResult(result);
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
//
// allowSuggest=false is used by every tab-bookkeeping action (switching,
// duplicating, closing, reopening) -- none of those reach a genuinely NEW
// position (the tab being shown was already sitting at whatever position
// it's at), so it redisplays whatever was already computed for it
// (suggestionCacheByGame) instead of re-running a fresh simulation; a
// genuine new position (allowSuggest=true, the default) invalidates that
// cache first, since it no longer describes the current position, and
// fetches fresh.
function renderAndMaybeSuggest(state, allowAutoplay = true, allowSuggest = true) {
  renderAll(state);
  showSampleWarning(null);
  hideProgress();
  hideSimulationInfo(); // re-shown once a fresh fetch (or a cache hit) redisplays results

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

  if (!allowSuggest) {
    const cached = suggestionCacheByGame.get(gameId);
    if (cached) {
      applySuggestionResult(cached);
      return;
    }
    // Cache miss (a brand-new tab, or one whose earlier fetch was
    // abandoned by switching away before it finished) -- fall through to
    // an ordinary fetch below.
  } else {
    suggestionCacheByGame.delete(gameId);
  }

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
// "Reset" just jumps this tab back to the very start (trick 0) -- like any
// other jump, it never actually discards anything, so the old line is
// still there to redo back into afterward if the confirm was a mistake.
document.getElementById("reset-deal-button").addEventListener("click", () => {
  if (!confirm("Reset deal?")) return;
  jumpToTrick(0);
});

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

      // "Known cards" first, matching the setup form's own field order.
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
      // same ledger via GET .../seats/{seat}/info). Saving makes this field
      // the seat's full set of pinned cards: add cards to pin them, delete
      // cards to un-pin them (already-PLAYED cards stay). Left blank
      // (for the placeholder to show) when nothing's pinned yet --
      // cardsToShorthand([]) returns "..." (one empty suit field per dot),
      // which was showing up as a literal typed-in value instead.
      if (info.known_cards.length) {
        knownInput.value = cardsToShorthand(info.known_cards);
      }
      knownRow.append(knownLabel, knownInput);
      panel.appendChild(knownRow);

      // Same fields as the setup form (suit lengths, HCP range, HCP-in-suit
      // rows, free text), pre-populated with what's already set for this
      // seat instead of starting blank -- namespaced under "edit-<seat>" so
      // these ids don't collide with the setup form's own "e"/"w" fields,
      // which stay in the DOM (just hidden) once a hand is underway.
      buildConstraintFields(panel, idPrefix, seat, info);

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
  // Resuming a paused hand after Back, with nothing changed on the setup
  // form -- tabs are left exactly as they were (Back never touched them).
  // `mode` ("declaring"/"defense") selects which mode's own tab set to
  // show; it's always the same mode the paused hand itself belongs to.
  resume(mode, id, state) {
    currentMode = mode;
    gameId = id;
    document.getElementById("setup-view").hidden = true;
    document.getElementById("table-view").hidden = false;
    renderTabBar();
    renderAndMaybeSuggest(state);
  },
  // A genuinely new hand (either mode's very first one, or one started
  // after changing a setup parameter) -- discards every existing tab of
  // THIS SAME mode (never the other mode's), down to a fresh "Tab 1" for
  // the new game_id. `tabName` (optional) names that first tab immediately
  // instead of leaving it as the default "Tab 1" -- used by each setup
  // form's "Try example" button to title the tab after the scenario (e.g.
  // "Merrimac coup") rather than a generic number.
  startFresh(mode, id, state, tabName) {
    closeAllTabsSilently(mode);
    resetTabs(mode, id, tabName);
    gameId = id;
    document.getElementById("setup-view").hidden = true;
    document.getElementById("table-view").hidden = false;
    renderAndMaybeSuggest(state);
  },
  // The tab game_ids belonging to ONE mode specifically (not whichever is
  // currently active) -- setup.js/defense.js each only ever need to know
  // about their own mode's tabs, to decide whether starting a changed hand
  // there would discard anything.
  getTabGameIds(mode) {
    return tabState[mode].tabs.map((t) => t.gameId);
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
