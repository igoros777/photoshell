// The Inbox tab: text Annotate suggested ("Send to the inbox"), waiting to be
// approved, edited or dismissed. One card per photo: per field, what the
// photo has now and the suggestion (editable). Approving is an edit through
// the page's edit queue (Edit metadata with each photo's own values, copies
// following their full export), so it waits behind a run, folds into Runs
// and can be undone; "Approve all" is one run. A field whose value changed
// since the suggestion is marked and left out of "Approve all". While an
// approval saves, the toolbar says how far its run has got (savingStatus) and
// its cards wait, their controls off; so it does while the toast's Undo undoes
// one.
//
// mergeKeywords(), defaultApproval(), approvable(), approvalEdit(),
// listToChips(), chipsToList() and savingStatus() are pure and unit-tested;
// initInbox() wires the page.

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

// One edit for the approvals [{path, fields, now}]: each photo its own values.
// ``now`` (what the page showed for each field) goes along as ``expect``, for
// the fields written: the server leaves out any that changed since.
export function approvalEdit(approvals, { root, library }) {
  return {
    kind: "values", root, library, withCopies: true,
    paths: approvals.map((a) => a.path),
    values: approvals.map((a) => {
      const now = a.now || {};
      const seen = Object.keys(a.fields).filter((f) => now[f] !== undefined && now[f] !== null);
      const value = { path: a.path, fields: a.fields };
      if (seen.length) value.expect = Object.fromEntries(seen.map((f) => [f, now[f]]));
      return value;
    }),
  };
}

// A card's keywords as chips, and back: trimmed, no blanks, no repeats (any case)
export function listToChips(list) {
  const seen = new Set();
  const out = [];
  for (const raw of list || []) {
    const word = String(raw).trim();
    if (!word || seen.has(word.toLowerCase())) continue;
    seen.add(word.toLowerCase());
    out.push({ word });
  }
  return out;
}

export function chipsToList(chips) {
  return listToChips((chips || []).map((c) => c.word)).map((c) => c.word);
}

const plural = (n, word = "photo") => `${formatCount(n)} ${word}${n === 1 ? "" : "s"}`;

