// The Inbox tab: text Annotate suggested ("Send to the inbox"), waiting to be
// approved, edited or dismissed. One card per photo: per field, what the
// photo has now and the suggestion (editable). Approving is an edit through
// the page's edit queue (Edit metadata with each photo's own values, copies
// following their full export), so it waits behind a run, folds into Runs
// and can be undone; "Approve all" is one run. A field whose value changed
// since the suggestion is marked and left out of "Approve all".
//
// mergeKeywords(), defaultApproval(), approvable() and approvalEdit() are
// pure and unit-tested; initInbox() wires the page.

import { escapeHtml, formatCount } from "./util.js";

export const FIELDS = ["caption", "headline", "keywords"];
const LABELS = { caption: "Caption", headline: "Headline", keywords: "Keywords" };

// The photo's keywords first (in their order), then the suggested ones it
// doesn't have yet (case-insensitive).
export function mergeKeywords(current, suggested) {
  const out = [];
  const seen = new Set();
  for (const word of [...(current || []), ...(suggested || [])]) {
    const w = String(word).trim();
    const key = w.toLowerCase();
    if (w && !seen.has(key)) {
      seen.add(key);
      out.push(w);
    }
  }
  return out;
}

// What a card proposes to write: the suggestion; keywords added to the
// keywords the photo has now.
export function defaultApproval(item) {
  const out = {};
  for (const [field, f] of Object.entries(item.fields)) {
    out[field] = field === "keywords" ? mergeKeywords(f.now != null ? f.now : f.current, f.value) : f.value;
  }
  return out;
}

// The fields "Approve all" writes: not those changed since the suggestion.
export function approvable(item) {
  if (item.missing) return [];
  return FIELDS.filter((f) => item.fields[f] && !item.fields[f].changed_since);
}

// The fields of a photo that became "changed since" between two loads of the
// inbox (the photo was edited meanwhile): they're unticked again.
export function newlyChanged(before, after) {
  if (!before || !after) return [];
  return FIELDS.filter((f) => after.fields[f] && after.fields[f].changed_since &&
                              !(before.fields[f] && before.fields[f].changed_since));
}

// A card's state {draft: {field: value}, ticks: Set, seen: {field: created_at}}
// after the inbox loads ``item`` again (``prev``: the item before, or null). Each
// field is its own suggestion: a new or replaced one (another created_at)
// starts from its default and ticked if approvable; an unchanged one keeps the
// user's edit and tick, except that one changed since is unticked again.
export function syncCard(prev, item, state) {
  const out = state ? { draft: { ...state.draft }, ticks: new Set(state.ticks), seen: { ...state.seen } }
                    : { draft: {}, ticks: new Set(), seen: {} };
  const fresh = defaultApproval(item);
  const ok = new Set(approvable(item));
  const stale = new Set(newlyChanged(prev, item));
  for (const field of FIELDS) {
    const f = item.fields[field];
    if (!f) {
      delete out.draft[field];
      delete out.seen[field];
      out.ticks.delete(field);
      continue;
    }
    if (out.seen[field] !== f.created_at || !(field in out.draft)) {
      out.draft[field] = fresh[field];
      out.seen[field] = f.created_at;
      if (ok.has(field)) out.ticks.add(field);
      else out.ticks.delete(field);
    } else if (stale.has(field)) {
      out.draft[field] = fresh[field];
      out.ticks.delete(field);
    }
  }
  return out;
}

// One edit for the approvals [{path, fields}]: each photo its own values.
export function approvalEdit(approvals, { root, library }) {
  return {
    kind: "values", root, library, withCopies: true,
    paths: approvals.map((a) => a.path),
    values: approvals.map((a) => ({ path: a.path, fields: a.fields })),
  };
}

const plural = (n, word = "photo") => `${formatCount(n)} ${word}${n === 1 ? "" : "s"}`;

function shown(value) {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "\u2014";
  return value ? String(value) : "\u2014";
}

