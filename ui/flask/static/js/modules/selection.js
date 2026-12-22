// Which photos are selected in the grid. Pure: works on lists of
// {id, folder, missing} in visible order; never selects a missing photo
// (a catalog row whose file is gone can never be sent to a run).

export function createSelection() {
  let selected = new Set();
  let anchor = null;
  const listeners = [];

  function commit(next) {
    const same = next.size === selected.size && [...next].every((id) => selected.has(id));
    selected = next;
    if (!same) listeners.forEach((fn) => fn());
  }

  function selectable(items) {
    return items.filter((it) => !it.missing);
  }

  return {
    click(id, items, { shift = false, toggle = false } = {}) {
      const item = items.find((it) => it.id === id);
      if (!item || item.missing) return;
      if (shift && anchor !== null) {
        const from = items.findIndex((it) => it.id === anchor);
        const to = items.findIndex((it) => it.id === id);
        if (from !== -1 && to !== -1) {
          const [lo, hi] = from <= to ? [from, to] : [to, from];
          commit(new Set(selectable(items.slice(lo, hi + 1)).map((it) => it.id)));
          return;
        }
      }
      if (toggle) {
        const next = new Set(selected);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        anchor = id;
        commit(next);
        return;
      }
      anchor = id;
      commit(new Set([id]));
    },
    selectAll(items) {
      commit(new Set(selectable(items).map((it) => it.id)));
    },
    clear() {
      anchor = null;
      commit(new Set());
    },
    invert(items) {
      commit(new Set(selectable(items).filter((it) => !selected.has(it.id)).map((it) => it.id)));
    },
    has(id) {
      return selected.has(id);
    },
    size() {
      return selected.size;
    },
    // Selected ids in the order of ``items`` (or the order they were picked).
    ids(items) {
      if (!items) return [...selected];
      return items.filter((it) => selected.has(it.id)).map((it) => it.id);
    },
    byFolder(items) {
      const groups = {};
      for (const it of items) {
        if (!selected.has(it.id)) continue;
        (groups[it.folder] = groups[it.folder] || []).push(it.id);
      }
      return groups;
    },
    // A new set of ids (e.g. the same photos under their new names)
    replace(ids) {
      anchor = null;
      commit(new Set(ids));
    },
    retain(items) {
      const listed = new Set(items.map((it) => it.id));
      commit(new Set([...selected].filter((id) => listed.has(id))));
    },
    onChange(fn) {
      listeners.push(fn);
    },
  };
}
