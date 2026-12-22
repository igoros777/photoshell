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

import { editsForKey } from "./editqueue.js";
import { curatedLine } from "./inspector.js";
import { escapeHtml, formatCount } from "./util.js";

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

  let index = -1;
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
    position.textContent = `${formatCount(i + 1)} of ${formatCount(grid.total())}`;
    prev.disabled = stepIndex(items(), i, -1) === i;
    next.disabled = stepIndex(items(), i, 1) === i && !grid.hasMore();
    if (!keepImage) {
      line.textContent = "Reading metadata\u2026";
      groups = [];
      renderMeta();
      editor.clear(item);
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
    } catch (e) {
      if (mine !== request) return;
      line.textContent = "Couldn't read the metadata";
      groups = [];
      metaEl.textContent = "";
    }
  }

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
  });

  const editor = initEditor({
    store, legacy, edits, viewerRoot: root, doc,
    reload: (path) => { if (isOpen() && current() && current().path === path) show(index, { keepImage: true }); },
  });

  prev.addEventListener("click", () => step(-1));
  next.addEventListener("click", () => step(1));
  $("ps-viewer-close").addEventListener("click", close);
  $("ps-viewer-rotate").addEventListener("click", () => {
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

  let photo = null;                 // {path, rating, pick, headline, caption, keywords}
  const overrides = new Map();      // path -> values sent but not yet saved
  const inflight = new Map();       // path -> actions not yet answered
  const history = [];               // [{path, library, runs: [{runId, dir}]}], newest last

  function setStatus(text, kind = "", { undo = false } = {}) {
    status.className = "ps-viewer-status" + (kind ? " ps-status-" + kind : "");
    status.textContent = text;
    if (undo && history.length) {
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
      remove.disabled = !edits;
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
  }

  function clear(item) {
    photo = null;
    controls.forEach((c) => { c.disabled = true; });
    render();
    if (!inflight.get(item.path)) setStatus("");
  }

  function load(item, summary) {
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
    controls.forEach((c) => { c.disabled = !edits; });
    render();
  }

  function rootFor() {
    const { scope, library } = store.get();
    return scope === "library" ? library : legacy.currentFolder();
  }

  // Send ``list`` (edits of this photo) through the queue; the panel shows the change at once
  async function act(list) {
    if (!photo || !edits || !list.length) return;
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
    const results = await Promise.all(list.map((e) => edits.push({ ...e, paths: [path], root, library })));
    inflight.set(path, inflight.get(path) - 1);
    const runs = results.filter((r) => r.ok && r.runId).map((r) => ({ runId: r.runId, dir: r.dir }));
    const last = history[history.length - 1];
    // collapsed star presses share one run: remember it once
    if (runs.length && !(last && last.runs.some((r) => runs.some((x) => x.runId === r.runId)))) {
      history.push({ path, library, runs });
    }
    const failed = results.find((r) => r.error);
    if (!inflight.get(path) || failed) overrides.delete(path);
    if (failed) {
      setStatus(failed.error, "error");
      reload(path);
    } else {
      const warned = results.find((r) => r.warning);
      setStatus(warned ? "Saved, but " + warned.warning.toLowerCase() : "Saved", warned ? "warning" : "", { undo: true });
    }
    legacy.refreshRuns();
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: [path], change } }));
  }

  async function undoLast() {
    if (!edits) return;
    const last = history.pop();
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

  return { load, clear, key, undo: undoLast };
}