export function initInbox({ store, legacy, edits, doc = document, win = window }) {
  const $ = (id) => doc.getElementById(id);
  const count = $("ps-inbox-count");
  const list = $("ps-inbox-list");
  const empty = $("ps-inbox-empty");
  const summary = $("ps-inbox-summary");
  const filter = $("ps-inbox-filter");
  const approveAll = $("ps-inbox-approve-all");

  let items = [];
  let request = 0;
  // each card's state (syncCard): the values it shows, as edited, and which fields are ticked
  const cards = new Map();

  function scopeRoot() {
    const { scope, library } = store.get();
    return scope === "library" ? library : legacy.currentFolder();
  }

  async function load() {
    const root = scopeRoot();
    const mine = ++request;
    if (!root) {
      items = [];
      render();
      return;
    }
    const { scope, thisLevelOnly, showOriginals } = store.get();
    const params = new URLSearchParams({ path: root, recursive: scope === "library" || !thisLevelOnly ? "1" : "0" });
    if (showOriginals) params.set("originals", "1");
    let data;
    try {
      data = await (await fetch("/api/inbox?" + params.toString())).json();
    } catch (e) {
      data = { error: "Couldn't read the inbox" };
    }
    if (mine !== request) return;
    if (data.error) {
      summary.textContent = data.error;
      return;
    }
    const previous = new Map(items.map((it) => [it.path, it]));
    items = data.items || [];
    for (const item of items) cards.set(item.path, syncCard(previous.get(item.path) || null, item, cards.get(item.path) || null));
    const paths = new Set(items.map((it) => it.path));
    for (const key of [...cards.keys()]) if (!paths.has(key)) cards.delete(key);
    render();
  }

  function cardOf(item) {
    if (!cards.has(item.path)) cards.set(item.path, syncCard(null, item, null));
    return cards.get(item.path);
  }
  const draftOf = (item) => cardOf(item).draft;
  const tickedOf = (item) => cardOf(item).ticks;

  const visibleFields = (item) => FIELDS.filter((f) => item.fields[f] && (!filter.value || filter.value === f));

  function render() {
    const n = items.length;
    count.textContent = n ? formatCount(n) : "";
    count.hidden = !n;
    empty.hidden = n > 0;
    list.textContent = "";
    const shownItems = items.filter((it) => visibleFields(it).length);
    const ready = shownItems.filter((it) => visibleFields(it).some((f) => approvable(it).includes(f)));
    approveAll.disabled = !ready.length;
    approveAll.textContent = ready.length ? `Approve all (${formatCount(ready.length)})` : "Approve all";
    summary.textContent = n ? `${plural(n)} with suggestions` : "";
    const frag = doc.createDocumentFragment();
    for (const item of shownItems) frag.appendChild(card(item));
    list.appendChild(frag);
  }

  function card(item) {
    const li = doc.createElement("li");
    li.className = "ps-inbox-card" + (item.missing ? " ps-inbox-missing" : "");
    li.dataset.path = item.path;
    const draft = draftOf(item);
    const on = tickedOf(item);
    const rows = visibleFields(item).map((field) => {
      const f = item.fields[field];
      const id = `ps-inbox-${field}-${encodeURIComponent(item.path).replace(/%/g, "_")}`;
      const editor = field === "caption"
        ? `<textarea class="form-control form-control-sm" id="${id}" data-field="caption" rows="2">${escapeHtml(draft.caption || "")}</textarea>`
        : field === "headline"
          ? `<input class="form-control form-control-sm" id="${id}" data-field="headline" value="${escapeHtml(draft.headline || "")}">`
          : `<input class="form-control form-control-sm" id="${id}" data-field="keywords" value="${escapeHtml((draft.keywords || []).join(", "))}"
                    aria-describedby="${id}-help"><span class="ps-inbox-help" id="${id}-help">Comma-separated; the photo's keywords and the new ones</span>`;
      const changed = f.changed_since
        ? `<span class="ps-inbox-changed" title="The photo's ${LABELS[field].toLowerCase()} changed after this was suggested">changed since</span>` : "";
      return `<div class="ps-inbox-field">
          <label class="ps-inbox-tick"><input type="checkbox" data-tick="${field}" ${on.has(field) ? "checked" : ""}
                 ${item.missing ? "disabled" : ""}> ${LABELS[field]}</label> ${changed}
          <div class="ps-inbox-now">Now: ${escapeHtml(shown(f.now != null ? f.now : f.current))}</div>
          <label class="visually-hidden" for="${id}">Suggested ${LABELS[field].toLowerCase()}</label>${editor}
        </div>`;
    }).join("");
    const where = item.folder ? `<span class="ps-inbox-folder">${escapeHtml(item.folder)}</span>` : "";
    li.innerHTML = `
      <img class="ps-inbox-thumb" alt="" loading="lazy" src="/api/thumbnail?path=${encodeURIComponent(item.path)}&amp;size=160">
      <div class="ps-inbox-body">
        <div class="ps-inbox-head"><span class="ps-inbox-name">${escapeHtml(item.name)}</span>${where}
          ${item.missing ? '<span class="ps-inbox-missing-label">missing</span>' : ""}</div>
        ${rows}
        <div class="ps-inbox-actions">
          <button type="button" class="btn btn-sm btn-photoshell" data-action="approve" ${item.missing ? "disabled" : ""}>Approve</button>
          <button type="button" class="btn btn-sm btn-outline-secondary" data-action="discard">Discard</button>
        </div>
      </div>`;
    return li;
  }

  // the card's values as edited
  list.addEventListener("input", (e) => {
    const li = e.target.closest(".ps-inbox-card");
    const field = e.target.dataset.field;
    const item = li && items.find((it) => it.path === li.dataset.path);
    if (!item || !field) return;
    draftOf(item)[field] = field === "keywords"
      ? e.target.value.split(",").map((w) => w.trim()).filter(Boolean) : e.target.value;
  });
  list.addEventListener("change", (e) => {
    const li = e.target.closest(".ps-inbox-card");
    const field = e.target.dataset.tick;
    if (!li || !field) return;
    const item = items.find((it) => it.path === li.dataset.path);
    const on = tickedOf(item);
    if (e.target.checked) on.add(field);
    else on.delete(field);
  });
  list.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-action]");
    if (!button) return;
    const li = button.closest(".ps-inbox-card");
    const item = items.find((it) => it.path === li.dataset.path);
    if (!item) return;
    if (button.dataset.action === "discard") discard([{ path: item.path, fields: visibleFields(item) }]);
    else {
      const fields = visibleFields(item).filter((f) => tickedOf(item).has(f));
      if (!fields.length) {
        legacy.showToast("Tick the fields to write first", "info");
        return;
      }
      approve([{ item, fields }]);
    }
  });
  filter.addEventListener("change", render);

  approveAll.addEventListener("click", () => {
    const picked = items
      .map((item) => ({ item, fields: visibleFields(item).filter((f) => approvable(item).includes(f) && tickedOf(item).has(f)) }))
      .filter((p) => p.fields.length);
    if (!picked.length) return;
    const n = picked.length;
    if (!win.confirm(`Write the suggested text to ${plural(n)} (and their copies)? It's one run: you can undo it in Runs.`)) return;
    approve(picked);
  });

  async function discard(entries) {
    try {
      const res = await fetch("/api/inbox/discard", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items: entries }),
      });
      if (!res.ok) throw new Error((await res.json()).error || "Couldn't discard");
    } catch (e) {
      legacy.showToast(e.message || "Couldn't discard", "danger");
    }
    load();
  }

  async function approve(picked) {
    const root = scopeRoot();
    if (!root) return;
    const { library, showOriginals } = store.get();
    // only fields with a value to write (a draft is always there for a shown field; never send undefined)
    const approvals = picked.map(({ item, fields }) => {
      const draft = draftOf(item);
      return { path: item.path, fields: Object.fromEntries(fields.filter((f) => draft[f] !== undefined).map((f) => [f, draft[f]])) };
    }).filter((a) => Object.keys(a.fields).length);
    if (!approvals.length) return;
    const n = approvals.length;
    legacy.showToast(`Saving ${plural(n)}\u2026`, "info");
    approveAll.disabled = true;
    const edit = { ...approvalEdit(approvals, { root, library: library || "" }), includeOriginals: showOriginals };
    const result = await edits.push(edit);
    const paths = approvals.map((a) => a.path);
    if (!result.ok) {
      legacy.showToast(result.error || "Couldn't save", "danger");
      doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change: null } }));
      load();
      return;
    }
    // saved: the approved fields that the photos now hold leave the inbox (an
    // undo doesn't bring them back); a photo the edit couldn't write keeps its suggestions
    await discard(approvals.map((a) => ({ path: a.path, fields: Object.keys(a.fields), written: a.fields })));
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change: null } }));
    const undo = { label: "Undo", onClick: async () => {
      const reply = await edits.push({ kind: "undo", runId: result.runId, dir: result.dir, library: library || "", paths });
      doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change: null } }));
      legacy.showToast(reply.ok ? "Approval undone (the suggestions stay dismissed)" : reply.error || "Couldn't undo",
                       reply.ok ? "success" : "danger");
      legacy.refreshRuns();
    } };
    legacy.showToast(result.warning || `Approved ${plural(n)}`, result.warning ? "warning" : "success", undo);
    legacy.refreshRuns();
  }

  // ---- What the tab covers follows the grid's folder ----

  doc.addEventListener("ps:folder", () => { cards.clear(); load(); });
  doc.addEventListener("ps:job-finished", load);          // a suggest run filled it
  doc.addEventListener("ps:inbox", load);                 // the viewer used or dismissed one
  store.subscribe(["scope", "library", "thisLevelOnly", "showOriginals"], load);
  let editedTimer = null;
  doc.addEventListener("ps:edited", () => {                // "changed since" may change
    clearTimeout(editedTimer);
    editedTimer = setTimeout(load, 800);
  });
  store.subscribe(["drawerTab"], () => { if (store.get().drawerTab === "inbox") load(); });
  load();

  return { load, items: () => items };
}
