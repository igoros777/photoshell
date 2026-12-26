// Rank with AI: 2–10 photos of one scene ranked by a cloud model, with its reasons.
//
// Opened by a "ps:rank" event: {paths} (the grid's selection) or {shots} (a
// Cull scene: its 10 sharpest shots that aren't rejected, pickForCull(), the
// same rule as the server's). The dialog shows the model and an estimate,
// or the last ranking of the same photos; then the result: a summary, a
// score matrix (photos × criteria, one hue, lighter = higher on the dark
// surface, every number printed: it is also the table view), and a card per
// photo in rank order with four labelled score bars, its overall score and
// the model's reason. "Pick #1" flags the winner (5 stars outside a
// library, as the Cull's Pick best), through the edit queue: undoable.
//
// rankingRows(), pickEdit(), pickForCull(), rankButtonState(), heatColor(),
// rankEstimate(), failureText() and relativeTime() are pure and unit-tested; initRanking()
// wires the page.

import { escapeHtml, formatCount } from "./util.js";
import { insideLibrary } from "./header.js";

export const CRITERIA = [["composition", "Composition"], ["light", "Light"], ["moment", "Subject & moment"],
                         ["technical", "Technical"]];
export const MAX_PHOTOS = 10;

// a score as a number 1-10, whatever a kept file says (rankings.json travels with the photos)
const score = (v) => Math.max(1, Math.min(10, Math.round(Number(v)) || 1));

export function rankingRows(result) {
  return (result.order || []).map((path, i) => {
    const p = result.photos[path] || {};
    const scores = Object.fromEntries(CRITERIA.map(([key]) => [key, score((p.scores || {})[key])]));
    return { path, rank: i + 1, label: String(p.label || ""), name: path.split("/").pop(), overall: score(p.overall),
             reason: String(p.reason || ""), scores };
  });
}

// The model to rank with: Settings' when its provider has a key (it's listed), else the default
export function rankModelFor(userSettings, models) {
  const listed = (id) => (models.cloud || []).find((m) => m.id === id) || null;
  return listed((userSettings || {}).ai_rank_model) || listed(models.rank_default);
}

// The winner's edit: the P flag in a library, else 5 stars; ``filesOf``: a shot's files (NEF and JPG together)
export function pickEdit(result, library, filesOf = (p) => [p]) {
  const best = (result.order || [])[0];
  if (!best) return null;
  const paths = filesOf(best);
  return library ? { kind: "pick", pick: true, paths } : { kind: "rating", fields: { rating: 5 }, paths };
}

// A Cull scene: its ``MAX_PHOTOS`` sharpest shots that aren't rejected, sharpest first, unscored last
export function pickForCull(shots, limit = MAX_PHOTOS) {
  const keep = shots.map((s, i) => ({ s, i })).filter(({ s }) => s.rating !== -1 && s.show);
  keep.sort((a, b) => {
    const sa = typeof a.s.sharpness === "number", sb = typeof b.s.sharpness === "number";
    if (sa !== sb) return sa ? -1 : 1;
    if (sa && a.s.sharpness !== b.s.sharpness) return b.s.sharpness - a.s.sharpness;
    return a.i - b.i;
  });
  const ordered = keep.map(({ s }) => s.show);
  return { chosen: ordered.slice(0, limit), leftOut: ordered.slice(limit) };
}

export function rankButtonState(count) {
  if (count > MAX_PHOTOS) return { disabled: true, title: `Pick ${MAX_PHOTOS} or fewer` };
  if (count < 2) return { disabled: true, title: "Select 2 to 10 photos of one scene to rank them" };
  return { disabled: false, title: `Rank the ${count} selected photos with a cloud model` };
}

// One hue (the reference blue ramp), stepped for the dark surface: low scores recede toward it
const RAMP = ["#0f4a96", "#1757ac", "#1b64be", "#2370cd", "#257de0", "#338ced", "#519ced", "#6aabf1", "#84b9f3",
              "#9dc8f7"];
export function heatColor(score) {
  const i = Math.max(1, Math.min(10, Math.round(Number(score) || 1))) - 1;
  return { bg: RAMP[i], fg: i >= 5 ? "#0e1a2b" : "#f2f6fb" };
}

// One request with every photo: images and their details in, scores and reasons out (with some reasoning)
export function rankEstimate({ photos, model }) {
  const tokensIn = photos * ((model.image_tokens || 0) + 150) + 900;
  const tokensOut = photos * 200 + 800;
  const dollars = (tokensIn * model.price.in + tokensOut * model.price.out) / 1e6;
  const cost = dollars < 0.01 ? "under $0.01" : `\u2248 $${dollars.toFixed(2)}`;
  return { tokensIn, tokensOut, dollars, text: `${formatCount(photos)} photos \u00b7 ${cost} with ${model.label} (estimate)` };
}