// What the toolbar says while an approval of ``photos`` saves: {text, value}
// (value: the bar's fraction, null when there's no count to show). progress is
// the run's {i, n, file} (the script is on file i of n; with copies n counts
// them too), null before its first photo, when the run records the photos for
// undo. Past the last photo it works out what changed, for undo. ``undo``:
// the approval is being undone (an undo has no count to show).
export function savingStatus({ photos, progress = null, waiting = false, undo = false }) {
  const what = undo ? `Undoing the approval of ${plural(photos)}` : `Saving ${plural(photos)}`;
  if (waiting) return { text: `${what}: waiting for the run in this folder to finish\u2026`, value: null };
  if (undo) return { text: `${what}\u2026`, value: null };
  const n = progress && progress.n > 0 ? progress.n : 0;
  if (!n) return { text: `${what}: recording ${photos === 1 ? "it" : "them"} for undo\u2026`, value: null };
  const i = Math.max(1, Math.min(progress.i, n));
  if (i >= n) return { text: `${what}: finishing up\u2026`, value: null };
  const copies = n <= photos ? "" : photos > 1 ? " and their copies" : n === 2 ? " and its copy" : " and its copies";
  return { text: `${what}${copies}: writing ${formatCount(i)} of ${formatCount(n)}`, value: (i - 1) / n };
}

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
  const status = $("ps-inbox-status");
  const statusText = $("ps-inbox-status-text");
  const bar = $("ps-inbox-bar");

  let items = [];
  // approvals saving (or being undone, ``undo``) now, oldest first:
  // {id, paths: Set (the cards that wait), photos, progress, waiting, undo}
  const saving = [];
  let saveId = 0;
  let reporting = null;        // the approval the status is about (the last that reported)
  const isSaving = (path) => saving.some((s) => s.paths.has(path));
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
    const approving = saving.some((a) => !a.undo);
    approveAll.disabled = approving || !ready.length;
    approveAll.textContent = approving ? "Saving\u2026"
      : ready.length ? `Approve all (${formatCount(ready.length)})` : "Approve all";
    summary.textContent = n ? `${plural(n)} with suggestions` : "";
    const frag = doc.createDocumentFragment();
    for (const item of shownItems) frag.appendChild(card(item));
    list.appendChild(frag);
  }

  function renderSaving() {
    const current = saving.includes(reporting) ? reporting : saving[0];
    status.hidden = !current;
    if (!current) {
      statusText.textContent = "";
      return;
    }
    const { text, value } = savingStatus(current);
    statusText.textContent = text;
    if (value === null) bar.removeAttribute("value");          // (a bar with no value just shows it's working)
    else bar.value = value;
  }

  function card(item) {
    const li = doc.createElement("li");
    const busy = isSaving(item.path);
    li.className = "ps-inbox-card" + (item.missing ? " ps-inbox-missing" : "") + (busy ? " ps-inbox-saving" : "");
    li.dataset.path = item.path;
    if (busy) li.setAttribute("aria-busy", "true");
    const off = busy ? " disabled" : "";
    const draft = draftOf(item);
    const on = tickedOf(item);
    const rows = visibleFields(item).map((field) => {
      const f = item.fields[field];
      const id = `ps-inbox-${field}-${encodeURIComponent(item.path).replace(/%/g, "_")}`;
      const editor = field === "caption"
        ? `<textarea class="form-control form-control-sm" id="${id}" data-field="caption" rows="2"${off}>${escapeHtml(draft.caption || "")}</textarea>`
        : field === "headline"
          ? `<input class="form-control form-control-sm" id="${id}" data-field="headline" value="${escapeHtml(draft.headline || "")}"${off}>`
          : `<div class="ps-keywords ps-inbox-keywords" role="group" aria-label="Suggested keywords">${
                listToChips(draft.keywords).map(({ word }) => `<span class="ps-keyword">${escapeHtml(word)}<button type="button"
                  class="ps-keyword-remove" data-remove-keyword="${escapeHtml(word)}" aria-label="Remove keyword ${escapeHtml(word)}"${off}>\u00d7</button></span>`).join("")}
              <input type="text" class="ps-keyword-input" id="${id}" data-keyword-input placeholder="Add keyword" autocomplete="off"
                     aria-describedby="${id}-help"${off}></div>
              <span class="ps-inbox-help" id="${id}-help">The photo's keywords and the new ones; Enter or comma adds</span>`;
      const changed = f.changed_since
        ? `<span class="ps-inbox-changed" title="The photo's ${LABELS[field].toLowerCase()} changed after this was suggested">changed since</span>` : "";
      return `<div class="ps-inbox-field">
          <label class="ps-inbox-tick"><input type="checkbox" data-tick="${field}" ${on.has(field) ? "checked" : ""}
                 ${item.missing || busy ? "disabled" : ""}> ${LABELS[field]}</label> ${changed}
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
          <button type="button" class="btn btn-sm btn-photoshell" data-action="approve"${item.missing || busy ? " disabled" : ""}>${
            busy ? "Saving\u2026" : "Approve"}</button>
          <button type="button" class="btn btn-sm btn-outline-secondary" data-action="discard"${off}>Discard</button>
        </div>
      </div>`;
    return li;
  }

  // the card's values as edited
  list.addEventListener("input", (e) => {
    const li = e.target.closest(".ps-inbox-card");
    const item = li && items.find((it) => it.path === li.dataset.path);
    if (!item) return;
    if (e.target.dataset.keywordInput !== undefined) {
      if (e.target.value.includes(",")) addTyped(item, e.target, { keep: true });
      return;
    }
    const field = e.target.dataset.field;
    if (field) draftOf(item)[field] = e.target.value;
  });
  list.addEventListener("keydown", (e) => {
    if (e.target.dataset.keywordInput === undefined || e.key !== "Enter") return;
    e.preventDefault();
    const li = e.target.closest(".ps-inbox-card");
    const item = li && items.find((it) => it.path === li.dataset.path);
    if (item) addTyped(item, e.target, { keep: true });
  });

  // Words typed into a card's keyword box become chips (``keep``: the box keeps the focus)
  function addTyped(item, input, { keep = false } = {}) {
    const typed = input.value.split(",").map((w) => w.trim()).filter(Boolean);
    input.value = "";
    if (!typed.length) return;
    const draft = draftOf(item);
    draft.keywords = chipsToList(listToChips([...(draft.keywords || []), ...typed]));
    rerender(item, keep ? input.id : null);
  }

  function rerender(item, focusId) {
    render();
    const again = focusId && doc.getElementById(focusId);
    if (again) again.focus();
  }

  // what's typed but not yet a chip counts when the card is approved
  function commitTyped(item) {
    const li = [...list.querySelectorAll(".ps-inbox-card")].find((n) => n.dataset.path === item.path);
    const input = li && li.querySelector("[data-keyword-input]");
    if (input && input.value.trim()) addTyped(item, input);
  }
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
    const removeKw = e.target.closest("button[data-remove-keyword]");
    if (removeKw) {
      const li = removeKw.closest(".ps-inbox-card");
      const item = items.find((it) => it.path === li.dataset.path);
      if (!item) return;
      const word = removeKw.dataset.removeKeyword;
      const draft = draftOf(item);
      draft.keywords = (draft.keywords || []).filter((w) => w !== word);
      const input = li.querySelector("[data-keyword-input]");
      rerender(item, input && input.id);
      return;
    }
    const button = e.target.closest("button[data-action]");
    if (!button) return;
    const li = button.closest(".ps-inbox-card");
    const item = items.find((it) => it.path === li.dataset.path);
    if (!item || isSaving(item.path)) return;
    commitTyped(item);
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
    items.forEach(commitTyped);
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
    return load();
  }

  async function approve(picked) {
    const root = scopeRoot();
    if (!root) return;
    const { library, showOriginals } = store.get();
    // only fields with a value to write (a draft is always there for a shown field; never send undefined)
    const approvals = picked.map(({ item, fields }) => {
      const draft = draftOf(item);
      const now = Object.fromEntries(FIELDS.filter((f) => item.fields[f]).map((f) => [f, item.fields[f].now]));
      return { path: item.path, now,
               fields: Object.fromEntries(fields.filter((f) => draft[f] !== undefined).map((f) => [f, draft[f]])) };
    }).filter((a) => Object.keys(a.fields).length);
    if (!approvals.length) return;
    const paths = approvals.map((a) => a.path);
    // the status and the waiting cards stay until the approved fields have left the inbox
    await tracked({ paths: new Set(paths), photos: approvals.length },
                  (mine) => save(mine, approvals, { root, library, showOriginals }));
  }

  // Shows ``work(mine)`` (an approval's save, or its undo) in the status until it's done
  async function tracked(what, work) {
    const mine = { id: ++saveId, paths: new Set(), progress: null, waiting: false, undo: false, ...what };
    saving.push(mine);
    reporting = mine;
    render();
    renderSaving();
    try {
      return await work(mine);
    } finally {
      saving.splice(saving.indexOf(mine), 1);
      render();
      renderSaving();
    }
  }

  async function save(mine, approvals, { root, library, showOriginals }) {
    const n = approvals.length;
    const paths = approvals.map((a) => a.path);
    const edit = { ...approvalEdit(approvals, { root, library: library || "" }), includeOriginals: showOriginals,
                   inboxSave: mine.id };
    const result = await edits.push(edit);
    const edited = () => doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths, change: null, copies: true } }));
    if (!result.ok) {
      legacy.showToast(result.error || "Couldn't save", "danger");
      edited();
      await load();
      return;
    }
    // fields that changed since the page looked weren't written: they stay in the inbox
    const skipped = new Map((result.changedSince || []).map((c) => [c.file, new Set(c.fields)]));
    const nSkipped = [...skipped.values()].reduce((sum, set) => sum + set.size, 0);
    // saved: the approved fields that the photos now hold leave the inbox (an
    // undo doesn't bring them back); a photo the edit couldn't write keeps its suggestions
    const landed = approvals.map((a) => {
      const keep = skipped.get(a.path) || new Set();
      const fields = Object.keys(a.fields).filter((f) => !keep.has(f));
      return { path: a.path, fields, written: Object.fromEntries(fields.map((f) => [f, a.fields[f]])) };
    }).filter((a) => a.fields.length);
    if (landed.length) await discard(landed);
    else await load();
    edited();
    const kept = nSkipped ? `${formatCount(nSkipped)} field${nSkipped === 1 ? "" : "s"} changed since this page looked: kept in the inbox` : "";
    if (!result.runId) {
      legacy.showToast(kept || "Nothing to write", "warning");
      return;
    }
    const undo = { label: "Undo", onClick: async () => {
      const reply = await tracked({ photos: n, undo: true }, (mine) => edits.push({
        kind: "undo", runId: result.runId, dir: result.dir, library: library || "", paths, inboxSave: mine.id }));
      edited();
      legacy.showToast(reply.ok ? "Approval undone (the suggestions stay dismissed)" : reply.error || "Couldn't undo",
                       reply.ok ? "success" : "danger");
      legacy.refreshRuns();
    } };
    const text = [result.warning || `Approved ${plural(n)}`, kept].filter(Boolean).join("; ");
    legacy.showToast(text, result.warning || kept ? "warning" : "success", undo);
    legacy.refreshRuns();
  }

  // ---- What the tab covers follows the grid's folder ----

  // how an approval's run is going (the page's edit queue; other edits are someone else's)
  doc.addEventListener("ps:edit-state", (e) => {
    const { state, edit, progress } = e.detail || {};
    const mine = edit && saving.find((s) => s.id === edit.inboxSave);
    if (!mine) return;
    mine.waiting = state === "waiting";
    if (state === "progress") mine.progress = progress;
    reporting = mine;
    renderSaving();
  });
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
  renderSaving();
  load();

  return { load, items: () => items };
}
