// Decorates rendered card elements with the per-card suggestion numbers
// (expected tricks / % making the contract) returned by the backend's
// Monte Carlo double-dummy simulation.

const Suggestions = (() => {
  function colorForMakePct(pct) {
    if (pct >= 66) return "var(--make-high)";
    if (pct >= 33) return "var(--make-mid)";
    return "var(--make-low)";
  }

  // handContainer: a DOM node containing .card elements with data-card set.
  // suggestions: [{card, avg_tricks, make_pct}, ...] from the suggestions
  // stream's final "done" message.
  function applyBadges(handContainer, suggestions) {
    if (!suggestions.length) return;
    const byCard = new Map(suggestions.map((s) => [s.card, s]));
    const bestAvgTricks = Math.max(...suggestions.map((s) => s.avg_tricks));
    const EPS = 1e-9;

    handContainer.querySelectorAll(".card[data-card]").forEach((el) => {
      const s = byCard.get(el.dataset.card);
      if (!s) return;
      const badge = document.createElement("div");
      badge.className = "badge";
      badge.style.background = colorForMakePct(s.make_pct);
      badge.textContent = `${s.avg_tricks.toFixed(1)} · ${Math.round(s.make_pct)}%`;
      el.appendChild(badge);
      if (s.avg_tricks >= bestAvgTricks - EPS) {
        el.classList.add("recommended");
      }
    });
  }

  return { applyBadges };
})();
