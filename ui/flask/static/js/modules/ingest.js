// Ingest from card: the dialog in front of ingest_card.sh (POST /api/ingest).
// Pick the card (a drive letter like D:\ or a folder), a new shoot (date and
// name, in the library folder) or an existing one; Preview lists what would
// be copied per camera; Start copies with progress, MB/s and Cancel; at the
// end "Open for culling" opens the photos folder that got the most stills.
//
// summaryRows(), cullFolder(), formatRate(), etaText(), doneText(),
// cameraInputs() and recentShoots() are pure and unit-tested; initIngest()
// wires the page.

import { escapeHtml, formatCount } from "./util.js";

const SOURCE_KEY = "photoshell.ingest.source";
const NEW = new Set(["copy", "clash"]);
const STILL = new Set(["raw", "dng", "jpg"]);

const stemOf = (path) => String(path || "").replace(/\.[^./]*$/, "").toLowerCase();
const parentOf = (path) => String(path || "").replace(/\/[^/]*$/, "");
const plural = (n, word, many = word + "s") => `${formatCount(n)} ${n === 1 ? word : many}`;

// One row per camera (by name), the files that aren't photos or videos last
export function summaryRows(summary, files) {
  const rows = new Map();
  let other = 0;
  for (const f of files || []) {
    if (f.action === "other") {
      other += 1;
      continue;
    }
    const key = f.camera || "";
    if (!rows.has(key)) {
      rows.set(key, { camera: f.camera || null, equipment: f.equipment || null, unknown: !!f.camera_unknown,
                      raw: 0, jpg: 0, video: 0, other: 0, skip: 0, bytes: 0 });
    }
    const row = rows.get(key);
    if (f.action === "skip") {
      row.skip += 1;
      continue;
    }
    row[f.kind === "dng" ? "raw" : f.kind] += 1;
    row.bytes += f.size || 0;
  }
  const out = [...rows.values()].sort((a, b) => String(a.camera).localeCompare(String(b.camera)));
  if (other) out.push({ camera: null, equipment: null, unknown: false, raw: 0, jpg: 0, video: 0, other, skip: 0, bytes: 0 });
  return out;
}

