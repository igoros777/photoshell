// The photo viewer: a full-window overlay over the grid's current photos.
// ←/→ move (loading further grid pages as needed, skipping missing photos),
// Home/End jump, Esc closes and puts focus back on the photo's tile. It shows
// the photo at 1600px (Rotate turns the view only; Download fetches the
// original), the curated camera line and every tag grouped, with a filter.
//
// Editing: headline, caption and keywords save on Enter or when the field is
// left (Esc reverts); 0-5, X, P, U and the star and flag buttons set stars,
// reject and pick. Every change is a recorded run, sent through the page's
// edit queue; Ctrl/Cmd+Z undoes the last change made here.
//
// stepIndex(), filterGroups(), valueText(), keywordsOf() and addKeywords()
// are pure and unit-tested.

import { createEditHistory, editsForKey } from "./editqueue.js";
import { curatedLine } from "./inspector.js";
import { escapeHtml, formatCount } from "./util.js";
import { mergeKeywords } from "./inbox.js";
import { cullSettings } from "./cull.js";
import { cropBox } from "./critics.js";

// The next index from ``index`` in direction ``delta`` (+1/-1) whose photo
// isn't missing; ``index`` itself when there's none that way.
export function stepIndex(items, index, delta) {
  for (let i = index + delta; i >= 0 && i < items.length; i += delta) {
    if (items[i] && !items[i].missing) return i;
  }
  return index;
}

export function valueText(value) {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(valueText).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

// Rows whose label, tag or value contain ``text`` (any case); empty groups go.
export function filterGroups(groups, text) {
  const needle = String(text || "").trim().toLowerCase();
  if (!needle) return groups;
  const out = [];
  for (const group of groups) {
    const rows = group.rows.filter((r) => [r.label, r.tag, valueText(r.value)]
      .some((s) => String(s).toLowerCase().includes(needle)));
    if (rows.length) out.push({ name: group.name, rows });
  }
  return out;
}

// IPTC keywords as a list (exiftool gives one keyword as a plain value)
export function keywordsOf(value) {
  if (Array.isArray(value)) return value.map(String);
  if (value === undefined || value === null || value === "") return [];
  return [String(value)];
}

// What the editor knows of a photo before its metadata arrives: its stars and
// pick from the tile, so a key pressed at once still acts on the right values
export function seedFromItem(item) {
  const b = (item && item.badges) || {};
  return {
    path: item.path,
    rating: Number.isFinite(b.rating) ? b.rating : 0,
    pick: b.pick === undefined ? null : b.pick,
    headline: "",
    caption: "",
    keywords: [],
    partial: true,
  };
}

// The list with the words typed into the keyword box added (split on commas)
export function addKeywords(list, typed) {
  const out = list.slice();
  for (const word of String(typed).split(",").map((w) => w.trim()).filter(Boolean)) {
    if (!out.includes(word)) out.push(word);
  }
  return out;
}

const FOCUSABLE = 'button:not([disabled]), a[href], input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

function inField(target) {
  const tag = target && target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable);
}

// Where the photo at ``path`` (shown at ``index``) is in a reloaded grid: its
// index, or -1 if it isn't there.
export function refind(items, path, index) {
  if (items[index] && items[index].path === path) return index;
  return items.findIndex((it) => it.path === path);
}

// The AI inbox's suggestions for the photo shown, as rows under its fields:
// [{field, text (what the row says), value (what Use writes)}]. A field whose
// suggestion the photo already has is skipped; keywords show only the new ones.
export function suggestionRows(item, photo) {
  if (!item || !item.fields || !photo) return [];
  const rows = [];
  for (const field of ["headline", "caption", "keywords"]) {
    const f = item.fields[field];
    if (!f) continue;
    if (field === "keywords") {
      const have = new Set((photo.keywords || []).map((w) => w.toLowerCase()));
      const fresh = (f.value || []).filter((w) => !have.has(String(w).trim().toLowerCase()));
      if (fresh.length) {
        rows.push({ field, text: "+ " + fresh.join(", "), value: mergeKeywords(photo.keywords, f.value) });
      }
    } else if (String(f.value || "").trim() && String(f.value).trim() !== String(photo[field] || "").trim()) {
      rows.push({ field, text: String(f.value), value: String(f.value) });
    }
  }
  // the order the fields are shown in
  return rows.sort((a, b) => ["caption", "headline", "keywords"].indexOf(a.field) -
                             ["caption", "headline", "keywords"].indexOf(b.field));
}

