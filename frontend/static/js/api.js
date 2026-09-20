// Thin fetch wrapper for the backend API. All requests/responses use the
// plain ASCII card/seat/strain format the backend defines (e.g. "SA", "W").

const SUIT_SYMBOL = { S: "♠", H: "♥", D: "♦", C: "♣" };
const SUIT_ORDER = ["S", "H", "D", "C"];
const RANK_ORDER = ["A", "K", "Q", "J", "T", "9", "8", "7", "6", "5", "4", "3", "2"];
const SEAT_NAME = { N: "North", E: "East", S: "South", W: "West" };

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
function renderCardElement(cardStr) {
  const { suit, rank } = parseCard(cardStr);
  const el = document.createElement("div");
  el.className = "card " + (suit === "H" || suit === "D" ? "red" : "black");
  el.dataset.card = cardStr;
  const rankSpan = document.createElement("span");
  rankSpan.className = "rank";
  rankSpan.textContent = rank;
  const suitSpan = document.createElement("span");
  suitSpan.className = "suit";
  suitSpan.textContent = SUIT_SYMBOL[suit];
  el.appendChild(rankSpan);
  el.appendChild(suitSpan);
  return el;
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

  // Reads the newline-delimited-JSON suggestions stream, calling
  // onProgress(completed, total) for each progress line and
  // onDone(suggestions, warning) for the final line. Lets the UI show real
  // simulation progress instead of a blind wait.
  async function streamSuggestions(gameId, onProgress, onDone, onError) {
    try {
      const resp = await fetch(`/api/game/${gameId}/suggestions/stream`);
      if (!resp.ok) {
        onError(new Error(`suggestions failed (${resp.status})`));
        return;
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let newlineIndex;
        while ((newlineIndex = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, newlineIndex).trim();
          buffer = buffer.slice(newlineIndex + 1);
          if (!line) continue;
          const msg = JSON.parse(line);
          if (msg.type === "progress") onProgress(msg.completed, msg.total);
          else if (msg.type === "done") onDone(msg.suggestions, msg.warning);
          else if (msg.type === "error") onError(new Error(msg.message));
        }
      }
    } catch (err) {
      onError(err);
    }
  }

  return {
    validateConstraint: (seat, text) =>
      request("POST", "/api/constraints/validate", { seat, text }),

    setupGame: (payload) => request("POST", "/api/game/setup", payload),

    getState: (gameId) => request("GET", `/api/game/${gameId}/state`),

    playCard: (gameId, seat, card) =>
      request("POST", `/api/game/${gameId}/play`, { seat, card }),

    streamSuggestions,

    undoCard: (gameId) => request("POST", `/api/game/${gameId}/undo`, { scope: "card" }),
    undoTrick: (gameId) => request("POST", `/api/game/${gameId}/undo`, { scope: "trick" }),
    redoCard: (gameId) => request("POST", `/api/game/${gameId}/redo`, { scope: "card" }),
    redoTrick: (gameId) => request("POST", `/api/game/${gameId}/redo`, { scope: "trick" }),
  };
})();
