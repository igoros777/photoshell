// Three critics and fitness for use: Claude, GPT and Gemini judge one picture of a shot, blind and
// independently, for the uses the photographer chose (critics_run.py on the server).
//
// Opened by a "ps:critics" event: {paths} (the grid's selection, the viewer's photo) or {shot, picks}
// (the Cull: the focused shot, or this scene's picks). The dialog shows who gets the pictures, the
// estimate and the cap, asks for consent once, then runs the job with each critic's progress. The
// panel (the viewer's side, the Cull's drawer) shows a shot's latest review side by side: per use the
// critics' scores (never averaged), the range, the flags, the strongest dissent and one experiment;
// "Argue it out" on a flagged use; and what came of it (the trial record). Everything a critic wrote
// is escaped: it comes from a model.
//
// estimateLine(), capLine(), useRows(), worksBest(), cropBox(), panelHtml() and criticsButtonState()
// are pure and unit-tested; initCritics() wires the page.

import { escapeHtml, formatCount } from "./util.js";

export const USE_NAMES = {
  fine_art: "Fine art or exhibition", stock: "Commercial stock", advertising: "Advertising, cover or web hero",
  editorial: "Editorial or documentary", travel: "Travel and destination", large_print: "Large print or wall decor",
  wildlife: "Wildlife or natural history", social: "Social feed or thumbnail", wallpaper: "Wallpaper or ambient display",
  portfolio: "Portfolio, book or sequence", brief: "Brief",
};
const SHORT_NAMES = {
  fine_art: "Fine art", stock: "Stock", advertising: "Advertising", editorial: "Editorial", travel: "Travel",
  large_print: "Large print", wildlife: "Wildlife", social: "Social feed", wallpaper: "Wallpaper", brief: "Brief",
};
export const ENABLED_USES = ["fine_art", "stock", "advertising", "editorial", "travel", "large_print", "wildlife",
                             "social", "wallpaper"];
export const PORTFOLIO_TEXT = "Portfolio or sequence \u2014 needs neighbouring frames (not yet available)";
export const MAX_SHOTS = 20;
const LABELS = { anthropic: "Claude", openai: "GPT", google: "Gemini" };
const COMPANIES = { anthropic: "Anthropic", openai: "OpenAI", google: "Google" };
const ORDER = ["anthropic", "openai", "google"];
const FLAG_TEXT = { split: "\u2691 split", framing: "\u2691 framing", opposite: "\u2691 opposite reads" };
const OUTCOMES = [["changed_pick", "Changed my pick"], ["new_edit", "New edit"], ["another_use", "Another use"],
                  ["disagree", "I disagree\u2026"]];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const plural = (n, word) => `${formatCount(n)} ${word}${n === 1 ? "" : "s"}`;