// The viewer's Similar request: near-duplicates as close as the Cull's similarity setting.
export function similarUrl(path, bits) {
  return `/api/cull/similar?path=${encodeURIComponent(path)}&bits=${bits}`;
}

// The viewer's "Similar" rows from /api/cull/similar: nearest first, each with a label.
export function similarRows(data) {
  if (!data || !data.prepared || !Array.isArray(data.items)) return [];
  return [...data.items].sort((a, b) => a.distance - b.distance || a.name.localeCompare(b.name)).map((it) => ({
    path: it.path, name: it.name, distance: it.distance,
    label: `${it.name} \u00b7 ${it.distance === 0 ? "the same look" : `${it.distance} bit${it.distance === 1 ? "" : "s"} apart`}`,
  }));
}

// Protect RAW originals: a field "Hidden in PhotoShell" (its camera file still holds a value), or one
// another app gave a new value after it was hidden (a conflict)
const HIDDEN_LABELS = {
  caption: "Caption", headline: "Headline", keywords: "Keywords", rating: "Rating", gps: "GPS position",
  city: "City", state: "State", country: "Country", copyright: "Copyright", creator: "Creator", credit: "Credit",
  title: "Title", source: "Source", creator_contact: "Creator's contact", alt_text: "Alt text",
  sublocation: "Sublocation",
};

export function isCameraFile(path) {
  return /\.(nef|nrw|cr2|cr3|arw|orf|raf|rw2|pef|srw|x3f|dng)$/i.test(path || "");
}

export function fieldState(summary, field) {
  if ((summary.conflicts || []).includes(field)) return "conflict";
  if ((summary.hidden || []).includes(field)) return "hidden";
  return "shown";
}

export function hiddenRows(summary) {
  return (summary.hidden || []).map((field) => {
    const label = HIDDEN_LABELS[field] || field;
    if (fieldState(summary, field) === "conflict") {
      return { field, label, text: "Changed outside PhotoShell",
               note: "Hidden in PhotoShell, then given a new value by another app",
               actions: [{ label: "Keep hidden", fields: { conflict: { field, choice: "keep" } } },
                         { label: "Use the new value", fields: { conflict: { field, choice: "use" } } }] };
    }
    return { field, label, text: "Hidden in PhotoShell", note: "Other apps reading the camera file may still see it",
             actions: [{ label: "Restore", fields: { restore: field } }] };
  });
}

