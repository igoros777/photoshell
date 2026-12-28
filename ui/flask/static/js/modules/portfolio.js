// The portfolio review: across the shoots of the open folder, what the photographer keeps (a finished edit, five
// stars or a flag) against what they shot, a burst counted once; up to twenty frames worth another look; one field
// exercise (portfolio_run.py). Opt-in: a setup dialog (the shoots, the usual use, the uses for the exceptions, the
// cost), scoring first when frames aren't scored, then a job, then the report as a full-window page, kept and
// reopenable.
//
// shareText(), rowFlag(), exceptionLines(), exerciseHtml() and reportHtml() are pure and unit-tested;
// initPortfolio() wires the page. Every name and every model's text is escaped. A frame that wasn't exported is
// "not exported", never "rejected".

import { escapeHtml, formatCount } from "./util.js";
import { money } from "./critics.js";
import { cullSettings } from "./cull.js";

const e = escapeHtml;
const stem = (path) => String(path || "").split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
const base = (path) => String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
const thumb = (path, size = 240) => `/api/thumbnail?path=${encodeURIComponent(path)}&size=${size}`;

const USE_SHORT = { fine_art: "fine art", stock: "stock", advertising: "advertising", editorial: "editorial",
                    travel: "travel", large_print: "large print", wildlife: "wildlife", social: "social feed",
                    wallpaper: "wallpaper" };
const TRAITS = { horizon: "Horizon", subject_scale: "Subject", foreground_anchor: "Foreground anchor",
                 weather: "Weather", people: "People", negative_space: "Empty space", symmetry: "Symmetry",
                 saturation: "Saturation", tonal_range: "Tonal range", shadows: "Shadows",
                 sharpness_where: "Sharpest" };
const VALUES = { upper_third: "upper third", lower_third: "lower third", middle: "across the middle",
                 no_clear_subject: "no clear subject", small: "small in the frame", fills_frame: "fills the frame",
                 partly_cloudy: "partly cloudy", fog_mist: "fog or mist", rain_snow: "rain or snow",
                 incidental: "in passing", center: "at the centre", edge: "away from the centre",
                 even: "edge to edge", true: "yes", false: "no" };
const valueName = (v) => VALUES[String(v)] || String(v).replace(/_/g, " ");

export function shareText([n, d] = [0, 0]) {
  if (!d) return "\u2014";
  return `${Math.round((100 * n) / d)}% (${formatCount(n)}/${formatCount(d)})`;
}

export function rowFlag(row) {
  return { kept: "\u2691 disproportionately kept", frequent: "frequently shot, not especially kept" }[row && row.flag] || "";
}

function scoresText(scores) {
  return (scores || []).map((s) => `${s.label} ${s.score ?? "\u2014"}`).join(" \u00b7 ");
}

export function exceptionLines(x) {
  const use = USE_SHORT[x.use] || String(x.use || "").replace(/_/g, " ");
  const scores = scoresText(x.scores);
  const kind = { other_use: `strong fit for ${use} (${scores})`,
                 minority: `a credible minority favourite for ${use} (${scores})`,
                 departure: `a stylistic departure (${use}: ${scores})` }[x.class] || "";
  const lines = [[x.rejects ? "Moved to _rejects" : "Not exported", stem(x.rep), base(x.shoot), kind].join(" \u00b7 ")];
  if (x.better && x.offers) {
    lines.push(`Your usual pick does better: ${x.better}`, `This one offers instead: ${x.offers}`);
    if (x.contrast_label) lines.push(`\u2014 ${x.contrast_label}, seeing both frames without names`);
  } else {
    lines.push(`No comparison with your usual pick (${x.fallback || "not asked"})`);
  }
  return lines;
}

export function exerciseHtml(ex) {
  if (!ex) return "<p>No habit is clear enough yet for an exercise (a value kept at least 1.5\u00d7 as often as it's shot, in ten or more kept bursts).</p>";
  return `<p class="ps-portfolio-exercise-text">${e(ex.text)}</p>`;
}