// Why a ranking job failed: its "Couldn't rank" line (the status's log is one string of lines)
export function failureText(job) {
  const log = job && job.log;
  const lines = Array.isArray(log) ? log : String(log || "").split("\n");
  const line = lines.filter((l) => /Couldn't rank/.test(l)).pop();
  return line ? line.trim() : "Couldn't rank the photos (see the Log)";
}

export function relativeTime(iso, now = Date.now()) {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "earlier";
  const min = Math.round((now - t) / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

function commonDir(paths) {
  const parts = paths.map((p) => p.split("/").slice(0, -1));
  const out = [];
  for (let i = 0; parts.every((p) => i < p.length && p[i] === parts[0][i]); i++) out.push(parts[0][i]);
  return out.join("/") || "/";
}

const thumb = (path, size) => `/api/thumbnail?path=${encodeURIComponent(path)}&size=${size}`;

export function initRanking({ store, legacy, edits, viewer, settings, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-rank");
  const status = $("ps-rank-status");
  const body = $("ps-rank-body");
  const go = $("ps-rank-go");
  const pick = $("ps-rank-pick");
  const view = $("ps-rank-view");
  let current = null;        // {paths, sharpness, leftOut, filesOf, model, result}
  let request = 0;

  function show() {
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal();
      else dialog.open = true;
    }
  }
  function close() {
    request++;
    if (dialog.open && dialog.close) dialog.close();
  }

  function renderResult(result) {
    const rows = rankingRows(result);
    const head = CRITERIA.map(([, name]) => `<th scope="col">${escapeHtml(name)}</th>`).join("");
    const cells = (row) => CRITERIA.map(([key]) => {
      const c = heatColor(row.scores[key]);
      return `<td style="background:${c.bg};color:${c.fg}">${row.scores[key]}</td>`;
    }).join("");
    const matrix = `<table class="ps-rank-matrix"><caption>Scores out of 10, best photo first</caption>
      <thead><tr><th scope="col">Rank</th><th scope="col">Photo</th>${head}<th scope="col">Overall</th></tr></thead>
      <tbody>${rows.map((r) => `<tr><td>#${r.rank}</td><th scope="row"><span class="ps-rank-label">${escapeHtml(r.label)}</span>
        ${escapeHtml(r.name)}</th>${cells(r)}<td class="ps-rank-overall">${r.overall}</td></tr>`).join("")}</tbody></table>`;
    const bars = (r) => CRITERIA.map(([key, name]) => `<div class="ps-rank-bar">
        <span class="ps-rank-bar-name">${escapeHtml(name)}</span>
        <span class="ps-rank-bar-track"><span class="ps-rank-bar-fill" style="width:${r.scores[key] * 10}%"></span></span>
        <span class="ps-rank-bar-value">${r.scores[key]}</span></div>`).join("");
    const card = (r) => `<li class="ps-rank-card${r.rank === 1 ? " ps-rank-first" : ""}">
        <button type="button" class="ps-rank-thumb" data-path="${escapeHtml(r.path)}" title="Open ${escapeHtml(r.name)} in the viewer">
          <img alt="" loading="lazy" src="${thumb(r.path, r.rank === 1 ? 480 : 240)}">
          <span class="ps-rank-label">${escapeHtml(r.label)}</span></button>
        <div class="ps-rank-text">
          <div class="ps-rank-head"><span class="ps-rank-pos">#${r.rank}</span> <span class="ps-rank-name">${escapeHtml(r.name)}</span>
            <span class="ps-rank-score" aria-label="Overall ${r.overall} out of 10">${r.overall}<small>/10</small></span></div>
          <div class="ps-rank-bars">${bars(r)}</div>
          <p class="ps-rank-reason">${escapeHtml(r.reason)}</p>
        </div></li>`;
    const left = (result.left_out || []).length
      ? `<p class="ps-rank-left">Left out (less sharp, or not scored yet): ${escapeHtml(result.left_out.map((p) => p.split("/").pop()).join(", "))}</p>` : "";
    body.innerHTML = `<p class="ps-rank-summary">${escapeHtml(result.summary)}</p>${matrix}
      <ol class="ps-rank-cards">${rows.map(card).join("")}</ol>${left}`;
    const lib = store.get().library || "";
    const inLib = insideLibrary(commonDir(result.order), lib);
    pick.hidden = false;
    pick.textContent = inLib ? "Pick #1" : "Give #1 five stars";
    pick.disabled = false;
    view.hidden = false;
  }

  async function open(detail) {
    const mine = ++request;
    let paths, sharpness = {}, leftOut = [], filesOf = (p) => [p];
    if (detail.shots) {
      const picked = pickForCull(detail.shots);
      paths = picked.chosen;
      leftOut = picked.leftOut;
      const files = new Map(detail.shots.map((s) => [s.show, s.files || [s.show]]));
      filesOf = (p) => files.get(p) || [p];
      for (const s of detail.shots) if (typeof s.sharpness === "number") sharpness[s.show] = s.sharpness;
    } else {
      paths = detail.paths || [];
    }
    const state = rankButtonState(paths.length);
    if (state.disabled) {
      legacy.showToast(state.title, "info");
      return;
    }
    current = { paths, sharpness, leftOut, filesOf, model: null, result: null };
    body.innerHTML = "";
    pick.hidden = true;
    view.hidden = true;
    go.hidden = true;
    status.textContent = "Getting ready\u2026";
    show();
    let models, userSettings, stored;
    try {
      const query = paths.map((p) => "paths=" + encodeURIComponent(p)).join("&");
      [models, userSettings, stored] = await Promise.all([
        fetch("/api/ai/models").then((r) => r.json()), fetch("/api/user_settings").then((r) => r.json()),
        fetch("/api/ai/rankings?" + query).then((r) => r.json())]);
    } catch (e) {
      if (mine === request) status.textContent = "Couldn't reach PhotoShell";
      return;
    }
    if (mine !== request) return;
    const model = rankModelFor(userSettings, models);
    if (!model) {
      status.innerHTML = 'Rank with AI needs a cloud model: add a key in Settings \u203a AI. '
        + '<button type="button" class="ps-link-button" data-rank-settings>Open Settings</button>';
      return;
    }
    current.model = model;
    const estimate = rankEstimate({ photos: paths.length, model }).text;
    go.hidden = false;
    go.disabled = false;
    if (stored && stored.result) {
      current.result = stored.result;
      renderResult(stored.result);
      status.textContent = `Ranked ${relativeTime(stored.result.at)} with ${stored.result.model_label}. Rank again: ${estimate}`;
      go.textContent = "Rank again";
    } else {
      status.textContent = estimate;
      go.textContent = `Rank with ${model.label}`;
    }
  }

  async function rank() {
    const mine = ++request;
    const { paths, model, sharpness, leftOut } = current;
    go.disabled = true;
    pick.disabled = true;
    status.innerHTML = `<span class="ps-rank-wait" aria-hidden="true"></span> Ranking ${formatCount(paths.length)} photos with ${escapeHtml(model.label)}\u2026`;
    let job;
    try {
      const res = await fetch("/api/ai/rank", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths, model: model.id, sharpness, left_out: leftOut }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't rank the photos");
      for (;;) {
        job = await (await fetch("/api/status/" + encodeURIComponent(data.job_id))).json();
        if (mine !== request) return;
        if (job.status !== "running") break;
        await new Promise((r) => setTimeout(r, 1000));
      }
      if (job.status !== "done" || !job.result) throw new Error(failureText(job));
    } catch (e) {
      if (mine !== request) return;
      status.textContent = e.message;
      go.disabled = false;
      return;
    }
    current.result = job.result;
    renderResult(job.result);
    const used = job.result.usage || {};
    status.textContent = `Ranked with ${job.result.model_label} (${formatCount(used.input || 0)} tokens in, ${formatCount(used.output || 0)} out).`;
    go.textContent = "Rank again";
    go.disabled = false;
  }

  async function pickWinner() {
    if (!current || !current.result) return;
    const lib = store.get().library || "";
    const inLib = insideLibrary(commonDir(current.result.order), lib);
    const edit = pickEdit(current.result, inLib ? lib : null, current.filesOf);
    if (!edit) return;
    pick.disabled = true;
    const result = await edits.push({ ...edit, root: commonDir(edit.paths.concat(current.result.order)),
                                      library: lib, includeOriginals: true });
    doc.dispatchEvent(new CustomEvent("ps:edited", { detail: { paths: edit.paths, change: inLib ? { pick: true } : { rating: 5 } } }));
    if (!result.ok) {
      legacy.showToast(result.error || "Couldn't save", "danger");
      pick.disabled = false;
      return;
    }
    const name = current.result.order[0].split("/").pop();
    legacy.showToast(inLib ? `Picked ${name} \u00b7 undo it in Runs` : `${name} got 5 stars \u00b7 undo it in Runs`, "success");
    legacy.refreshRuns();
  }

  go.addEventListener("click", () => { if (current && current.model) rank(); });
  pick.addEventListener("click", pickWinner);
  view.addEventListener("click", () => {
    if (!current || !current.result) return;
    const path = current.result.order[0];
    close();
    if (!viewer.openPath(path)) legacy.openPhotoPreview(current.result.order, 0);
  });
  body.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-path]");
    if (!button || !current || !current.result) return;
    const order = current.result.order;
    close();
    if (!viewer.openPath(button.dataset.path)) legacy.openPhotoPreview(order, order.indexOf(button.dataset.path));
  });
  status.addEventListener("click", (e) => {
    if (!e.target.closest("[data-rank-settings]")) return;
    close();
    if (settings) settings.open();
  });
  $("ps-rank-close").addEventListener("click", close);
  doc.addEventListener("ps:rank", (e) => open(e.detail || {}));
  return { open, close };
}
