// Persists a small set of general "preference" fields (sample counts, and
// the last-used contract level/strain/declarer/opening-leader) across
// sessions via localStorage, so they don't reset to the form defaults
// every time the app starts. Deliberately does NOT persist hands or
// per-seat constraints -- those describe whatever specific deal you're
// currently working on, not a general preference, and auto-filling them
// on a fresh launch would be surprising more often than useful.
//
// Restoring happens here as the FIRST tab-specific script (loaded right
// after api.js, before table.js/setup.js/opening_lead.js/defense.js) by
// writing directly onto each field's underlying value/checked property.
// For the custom-select dropdowns (contract level/strain/declarer/opening
// leader), that's enough on its own: setup.js/opening_lead.js/defense.js
// call initCustomSelect(...) on the underlying native <select> AFTER this
// runs, and initCustomSelect's own init-time sync (setValue(nativeSelect
// .value, false)) picks up the restored value automatically -- this file
// never needs to touch the visible dropdown UI itself.

const SETTINGS_STORAGE_PREFIX = "bridge-engine:";

const PERSISTED_FIELDS = [
  { id: "contract-level", type: "value" },
  { id: "contract-strain", type: "value" },
  { id: "on-lead", type: "value" },
  { id: "num-samples", type: "value" },
  { id: "ol-contract-level", type: "value" },
  { id: "ol-contract-strain", type: "value" },
  { id: "ol-num-samples", type: "value" },
  { id: "df-contract-level", type: "value" },
  { id: "df-contract-strain", type: "value" },
  { id: "df-declarer", type: "value" },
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
