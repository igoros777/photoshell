// The search bar: "This folder" or "Library", the query (with folder limits
// like in:2025 or in:"Longwood Gardens"), chips for the parsed terms,
// suggestions while typing in:, camera: and lens:, and the ✨ AI search.
// Results go to the grid; notes from the server show under the bar.
//
// The pure helpers at the top are unit-tested; initFilterbar() wires the DOM.

import { describeQuery, parseQuery, removeToken } from "./query.js";
import { camerasLabel, chipsFromSummary, dateRangeLabel } from "./chips.js";
import { escapeHtml, formatCount } from "./util.js";

const DEBOUNCE_MS = 300;
const MAX_SUGGESTIONS = 12;

// The whitespace-delimited token under ``caret`` ("double quotes" keep spaces).
export function tokenAt(text, caret) {
  let start = 0;
  let quoted = false;
  for (let i = 0; i < caret; i += 1) {
    if (text[i] === '"') quoted = !quoted;
    if (!quoted && /\s/.test(text[i])) start = i + 1;
  }
  let end = caret;
  while (end < text.length) {
    if (text[end] === '"') quoted = !quoted;
    if (!quoted && /\s/.test(text[end])) break;
    end += 1;
  }
  return { start, end, token: text.slice(start, end) };
}

export function quoteValue(value) {
  return /\s/.test(value) ? `"${value}"` : value;
}

// Replace the token under the caret with key:value (and a space after it).
export function applySuggestion(text, caret, key, value) {
  const { start, end } = tokenAt(text, caret);
  const before = text.slice(0, start) + `${key}:${quoteValue(value)}`;
  let rest = text.slice(end);
  if (!rest) return { text: before + " ", caret: before.length + 1 };
  if (!/^\s/.test(rest)) rest = " " + rest;
  return { text: before + rest, caret: before.length };
}

export function suggestionKind(token) {
  const m = /^(in|camera|lens):(.*)$/i.exec(token);
  if (!m) return null;
  return { key: m[1].toLowerCase(), prefix: m[2].replace(/^"/, "").replace(/"$/, "") };
}

export function isEmptyQuery(q) {
  return !q.in.length && !q.text.length && !q.regex.length && !q.filters.length && !q.has.length
    && !q.missing.length && !q.type && !q.tags.length && !q.groups.exif.length && !q.groups.iptc.length
    && !(q.is || []).length;
}

// What a newly opened folder means for the search: reopening the last
// folder on page load keeps Library scope; opening one yourself goes there.
export function folderChangeAction({ scope, query, restored }) {
  if (scope === "library" && restored) return { scope: "library", action: "search" };
  return { scope: "folder", action: isEmptyQuery(parseQuery(query || "")) ? "folder" : "search" };
}

function valuesOf(discover, names) {
  const fields = [...(discover.exif_fields || []), ...(discover.iptc_fields || [])];
  const field = fields.find((f) => names.includes(String(f.field || f.name || "").toLowerCase()));
  return field && field.values ? field.values.map(String) : [];
}