// The ".../photos" folder that got the most new stills (else the most stills there)
export function cullFolder(files) {
  const count = (list) => {
    const n = new Map();
    for (const f of list) {
      if (!f.dest || !STILL.has(f.kind)) continue;
      const folder = parentOf(parentOf(f.dest));
      n.set(folder, (n.get(folder) || 0) + 1);
    }
    return [...n.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  };
  const fresh = count((files || []).filter((f) => NEW.has(f.action)));
  const any = fresh.length ? fresh : count((files || []).filter((f) => f.action === "skip"));
  return any.length ? any[0][0] : null;
}

// How many bytes the ingest has copied: its finished files, or further into a large one.
export function copiedBytes(result, progress) {
  return Math.max((result && result.bytes_copied) || 0, (progress && progress.bytes) || 0);
}

export function formatRate(bytes, seconds) {
  if (!(seconds > 0)) return "";
  const rate = bytes / seconds;
  if (rate >= 1e9) return `${(rate / 1e9).toFixed(1)} GB/s`;
  const mb = rate / 1e6;
  return `${mb >= 10 || mb === 0 ? Math.round(mb) : mb.toFixed(1)} MB/s`;
}

export function etaText(done, total, seconds) {
  if (!(done > 0) || !(seconds > 0) || done >= total) return "";
  const left = ((total - done) / done) * seconds;
  return left < 90 ? `about ${Math.round(left)} s left` : `about ${Math.round(left / 60)} min left`;
}

function humanBytes(n) {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n || 0} bytes`;
}

function andList(parts) {
  return parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts[parts.length - 1] : parts[0] || "";
}

// "352 pairs and 3 videos copied and checked · 0 already there"
export function doneText(files, result, summary) {
  const skip = (summary && summary.skip) || 0;
  const there = skip ? ` \u00b7 ${formatCount(skip)} already there` : "";
  const failed = (result && result.failed) || 0;
  const copied = (result && result.copied) || 0;
  if (!copied && !failed) return `Nothing new on the card${there}`;
  if (failed) return `${plural(copied, "file")} copied and checked \u00b7 ${formatCount(failed)} failed (see the Log)${there}`;
  const fresh = (files || []).filter((f) => NEW.has(f.action));
  const raws = new Map(fresh.filter((f) => f.kind === "raw" || f.kind === "dng").map((f) => [stemOf(f.src), f]));
  let pairs = 0;
  let jpg = 0;
  for (const f of fresh.filter((x) => x.kind === "jpg")) {
    if (raws.delete(stemOf(f.src))) pairs += 1;
    else jpg += 1;
  }
  const video = fresh.filter((f) => f.kind === "video").length;
  const parts = [];
  if (pairs) parts.push(plural(pairs, "pair"));
  if (raws.size) parts.push(`${formatCount(raws.size)} RAW`);
  if (jpg) parts.push(`${formatCount(jpg)} JPG`);
  if (video) parts.push(plural(video, "video"));
  return `${andList(parts) || plural(copied, "file")} copied and checked${there}`;
}

// Which cameras ask where their files go: the ones the config doesn't list,
// and any the user already answered for (``chosen``: model -> category/equipment)
export function cameraInputs(rows, chosen) {
  return (rows || []).filter((r) => r.camera !== null && (r.unknown || chosen.has(r.camera)))
    .map((r) => ({ model: r.camera, value: chosen.get(r.camera) || r.equipment }));
}

// A library's folders for the "existing shoot" list: dated ones first, newest first
export function recentShoots(dirs) {
  const dated = (d) => /^\d{4}-\d\d-\d\d/.test(d.name);
  return (dirs || []).slice().sort((a, b) => {
    if (dated(a) !== dated(b)) return dated(a) ? -1 : 1;
    return dated(a) ? b.name.localeCompare(a.name) : a.name.localeCompare(b.name);
  });
}

export function initIngest({ store, legacy, settings = null, doc = document, win = window }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-ingest");
  if (!dialog) return null;
  const openButton = $("btn-ingest");
  const source = $("ps-ingest-source");
  const hint = $("ps-ingest-hint");
  const mode = $("ps-ingest-mode");
  const date = $("ps-ingest-date");
  const name = $("ps-ingest-name");
  const libraryNote = $("ps-ingest-library");
  const shoot = $("ps-ingest-shoot");
  const shootList = $("ps-ingest-shoots");
  const summaryBox = $("ps-ingest-summary");
  const camerasBox = $("ps-ingest-cameras");
  const progressBox = $("ps-ingest-progress");
  const bar = $("ps-ingest-bar");
  const rateText = $("ps-ingest-rate");
  const status = $("ps-ingest-status");
  const previewButton = $("ps-ingest-preview");
  const startButton = $("ps-ingest-start");
  const cancelButton = $("ps-ingest-cancel");
  const cullButton = $("ps-ingest-open-cull");
  const shootButton = $("ps-ingest-open-shoot");
  const backdrop = doc.createElement("div");
  backdrop.className = "ps-dialog-backdrop";
  backdrop.hidden = true;
  doc.body.appendChild(backdrop);

  let plan = null;          // {summary, files}: the last preview
  let job = null;           // the running job's id
  let finished = null;      // {cull, shoot} after an ingest
  const chosen = new Map(); // camera model -> "category/equipment" the user typed (kept across previews)

  const storage = (() => { try { return win.localStorage; } catch (e) { return null; } })();

  function setStatus(text, kind = "") {
    status.textContent = text;
    status.dataset.kind = kind;
  }

  function showMode() {
    const existing = mode.value === "existing";
    $("ps-ingest-new").hidden = existing;
    $("ps-ingest-existing").hidden = !existing;
    const library = store.get().library;
    libraryNote.textContent = library ? `In the library folder: ${library}`
      : "Set the library folder in Settings first (new shoots go there)";
  }

  async function fillShoots() {
    const library = store.get().library;
    shootList.textContent = "";
    if (!library) return;
    try {
      const data = await (await fetch("/api/browse?path=" + encodeURIComponent(library))).json();
      for (const d of recentShoots(data.dirs || []).slice(0, 50)) {
        const option = doc.createElement("option");
        option.value = d.path;
        option.label = d.name;
        shootList.appendChild(option);
      }
    } catch (e) { /* the list is a convenience */ }
  }

  function buttons() {
    const running = !!job;
    previewButton.disabled = running;
    startButton.disabled = running || !plan || !plan.summary || !(plan.summary.copy > 0);
    cancelButton.hidden = !running;
    cullButton.hidden = !(finished && finished.cull);
    shootButton.hidden = !finished;
  }

  function stale() {
    if (job) return;
    if (plan) setStatus("Changed: Preview again to see what will be copied");
    plan = null;
    finished = null;
    buttons();
  }

  function request(dryRun) {
    const body = { source: source.value.trim(), dry_run: dryRun };
    if (mode.value === "existing") {
      body.shoot = shoot.value.trim();
      if (store.get().library) body.library = store.get().library;
    } else {
      body.library = store.get().library || "";
      body.name = name.value.trim();
      if (date.value) body.date = date.value;
    }
    const cameras = {};
    camerasBox.querySelectorAll("input[data-model]").forEach((input) => {
      if (input.value.trim()) cameras[input.dataset.model] = input.value.trim();
    });
    if (Object.keys(cameras).length) body.cameras = cameras;
    return body;
  }

  function problem(body) {
    if (!body.source) return "Name the card: a drive letter like D:\\ or a folder";
    if (mode.value === "existing") return body.shoot ? "" : "Choose the shoot to add to";
    if (!body.library) return "Set the library folder in Settings first";
    return body.name ? "" : "Name the new shoot";
  }

  async function post(body) {
    const res = await fetch("/api/ingest", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify(body) });
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    return { ok: res.ok, status: res.status, data };
  }

  async function follow(id, onTick) {
    const started = Date.now();
    for (;;) {
      let data;
      try {
        data = await (await fetch("/api/status/" + encodeURIComponent(id))).json();
      } catch (e) {
        data = null;
      }
      if (data && onTick) onTick(data, (Date.now() - started) / 1000);
      if (data && data.status !== "running") return data;
      await new Promise((r) => setTimeout(r, 400));
    }
  }

  function renderSummary(summary, files) {
    const rows = summaryRows(summary, files);
    const body = rows.map((r) => r.camera === null
      ? ""
      : `<tr><th scope="row">${escapeHtml(r.camera)}${r.unknown ? ' <span class="ps-ingest-new-camera">new camera</span>' : ""}</th>
           <td>${escapeHtml(r.equipment || "")}</td><td>${r.raw || ""}</td><td>${r.jpg || ""}</td><td>${r.video || ""}</td>
           <td>${r.skip || ""}</td><td>${r.bytes ? humanBytes(r.bytes) : ""}</td></tr>`).join("");
    const others = files.filter((f) => f.action === "other").map((f) => f.src.split("/").pop());
    const clashes = files.filter((f) => f.action === "clash");
    const tight = summary.bytes > summary.free;
    summaryBox.innerHTML = `
      <p class="ps-ingest-shoot-line">Shoot: <strong>${escapeHtml(summary.shoot)}</strong>${summary.new ? " (new)" : ""}</p>
      ${rows.some((r) => r.camera !== null) ? `<table class="ps-ingest-table">
        <thead><tr><th scope="col">Camera</th><th scope="col">Goes to</th><th scope="col">RAW</th><th scope="col">JPG</th>
          <th scope="col">Video</th><th scope="col">Already there</th><th scope="col">Size</th></tr></thead>
        <tbody>${body}</tbody></table>` : "<p>No photos or videos on the card.</p>"}
      ${clashes.length ? `<p>${plural(clashes.length, "file")} get a new name: another shot already has theirs (e.g. ${escapeHtml(clashes[0].dest.split("/").pop())}).</p>` : ""}
      ${others.length ? `<p class="ps-ingest-others">Left on the card (not photos or videos): ${escapeHtml(others.slice(0, 8).join(", "))}${others.length > 8 ? "\u2026" : ""}</p>` : ""}
      <p class="${tight ? "ps-ingest-tight" : ""}">To copy: ${plural(summary.copy, "file")}, ${humanBytes(summary.bytes)} \u00b7 free there: ${humanBytes(summary.free)}${tight ? " \u2014 not enough space" : ""}</p>`;
    camerasBox.textContent = "";
    cameraInputs(rows, chosen).forEach(({ model, value }, i) => {
      const id = `ps-ingest-cam-${i}`;
      const div = doc.createElement("div");
      div.className = "ps-ingest-camera";
      div.innerHTML = `<label for="${id}">${escapeHtml(model)} isn't in your Create Project Folders config. Its files go to originals/</label>
        <input type="text" class="form-control form-control-sm" id="${id}" data-model="${escapeHtml(model)}"
               value="${escapeHtml(value)}" aria-describedby="${id}-help" autocomplete="off">
        <span class="ps-dialog-help" id="${id}-help">category/equipment, e.g. photo_cameras/R5 (remembered)</span>`;
      camerasBox.appendChild(div);
    });
  }

  async function preview() {
    const body = request(true);
    const why = problem(body);
    if (why) {
      setStatus(why, "warn");
      return;
    }
    hint.hidden = true;
    storage && storage.setItem(SOURCE_KEY, body.source);
    setStatus("Reading the card\u2026");
    finished = null;
    plan = null;
    const reply = await post(body);
    if (!reply.ok) {
      setStatus(reply.data.error || "Couldn't read the card", "error");
      if (reply.data.hint) {
        hint.hidden = false;
        hint.querySelector("code").textContent = reply.data.hint;
      }
      buttons();
      return;
    }
    job = reply.data.job_id;
    buttons();
    const done = await follow(job);
    job = null;
    const result = (done && done.result) || {};
    if (!done || done.status !== "done" || !result.summary) {
      setStatus("Couldn't read the card (see the Log)", "error");
      buttons();
      return;
    }
    plan = { summary: result.summary, files: result.files || [] };
    if (mode.value !== "existing" && !date.value && result.summary.date) date.value = result.summary.date;
    renderSummary(result.summary, plan.files);
    setStatus(result.summary.copy ? "Ready: check the summary, then Start" : "Nothing new on the card", "");
    buttons();
  }

  async function start() {
    if (!plan) return;
    const body = request(false);
    const why = problem(body);
    if (why) {
      setStatus(why, "warn");
      return;
    }
    const reply = await post(body);
    if (!reply.ok) {
      setStatus(reply.data.error || "Couldn't start the ingest", "error");
      return;
    }
    job = reply.data.job_id;
    const total = plan.summary.bytes || 0;
    progressBox.hidden = false;
    bar.value = 0;
    bar.max = total || 1;
    setStatus("Copying\u2026");
    buttons();
    const done = await follow(job, (data, seconds) => {
      const result = data.result || {};
      const p = data.progress;
      const copied = copiedBytes(result, p);
      bar.value = copied;
      const at = p ? `${formatCount(p.i)} of ${formatCount(p.n)}: ${p.file}` : "";
      rateText.textContent = [at, formatRate(copied, seconds), etaText(copied, total, seconds)].filter(Boolean).join(" \u00b7 ");
    });
    job = null;
    const result = (done && done.result) || {};
    const files = result.files || [];
    if (done && done.status === "done") {
      finished = { cull: cullFolder(files), shoot: reply.data.shoot || (result.summary || {}).shoot };
      setStatus(doneText(files, result, result.summary || plan.summary), done.warnings ? "warn" : "ok");
      bar.value = bar.max;
    } else if (done && done.status === "cancelled") {
      finished = { cull: cullFolder(files.filter((f) => f.action !== "copy" && f.action !== "clash")), shoot: reply.data.shoot };
      setStatus(`Cancelled: ${plural(result.copied || 0, "file")} copied and checked so far; the rest weren't copied`, "warn");
    } else {
      setStatus("The ingest stopped (see the Log)", "error");
    }
    plan = null;
    buttons();
    legacy.refreshRuns();
  }

  function open() {
    const menu = $("ps-folder-menu");
    if (menu) menu.hidden = true;
    const folderButton = $("ps-folder-button");
    if (folderButton) folderButton.setAttribute("aria-expanded", "false");
    if (!source.value && storage) source.value = storage.getItem(SOURCE_KEY) || "";
    if (!job) chosen.clear();
    showMode();
    fillShoots();
    backdrop.hidden = false;
    dialog.show();
    buttons();
    source.focus();
  }

  function close() {
    if (!dialog.open) return;
    dialog.close();
    backdrop.hidden = true;
    if (openButton) $("ps-folder-button").focus();
  }

  function openFolder(path, { cull = false } = {}) {
    if (!path) return;
    close();
    if (cull) store.set({ view: "cull" });      // the folder opens on the Cull tab
    legacy.openFolder(path);
  }

  openButton && openButton.addEventListener("click", open);
  $("ps-ingest-close").addEventListener("click", close);
  backdrop.addEventListener("click", () => { if (!job) close(); });
  dialog.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !doc.querySelector(".modal.show")) {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });
  mode.addEventListener("change", () => { showMode(); stale(); });
  [source, date, name, shoot].forEach((el) => el.addEventListener("input", stale));
  camerasBox.addEventListener("input", (e) => {
    if (e.target.dataset.model) chosen.set(e.target.dataset.model, e.target.value.trim());
    stale();
  });
  $("ps-ingest-browse").addEventListener("click", async () => {
    const picked = await legacy.pickFolder(source.value.trim() || "/mnt");
    if (picked) { source.value = picked; stale(); }
  });
  $("ps-ingest-shoot-browse").addEventListener("click", async () => {
    const picked = await legacy.pickFolder(shoot.value.trim() || store.get().library || "/");
    if (picked) { shoot.value = picked; stale(); }
  });
  $("ps-ingest-settings").addEventListener("click", () => settings && settings.open(() => { showMode(); fillShoots(); }));
  previewButton.addEventListener("click", preview);
  startButton.addEventListener("click", start);
  cancelButton.addEventListener("click", async () => {
    if (!job) return;
    setStatus("Cancelling\u2026 (the file being copied is removed)");
    try { await fetch("/api/cancel/" + encodeURIComponent(job), { method: "POST" }); } catch (e) { /* retried by the user */ }
  });
  cullButton.addEventListener("click", () => openFolder(finished && finished.cull, { cull: true }));
  shootButton.addEventListener("click", () => openFolder(finished && finished.shoot));

  return { open, close };
}