const label = (provider) => LABELS[provider] || String(provider);
const dollars = (v) => `$${Number(v || 0).toFixed(2)}`;
export function money(v) {
  const n = Number(v) || 0;
  if (n <= 0) return "free";
  return n < 0.01 ? "under $0.01" : `\u2248 ${dollars(n)}`;
}
function listing(names) {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

// "3 critics × 5 shots = 15 requests · ≈ $0.90 · cap $5.00 · 6 already answered (free)"
export function estimateLine({ critics, shots, requests, cost, cap }) {
  const total = (requests.new || 0) + (requests.cached || 0);
  let line = `${plural(critics, "critic")} \u00d7 ${plural(shots, "shot")} = ${plural(total, "request")} \u00b7 ` +
    `${money(cost)} \u00b7 cap ${dollars(cap)}`;
  if (requests.cached) line += ` \u00b7 ${formatCount(requests.cached)} already answered (free)`;
  return line;
}

export function capLine({ made, needed, cap }) {
  return `stopped at the ${dollars(cap)} cap: ${formatCount(made)} of ${formatCount(needed)} requests made`;
}

// How many shots ``paths`` are: a RAW beside its JPG (raw/ and jpg/ under one camera folder) is one shot
export function shotCount(paths) {
  const keys = new Set();
  for (const path of paths || []) {
    const parts = String(path).split(/[\\/]/);
    const name = parts.pop() || "";
    if (/^(raw|jpg|jpeg|dng)$/i.test(parts[parts.length - 1] || "")) parts.pop();
    keys.add(`${parts.join("/")}/${name.replace(/\.[^.]+$/, "").toLowerCase()}`);
  }
  return keys.size;
}

export function criticsButtonState(count) {
  if (count > MAX_SHOTS) return { disabled: true, title: `Pick ${MAX_SHOTS} or fewer` };
  if (count < 1) return { disabled: true, title: "Select 1 to 20 photos to ask the critics" };
  return { disabled: false, title: `Ask three critics about the ${plural(count, "selected photo")}` };
}

const byScore = (a, b) => (a.score == null) - (b.score == null) || (b.score ?? 0) - (a.score ?? 0)
  || ORDER.indexOf(a.provider) - ORDER.indexOf(b.provider);
const nameOf = (purpose, names = {}) => names[purpose] || USE_NAMES[purpose] || String(purpose);
const shortOf = (purpose, names = {}) => names[purpose] || SHORT_NAMES[purpose] || String(purpose);

// One row per use, in the comparison's order (best first): the scores per critic, highest first
export function useRows(comparison, names = {}) {
  return ((comparison && comparison.uses) || []).map((u) => ({
    purpose: u.purpose,
    name: nameOf(u.purpose, names),
    scores: [...u.scores].sort(byScore).map((s) => `${label(s.provider)} ${s.score ?? "\u2014"}`).join(" \u00b7 "),
    range: u.range == null ? "" : `range ${u.range}`,
    flags: (u.flags || []).map((f) => FLAG_TEXT[f] || f),
    flagged: (u.flags || []).length > 0,
    opposite: (u.opposite || []).map((o) => `${String(o.where).replace(/_/g, " ")} \u2014 ${label(o.asset.provider)}: ` +
      `asset (${o.asset.feature}) \u00b7 ${label(o.problem.provider)}: problem (${o.problem.feature})`),
    agreement: u.agreement || "",
    dissent: u.dissent || null,
    experiment: u.experiment || null,
  }));
}

// "Works best for: Fine art (8 · 7 · 4)"; with one or two replies, it says so
export function worksBest(comparison, names = {}) {
  const best = (comparison && comparison.works_best) || [];
  if (!best.length) {
    const scored = ((comparison && comparison.uses) || []).flatMap((u) => u.scores || []);
    return scored.length ? "Every critic abstained" : "No critic answered";
  }
  const parts = best.map((purpose) => {
    const u = comparison.uses.find((x) => x.purpose === purpose) || { scores: [] };
    const values = u.scores.map((s) => s.score).filter((v) => v != null).sort((a, b) => b - a);
    return `${shortOf(purpose, names)} (${values.join(" \u00b7 ")})`;
  });
  const opinions = comparison.opinions === "single opinion" || comparison.opinions === "two opinions"
    ? ` \u00b7 ${comparison.opinions}` : "";
  return `Works best for: ${parts.join(", ")}${opinions}`;
}

// The experiment's crop (fractions of the frame) over the photo as shown (its box on the page)
export function cropBox(crop, rect) {
  if (!crop || !rect) return null;
  return { left: Math.round(rect.left + crop.left * rect.width), top: Math.round(rect.top + crop.top * rect.height),
           width: Math.round((crop.right - crop.left) * rect.width),
           height: Math.round((crop.bottom - crop.top) * rect.height) };
}

function when(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const two = (n) => String(n).padStart(2, "0");
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${two(d.getHours())}:${two(d.getMinutes())}`;
}

export function tallyLine(t) {
  if (!t) return "";
  return `In this shoot: ${plural(t.reviews || 0, "review")} \u00b7 ${formatCount(t.changed_pick || 0)} changed a pick ` +
    `\u00b7 ${plural(t.new_edit || 0, "new edit")} \u00b7 ${formatCount(t.another_use || 0)} another use ` +
    `\u00b7 ${formatCount(t.disagree || 0)} disagreed`;
}

const e = escapeHtml;
const kindText = (kind) => (kind === "finished_edit" ? "finished edit" : "camera preview");

function criticHtml(entry, answer, round2, models) {
  const facts = [["Eye", (answer.eye_path || []).join(" \u2192 ")], ["Evidence", answer.evidence], ["Gain", answer.gain],
                 ["Cost", answer.cost], ["Defends", answer.unconventional], ["Framing", String(answer.framing || "").replace("_", " ")],
                 ["Experiment", answer.experiment], ["Trade-off", answer.tradeoff],
                 ["Can't tell", (answer.unknowns || []).join("; ")], ["Abstained", answer.abstain_reason]]
    .filter(([, v]) => v);
  const two = round2 && round2.status === "ok" && round2.answers[0] ? round2.answers[0] : null;
  const second = two ? `<div class="ps-critics-round2"><strong>Round 2</strong> \u2014 the opposing case: ${e(two.opposing_case)}
      <br>Would change if: ${e(two.would_change_if)}<br>${two.revised_score == null ? "Score stands"
        : `Revised score: ${e(String(two.revised_score))}`}</div>`
    : (round2 ? `<div class="ps-critics-round2">Round 2: no answer (${e(round2.error || "missing")})</div>` : "");
  const model = (models && models[entry.model]) || entry.model;
  return `<details class="ps-critics-critic"><summary title="${e(model)}">${e(label(entry.provider))} ${
    e(String(answer.score ?? "\u2014"))} <span class="ps-critics-eye">${e((answer.eye_path || [])[0] || "")}</span></summary>
    <dl class="ps-critics-facts">${facts.map(([k, v]) => `<div><dt>${e(k)}</dt><dd>${e(v)}</dd></div>`).join("")}</dl>
    ${second}</details>`;
}

function useHtml(row, review, models, cropHere) {
  const answered = (review.critics || []).filter((c) => c.status === "ok")
    .map((c) => [c, (c.answers || []).find((a) => a.purpose === row.purpose)]).filter(([, a]) => a)
    .sort((x, y) => ORDER.indexOf(x[0].provider) - ORDER.indexOf(y[0].provider));
  const round2 = ((review.round2 || []).find((r) => r.purpose === row.purpose) || { critics: [] }).critics;
  const d = row.dissent, x = row.experiment;
  return `<section class="ps-critics-use">
    <div class="ps-critics-use-head"><span class="ps-critics-use-name">${e(row.name)}</span>
      <span class="ps-critics-scores">${e(row.scores)}</span> <span class="ps-critics-range">${e(row.range)}</span>
      ${row.flags.map((f) => `<span class="ps-critics-flag">${e(f)}</span>`).join(" ")}</div>
    ${row.agreement ? `<div class="ps-critics-line">Agreement: ${e(row.agreement)}</div>` : ""}
    ${row.opposite.map((o) => `<div class="ps-critics-line">\u2691 opposite reads: ${e(o)}</div>`).join("")}
    ${d ? `<div class="ps-critics-line ps-critics-dissent">Strongest dissent \u2014 ${e(label(d.provider))} (${e(String(d.score))}):
      \u201c${e(d.evidence)}\u201d ${e(d.cost)}</div>` : ""}
    ${x ? `<div class="ps-critics-line">Try (${e(label(x.provider))}): ${e(x.text)}${!x.crop ? "" : cropHere
      ? ` <button type="button" class="ps-link-button" data-critics-crop="${e(row.purpose)}">show crop</button>`
      : ` <span class="ps-critics-eye">(a crop of the ${e(kindText((review.rendition || {}).kind))})</span>`}</div>` : ""}
    ${answered.map(([c, a]) => criticHtml(c, a, round2.find((r) => r.provider === c.provider), models)).join("")}
    ${row.flagged && round2.filter((r) => r.status === "ok").length < answered.length ? `<button type="button" class="btn btn-sm btn-outline-secondary ps-critics-argue" data-critics-argue="${
      e(row.purpose)}">Argue it out \u00b7 ${e(money(review.argue_estimate))}</button>` : ""}
  </section>`;
}

// The panel for a shot: its review (``index`` of data.reviews, newest first), side by side. "show crop"
// only where a crop can be drawn (``crop``) over the picture the critics judged (``shown`` is it).
export function panelHtml(data, index = 0, { shown = null, crop = false } = {}) {
  const reviews = (data && data.reviews) || [];
  if (!reviews.length) {
    return `<p class="ps-critics-empty">No review by the critics yet.</p>
      <button type="button" class="ps-link-button" data-critics-ask="1">Ask the critics\u2026</button>`;
  }
  const r = reviews[index] || reviews[0];
  const names = r.brief && r.brief.custom ? { brief: r.brief.custom.name } : {};
  const c = r.comparison || { uses: [], missing: [], works_best: [] };
  const rendition = r.rendition || {};
  const fallback = rendition.fallback ? ` (${rendition.fallback})` : "";
  const missing = (r.critics || []).filter((m) => m.status !== "ok").map((m) => `<div class="ps-critics-missing">${
    e(label(m.provider))}: no answer (${e(m.error || "missing")})</div>`).join("");
  const left = (r.left_out || []).map((l) => `<div class="ps-critics-missing">${e(label(l.provider))}: left out (${
    e(l.reason)})</div>`).join("");
  const on = new Set((r.outcomes || []).map((o) => o.kind));
  const disagree = (r.outcomes || []).find((o) => o.kind === "disagree" && o.note);
  const earlier = reviews.length > 1 ? `<details class="ps-critics-earlier"><summary>Earlier reviews (${
    formatCount(reviews.length - 1)})</summary><ul>${reviews.map((x, i) => (x === r ? "" : `<li><button type="button"
      class="ps-link-button" data-critics-review="${i}">${e(when(x.created_at))} \u00b7 ${e(kindText((x.rendition || {}).kind))}
      \u00b7 ${e(((x.brief || {}).purposes || []).map((p) => shortOf(p)).join(", "))}</button></li>`)).join("")}</ul></details>` : "";
  const kind = kindText(rendition.kind);
  const judged = data.shoot && rendition.source ? `${String(data.shoot).replace(/\/$/, "")}/${rendition.source}` : null;
  const cropHere = !!(crop && judged && shown === judged);
  return `<div class="ps-critics-head"><span>${e(kind[0].toUpperCase() + kind.slice(1))}${e(fallback)} \u00b7 ${
      e(when(r.created_at))}</span>
      <button type="button" class="ps-link-button" data-critics-ask="1">Ask again\u2026</button></div>
    <div class="ps-critics-best">${e(worksBest(c, names))}</div>${missing}${left}
    ${useRows(c, names).map((row) => useHtml(row, r, data.models, cropHere)).join("")}
    <div class="ps-critics-outcomes" role="group" aria-label="What came of it">What came of it:
      ${OUTCOMES.map(([kind, text]) => `<button type="button" class="ps-critics-outcome" data-critics-outcome="${kind}" aria-pressed="${
        on.has(kind) ? "true" : "false"}">${e(text)}</button>`).join("")}</div>
    ${disagree ? `<div class="ps-critics-line">Your note: ${e(disagree.note)}</div>` : ""}
    <div class="ps-critics-tally">${e(tallyLine(data.tally))}</div>${earlier}`;
}

const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                         body: JSON.stringify(body) }).then(async (r) => {
  const data = await r.json();
  if (!r.ok) throw new Error((data && data.error) || "PhotoShell couldn't do that");
  return data;
});
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// every file of the shots (a NEF open in the viewer hears of its JPG's review)
const filesOf = (shots) => shots.flatMap((x) => x.files || [x.show]);

async function follow(jobId, onPoll, stillMine) {
  for (;;) {
    const job = await (await fetch("/api/status/" + encodeURIComponent(jobId))).json();
    if (!stillMine()) return null;
    onPoll(job);
    if (job.status !== "running") return job;
    await pause(1000);
  }
}

export function progressText(progress) {
  return ORDER.filter((p) => progress && progress[p]).map((p) => `${label(p)} ${progress[p][0]}/${progress[p][1]}`)
    .join(" \u00b7 ");
}

export function initCritics({ store, legacy, viewer, settings = null, doc = document, win = window, briefForm = null }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-critics");
  const go = $("ps-critics-go");
  const cancel = $("ps-critics-cancel");
  const status = $("ps-critics-status");
  const consentRow = $("ps-critics-consent-row");
  const consent = $("ps-critics-consent");
  const briefBox = $("ps-critics-use-brief");
  const briefSelect = $("ps-critics-brief");
  const briefNew = $("ps-critics-brief-new");
  const scopeBox = $("ps-critics-scope");
  const scopePicks = $("ps-critics-scope-picks");
  const argueBox = $("ps-critics-argue");
  const editPic = $("ps-critics-pic-edit");
  $("ps-critics-use-portfolio").disabled = true;
  $("ps-critics-use-portfolio-label").textContent = PORTFOLIO_TEXT;
  if (briefNew) briefNew.hidden = !briefForm;

  let state = null;          // {detail, settings, estimate, job}
  let request = 0;

  // ---- the dialog ----
  const usesChosen = () => ENABLED_USES.filter((id) => $("ps-critics-use-" + id).checked);
  const briefChosen = () => (briefBox.checked && briefSelect.value ? briefSelect.value : null);
  function files() {
    const d = state.detail;
    if (d.paths) return d.paths;
    return scopePicks.checked && (d.picks || []).length ? d.picks : [d.shot];
  }
  const body = () => ({ files: files(), uses: usesChosen(), brief: briefChosen(),
                        rendition: editPic.checked ? "finished_edit" : "camera_preview",
                        round2: argueBox.checked ? "flagged" : "none" });

  function show() {
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal();
      else dialog.open = true;
    }
  }
  function close() {
    request++;
    if (dialog.open && dialog.close) dialog.close();
    else dialog.open = false;
  }

  function fillBriefs(s, select = null) {
    const briefs = s.critics_briefs || [];
    briefSelect.innerHTML = briefs.length ? briefs.map((b) => `<option value="${e(b.name)}">${e(b.name)}</option>`).join("")
      : '<option value="">No saved briefs yet</option>';
    if (select) briefSelect.value = select;
    briefBox.disabled = !briefs.length;
    briefSelect.disabled = !briefs.length;
    if (!briefs.length) briefBox.checked = false;
  }

  function canAsk() {
    const est = state && state.estimate;
    if (!est || state.job) return false;
    const keyed = est.providers.filter((p) => p.key).length;
    const shots = est.shots.filter((s) => s.rendition).length;
    const cost = est.cost + (argueBox.checked ? est.round2_max || 0 : 0);
    const agreed = state.settings.critics_consent || consent.checked;
    return keyed > 0 && shots > 0 && cost <= est.cap + 1e-9 && agreed && (usesChosen().length > 0 || !!briefChosen());
  }

  function renderEstimate() {
    const est = state.estimate;
    const keyed = est.providers.filter((p) => p.key);
    const judged = est.shots.filter((s) => s.rendition);
    $("ps-critics-who").textContent = est.providers.map((p) => (p.key ? `${p.label} (${p.model_label})`
      : `${p.label}: no key \u2014 left out`)).join(" \u00b7 ");
    $("ps-critics-sent").textContent = keyed.length
      ? `Sent to ${listing(keyed.map((p) => COMPANIES[p.provider]))}: ${plural(judged.length, "picture")}, resized, without metadata`
      : "";
    const found = est.shots.filter((s) => s.rendition === "finished_edit").length;
    $("ps-critics-pic-note").textContent = editPic.checked
      ? `found for ${formatCount(found)} of ${formatCount(est.shots.length)}${found < est.shots.length ? " (the others use their camera preview)" : ""}`
      : "";
    $("ps-critics-estimate").textContent = estimateLine({ critics: keyed.length, shots: judged.length, requests: est.requests,
                                                          cost: est.cost, cap: est.cap });
    $("ps-critics-argue-label").textContent = `Also argue out flagged uses, up to ${money(est.round2_max)}`;
    const skipped = est.shots.filter((s) => !s.rendition)
      .map((s) => `${s.show.split("/").pop()}: ${s.reason} \u2014 skipped`);
    const cost = est.cost + (argueBox.checked ? est.round2_max || 0 : 0);
    let why = "";
    if (!keyed.length) why = "Add a key in Settings \u203a AI to ask the critics";
    else if (cost > est.cap + 1e-9) why = `${money(cost)} is over the ${dollars(est.cap)} cap (Settings \u203a AI \u203a Critics)`;
    else if (!usesChosen().length && !briefChosen()) why = "Choose at least one use";
    const unread = est.unread ? `${formatCount(est.unread)} ${est.unread === 1 ? "photo's" : "photos'"} capture details couldn't be read: their history is kept by file name` : "";
    status.textContent = [why, ...skipped, unread].filter(Boolean).join(" \u00b7 ");
    go.disabled = !canAsk();
  }

  async function estimate() {
    if (!state || state.job) return;          // (a run in progress: its progress stays shown)
    const mine = ++request;
    go.disabled = true;
    status.textContent = "Working out the estimate\u2026";
    let est;
    try {
      est = await post("/api/ai/critics/estimate", body());
    } catch (err) {
      if (mine === request) status.textContent = err.message;
      return;
    }
    if (mine !== request || !state) return;
    state.estimate = est;
    renderEstimate();
  }

  async function open(detail) {
    const mine = ++request;
    state = { detail, settings: null, estimate: null, job: null };
    go.hidden = false;
    go.disabled = true;
    go.textContent = "Ask";
    cancel.textContent = "Cancel";
    status.textContent = "Getting ready\u2026";
    const picks = detail.paths ? [] : (detail.picks || []);
    scopeBox.hidden = !picks.length;
    $("ps-critics-scope-shot").checked = true;
    scopePicks.checked = false;
    $("ps-critics-scope-picks-label").textContent = `This scene's picks (${formatCount(picks.length)})`;
    show();
    let s;
    try {
      s = await fetch("/api/user_settings").then((r) => r.json());
    } catch (err) {
      if (mine === request) status.textContent = "Couldn't reach PhotoShell";
      return;
    }
    if (mine !== request) return;
    state.settings = s;
    const ticked = new Set(s.critics_uses || ["fine_art", "stock"]);
    ENABLED_USES.forEach((id) => { $("ps-critics-use-" + id).checked = ticked.has(id); });
    fillBriefs(s);
    consentRow.hidden = !!s.critics_consent;
    consent.checked = false;
    const runningJob = running.get(runKey(files()));
    if (runningJob) {                         // (asked about already, still answering: follow that run)
      state.job = runningJob;
      go.disabled = true;
      cancel.textContent = "Stop";
      status.textContent = "Asking the critics\u2026 (already asked about these photos)";
      return;
    }
    await estimate();
  }

  const running = new Map();         // the photos asked about (sorted) -> the run's job: a dialog reopened on them follows it
  const runKey = (files) => JSON.stringify([...files].sort());

  async function ask() {
    if (!canAsk()) return;
    const mineState = state;
    const run = body();
    const key = runKey(run.files);
    let jobId = null;
    // the dialog shows this run while it's open on it: this state, or one reopened on the same photos
    const here = () => !!dialog.open && !!state && (state === mineState || (jobId !== null && state.job === jobId));
    const remember = { critics_uses: run.uses };
    if (!mineState.settings.critics_consent) remember.critics_consent = true;
    mineState.job = "starting";
    go.disabled = true;
    status.textContent = "Asking the critics\u2026";
    let job;
    try {
      const saved = await post("/api/user_settings", remember);
      mineState.settings = { ...mineState.settings, ...saved, critics_consent: true };
      if (here()) consentRow.hidden = true;
      const started = await post("/api/ai/critics", run);
      jobId = started.job_id;
      mineState.job = jobId;
      running.set(key, jobId);
      if (here()) cancel.textContent = "Stop";
      const announced = new Set();
      job = await follow(jobId, (j) => {
        const shots = ((j.result || {}).shots || []).filter(Boolean);
        const fresh = shots.filter((x) => !announced.has(x.show));
        fresh.forEach((x) => announced.add(x.show));
        if (fresh.length) doc.dispatchEvent(new CustomEvent("ps:critics-updated", { detail: { paths: filesOf(fresh) } }));
        if (j.status === "running" && here()) status.textContent = `Asking the critics\u2026 ${progressText(j.progress)}`;
      }, () => true);                     // (closing the dialog leaves the run going: it's paid for)
    } catch (err) {
      mineState.job = null;
      if (!here()) return;
      status.textContent = err.message;
      go.disabled = !canAsk();
      return;
    } finally {
      if (jobId !== null && running.get(key) === jobId) running.delete(key);
    }
    if (!job) return;
    const shown = here();
    mineState.job = null;
    if (state && state.job === jobId) state.job = null;
    const result = job.result || {};
    const shots = (result.shots || []).filter(Boolean);
    // again at the end: round 2 ("also argue out") came after the shots were announced
    if (shots.length) doc.dispatchEvent(new CustomEvent("ps:critics-updated", { detail: { paths: filesOf(shots) } }));
    if (!shown) return;
    cancel.textContent = "Close";
    go.hidden = true;
    const reviewed = shots.filter((x) => x.review && !x.failed).length;
    const parts = [`${plural(reviewed, "shot")} reviewed`, `spent ${money(result.spent)}`];
    if (job.status === "cancelled") parts.unshift("Stopped");
    if (result.stopped_at_cap) parts.push(capLine({ ...(result.requests || {}), cap: (mineState.estimate || {}).cap }));
    if (result.kept === false) parts.push("some shown, not kept: the shoot's folder can't be written");
    const skipped = shots.filter((x) => x.skipped || x.failed)
      .map((x) => `${x.show.split("/").pop()}: ${x.skipped || x.failed}`);
    status.textContent = [...parts, ...skipped].join(" \u00b7 ");
    if (job.status === "failed") status.textContent = "The critics couldn't be asked (see the Log)";
  }

  go.addEventListener("click", ask);
  cancel.addEventListener("click", () => {
    if (state && state.job && state.job !== "starting") {
      post("/api/cancel/" + encodeURIComponent(state.job), {}).catch(() => {});
      status.textContent = "Stopping: the answers already on their way are kept\u2026";
      return;
    }
    close();
  });
  $("ps-critics-close").addEventListener("click", close);
  consent.addEventListener("change", () => { go.disabled = !canAsk(); });
  for (const id of [...ENABLED_USES.map((u) => "ps-critics-use-" + u), "ps-critics-use-brief", "ps-critics-brief",
                    "ps-critics-pic-camera", "ps-critics-pic-edit", "ps-critics-argue", "ps-critics-scope-shot",
                    "ps-critics-scope-picks"]) {
    $(id).addEventListener("change", () => estimate());
  }
  if (briefNew && briefForm) {
    briefNew.addEventListener("click", async () => {
      const saved = await briefForm(doc);
      if (!saved || !state) return;
      const s = await fetch("/api/user_settings").then((r) => r.json());
      state.settings = s;
      fillBriefs(s, saved.name);
      briefBox.checked = true;
      estimate();
    });
  }
  doc.addEventListener("ps:critics", (ev) => open((ev && ev.detail) || {}));
  doc.addEventListener("ps:critics-settings", async () => {
    if (!state || !dialog.open) return;
    const s = await fetch("/api/user_settings").then((r) => r.json());
    state.settings = s;
    fillBriefs(s, briefSelect.value);
    estimate();
  });

  // ---- the panels: the viewer's side, the Cull's drawer ----
  function panel(box, bodyEl, { onCrop = null } = {}) {
    const me = { path: null, data: null, index: 0, request: 0, crop: null };
    function render() {
      bodyEl.innerHTML = panelHtml(me.data, me.index, { shown: me.path, crop: !!onCrop });
    }
    me.load = async (path, keepId = null) => {
      me.path = path;
      me.index = 0;
      me.crop = null;
      if (onCrop) onCrop(null);
      if (!path) return;
      const mine = ++me.request;
      box.hidden = false;
      bodyEl.innerHTML = '<p class="ps-critics-empty">Reading the critics\u2019 reviews\u2026</p>';
      let data;
      try {
        data = await fetch("/api/ai/critics?path=" + encodeURIComponent(path)).then((r) => r.json());
      } catch (err) {
        data = null;
      }
      if (mine !== me.request) return;
      me.data = data && data.reviews ? data : { reviews: [] };
      if (keepId) me.index = Math.max(0, me.data.reviews.findIndex((r) => r.id === keepId));
      render();
    };
    bodyEl.addEventListener("click", async (ev) => {
      const t = ev.target;
      if (!t || !t.closest) return;
      const review = me.data && me.data.reviews ? me.data.reviews[me.index] : null;
      if (t.closest("[data-critics-ask]")) {
        doc.dispatchEvent(new CustomEvent("ps:critics", { detail: { paths: [me.path] } }));
        return;
      }
      const pick = t.closest("[data-critics-review]");
      if (pick) {
        me.index = Number(pick.dataset.criticsReview) || 0;
        render();
        return;
      }
      const cropButton = t.closest("[data-critics-crop]");
      if (cropButton && review && onCrop) {
        const purpose = cropButton.dataset.criticsCrop;
        const use = (review.comparison.uses || []).find((u) => u.purpose === purpose);
        me.crop = me.crop === purpose ? null : purpose;
        onCrop(me.crop && use && use.experiment ? use.experiment.crop : null);
        return;
      }
      const outcome = t.closest("[data-critics-outcome]");
      if (outcome && review) {
        const kind = outcome.dataset.criticsOutcome;
        const on = outcome.getAttribute("aria-pressed") !== "true";
        let note = null;
        if (kind === "disagree" && on) {
          note = win.prompt ? win.prompt("What do you disagree with? (optional)", "") : "";
          if (note === null) return;
        }
        try {
          const got = await post("/api/ai/critics/outcome", { review_id: review.id, file: me.path, kind, on, note });
          review.outcomes = got.outcomes;
          me.data.tally = got.tally;
          render();
        } catch (err) {
          legacy.showToast(err.message, "danger");
        }
        return;
      }
      const argue = t.closest("[data-critics-argue]");
      if (argue && review) {
        const purpose = argue.dataset.criticsArgue;
        argue.disabled = true;
        argue.textContent = "Arguing it out\u2026";
        const mine = me.request;
        try {
          const started = await post("/api/ai/critics/argue", { review_id: review.id, file: me.path, purpose });
          const job = await follow(started.job_id, () => {}, () => mine === me.request);
          if (!job) return;
          if (job.status !== "done") legacy.showToast("The critics couldn't argue it out (see the Log)", "danger");
          else if (job.result && job.result.stopped_at_cap) legacy.showToast("Stopped at the cost cap (Settings \u203a AI \u203a Critics)", "info");
        } catch (err) {
          legacy.showToast(err.message, "danger");
        }
        if (mine === me.request) me.load(me.path, review.id);      // (the review argued on stays shown)
      }
    });
    doc.addEventListener("ps:critics-updated", (ev) => {
      const paths = (ev.detail && ev.detail.paths) || [];
      if (me.path && paths.includes(me.path)) me.load(me.path);
    });
    return me;
  }

  const viewerBox = $("ps-viewer-critics");
  const viewerPanel = panel(viewerBox, $("ps-viewer-critics-body"),
                            { onCrop: (crop) => { if (viewer.showCrop) viewer.showCrop(crop); } });
  viewer.onPhoto((item) => viewerPanel.load(item && item.path));

  const drawer = $("ps-cull-critics-drawer");
  const cullPanel = panel(drawer, $("ps-cull-critics-body"));
  let cullShot = null;
  doc.addEventListener("ps:cull-focus", (ev) => {
    cullShot = (ev.detail && ev.detail.shot) || null;
    if (drawer.open && cullShot !== cullPanel.path) cullPanel.load(cullShot);
  });
  drawer.addEventListener("toggle", () => { if (drawer.open && cullShot !== cullPanel.path) cullPanel.load(cullShot); });

  return { open, close, viewerPanel, cullPanel };
}