function patternHtml(review) {
  const p = review.pattern || {};
  const withPortfolio = !!review.portfolio;
  let lastTrait = "";
  const rows = (p.rows || []).map((r) => {
    const first = r.trait !== lastTrait;
    lastTrait = r.trait;
    const pairs = (r.pairs || []).map((pair) => `<span class="ps-portfolio-pair">
        <img alt="kept" loading="lazy" src="${e(thumb(pair.kept, 160))}" title="${e(stem(pair.kept))} (kept)">
        <img alt="not exported" loading="lazy" src="${e(thumb(pair.other, 160))}" title="${e(stem(pair.other))} (not exported)">
      </span>`).join("");
    return `<tr class="${r.flag ? `ps-portfolio-flag-${e(r.flag)}` : ""}">
      <th scope="row">${first ? e(TRAITS[r.trait] || r.trait) : ""}</th><td>${e(valueName(r.value))}</td>
      <td>${e(shareText(r.shot))}</td><td>${e(shareText(r.kept))}</td>
      ${withPortfolio ? `<td>${r.portfolio ? e(shareText(r.portfolio)) : ""}</td>` : ""}
      <td>${e(rowFlag(r))}</td></tr>${pairs ? `<tr class="ps-portfolio-pairs"><td></td><td colspan="${withPortfolio ? 5 : 4}">${pairs}</td></tr>` : ""}`;
  }).join("");
  const frequent = (p.rows || []).filter((r) => r.flag === "frequent")
    .map((r) => `${e((TRAITS[r.trait] || r.trait).toLowerCase())} ${e(valueName(r.value))} ${e(shareText(r.shot).split(" ")[0])} shot / ${
      e(shareText(r.kept).split(" ")[0])} kept`).join(" \u00b7 ");
  const pf = review.portfolio;
  return `<h3>The pattern</h3>
    <table class="ps-portfolio-table"><thead><tr><th></th><th></th><th>shot (bursts)</th><th>kept</th>${
      withPortfolio ? "<th>portfolio*</th>" : ""}<th></th></tr></thead><tbody>${rows}</tbody></table>
    ${pf ? `<p class="ps-dialog-help">* your portfolio: ${formatCount(pf.frames)} finished frames${
      pf.years ? `, ${pf.years[0]}\u2013${pf.years[1]}` : ""}, outside these shoots (a reference, not a selection step; what the model sees only)</p>` : ""}
    ${frequent ? `<p><strong>Frequently shot, not especially kept:</strong> ${frequent}</p>` : ""}
    ${(p.not_compared || []).length ? `<p class="ps-dialog-help">Not compared: nothing exported \u2014 ${
      (p.not_compared || []).map((s) => e(base(s))).join(", ")}</p>` : ""}`;
}

const CRITIC_LABELS = { anthropic: "Claude", openai: "GPT", google: "Gemini" };
const CRITIC_ORDER = ["anthropic", "openai", "google"];

// The kept critics' review of a frame worth another look: each critic's score and reasons for the use
export function reasonsHtml(review, use) {
  if (!review) return '<p class="ps-dialog-help">This review is no longer kept beside the photos.</p>';
  const items = CRITIC_ORDER.map((p) => (review.critics || []).find((c) => c.provider === p)).filter(Boolean).map((c) => {
    const name = CRITIC_LABELS[c.provider] || c.provider;
    if (c.status !== "ok") return `<li>${e(name)}: no answer (${e(c.error || "missing")})</li>`;
    const a = (c.answers || []).find((x) => x.purpose === use);
    if (!a) return `<li>${e(name)}: not asked about this use</li>`;
    if (a.score == null) return `<li>${e(name)} abstained: ${e(a.abstain_reason || "")}</li>`;
    return `<li><strong>${e(name)} ${e(String(a.score))}</strong>: ${e([a.evidence, a.gain, a.cost].filter(Boolean).join(" "))}</li>`;
  }).join("");
  return `<ul class="ps-portfolio-reasons-list">${items}</ul>`;
}

function exceptionsHtml(review) {
  const cards = (review.exceptions || []).map((x, i) => {
    const [head, ...rest] = exceptionLines(x);
    return `<li class="ps-portfolio-exception">
      <img alt="" loading="lazy" src="${e(thumb(x.rep))}" title="${e(stem(x.rep))}: show it large" data-portfolio-large="${e(x.rep)}">
      ${x.kept_frame ? `<figure class="ps-portfolio-usual"><img alt="your usual pick" loading="lazy" src="${e(thumb(x.kept_frame, 160))}" title="${e(stem(x.kept_frame))} (kept)"><figcaption>your usual pick</figcaption></figure>` : ""}
      <div><p class="ps-portfolio-exception-head">${e(head)}</p>${rest.map((l) => `<p>${e(l)}</p>`).join("")}${
        x.review ? `<details class="ps-portfolio-reasons" data-portfolio-reasons="${e(x.rep)}" data-review="${e(x.review)}"
          data-use="${e(x.use)}" data-index="${i}"><summary>Why the critics liked it</summary>
          <div id="ps-portfolio-reasons-${i}"></div></details>` : ""}</div></li>`;
  }).join("");
  return `<h3>Up to 20 frames worth another look <span class="ps-dialog-help">(not exported)</span></h3>
    ${review.exceptions_note ? `<p class="ps-dialog-help">${e(review.exceptions_note)}</p>` : ""}
    ${cards ? `<ul class="ps-portfolio-exceptions">${cards}</ul>` : (review.exceptions_note ? "" : "<p>None stood out this time.</p>")}`;
}

