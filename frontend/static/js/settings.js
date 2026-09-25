// Persists a small set of general "preference" fields (simulation sample
// counts and the autoplay-singletons checkbox) across sessions via
// localStorage, so they don't reset to the form defaults every time the
// app starts. Deliberately does NOT persist hands, per-seat constraints,
// or contract info (level/strain/declarer/opening-leader) -- those
// describe whatever specific deal you're currently working on (or, for
// the contract fields, are just a common starting default -- 3NT -- not
// a remembered preference), and auto-filling them on a fresh launch would
// be surprising more often than useful.
//
// Restoring happens here as the FIRST tab-specific script (loaded right
// after api.js, before table.js/setup.js/opening_lead.js/defense.js) by
// writing directly onto each field's underlying value/checked property.

const SETTINGS_STORAGE_PREFIX = "bridge-engine:";

const PERSISTED_FIELDS = [
  { id: "num-samples", type: "value" },
  { id: "ol-num-samples", type: "value" },
  { id: "df-num-samples", type: "value" },
  { id: "autoplay-singletons-checkbox", type: "checked" },
];

function settingsStorageKey(id) {
  return `${SETTINGS_STORAGE_PREFIX}${id}`;
}

PERSISTED_FIELDS.forEach(({ id, type }) => {
  const el = document.getElementById(id);
  if (!el) return;
  let stored;
  try {
    stored = localStorage.getItem(settingsStorageKey(id));
  } catch (e) {
    return; // private window, disabled storage, etc. -- just skip persistence entirely
  }
  if (stored === null) return;
  if (type === "checked") {
    el.checked = stored === "true";
  } else {
    el.value = stored;
  }
});

// Event delegation on `document` (rather than one listener per field)
// picks up both plain <input> changes and the native <select>'s own
// "change" event, which initCustomSelect's setValue(..., true) dispatches
// with bubbles:true whenever the user picks a custom-dropdown option.
document.addEventListener("change", (e) => {
  const field = PERSISTED_FIELDS.find((f) => f.id === e.target.id);
  if (!field) return;
  const value = field.type === "checked" ? e.target.checked : e.target.value;
  try {
    localStorage.setItem(settingsStorageKey(field.id), String(value));
  } catch (err) {
    // private window, disabled storage, etc. -- fine to just not persist
  }
});

// The "highlight card with highest: expected tricks / make chance" toggle
// is a genuine general preference too (how you like suggestions
// displayed, not anything about a specific deal), but it's a plain
// button group (table.js's #highlight-toggle .toggle-option), not a
// native form control -- so it's restored/persisted separately from the
// generic PERSISTED_FIELDS list above. Only the `.active` class is
// applied here (table.js hasn't attached its own click listener yet at
// this point in script load order, so a real .click() would do nothing);
// table.js's own `highlightCriterion` reads whichever button already has
// `.active` at its own init time, same split-responsibility pattern the
// custom-select dropdowns already use elsewhere in this file.
try {
  const storedHighlight = localStorage.getItem(settingsStorageKey("highlight-toggle"));
  if (storedHighlight) {
    const target = document.querySelector(`#highlight-toggle .toggle-option[data-value="${storedHighlight}"]`);
    if (target) {
      document.querySelectorAll("#highlight-toggle .toggle-option").forEach((b) => b.classList.remove("active"));
      target.classList.add("active");
    }
  }
} catch (e) {
  // private window, disabled storage, etc.
}

// Dark mode: the actual theme was already applied (or not) by the inline
// <head> script before the stylesheet even loaded, to avoid a flash of
// the light theme -- this just syncs the toggle switch's own
// aria-checked/title to match (its thumb slides via a CSS rule keyed off
// aria-checked, and its two icons are static markup, not swapped), and
// wires up the click that flips it (and persists the choice) from here
// on.
function themeToggleUpdateButton(isDark) {
  const button = document.getElementById("theme-toggle-button");
  if (!button) return;
  button.setAttribute("aria-checked", isDark ? "true" : "false");
  button.title = isDark ? "Switch to light mode" : "Switch to dark mode";
}
themeToggleUpdateButton(document.documentElement.getAttribute("data-theme") === "dark");

const themeToggleButton = document.getElementById("theme-toggle-button");
if (themeToggleButton) {
  themeToggleButton.addEventListener("click", () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const next = isDark ? "light" : "dark";
    if (next === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    themeToggleUpdateButton(next === "dark");
    try {
      localStorage.setItem(settingsStorageKey("theme"), next);
    } catch (e) {
      // private window, disabled storage, etc. -- fine to just not persist
    }
  });
}