export function initViewer({ store, legacy, grid, edits = null, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const root = $("ps-viewer");
  const img = $("ps-viewer-img");
  const title = $("ps-viewer-title");
  const folderEl = $("ps-viewer-folder");
  const position = $("ps-viewer-position");
  const line = $("ps-viewer-line");
  const filter = $("ps-viewer-filter");
  const metaEl = $("ps-viewer-meta");
  const download = $("ps-viewer-download");
  const prev = $("ps-viewer-prev");
  const next = $("ps-viewer-next");
  const workspace = $("ps-app");
  const similarBox = $("ps-viewer-similar");
  const similarLabel = $("ps-viewer-similar-label");
  const similarList = $("ps-viewer-similar-list");
  const cropEl = $("ps-viewer-crop");

  let index = -1;
  let shownPath = null;        // the photo shown (it follows renames; the grid may reload around it)
  let rotation = 0;
  let groups = [];
  let request = 0;
  let opener = null;           // focus goes back here when no tile is found
  const listeners = [];        // (photo, summary) callbacks, for the editor (Task 6)

  const isOpen = () => !root.hidden;
  const items = () => grid.items();
  const current = () => items()[index] || null;

  function renderMeta() {
    const shown = filterGroups(groups, filter.value);
    if (!groups.length) {
      metaEl.innerHTML = '<div class="ps-muted">Reading metadata\u2026</div>';
      return;
    }
    if (!shown.length) {
      metaEl.innerHTML = '<div class="ps-muted">No tags match.</div>';
      return;
    }
    metaEl.innerHTML = shown.map((g) => `
      <section class="ps-viewer-group" aria-label="${escapeHtml(g.name)}">
        <h3 class="ps-viewer-group-name">${escapeHtml(g.name)}</h3>
        <dl class="ps-viewer-rows">${g.rows.map((r) => `
          <div class="ps-viewer-row" title="${escapeHtml(r.tag)}"><dt>${escapeHtml(r.label)}</dt><dd>${escapeHtml(valueText(r.value))}</dd></div>`).join("")}
        </dl>
      </section>`).join("");
  }

  async function show(i, { keepImage = false } = {}) {
    const item = items()[i];
    if (!item) return;
    index = i;
    const mine = ++request;
    const path = item.path;
    shownPath = path;
    if (!keepImage) {
      rotation = 0;
      img.style.transform = "";
      img.src = "/api/thumbnail?path=" + encodeURIComponent(path) + "&size=1600";
    }
    img.alt = item.name;
    title.textContent = item.name;
    folderEl.textContent = item.folder || "";
    folderEl.title = item.folder || "";
    download.href = "/api/download?path=" + encodeURIComponent(path);
    renderPosition();
    if (!keepImage) {
      line.textContent = "Reading metadata\u2026";
      groups = [];
      renderMeta();
      editor.clear(item);
      if (similarBox) similarBox.hidden = true;
      if (cropEl) cropEl.hidden = true;
      // the neighbours, so stepping is instant
      for (const j of [stepIndex(items(), i, 1), stepIndex(items(), i, -1)]) {
        if (j !== i) new Image().src = "/api/thumbnail?path=" + encodeURIComponent(items()[j].path) + "&size=1600";
      }
    }
    const library = store.get().library;
    const query = (group) => "/api/file_metadata?group=" + group + "&path=" + encodeURIComponent(path) +
      (library ? "&library=" + encodeURIComponent(library) : "");
    try {
      const [summary, all] = await Promise.all([
        fetch(query("summary")).then((r) => r.json()),
        fetch(query("all")).then((r) => r.json()),
      ]);
      if (mine !== request) return;
      line.textContent = curatedLine(summary.metadata || {}) || "No camera details";
      groups = all.groups || [];
      renderMeta();
      editor.load(item, summary);
      listeners.forEach((fn) => fn(item, summary));
      // the AI inbox's pending suggestions for this photo
      const pending = await fetch("/api/inbox/photo?path=" + encodeURIComponent(path)).then((r) => r.json())
        .catch(() => ({ item: null }));
      if (mine !== request) return;
      editor.suggest(pending.item || null);
      showSimilar(path, mine);
    } catch (e) {
      if (mine !== request) return;
      line.textContent = "Couldn't read the metadata";
      groups = [];
      metaEl.textContent = "";
    }
  }

  // Similar: the photo's near-duplicates, where its folder was prepared for the cull
  async function showSimilar(path, mine) {
    if (!similarBox) return;
    let storage = null;
    try { storage = globalThis.localStorage || null; } catch (e) { storage = null; }
    const data = await fetch(similarUrl(path, cullSettings(storage).bits)).then((r) => r.json()).catch(() => null);
    if (mine !== request) return;
    const rows = similarRows(data);
    similarBox.hidden = !rows.length;
    similarLabel.textContent = `Similar (${formatCount(rows.length)})`;
    similarList.innerHTML = rows.map((r, i) => `
      <li><button type="button" class="ps-viewer-similar-item" data-index="${i}" title="${escapeHtml(r.label)}"
                  aria-label="${escapeHtml(r.label)}">
        <img alt="" loading="lazy" src="/api/thumbnail?path=${encodeURIComponent(r.path)}&amp;size=160">
        <span>${escapeHtml(r.distance === 0 ? "=" : `\u2248${r.distance}`)}</span>
      </button></li>`).join("");
    similarList.onclick = (e) => {
      const button = e.target.closest(".ps-viewer-similar-item");
      if (!button) return;
      const row = rows[Number(button.dataset.index)];
      if (!row || openPath(row.path)) return;
      close();
      legacy.openPhotoPreview(rows.map((r) => r.path), Number(button.dataset.index));
    };
  }

  function renderPosition() {
    position.textContent = `${formatCount(index + 1)} of ${formatCount(grid.total())}`;
    // aria-disabled, not disabled: a focused button that became disabled would drop focus to <body>
    prev.setAttribute("aria-disabled", stepIndex(items(), index, -1) === index ? "true" : "false");
    next.setAttribute("aria-disabled", stepIndex(items(), index, 1) === index && !grid.hasMore() ? "true" : "false");
  }

  // The grid reloaded under the viewer (after a run): keep showing the same
  // photo at its new place, or close when it's gone
  doc.addEventListener("ps:grid-rendered", () => {
    if (!isOpen() || !shownPath) return;
    const found = refind(items(), shownPath, index);
    if (found === index) return;
    if (found >= 0) {
      index = found;
      renderPosition();
    } else if (!grid.hasMore()) {
      close();
      legacy.showToast("The photo you were viewing isn't in the grid any more", "info");
    }
  });
  doc.addEventListener("ps:job-finished", (e) => {
    for (const [from, to] of (e.detail && e.detail.renamed) || []) if (shownPath === from) shownPath = to;
  });

  async function step(delta) {
    let target = stepIndex(items(), index, delta);
    while (target === index && delta > 0 && grid.hasMore()) {
      const before = items().length;
      await grid.loadMore();
      if (items().length === before) break;          // the page didn't load
      target = stepIndex(items(), index, delta);
    }
    if (target !== index && isOpen()) show(target);
  }

  function open(i) {
    if (!items()[i] || items()[i].missing) return;
    opener = doc.activeElement;
    root.hidden = false;
    doc.body.classList.add("ps-viewer-open");
    if (workspace) workspace.inert = true;           // nothing behind the dialog takes focus or clicks
    filter.value = "";
    show(i);
    $("ps-viewer-close").focus();
  }

  function openPath(path) {
    const i = items().findIndex((it) => it.path === path);
    if (i < 0) return false;
    open(i);
    return true;
  }

  function close() {
    if (!isOpen()) return;
    root.hidden = true;
    doc.body.classList.remove("ps-viewer-open");
    if (workspace) workspace.inert = false;
    request += 1;
    img.removeAttribute("src");
    if (!grid.focusTile(index) && opener && opener.focus) opener.focus();
  }

  function trapTab(e) {
    const nodes = [...root.querySelectorAll(FOCUSABLE)].filter((n) => n.offsetParent !== null || n === doc.activeElement);
    if (!nodes.length) return;
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (e.shiftKey && (doc.activeElement === first || !root.contains(doc.activeElement))) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (doc.activeElement === last || !root.contains(doc.activeElement))) {
      e.preventDefault();
      first.focus();
    }
  }

  // Keys stop here: app.js's shortcuts (R runs the pipeline) must not fire under the viewer
  root.addEventListener("keydown", (e) => {
    e.stopPropagation();
    handleKey(e);
  });
  // ...and if focus ever lands outside the dialog (on <body>), the keys still belong to it
  doc.addEventListener("keydown", (e) => {
    if (!isOpen() || root.contains(e.target)) return;
    e.stopPropagation();
    if (e.key !== "Tab") root.focus();
    handleKey(e);
  }, true);

  function handleKey(e) {
    if (e.key === "Tab") {
      trapTab(e);
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      if (e.target === filter && filter.value) {
        filter.value = "";
        renderMeta();
      } else if (!inField(e.target) || e.target === filter) {
        close();
      }
      return;
    }
    if (inField(e.target)) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === "z" || e.key === "Z")) {
      e.preventDefault();
      editor.undo();
      return;
    }
    if (!e.ctrlKey && !e.metaKey && !e.altKey && /^[0-5xXpPuU]$/.test(e.key)) {
      e.preventDefault();
      editor.key(e.key);
      return;
    }
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    else if (e.key === "Home") { e.preventDefault(); show(stepIndex(items(), -1, 1)); }
    else if (e.key === "End") { e.preventDefault(); show(stepIndex(items(), items().length, -1)); }
  }

  const editor = initEditor({
    store, legacy, edits, viewerRoot: root, doc,
    reload: (path) => { if (isOpen() && current() && current().path === path) show(index, { keepImage: true }); },
  });

  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  $("ps-viewer-close").addEventListener("click", close);
  // A critic's crop over the photo as shown (critics.js): null hides it. The frame covers the photo (and clips
  // the dimming around the box to it); the photo is shown upright for it.
  function showCrop(crop) {
    if (!cropEl) return;
    const width = img.offsetWidth, height = img.offsetHeight;
    const box = crop && width ? cropBox(crop, { left: 0, top: 0, width, height }) : null;
    cropEl.hidden = !box;
    if (!box) return;
    rotation = 0;
    img.style.transform = "";
    Object.assign(cropEl.style, { left: `${img.offsetLeft}px`, top: `${img.offsetTop}px`, width: `${width}px`,
                                  height: `${height}px` });
    Object.assign($("ps-viewer-crop-box").style, { left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`,
                                                   height: `${box.height}px` });
  }

  $("ps-viewer-rotate").addEventListener("click", () => {
    if (cropEl) cropEl.hidden = true;
    rotation = (rotation + 90) % 360;
    img.style.transform = rotation ? `rotate(${rotation}deg)` : "";
  });
  filter.addEventListener("input", renderMeta);
  // the grid reloaded (a run renamed or removed photos): close rather than show a stale photo
  doc.addEventListener("ps:folder", close);

  return {
    open,
    openPath,
    close,
    isOpen,
    current,
    show,
    onPhoto: (fn) => listeners.push(fn),
    showCrop,
  };
}

// The editing panel of the viewer
function initEditor({ store, legacy, edits, viewerRoot, reload, doc }) {
  const $ = (id) => doc.getElementById(id);
  const headline = $("ps-viewer-headline");
  const caption = $("ps-viewer-caption");
  const kwBox = $("ps-viewer-keywords");
  const kwInput = $("ps-viewer-keyword-input");
  const status = $("ps-viewer-status");
  const stars = [...doc.querySelectorAll("#ps-viewer-stars .ps-star")];
  const reject = $("ps-viewer-reject");
  const pickBtn = $("ps-viewer-pick");
  const unflag = $("ps-viewer-unflag");
  const controls = [headline, caption, kwInput, reject, pickBtn, unflag, ...stars];
  const suggestBoxes = { headline: $("ps-suggest-headline"), caption: $("ps-suggest-caption"),
                         keywords: $("ps-suggest-keywords") };
  let suggestion = null;            // the inbox item for the photo shown

  // Controls are made read-only / aria-disabled, never disabled: a disabled control
  // that has focus drops it to <body>, and the viewer would lose the keyboard
  function setEnabled(on, { fields = on } = {}) {
    for (const c of controls) {
      if (c.tagName === "INPUT" || c.tagName === "TEXTAREA") c.readOnly = !fields;
      else c.setAttribute("aria-disabled", on ? "false" : "true");
    }
  }

  let photo = null;                 // {path, rating, pick, headline, caption, keywords}
  const overrides = new Map();      // path -> values sent but not yet saved
  const inflight = new Map();       // path -> actions not yet answered
  const history = createEditHistory();

  function setStatus(text, kind = "", { undo = false } = {}) {
    status.className = "ps-viewer-status" + (kind ? " ps-status-" + kind : "");
    status.textContent = text;
    if (undo && history.size()) {
      status.append(" \u00b7 ");
      const btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "ps-link-btn";
      btn.textContent = "Undo";
      btn.title = "Undo (Ctrl+Z)";
      btn.addEventListener("click", undoLast);
      status.append(btn);
    }
  }

  doc.addEventListener("ps:edit-state", (e) => {
    if (e.detail.state === "saving") setStatus("Saving\u2026");
    else if (e.detail.state === "waiting") setStatus("Waiting for the run in this folder\u2026", "warning");
  });

  function renderFlags() {
    const rating = photo ? photo.rating : 0;
    stars.forEach((b) => {
      const n = Number(b.dataset.rating);
      const on = rating >= n;
      b.classList.toggle("ps-star-on", on);
      b.setAttribute("aria-pressed", rating === n ? "true" : "false");
      b.querySelector("i").className = "bi " + (on ? "bi-star-fill" : "bi-star");
    });
    reject.setAttribute("aria-pressed", rating === -1 ? "true" : "false");
    pickBtn.hidden = !photo || photo.pick === null;
    pickBtn.setAttribute("aria-pressed", photo && photo.pick ? "true" : "false");
    pickBtn.querySelector("i").className = "bi " + (photo && photo.pick ? "bi-flag-fill" : "bi-flag");
  }

  function renderKeywords() {
    kwBox.querySelectorAll(".ps-keyword").forEach((n) => n.remove());
    (photo ? photo.keywords : []).forEach((word) => {
      const chip = doc.createElement("span");
      chip.className = "ps-keyword";
      chip.textContent = word;
      const remove = doc.createElement("button");
      remove.type = "button";
      remove.className = "ps-keyword-remove";
      remove.setAttribute("aria-label", "Remove keyword " + word);
      remove.textContent = "\u00d7";
      if (!edits) remove.setAttribute("aria-disabled", "true");
      remove.addEventListener("click", () => save("keywords", photo.keywords.filter((w) => w !== word)));
      chip.append(remove);
      kwBox.insertBefore(chip, kwInput);
    });
  }

  function render() {
    headline.value = photo ? photo.headline : "";
    caption.value = photo ? photo.caption : "";
    kwInput.value = "";
    renderFlags();
    renderKeywords();
    renderSuggestions();
  }

  // "Suggested: … · Use · Dismiss" under each field the AI inbox has text for
  function renderSuggestions() {
    const rows = photo && suggestion && suggestion.path === photo.path ? suggestionRows(suggestion, photo) : [];
    for (const [field, box] of Object.entries(suggestBoxes)) {
      const row = rows.find((r) => r.field === field);
      box.hidden = !row;
      box.textContent = "";
      if (!row) continue;
      const label = doc.createElement("span");
      label.className = "ps-suggestion-text";
      label.textContent = "Suggested: " + row.text;
      const use = doc.createElement("button");
      use.type = "button";
      use.className = "ps-link-btn";
      use.textContent = "Use";
      use.title = "Write this into the photo (and its copies)";
      if (!edits) use.setAttribute("aria-disabled", "true");
      use.addEventListener("click", () => useSuggestion(row));
      const dismiss = doc.createElement("button");
      dismiss.type = "button";
      dismiss.className = "ps-link-btn";
      dismiss.textContent = "Dismiss";
      dismiss.addEventListener("click", () => dismissSuggestion(row.field));
      box.append(label, " \u00b7 ", use, " \u00b7 ", dismiss);
    }
  }

  function suggest(item) {
    suggestion = item;
    renderSuggestions();
  }

  async function forget(path, field) {
    try {
      await fetch("/api/inbox/discard", { method: "POST", headers: { "Content-Type": "application/json" },
                                          body: JSON.stringify({ items: [{ path, fields: [field] }] }) });
    } catch (e) { /* the inbox keeps it; nothing else is lost */ }
    if (suggestion && suggestion.path === path && suggestion.fields) {
      const fields = { ...suggestion.fields };
      delete fields[field];
      suggestion = { ...suggestion, fields };
    }
    renderSuggestions();
    doc.dispatchEvent(new CustomEvent("ps:inbox", { detail: { paths: [path] } }));
  }

  async function useSuggestion(row) {
    if (!photo || !edits) return;
    const path = photo.path;
    if (await act([{ kind: "fields", fields: { [row.field]: row.value }, withCopies: true }])) forget(path, row.field);
  }

  function dismissSuggestion(field) {
    if (photo) forget(photo.path, field);
  }

  // A new photo: stars and flags work at once (from its tile); the text
  // fields wait, read-only, for its metadata
  function clear(item) {
    suggestion = null;
    renderHidden(null);
    photo = { ...seedFromItem(item), ...(overrides.get(item.path) || {}) };
    setEnabled(!!edits, { fields: false });
    render();
    if (!inflight.get(item.path)) setStatus("");
  }

  // A run renamed photos: the photo shown and its unsaved changes follow
  doc.addEventListener("ps:job-finished", (e) => {
    for (const [from, to] of e.detail.renamed || []) {
      if (photo && photo.path === from) photo.path = to;
      for (const map of [overrides, inflight]) {
        if (map.has(from)) {
          map.set(to, map.get(from));
          map.delete(from);
        }
      }
    }
  });

  // Protect RAW originals: the fields hidden in PhotoShell, each with Restore (or a conflict's two choices)
  const hiddenBox = $("ps-viewer-hidden");
  function renderHidden(summary) {
    if (!hiddenBox) return;
    const rows = summary ? hiddenRows(summary) : [];
    hiddenBox.hidden = !rows.length;
    hiddenBox.innerHTML = rows.map((r, i) => `
      <div class="ps-viewer-hidden-row${r.actions.length > 1 ? " ps-viewer-hidden-conflict" : ""}">
        <div><strong>${escapeHtml(r.label)}</strong> \u00b7 ${escapeHtml(r.text)}
          <span class="ps-viewer-hidden-note">${escapeHtml(r.note)}</span></div>
        <div class="ps-viewer-hidden-actions">${r.actions.map((a, j) => `
          <button type="button" class="btn btn-sm btn-outline-secondary" data-row="${i}" data-action="${j}"
                  ${edits ? "" : "disabled"}>${escapeHtml(a.label)}</button>`).join("")}</div>
      </div>`).join("");
    hiddenBox.onclick = (e) => {
      const button = e.target.closest && e.target.closest("button[data-row]");
      if (!button) return;
      const action = rows[Number(button.dataset.row)].actions[Number(button.dataset.action)];
      markerAct(action.fields, action.label === "Restore" ? "Restored" : "Saved");
    };
  }

  // A marker change (Restore, Keep hidden, Use the new value): a recorded run like any edit; the panel
  // then reads the photo again
  async function markerAct(fields, okText) {
    if (!photo || !edits) return;
    const path = photo.path;
    const library = store.get().library || "";
    setStatus("Saving\u2026");
    const pending = edits.push({ kind: "fields", fields, paths: [path], root: rootFor(), library,
                                 includeOriginals: store.get().showOriginals });
    history.record({ path, library, done: pending.then((r) => (r.ok && r.runId ? [{ runId: r.runId, dir: r.dir }] : [])) });
    const result = await pending;
    if (result.error) setStatus(result.error, "error");
    else setStatus(okText, "", { undo: true });
    reload(path);
    legacy.refreshRuns();
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: [path], change: null } }));
  }

  function load(item, summary) {
    renderHidden(summary);
    const m = summary.metadata || {};
    const rating = Number(m.Rating);
    photo = {
      path: item.path,
      rating: Number.isFinite(rating) ? rating : 0,
      pick: summary.pick === undefined ? null : summary.pick,
      headline: m.Headline ? String(m.Headline) : "",
      caption: m["Caption-Abstract"] ? String(m["Caption-Abstract"]) : "",
      keywords: keywordsOf(m.Keywords),
      ...(overrides.get(item.path) || {}),
    };
    setEnabled(!!edits);
    render();
  }

  function rootFor() {
    const { scope, library } = store.get();
    return scope === "library" ? library : legacy.currentFolder();
  }

  // Send ``list`` (edits of this photo) through the queue; the panel shows the change at once.
  // Resolves true when every edit was saved.
  async function act(list) {
    if (!photo || !edits || !list.length) return false;
    const path = photo.path;
    const library = store.get().library || "";
    const root = rootFor();
    const change = {};
    for (const e of list) {
      if (e.kind === "pick") change.pick = e.pick;
      else Object.assign(change, e.fields);
    }
    overrides.set(path, { ...(overrides.get(path) || {}), ...change });
    Object.assign(photo, change);
    render();
    inflight.set(path, (inflight.get(path) || 0) + 1);
    const includeOriginals = store.get().showOriginals;
    const pending = Promise.all(list.map((e) => edits.push({ ...e, paths: [path], root, library, includeOriginals })));
    // recorded now, so Ctrl+Z right after this press undoes this press (once it's saved)
    history.record({ path, library, done: pending.then((rs) => rs.filter((r) => r.ok && r.runId)
      .map((r) => ({ runId: r.runId, dir: r.dir }))) });
    const results = await pending;
    inflight.set(path, inflight.get(path) - 1);
    const failed = results.find((r) => r.error);
    if (!inflight.get(path) || failed) overrides.delete(path);
    if (failed) {
      setStatus(failed.error, "error");
      reload(path);
    } else {
      const warned = results.find((r) => r.warning);
      const text = !warned ? "Saved" : warned.warning.startsWith("Saved") ? warned.warning
        : "Saved, but " + warned.warning.toLowerCase();
      setStatus(text, warned ? "warning" : "", { undo: true });
      // a camera file's clear may have hidden a field (Protect RAW originals), a set unhidden one
      if (isCameraFile(path) && !inflight.get(path)) reload(path);
    }
    legacy.refreshRuns();
    // the tiles show what was saved: after a failure they read the photo again
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: [path], change: failed ? null : change,
                                                               copies: list.some((e) => e.withCopies) } }));
    return !failed;
  }

  async function undoLast() {
    if (!edits) return;
    setStatus("Undoing\u2026");
    const last = await history.takeLast();
    if (!last) {
      setStatus("Nothing to undo here");
      return;
    }
    const results = await Promise.all([...last.runs].reverse().map((r) =>
      edits.push({ kind: "undo", runId: r.runId, dir: r.dir, library: last.library, paths: [last.path] })));
    overrides.delete(last.path);
    const failed = results.find((r) => r.error);
    setStatus(failed ? failed.error : "Undone", failed ? "error" : "", { undo: !failed });
    reload(last.path);
    legacy.refreshRuns();
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: [last.path], change: null } }));
  }

  function save(name, value) {
    if (!photo || JSON.stringify(photo[name]) === JSON.stringify(value)) return;
    act([{ kind: "fields", fields: { [name]: value } }]);
  }

  function key(k) {
    if (!photo) return;
    const list = editsForKey(k, photo);
    if (!list.length && /^[pP]$/.test(k) && photo.pick === null) {
      setStatus("Picks need the library catalog (Settings \u203a Library)", "warning");
      return;
    }
    act(list);
  }

  // Enter saves a field; Esc reverts it and leaves it (the next Esc closes the viewer)
  function wireField(field, name) {
    field.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        field.value = photo && name ? photo[name] : "";
        viewerRoot.focus();
      } else if (e.key === "Enter" && !e.shiftKey && name) {
        e.preventDefault();
        save(name, field.value);
      }
    });
    if (name) field.addEventListener("blur", () => save(name, field.value));
  }
  wireField(headline, "headline");
  wireField(caption, "caption");
  wireField(kwInput, null);

  function addTyped() {
    if (!photo || !kwInput.value.trim()) return;
    const next = addKeywords(photo.keywords, kwInput.value);
    kwInput.value = "";
    save("keywords", next);
  }
  kwInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      addTyped();
    }
  });
  kwInput.addEventListener("blur", addTyped);

  stars.forEach((b) => b.addEventListener("click", () => {
    const n = Number(b.dataset.rating);
    key(String(photo && photo.rating === n ? 0 : n));
  }));
  reject.addEventListener("click", () => key(photo && photo.rating === -1 ? "u" : "x"));
  pickBtn.addEventListener("click", () => {
    if (photo && photo.pick) act([{ kind: "pick", pick: false }]);
    else key("p");
  });
  unflag.addEventListener("click", () => key("u"));

  return { load, clear, key, undo: undoLast, suggest };
}