export function reportHtml(review) {
  const b = (review.pattern || {}).bursts || {};
  const names = review.names || [];
  const dates = review.dates ? ` \u00b7 ${e(review.dates[0])} \u2013 ${e(review.dates[1])}` : "";
  const compared = ((review.pattern || {}).compared || []).length;
  const few = (b.kept || 0) < 10
    ? `<p class="ps-dialog-help">With ${formatCount(b.kept || 0)} kept bursts, no habit can be named yet: a flag needs ten.</p>` : "";
  const looked = (b.measured || 0) < (b.shot || 0)
    ? `<p class="ps-dialog-help">Looked at ${formatCount(b.measured || 0)} of ${formatCount(b.shot || 0)} bursts${
      review.measuring_stopped ? " (stopped at the cap)" : ""}: the shares count those.</p>` : "";
  return `<header class="ps-portfolio-report-head">
      <h2>Portfolio review \u00b7 ${formatCount(names.length)} shoots${
        compared && compared !== names.length ? ` (${formatCount(compared)} compared)` : ""}${dates} \u00b7 ${formatCount(b.shot || 0)} bursts shot \u00b7 ${
        formatCount(b.kept || 0)} kept (finished edits, flags or five stars)</h2>
      <p class="ps-portfolio-archive">An archive cannot show what was never photographed.</p>
      <p class="ps-dialog-help">${names.map((n) => e(n)).join(" \u00b7 ")}${
        review.usual_use ? ` \u00b7 your usual use: ${e(USE_SHORT[review.usual_use.use] || review.usual_use.use)}` : ""}${
        review.spent == null ? "" : (Number(review.spent) > 0 ? ` \u00b7 spent ${e(money(review.spent))}`
          : " \u00b7 nothing spent (every answer reused)")}</p>
      ${looked}${few}
    </header>
    <section>${patternHtml(review)}</section>
    <section>${exceptionsHtml(review)}</section>
    <section><h3>A field exercise</h3>${exerciseHtml(review.exercise)}</section>`;
}

function earlierHtml(reviews) {
  if (!(reviews || []).length) return "";
  return `<p class="ps-dialog-help">Earlier reviews of this folder</p><ul class="ps-portfolio-earlier-list">${reviews.map((r) =>
    `<li><button type="button" class="ps-link-button" data-portfolio-review="${e(r.id)}">${e(String(r.created_at || "").slice(0, 10))} \u00b7 ${
      formatCount((r.names || []).length)} shoots \u00b7 ${formatCount(r.exceptions || 0)} frames worth another look</button></li>`).join("")}</ul>`;
}

const post = (url, body) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                                         body: JSON.stringify(body) }).then(async (r) => {
  const data = await r.json();
  if (!r.ok) throw Object.assign(new Error((data && data.error) || "PhotoShell couldn't do that"), { data });
  return data;
});
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function follow(jobId, onPoll = () => {}, pollMs = 1000) {
  for (;;) {
    const job = await (await fetch("/api/status/" + encodeURIComponent(jobId))).json();
    onPoll(job);
    if (job.status !== "running") return job;
    await pause(pollMs);
  }
}

function progressText(job) {
  const p = job && job.progress;
  if (p && p.stage === "measuring") return `Measuring ${formatCount(p.done)} of ${formatCount(p.of)}\u2026`;
  if (p && p.stage === "exceptions") return "Asking the critics about the frames worth another look\u2026";
  if (p && p.stage === "counting") return `Counting the bursts: shoot ${formatCount(p.done + 1)} of ${formatCount(p.of)}\u2026`;
  if (p && p.n) return `Scoring ${formatCount(p.i)} of ${formatCount(p.n)} frames\u2026`;
  return "Working\u2026";
}

