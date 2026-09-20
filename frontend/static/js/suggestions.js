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
  // stream's final "done" message. Rendered as two corner badges on the
  // card: expected tricks bottom-left, make % bottom-right. Clears any
  // badges from a previous call first (e.g. a "simulate more" re-render
  // reusing the same card elements), so they don't stack up.
  function applyBadges(handContainer, suggestions) {
    handContainer.querySelectorAll(".badge-tricks, .badge-pct").forEach((el) => el.remove());
    handContainer.querySelectorAll(".card.recommended").forEach((el) => el.classList.remove("recommended"));
    if (!suggestions.length) return;
    const byCard = new Map(suggestions.map((s) => [s.card, s]));
    const bestAvgTricks = Math.max(...suggestions.map((s) => s.avg_tricks));
    const EPS = 1e-9;

    handContainer.querySelectorAll(".card[data-card]").forEach((el) => {
      const s = byCard.get(el.dataset.card);
      if (!s) return;

      const tricksBadge = document.createElement("div");
      tricksBadge.className = "badge-tricks";
      tricksBadge.textContent = s.avg_tricks.toFixed(1);
      el.appendChild(tricksBadge);

      const pctBadge = document.createElement("div");
      pctBadge.className = "badge-pct";
      pctBadge.style.background = colorForMakePct(s.make_pct);
      pctBadge.textContent = `${Math.round(s.make_pct)}%`;
      el.appendChild(pctBadge);

      if (s.avg_tricks >= bestAvgTricks - EPS) {
        el.classList.add("recommended");
      }
    });
  }

  return { applyBadges, colorForMakePct };
})();
