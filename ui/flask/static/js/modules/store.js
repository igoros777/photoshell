// A small observable store for the workspace UI, with safe persistence.
//
// createStore(initial, {storage, key, persist, allowed}) -> {get, set, subscribe}
// - persist: keys saved to storage[key] as JSON after every set()
// - stored values are used only when their type matches the default's
//   (arrays must be arrays) and, for keys in ``allowed``, when the value is
//   one of the allowed ones, so old, hand-edited or corrupt storage can
//   never break the page: it just falls back to the defaults.

function sameType(value, fallback) {
  if (Array.isArray(fallback)) return Array.isArray(value);
  if (fallback === null) return true;
  return typeof value === typeof fallback && !Array.isArray(value) && value !== null;
}

function equal(a, b) {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

export function createStore(initial, { storage = null, key = "photoshell.ui.v1", persist = [], allowed = {} } = {}) {
  let state = { ...initial };
  const listeners = new Set();

  if (storage && persist.length) {
    try {
      const raw = storage.getItem(key);
      const saved = raw ? JSON.parse(raw) : null;
      if (saved && typeof saved === "object" && !Array.isArray(saved)) {
        for (const k of persist) {
          if (!(k in saved && k in initial && sameType(saved[k], initial[k]))) continue;
          if (allowed[k] && !allowed[k].includes(saved[k])) continue;
          state[k] = saved[k];
        }
      }
    } catch (e) {
      // corrupt or unavailable storage: keep the defaults
    }
  }

  function save() {
    if (!storage || !persist.length) return;
    const out = {};
    for (const k of persist) out[k] = state[k];
    try {
      storage.setItem(key, JSON.stringify(out));
    } catch (e) {
      // full or denied storage: the UI keeps working without persistence
    }
  }

  return {
    get() {
      return state;
    },
    set(patch) {
      const changed = Object.keys(patch).filter((k) => !equal(state[k], patch[k]));
      if (!changed.length) return;
      state = { ...state, ...patch };
      if (changed.some((k) => persist.includes(k))) save();
      for (const { keys, fn } of [...listeners]) {
        if (keys === null || changed.some((k) => keys.includes(k))) fn(state, changed);
      }
    },
    subscribe(keys, fn) {
      const entry = { keys, fn };
      listeners.add(entry);
      return () => listeners.delete(entry);
    },
  };
}