export function initPortfolio({ store, legacy, doc = document, win = window, debounceMs = 350, pollMs = 1000 }) {
  const $ = (id) => doc.getElementById(id);
  const openButton = $("ps-portfolio-open");
  const dialog = $("ps-portfolio");
  const shootsBox = $("ps-portfolio-shoots");
  const rejects = $("ps-portfolio-rejects");
  const usualSelect = $("ps-portfolio-usual");
  const usesBox = $("ps-portfolio-uses");
  const scoreRow = $("ps-portfolio-score-row");
  const scoreButton = $("ps-portfolio-score");
  const consent = $("ps-portfolio-consent");
  const consentRow = $("ps-portfolio-consent-row");
  const status = $("ps-portfolio-status");
  const start = $("ps-portfolio-start");
  const earlier = $("ps-portfolio-earlier");
  const report = $("ps-portfolio-report");
  const reportBody = $("ps-portfolio-report-body");
  const large = $("ps-portfolio-large");
  const largeImg = $("ps-portfolio-large-img");
  large.hidden = true;
  let folder = "";
  let setup = null;          // {path, settings, uses, estimate, shoots: Set|null, usual: id|null, chosen: Set, job}
  let request = 0;
  let timer = null;
  openButton.hidden = true;

  function body() {
    const s = cullSettings(win.localStorage);
    return { path: setup.path, shoots: setup.shoots ? [...setup.shoots] : null, include_rejects: !!rejects.checked,
             uses: [...setup.chosen], usual_use: setup.usual, gap: s.gap, bits: s.bits,
             library: (store.get() || {}).library || null };
  }
  const total = (est) => (est.measure_cost || 0) + (est.exceptions_cost || 0);
  function canStart() {
    const est = setup && setup.estimate;
    if (!est || setup.job || est.unscored || est.bursts == null || !setup.chosen.size) return false;
    const agreed = setup.settings.critics_consent || consent.checked;
    return (est.providers || []).some((p) => p.key) && total(est) <= est.cap + 1e-9 && agreed;
  }
  function renderEstimate(est) {
    const ticked = setup.shoots;
    shootsBox.innerHTML = (setup.all || est.shoots).map((sh) => `<label class="ps-critics-choice"><input type="checkbox" data-portfolio-shoot="${
      e(sh.path)}"${!ticked || ticked.has(sh.path) ? " checked" : ""}> ${e(sh.name)} (${formatCount(sh.frames)} frames \u00b7 ${
      formatCount(sh.exports)} exports)</label>`).join("");
    if (!setup.usual) usualSelect.value = est.usual_use.use;
    $("ps-portfolio-usual-why").textContent = setup.usual && setup.usual !== est.usual_use.use ? ""
      : `(from where your exports went: ${est.usual_use.why})`;
    scoreRow.hidden = !est.unscored;
    $("ps-portfolio-scoring").textContent = est.unscored
      ? `${formatCount(est.unscored)} frames aren't scored yet (the Cull's sharpness and look; free, it takes a while):` : "";
    const others = est.not_compared || [];
    $("ps-portfolio-not-compared").textContent = others.length
      ? `Not compared (nothing kept): ${others.join(", ")} \u2014 ${others.length === 1 ? "its" : "their"} bursts aren't measured` : "";
    $("ps-portfolio-cost").textContent = est.counting
      ? `Counting the bursts in ${formatCount((est.to_count || []).length)} shoots (the first look after PhotoShell starts reads each frame's EXIF: a few minutes for a large library)\u2026`
      : est.bursts == null
      ? "The bursts and the cost are worked out once they're scored."
      : `${formatCount(est.bursts)} bursts to measure \u00b7 measuring ${money(est.measure_cost)}${est.chooser ? ` (${est.chooser})` : ""} \u00b7 exceptions ${
        money(est.exceptions_cost)} \u00b7 cap $${Number(est.cap).toFixed(2)}`;
    const keyed = (est.providers || []).some((p) => p.key);
    status.textContent = !keyed ? "Add a key in Settings \u203a AI to ask the critics"
      : (est.bursts != null && total(est) > est.cap + 1e-9
        ? `${money(total(est))} is over the $${Number(est.cap).toFixed(2)} cap: tick fewer shoots, or raise the cap in Settings \u203a AI \u203a Critics`
        : "");
    start.disabled = !canStart();
    if (est.counting) watch(est.counting);      // (then the estimate again: immediate)
  }
  async function estimate() {
    if (!setup || setup.job) return;          // (while scoring or a review runs, the dialog shows its progress)
    const mine = ++request;
    start.disabled = true;
    status.textContent = "Looking through the shoots\u2026";
    let est;
    try {
      est = await post("/api/portfolio/estimate", body());
    } catch (err) {
      if (mine === request) status.textContent = err.message;
      return;
    }
    if (mine !== request) return;
    setup.estimate = est;
    if (!setup.all) setup.all = est.shoots;
    renderEstimate(est);
  }
  async function loadEarlier(path) {
    try {
      const got = await (await fetch(`/api/portfolio/reviews?path=${encodeURIComponent(path)}`)).json();
      return got;
    } catch (err) {
      return { reviews: [], shoots: 0 };
    }
  }
  async function open(path) {
    const mine = ++request;
    setup = { path, settings: null, estimate: null, shoots: null, usual: null, chosen: new Set(), job: null, all: null };
    status.textContent = "Getting ready\u2026";
    start.disabled = true;
    rejects.checked = false;
    consent.checked = false;
    if (!dialog.open) {
      if (dialog.showModal) dialog.showModal();
      else dialog.open = true;
    }
    let s, uses, past;
    try {
      [s, uses, past] = await Promise.all([fetch("/api/user_settings").then((r) => r.json()),
                                           fetch("/api/ai/critics/uses").then((r) => r.json()), loadEarlier(path)]);
    } catch (err) {
      if (mine === request) status.textContent = "Couldn't reach PhotoShell";
      return;
    }
    if (mine !== request) return;
    setup.settings = s;
    const enabled = (uses.uses || []).filter((u) => u.enabled);
    usualSelect.innerHTML = enabled.map((u) => `<option value="${e(u.id)}">${e(u.name)}</option>`).join("");
    for (const id of s.critics_uses || ["fine_art", "stock"]) if (enabled.some((u) => u.id === id)) setup.chosen.add(id);
    usesBox.innerHTML = enabled.map((u) => `<label class="ps-critics-choice"><input type="checkbox" data-portfolio-use="${
      e(u.id)}"${setup.chosen.has(u.id) ? " checked" : ""}> ${e(u.name)}</label>`).join("");
    earlier.innerHTML = earlierHtml(past.reviews);
    consentRow.hidden = !!s.critics_consent;
    if (past.running) await watch(past.running);    // (a review or scoring already running here: follow it)
    else await estimate();
  }
  function closeDialog() {
    request++;
    if (dialog.open && dialog.close) dialog.close();
    else dialog.open = false;
  }
  function later() {                          // (ticks in quick succession: one estimate)
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => { timer = null; estimate(); }, debounceMs);
  }
  // A job (scoring or a review), started here or already running for this folder: its progress in the dialog, then
  // the report (a review) or the estimate again (scoring, a stop).
  async function watch(jobId) {
    const mine = setup;
    mine.job = jobId;
    start.disabled = true;
    scoreButton.disabled = true;
    status.textContent = "Working\u2026";
    const job = await follow(jobId, (j) => { if (j.status === "running" && setup === mine) status.textContent = progressText(j); },
                             pollMs);
    mine.job = null;
    scoreButton.disabled = false;
    if (setup !== mine) return;
    if (job.status === "done" && (job.result || {}).review) {
      closeDialog();
      await showReport(mine.path, job.result.review);
      return;
    }
    status.textContent = job.status === "cancelled" ? "Stopped: what was done is kept, and the next one goes on from it"
      : (job.status === "done" ? "" : "It stopped (see the Log)");
    await estimate();
  }
  async function startJob(url) {
    let jobId;
    try {
      jobId = (await post(url, body())).job_id;
    } catch (err) {
      if (!(err.data && err.data.job_id)) throw err;
      jobId = err.data.job_id;                // (one already running for this folder: follow that one)
    }
    await watch(jobId);
  }
  async function score() {
    if (!setup || setup.job) return;
    try {
      await startJob("/api/portfolio/prepare");
    } catch (err) {
      status.textContent = err.message;
    }
  }
  async function begin() {
    if (!canStart()) return;
    start.disabled = true;
    try {
      if (!setup.settings.critics_consent) {
        await post("/api/user_settings", { critics_consent: true });
        setup.settings.critics_consent = true;
      }
      await startJob("/api/portfolio/start");
    } catch (err) {
      status.textContent = err.message;
      start.disabled = !canStart();
    }
  }

  // ---- the report ----
  async function showReport(path, id) {
    let review;
    try {
      const r = await fetch(`/api/portfolio/review?path=${encodeURIComponent(path)}&id=${encodeURIComponent(id)}`);
      review = await r.json();
      if (!r.ok) throw new Error(review.error || "No such review");
    } catch (err) {
      legacy.showToast(err.message, "danger");
      return;
    }
    if (dialog.open) closeDialog();
    reportBody.innerHTML = reportHtml(review);
    if (!report.open) {
      if (report.showModal) report.showModal();
      else report.open = true;
    }
    doc.body.classList.add("ps-viewer-open");
  }
  function closeReport() {
    if (report.open && report.close) report.close();
    else report.open = false;
    doc.body.classList.remove("ps-viewer-open");
  }

  openButton.addEventListener("click", () => { if (folder) open(folder); });
  start.addEventListener("click", begin);
  scoreButton.addEventListener("click", score);
  consent.addEventListener("change", () => { start.disabled = !canStart(); });
  rejects.addEventListener("change", later);
  usualSelect.addEventListener("change", () => { if (setup) { setup.usual = usualSelect.value; later(); } });
  shootsBox.addEventListener("change", (ev) => {
    const t = ev.target;
    if (!setup || !t || !t.dataset || !t.dataset.portfolioShoot) return;
    if (!setup.shoots) setup.shoots = new Set((setup.all || []).map((s) => s.path));
    if (t.checked) setup.shoots.add(t.dataset.portfolioShoot);
    else setup.shoots.delete(t.dataset.portfolioShoot);
    later();
  });
  usesBox.addEventListener("change", (ev) => {
    const t = ev.target;
    if (!setup || !t || !t.dataset || !t.dataset.portfolioUse) return;
    if (t.checked) setup.chosen.add(t.dataset.portfolioUse);
    else setup.chosen.delete(t.dataset.portfolioUse);
    later();
  });
  earlier.addEventListener("click", (ev) => {
    const button = ev.target && ev.target.closest ? ev.target.closest("[data-portfolio-review]") : null;
    if (button && setup) showReport(setup.path, button.dataset.portfolioReview);
  });
  $("ps-portfolio-cancel").addEventListener("click", () => {
    if (setup && setup.job) {                    // (scoring or the review: stop it; the dialog stays to say so)
      post("/api/cancel/" + encodeURIComponent(setup.job), {}).catch(() => {});
      status.textContent = "Stopping\u2026";
      return;
    }
    closeDialog();
  });
  $("ps-portfolio-close").addEventListener("click", closeDialog);
  $("ps-portfolio-report-close").addEventListener("click", closeReport);
  report.addEventListener("cancel", (ev) => {
    if (ev.preventDefault) ev.preventDefault();
    if (!large.hidden) large.hidden = true;     // (Escape closes the large picture first)
    else closeReport();
  });
  large.addEventListener("click", () => { large.hidden = true; });
  largeImg.addEventListener("load", () => { largeImg.hidden = false; });
  reportBody.addEventListener("click", async (ev) => {
    const t = ev.target;
    if (!t || !t.closest) return;
    const big = t.closest("[data-portfolio-large]");
    if (big) {
      largeImg.hidden = true;                  // (shown once loaded: never the previous picture meanwhile)
      largeImg.src = thumb(big.dataset.portfolioLarge, 2000);    // (above 1600: the full file, not its small embedded preview)
      large.hidden = false;
      return;
    }
    const why = t.closest("[data-portfolio-reasons]");
    if (why && !why.dataset.loaded) {           // (read once, when first opened)
      why.dataset.loaded = "1";
      const box = $("ps-portfolio-reasons-" + why.dataset.index);
      box.innerHTML = '<p class="ps-dialog-help">Reading the critics\u2019 review\u2026</p>';
      let found = null;
      try {
        const got = await (await fetch("/api/ai/critics?path=" + encodeURIComponent(why.dataset.portfolioReasons))).json();
        found = (got.reviews || []).find((r) => r.id === why.dataset.review) || null;
      } catch (err) {
        found = null;
      }
      box.innerHTML = reasonsHtml(found, why.dataset.use);
    }
  });
  doc.addEventListener("ps:folder", async (ev) => {
    folder = (ev && ev.detail && ev.detail.path) || "";
    openButton.hidden = true;
    if (!folder) return;
    const asked = folder;
    const got = await loadEarlier(folder);
    if (asked === folder) openButton.hidden = !got.shoots;
  });
  return { open, showReport };
}