export function initFilterbar({ store, legacy, grid, settings, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const input = $("ps-query");
  const clear = $("ps-query-clear");
  const chips = $("ps-query-chips");
  const notes = $("ps-search-notes");
  const suggest = $("ps-suggest");
  const scopeButtons = [...doc.querySelectorAll(".ps-scope-button")];
  const aiButton = $("ps-ai-button");
  const aiMenu = $("ps-ai-menu");
  const aiRun = $("ps-ai-run");
  let timer = null;
  let suggestions = [];
  let activeSuggestion = -1;
  let suggestRequest = 0;
  const discoverCache = new Map();

  // ---- Notes under the bar ----

  function showNotes(list) {
    notes.textContent = "";
    for (const note of list) {
      const div = doc.createElement("div");
      div.className = "ps-search-note" + (note.kind ? " ps-search-note-" + note.kind : "");
      div.textContent = note.text;
      if (note.action) {
        const btn = doc.createElement("button");
        btn.type = "button";
        btn.className = "ps-link-button";
        btn.textContent = note.action.label;
        btn.addEventListener("click", note.action.onClick);
        div.appendChild(btn);
      }
      notes.appendChild(div);
    }
  }

  const buildNote = () => ({ label: "Build\u2026", onClick: () => settings.open() });

  function onResult(data) {
    const list = (data.notes || []).map((text) => (
      text === "library catalog not built"
        ? { text: "The library catalog isn't built yet.", kind: "warning", action: buildNote() }
        : { text, kind: "info" }));
    showNotes(list.concat(parseNotes));
  }

  let parseNotes = [];

  // ---- Chips ----

  function renderChips(q) {
    chips.textContent = "";
    for (const chip of describeQuery(q)) {
      const el = doc.createElement("span");
      el.className = "ps-chip ps-chip-" + chip.kind;
      el.innerHTML = `<span>${escapeHtml(chip.label)}</span>`;
      const x = doc.createElement("button");
      x.type = "button";
      x.className = "ps-chip-remove";
      x.setAttribute("aria-label", "Remove " + chip.label);
      x.innerHTML = '<i class="bi bi-x" aria-hidden="true"></i>';
      x.addEventListener("click", () => {
        setQuery(removeToken(input.value, chip.token));
        run();
        input.focus();
      });
      el.appendChild(x);
      chips.appendChild(el);
    }
  }

  // ---- Running a search ----

  function requestBody(q) {
    const { scope, library, thisLevelOnly, showOriginals } = store.get();
    const { tokens, errors, ...parts } = q;
    return { ...parts, scope, folder: legacy.currentFolder() || undefined, library: library || undefined,
             this_level: scope === "folder" && thisLevelOnly, ...(showOriginals ? { include_originals: true } : {}) };
  }

  function setQuery(text) {
    input.value = text;
    clear.hidden = !text;
    store.set({ query: text });
  }

  function run() {
    clearTimeout(timer);
    const q = parseQuery(input.value);
    renderChips(q);
    parseNotes = q.errors.map((text) => ({ text, kind: "warning" }));
    const { scope, library } = store.get();
    if (scope === "library") {
      if (!library) {
        showNotes([{ text: "Choose your library folder to search across shoots.", kind: "warning",
                     action: { label: "Choose\u2026", onClick: () => settings.open() } }]);
        return Promise.resolve();
      }
      showNotes(parseNotes);
      return grid.showQuery(requestBody(q), { library: true, onResult });
    }
    const folder = legacy.currentFolder();
    showNotes(parseNotes);
    if (!folder) return Promise.resolve();
    return isEmptyQuery(q) ? grid.showFolder(folder) : grid.showQuery(requestBody(q), { library: false, onResult });
  }

  input.addEventListener("input", () => {
    clear.hidden = !input.value;
    store.set({ query: input.value });
    clearTimeout(timer);
    timer = setTimeout(run, DEBOUNCE_MS);
    updateSuggestions();
  });
  clear.addEventListener("click", () => {
    setQuery("");
    closeSuggestions();
    run();
    input.focus();
  });

  // ---- Scope ----

  function renderScope() {
    const { scope } = store.get();
    for (const b of scopeButtons) b.setAttribute("aria-pressed", b.dataset.scope === scope ? "true" : "false");
    input.placeholder = scope === "library"
      ? 'Search every shoot: in:2025, in:"Longwood Gardens", words, camera:X-T3\u2026'
      : 'Words, in:2025, camera:X-T3, iso:>3200, has:gps, !caption\u2026';
  }

  function setScope(scope) {
    if (scope === store.get().scope) return;
    if (!grid.confirmLeave()) return;
    if (scope === "library" && !store.get().library) {
      settings.open(() => {
        if (store.get().library) setScope("library");
      });
      return;
    }
    store.set({ scope });
    run();
  }
  scopeButtons.forEach((b) => b.addEventListener("click", () => setScope(b.dataset.scope)));
  store.subscribe(["scope"], renderScope);
  store.subscribe(["library"], () => { if (store.get().scope === "library") run(); });

  // The grid asks before showing a newly opened folder
  grid.hooks.folderChanged = (path, detail = {}) => {
    const next = folderChangeAction({ scope: store.get().scope, query: input.value, restored: !!detail.restored });
    if (next.scope !== store.get().scope) store.set({ scope: next.scope });
    if (next.action === "folder") return false;
    run();
    return true;
  };
  // A folder link in library results opens that folder as it is
  grid.hooks.beforeOpenFolder = () => {
    setQuery("");
    renderChips(parseQuery(""));
    showNotes([]);
    store.set({ scope: "folder" });
  };

  // ---- Suggestions (in:, camera:, lens:) ----

  function closeSuggestions() {
    suggestions = [];
    activeSuggestion = -1;
    suggest.hidden = true;
    suggest.textContent = "";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function renderSuggestions(key) {
    suggest.textContent = "";
    if (!suggestions.length) {
      closeSuggestions();
      return;
    }
    suggestions.forEach((value, i) => {
      const li = doc.createElement("li");
      li.id = "ps-suggest-" + i;
      li.className = "ps-suggest-item" + (i === activeSuggestion ? " active" : "");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", i === activeSuggestion ? "true" : "false");
      li.innerHTML = `<span class="ps-suggest-key">${key}:</span>${escapeHtml(value)}`;
      li.addEventListener("mousedown", (e) => {
        e.preventDefault();
        accept(i, key);
      });
      suggest.appendChild(li);
    });
    suggest.hidden = false;
    suggest.dataset.key = key;
    input.setAttribute("aria-expanded", "true");
    if (activeSuggestion >= 0) input.setAttribute("aria-activedescendant", "ps-suggest-" + activeSuggestion);
  }

  async function discover(key) {
    const { scope, library } = store.get();
    const root = scope === "library" ? library : legacy.currentFolder();
    if (!root) return {};
    const url = scope === "library"
      ? "/api/catalog/discover?path=" + encodeURIComponent(root)
      : "/api/search/discover?recursive=1&path=" + encodeURIComponent(root);
    if (!discoverCache.has(url)) {
      discoverCache.set(url, fetch(url).then((r) => r.json()).catch(() => ({})));
    }
    return discoverCache.get(url);
  }

  async function updateSuggestions() {
    const { token } = tokenAt(input.value, input.selectionStart);
    const kind = suggestionKind(token);
    if (!kind) {
      closeSuggestions();
      return;
    }
    const mine = ++suggestRequest;
    const want = kind.prefix.toLowerCase();
    let values = [];
    try {
      if (kind.key === "in") {
        const { library } = store.get();
        const root = library || legacy.currentFolder();
        if (!root) return;
        const res = await fetch(`/api/query/folders?library=${encodeURIComponent(root)}&prefix=${encodeURIComponent(kind.prefix)}`);
        values = (await res.json()).folders || [];
      } else {
        const data = await discover(kind.key);
        values = valuesOf(data, kind.key === "camera" ? ["model"] : ["lens_model", "lensmodel"])
          .filter((v) => v.toLowerCase().includes(want));
      }
    } catch (e) {
      values = [];
    }
    if (mine !== suggestRequest) return;
    suggestions = values.slice(0, MAX_SUGGESTIONS);
    activeSuggestion = -1;
    renderSuggestions(kind.key);
  }

  function accept(index, key) {
    const value = suggestions[index];
    if (value === undefined) return;
    const next = applySuggestion(input.value, input.selectionStart, key, value);
    setQuery(next.text);
    input.setSelectionRange(next.caret, next.caret);
    closeSuggestions();
    run();
  }

  input.addEventListener("keydown", (e) => {
    if (!suggest.hidden && suggestions.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const step = e.key === "ArrowDown" ? 1 : -1;
        activeSuggestion = (activeSuggestion + step + suggestions.length) % suggestions.length;
        renderSuggestions(suggest.dataset.key);
        return;
      }
      if ((e.key === "Enter" || e.key === "Tab") && activeSuggestion >= 0) {
        e.preventDefault();
        accept(activeSuggestion, suggest.dataset.key);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        closeSuggestions();
        return;
      }
    }
    if (e.key === "Enter") {
      e.preventDefault();
      run();
    }
  });
  input.addEventListener("blur", () => setTimeout(closeSuggestions, 150));
  input.addEventListener("click", updateSuggestions);

  // ---- ✨ AI search ----

  function setAiMenu(open) {
    aiMenu.hidden = !open;
    aiButton.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) {
      legacy.fetchPrompts("ai_search");
      legacy.fetchOllamaModels();
    }
  }
  aiButton.addEventListener("click", () => setAiMenu(aiMenu.hidden));
  aiMenu.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      setAiMenu(false);
      aiButton.focus();
    }
  });
  doc.addEventListener("click", (e) => {
    if (!aiMenu.hidden && !aiMenu.contains(e.target) && !aiButton.contains(e.target)) setAiMenu(false);
  });

  aiRun.addEventListener("click", async () => {
    const q = parseQuery(input.value);
    const words = q.text.join(" ").trim();
    const model = $("ais-model-select").value;
    const { scope, library, thisLevelOnly, showOriginals } = store.get();
    if (!words) {
      showNotes([{ text: "Describe what you're looking for in the search box first.", kind: "warning" }]);
      return;
    }
    if (!model) {
      showNotes([{ text: "Choose an Ollama model (is Ollama running?).", kind: "warning" }]);
      return;
    }
    const promptText = $("ais-prompt-text");
    aiRun.disabled = true;
    showNotes([{ text: "Asking the model for keywords\u2026", kind: "info" }]);
    try {
      const res = await fetch("/api/ai_search", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: words, model, scope, in: q.in,
          folder: legacy.currentFolder() || undefined, library: library || undefined,
          this_level: scope === "folder" && thisLevelOnly,
          include_originals: showOriginals || undefined,
          prompt_id: parseInt($("ais-prompt-select").value, 10) || 1,
          prompt_text: promptText && !promptText.readOnly ? promptText.value.trim() : "",
        }),
      });
      const data = await res.json();
      if (data.error) {
        showNotes([{ text: data.error, kind: "warning" }]);
        return;
      }
      setAiMenu(false);
      grid.showItems(data.items || [], { library: scope === "library" });
      const list = (data.notes || []).map((text) => (
        text === "library catalog not built"
          ? { text: "AI search needs the library catalog.", kind: "warning", action: buildNote() }
          : { text, kind: "info" }));
      if (data.keywords && data.keywords.length) list.unshift({ text: "AI keywords: " + data.keywords.join(", "), kind: "info" });
      showNotes(list);
    } catch (e) {
      showNotes([{ text: "AI search failed", kind: "warning" }]);
    } finally {
      aiRun.disabled = false;
    }
  });

  // ---- Coverage chips: filter to the photos missing something; set up the fixing step ----

  const coverage = $("ps-coverage");
  let coverageRequest = 0;

  function hasToken(token) {
    return input.value.split(/\s+/).includes(token);
  }

  function toggleToken(token) {
    setQuery(hasToken(token) ? removeToken(input.value, token) : (input.value.trim() + " " + token).trim());
    return run();
  }

  async function fix(chip) {
    if (!legacy.enableStep(chip.step)) {
      legacy.showToast("That step can't be turned on with the steps already ticked", "warning");
      return;
    }
    if (!hasToken(chip.token)) await toggleToken(chip.token);
    await grid.selectAll();
    store.set({ inspectorOpen: true });
  }

  function renderCoverage(summary) {
    coverage.textContent = "";
    if (summary.needs_catalog) {
      coverage.innerHTML = '<span class="ps-coverage-note">Build the library catalog (Settings) to see the library\u2019s coverage</span>';
      return;
    }
    if (summary.error) {
      coverage.innerHTML = `<span class="ps-coverage-note">${escapeHtml(summary.error)}</span>`;
      return;
    }
    for (const chip of chipsFromSummary(summary)) {
      const group = doc.createElement("span");
      group.className = "ps-cov";
      const button = doc.createElement("button");
      button.type = "button";
      button.className = "ps-cov-chip" + (chip.count === chip.total ? " ps-cov-complete" : "");
      button.setAttribute("aria-pressed", hasToken(chip.token) ? "true" : "false");
      button.title = chip.key === "rating" ? "Show the photos with stars"
        : chip.count === chip.total ? `Every photo has ${chip.key}` : `Show the photos without ${chip.key}`;
      button.innerHTML = `<span class="ps-cov-bar" style="--ps-cov:${Math.round((100 * chip.count) / chip.total)}%"></span>${escapeHtml(chip.label)}`;
      button.addEventListener("click", () => toggleToken(chip.token).then(() => renderCoverage(summary)));
      group.appendChild(button);
      if (chip.step && chip.count < chip.total) {
        const action = doc.createElement("button");
        action.type = "button";
        action.className = "ps-cov-fix";
        action.textContent = "\u25b8 " + chip.action;
        action.title = `Tick the step that fills in ${chip.key}, select the photos without it and open the step`;
        // app.js closes a step's settings on any click in the photo area: this click opens one
        action.addEventListener("click", (e) => { e.stopPropagation(); fix(chip); });
        group.appendChild(action);
      }
      coverage.appendChild(group);
    }
    const extra = [dateRangeLabel(summary.date_min, summary.date_max), camerasLabel(summary.cameras)].filter(Boolean);
    if (summary.source === "catalog" && summary.indexed < summary.total) {
      extra.push(`catalog covers ${formatCount(summary.indexed)} of ${formatCount(summary.total)}`);
    }
    if (extra.length) {
      const span = doc.createElement("span");
      span.className = "ps-coverage-note";
      span.textContent = extra.join(" \u00b7 ");
      coverage.appendChild(span);
    }
  }

  async function refreshCoverage() {
    const { scope, library, thisLevelOnly, showOriginals } = store.get();
    const path = scope === "library" ? library : legacy.currentFolder();
    const mine = ++coverageRequest;
    if (!path) {
      coverage.textContent = "";
      doc.dispatchEvent(new CustomEvent("ps:summary", { detail: { summary: null, scope } }));
      return;
    }
    const params = new URLSearchParams({ path, recursive: scope === "library" || !thisLevelOnly ? "1" : "0", scope });
    if (library) params.set("library", library);
    if (showOriginals) params.set("originals", "1");
    coverage.innerHTML = '<span class="ps-coverage-note">Reading the photos\u2026</span>';
    let summary;
    try {
      summary = await (await fetch("/api/folder_summary?" + params.toString())).json();
    } catch (e) {
      summary = { error: "Couldn't read the photos" };
    }
    if (mine !== coverageRequest) return;
    renderCoverage(summary);
    if (!summary.error && !summary.needs_catalog) doc.dispatchEvent(new CustomEvent("ps:summary", { detail: { summary, scope } }));
  }

  doc.addEventListener("ps:folder", refreshCoverage);
  doc.addEventListener("ps:content-changed", refreshCoverage);
  // stars, flags, captions edited: count again once a burst of edits settles
  let editedTimer = null;
  doc.addEventListener("ps:edited", () => {
    clearTimeout(editedTimer);
    editedTimer = setTimeout(refreshCoverage, 800);
  });
  store.subscribe(["scope", "thisLevelOnly", "library"], refreshCoverage);
  store.subscribe(["showOriginals"], () => {
    refreshCoverage();
    // a search on screen runs again with or without the originals (the folder itself: grid.js)
    if (store.get().scope === "library" || !isEmptyQuery(parseQuery(input.value))) run();
  });
  function markChips() {
    coverage.querySelectorAll(".ps-cov-chip").forEach((b, i) => {
      const chip = ["!gps", "!caption", "!keywords", "!headline"][i];
      b.setAttribute("aria-pressed", hasToken(chip) ? "true" : "false");
    });
  }
  input.addEventListener("input", markChips);

  // Another part of the page asks to see the photos without something (the
  // GPS note's "Show them"): the token joins the search, once.
  async function showWithout(token) {
    if (!hasToken(token)) await toggleToken(token);
    markChips();
  }

  // ---- Start: restore the scope and query ----

  setQuery(store.get().query);
  renderScope();
  renderChips(parseQuery(input.value));
  if (store.get().scope === "library" || !isEmptyQuery(parseQuery(input.value))) {
    // run once a folder is known (library scope can run right away)
    if (store.get().scope === "library") run();
  }

  return { run, setScope, setQuery, showWithout };
}
