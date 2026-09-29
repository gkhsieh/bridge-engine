// Switches between the setup view's mode tabs (Declaring / Opening Lead /
// Defense). Panels are toggled via the "hidden" attribute rather than
// rebuilt, so each tab's form fields are preserved when you switch away and
// back -- nothing is re-rendered or reset.
const TAB_SUBTITLES = {
  declaring: "Declaring analyzer",
  "opening-lead": "Opening lead analyzer",
  defense: "Defense analyzer",
  "suit-combos": "Suit combination analyzer",
  simulation: "Simulation",
};

document.querySelectorAll(".mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    const target = tab.dataset.tab;
    document.querySelectorAll(".mode-tab").forEach((t) => {
      const active = t === tab;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.hidden = panel.dataset.tabPanel !== target;
    });
    document.getElementById("app-subtitle").textContent = TAB_SUBTITLES[target] || "";
  });
});
