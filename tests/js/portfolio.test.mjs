import { test } from "node:test";
import assert from "node:assert/strict";
import { shareText, rowFlag, exceptionLines, exerciseHtml, reportHtml, initPortfolio, reasonsHtml }
  from "../../ui/flask/static/js/modules/portfolio.js";
import { fakePage, settle } from "./fakepage.mjs";

const X = { rep: "/lib/2026-11-20 Longwood Gardens/originals/Z9/jpg/DSC_2553.JPG",
            shoot: "/lib/2026-11-20 Longwood Gardens", class: "other_use", use: "stock", median: 8, rejects: false,
            scores: [{ provider: "anthropic", label: "Claude", score: 8 }, { provider: "openai", label: "GPT", score: 7 },
                     { provider: "google", label: "Gemini", score: 8 }],
            better: "The kept frame holds the light on the dome.", offers: "Clean negative space for copy.",
            contrast_label: "Claude Opus 5.6",
            kept_frame: "/lib/2026-11-20 Longwood Gardens/originals/Z9/jpg/DSC_2549.JPG", review: "rv1" };

const REVIEW = {
  id: "r1", created_at: "2026-12-27T10:00:00+00:00", names: ["2026-10-09 A", "2026-11-20 Longwood Gardens", "2026-11-07 Party"],
  dates: ["2026-10-09", "2026-11-20"], usual_use: { use: "social", why: "382 of 406 exports have a copy under processed/social" },
  pattern: { bursts: { shot: 1058, kept: 120, measured: 1058, local: 1058 }, not_compared: ["/lib/2026-11-07 Party"],
             compared: ["/lib/2026-10-09 A", "/lib/2026-11-20 Longwood Gardens"],
             rows: [{ trait: "horizon", value: "lower_third", shot: [402, 1058], kept: [73, 120], ratio: 1.6, flag: "kept",
                      portfolio: [17, 24], pairs: [{ kept: "/lib/a/k.JPG", other: "/lib/a/o.JPG" }] },
                    { trait: "people", value: "none", shot: [600, 1058], kept: [65, 120], ratio: 0.95, flag: "frequent",
                      portfolio: [20, 24], pairs: [] },
                    { trait: "saturation", value: "high", shot: [300, 1058], kept: [40, 120], ratio: 1.1, flag: null,
                      portfolio: null, pairs: [] }] },
  portfolio: { frames: 24, years: [2016, 2025] },
  exceptions: [X], exceptions_note: null,
  exercise: { trait: "horizon", value: "lower_third", ratio: 1.6, shoot: "/lib/2026-11-20 Longwood Gardens",
              text: "Wide views with the horizon in the lower third are kept 1.6× as often as they're shot. Revisit 2026-11-20 Longwood Gardens and make a second composition of the same subject without the horizon. Keep the first version for comparison." },
  spent: 3.21, cap: 15, stopped_at_cap: false,
};

test("shareText: the share with its count", () => {
  assert.equal(shareText([73, 120]), "61% (73/120)");
  assert.equal(shareText([402, 1058]), "38% (402/1,058)");
  assert.equal(shareText([0, 0]), "\u2014");
});

test("rowFlag", () => {
  assert.equal(rowFlag({ flag: "kept" }), "\u2691 disproportionately kept");
  assert.equal(rowFlag({ flag: "frequent" }), "frequently shot, not especially kept");
  assert.equal(rowFlag({ flag: null }), "");
});

test("exceptionLines: not exported, the class with the critics' scores, the contrast", () => {
  assert.deepEqual(exceptionLines(X), [
    "Not exported \u00b7 DSC_2553 \u00b7 2026-11-20 Longwood Gardens \u00b7 strong fit for stock (Claude 8 \u00b7 GPT 7 \u00b7 Gemini 8)",
    "Your usual pick does better: The kept frame holds the light on the dome.",
    "This one offers instead: Clean negative space for copy.",
    "\u2014 Claude Opus 5.6, seeing both frames without names",
  ]);
  const minority = exceptionLines({ ...X, class: "minority", use: "fine_art", rejects: true, better: null, offers: null,
                                    fallback: "stopped at the cap" });
  assert.match(minority[0], /^Moved to _rejects \u00b7 DSC_2553 .* a credible minority favourite for fine art/);
  assert.equal(minority[1], "No comparison with your usual pick (stopped at the cap)");
  assert.equal(minority.length, 2);
  assert.match(exceptionLines({ ...X, class: "departure", use: "social" })[0], /a stylistic departure \(social feed:/);
  for (const line of exceptionLines(X)) assert.ok(!/reject(ed)?\b|passed over|discard/i.test(line.replace("_rejects", "")));
});

test("exerciseHtml", () => {
  assert.match(exerciseHtml(REVIEW.exercise), /Revisit 2026-11-20 Longwood Gardens/);
  assert.match(exerciseHtml(REVIEW.exercise), /Keep the first version for comparison\./);
  assert.match(exerciseHtml(null), /No habit is clear enough/);
  assert.match(exerciseHtml({ ...REVIEW.exercise, text: "<b>x</b>" }), /&lt;b&gt;/);
});

test("reportHtml: the header, the archive line, the pattern with counts and flags, the exceptions, the exercise", () => {
  const html = reportHtml(REVIEW);
  assert.match(html, /Portfolio review \u00b7 3 shoots \(2 compared\) \u00b7 2026-10-09 \u2013 2026-11-20 \u00b7 1,058 bursts shot \u00b7 120 kept/);
  assert.match(html, /An archive cannot show what was never photographed\./);
  assert.match(html, /lower third/);
  assert.match(html, /38% \(402\/1,058\)/);
  assert.match(html, /61% \(73\/120\)/);
  assert.match(html, /71% \(17\/24\)/);
  assert.match(html, /\u2691 disproportionately kept/);
  assert.match(html, /Frequently shot, not especially kept/);
  assert.match(html, /Not compared: nothing exported \u2014 2026-11-07 Party/);
  assert.match(html, /your portfolio: 24 finished frames, 2016\u20132025, outside these shoots/);
  assert.match(html, /\/api\/thumbnail\?path=%2Flib%2Fa%2Fk\.JPG/);
  assert.match(html, /Up to 20 frames worth another look/);
  assert.match(html, /strong fit for stock/);
  assert.match(html, /Keep the first version for comparison\./);
  assert.ok(!/\breject(ed)?\b|passed over|discarded/i.test(html.replace(/_rejects/g, "")));
  const capped = reportHtml({ ...REVIEW, exceptions: [], exceptions_note: "the exceptions were left out at the cap",
                              stopped_at_cap: true, measuring_stopped: true, pattern: { ...REVIEW.pattern, bursts: { shot: 1058, kept: 120, measured: 500, local: 1058 } } });
  assert.match(capped, /the exceptions were left out at the cap/);
  assert.match(capped, /Looked at 500 of 1,058 bursts \(stopped at the cap\)/);
  const criticsOnly = reportHtml({ ...REVIEW, stopped_at_cap: true, measuring_stopped: false,
                                   exceptions_note: "the critics stopped at the cap: some frames weren't judged" });
  assert.ok(!/Looked at/.test(criticsOnly));
  assert.match(criticsOnly, /the critics stopped at the cap/);
  assert.match(reportHtml({ ...REVIEW, names: ["<img src=x>"] }), /&lt;img/);
  assert.match(html, /3 shoots \(2 compared\)/);
  assert.ok(!/no habit can be named yet/.test(html));
  const few = reportHtml({ ...REVIEW, pattern: { ...REVIEW.pattern, bursts: { shot: 58, kept: 6, measured: 58, local: 58 } } });
  assert.match(few, /With 6 kept bursts, no habit can be named yet: a flag needs ten\./);
  assert.match(html, /<figcaption>your usual pick<\/figcaption>/);
  assert.match(html, /spent \u2248 \$3\.21/);
  assert.match(reportHtml({ ...REVIEW, spent: 0 }), /nothing spent \(every answer reused\)/);
});

const ESTIMATE = {
  shoots: [{ path: "/lib/2026-10-09 A", name: "2026-10-09 A", frames: 340, exports: 63, unscored: 0 },
           { path: "/lib/2026-11-07 Party", name: "2026-11-07 Party", frames: 120, exports: 0, unscored: 0 }],
  unscored: 0, bursts: 300, kept: 40, not_compared: ["2026-11-07 Party"], measure_cost: 0.6, exceptions_cost: 6.4, cap: 15,
  usual_use: { use: "social", why: "382 of 406 exports have a copy under processed/social" }, uses: ["fine_art", "stock"],
  chooser: "Claude Haiku 5.5", providers: [{ provider: "anthropic", key: true }], consent: false,
  portfolio: { frames: 24, years: [2016, 2025] },
};

function stub(routes) {
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null;
    calls.push([opts.method || "GET", url, body]);
    const hit = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => url.startsWith(k));
    const value = hit ? (typeof routes[hit] === "function" ? routes[hit](body, url) : routes[hit]) : {};
    return { ok: !(value && value.__status), status: (value && value.__status) || 200, json: async () => value };
  };
  return calls;
}

function open(routes = {}, opts = {}) {
  const page = fakePage();
  const calls = stub({
    "/api/user_settings": (b) => ({ critics_consent: !!b, critics_uses: ["fine_art", "stock"] }),
    "/api/ai/critics/uses": { uses: [{ id: "fine_art", name: "Fine art or exhibition", enabled: true },
                                     { id: "stock", name: "Commercial stock", enabled: true },
                                     { id: "social", name: "Social feed or thumbnail", enabled: true },
                                     { id: "portfolio", name: "Portfolio", enabled: false }] },
    "/api/portfolio/estimate": ESTIMATE, "/api/portfolio/start": { job_id: "j1" },
    "/api/portfolio/prepare": { job_id: "j0" },
    "/api/status/j0": { status: "done" },
    "/api/status/j1": { status: "done", result: { review: "r1" } },
    "/api/portfolio/reviews": { reviews: [{ id: "r0", created_at: "2026-12-20T10:00:00+00:00", names: ["a", "b"],
                                            dates: ["2026-10-09", "2026-11-20"], exceptions: 4, spent: 2.1 }], shoots: 2 },
    "/api/portfolio/review": REVIEW,
    ...routes,
  });
  const bodyClasses = new Set();
  page.doc.body.classList = { add: (c) => bodyClasses.add(c), remove: (c) => bodyClasses.delete(c),
                              contains: (c) => bodyClasses.has(c) };
  for (const id of ["ps-portfolio", "ps-portfolio-report"]) {
    const d = page.doc.getElementById(id);
    d.showModal = () => { d.open = true; d.modal = true; };
    d.close = () => { d.open = false; };
  }
  initPortfolio({ store: { get: () => ({ library: "" }) }, legacy: { showToast() {} }, doc: page.doc, win: page.win,
                  debounceMs: opts.debounceMs ?? 0, pollMs: 0 });
  return { page, calls, bodyClasses };
}

test("the folder bar's button shows for a folder that holds shoots", async () => {
  const { page } = open();
  assert.equal(page.els["ps-portfolio-open"].hidden, true);
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  assert.equal(page.els["ps-portfolio-open"].hidden, false);
  const none = open({ "/api/portfolio/reviews": { reviews: [], shoots: 0 } });
  none.page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/x" } });
  await settle(10);
  assert.equal(none.page.els["ps-portfolio-open"].hidden, true);
});

test("the setup: shoots ticked, _rejects off, the usual use from the exports, the cost, consent, Start", async () => {
  const { page, calls } = open();
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  const els = page.els;
  assert.equal(els["ps-portfolio"].open, true);
  const est = calls.find((c) => c[1] === "/api/portfolio/estimate");
  assert.deepEqual(est[2], { path: "/lib", shoots: null, include_rejects: false, uses: ["fine_art", "stock"],
                             usual_use: null, gap: 5, bits: 10, library: null });
  assert.match(els["ps-portfolio-shoots"].innerHTML, /data-portfolio-shoot="\/lib\/2026-10-09 A" checked/);
  assert.match(els["ps-portfolio-shoots"].innerHTML, /2026-10-09 A \(340 frames \u00b7 63 exports\)/);
  assert.equal(els["ps-portfolio-rejects"].checked, false);
  assert.equal(els["ps-portfolio-usual"].value, "social");
  assert.match(els["ps-portfolio-usual-why"].textContent, /382 of 406/);
  assert.equal(els["ps-portfolio-score-row"].hidden, true);
  assert.match(els["ps-portfolio-cost"].textContent,
               /300 bursts to measure \u00b7 measuring \u2248 \$0\.60 \(Claude Haiku 5\.5\) \u00b7 exceptions \u2248 \$6\.40 \u00b7 cap \$15\.00/);
  assert.match(els["ps-portfolio-not-compared"].textContent,
               /^Not compared \(nothing kept\): 2026-11-07 Party \u2014 its bursts aren't measured$/);
  assert.match(els["ps-portfolio-earlier"].innerHTML, /data-portfolio-review="r0"/);
  assert.equal(els["ps-portfolio-start"].disabled, true);                    // (no consent yet)
  els["ps-portfolio-consent"].checked = true;
  els["ps-portfolio-consent"].dispatch("change");
  assert.equal(els["ps-portfolio-start"].disabled, false);
  // a shoot unticked: the estimate again, for the rest
  els["ps-portfolio-shoots"].dispatch("change", { target: { dataset: { portfolioShoot: "/lib/2026-11-07 Party" }, checked: false } });
  await settle(10);
  assert.deepEqual(calls.filter((c) => c[1] === "/api/portfolio/estimate").pop()[2].shoots, ["/lib/2026-10-09 A"]);
});

test("unscored frames: Score them first, then the estimate", async () => {
  let scored = false;
  const { page, calls } = open({ "/api/portfolio/estimate": () => (scored ? ESTIMATE
    : { ...ESTIMATE, unscored: 4980, bursts: null, kept: null, measure_cost: null, exceptions_cost: null }),
                                 "/api/status/j0": () => { scored = true; return { status: "done" }; } });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  const els = page.els;
  assert.equal(els["ps-portfolio-score-row"].hidden, false);
  assert.match(els["ps-portfolio-scoring"].textContent, /4,980 frames aren't scored yet/);
  assert.match(els["ps-portfolio-cost"].textContent, /worked out once they're scored/);
  els["ps-portfolio-consent"].checked = true;
  els["ps-portfolio-consent"].dispatch("change");
  assert.equal(els["ps-portfolio-start"].disabled, true);
  els["ps-portfolio-score"].click();
  await settle(30);
  assert.ok(calls.some((c) => c[1] === "/api/portfolio/prepare"));
  assert.equal(els["ps-portfolio-score-row"].hidden, true);
  assert.equal(els["ps-portfolio-start"].disabled, false);
});

test("over the cap: Start stays off", async () => {
  const { page } = open({ "/api/portfolio/estimate": { ...ESTIMATE, exceptions_cost: 20 } });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  page.els["ps-portfolio-consent"].checked = true;
  page.els["ps-portfolio-consent"].dispatch("change");
  assert.equal(page.els["ps-portfolio-start"].disabled, true);
  assert.match(page.els["ps-portfolio-status"].textContent, /over the \$15\.00 cap/);
});

test("Start: the job, then the report as a modal page with the viewer's body class", async () => {
  const { page, calls, bodyClasses } = open();
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  page.els["ps-portfolio-consent"].checked = true;
  page.els["ps-portfolio-consent"].dispatch("change");
  page.els["ps-portfolio-start"].click();
  await settle(30);
  assert.ok(calls.some((c) => c[1] === "/api/user_settings" && c[2] && c[2].critics_consent === true));
  assert.ok(calls.some((c) => c[1] === "/api/portfolio/start"));
  assert.ok(calls.some((c) => c[1].startsWith("/api/portfolio/review?path=%2Flib&id=r1")));
  const report = page.els["ps-portfolio-report"];
  assert.equal(report.open, true);
  assert.equal(report.modal, true);
  assert.ok(bodyClasses.has("ps-viewer-open"));
  assert.match(page.els["ps-portfolio-report-body"].innerHTML, /An archive cannot show what was never photographed/);
  page.els["ps-portfolio-report-close"].click();
  assert.equal(report.open, false);
  assert.ok(!bodyClasses.has("ps-viewer-open"));
});

test("an earlier review reopens", async () => {
  const { page, calls } = open();
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  page.els["ps-portfolio-earlier"].dispatch("click", { target: { closest: (sel) => (sel === "[data-portfolio-review]"
    ? { dataset: { portfolioReview: "r0" } } : null) } });
  await settle(10);
  assert.ok(calls.some((c) => c[1] === "/api/portfolio/review?path=%2Flib&id=r0"));
  assert.equal(page.els["ps-portfolio-report"].open, true);
});

test("ticks in quick succession ask for one estimate", async () => {
  const { page, calls } = open({}, { debounceMs: 30 });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await new Promise((r) => setTimeout(r, 60));
  await settle(10);
  const before = calls.filter((c) => c[1] === "/api/portfolio/estimate").length;
  for (const path of ["/lib/2026-10-09 A", "/lib/2026-11-07 Party"]) {
    page.els["ps-portfolio-shoots"].dispatch("change", { target: { dataset: { portfolioShoot: path }, checked: false } });
  }
  await new Promise((r) => setTimeout(r, 60));
  await settle(10);
  assert.equal(calls.filter((c) => c[1] === "/api/portfolio/estimate").length, before + 1);
});

test("scoring shows its progress", async () => {
  let polls = 0;
  const seen = [];
  const { page } = open({
    "/api/portfolio/estimate": () => ({ ...ESTIMATE, unscored: polls > 1 ? 0 : 4980, bursts: polls > 1 ? 300 : null }),
    "/api/status/j0": () => (++polls === 1 ? { status: "running", progress: { step: 0, i: 40, n: 122 } } : { status: "done" }),
  });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  const status = page.els["ps-portfolio-status"];
  let text = "";
  Object.defineProperty(status, "textContent", { get: () => text, set: (v) => { text = String(v); seen.push(text); } });
  page.els["ps-portfolio-score"].click();
  await settle(30);
  assert.ok(seen.includes("Scoring 40 of 122 frames\u2026"), seen.join(" | "));
});

test("a review already running: the dialog follows it, then shows its report", async () => {
  const { page, calls } = open({
    "/api/portfolio/reviews": { reviews: [], shoots: 2, running: "j1" },
  });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(30);
  assert.ok(calls.some((c) => c[1] === "/api/status/j1"));
  assert.ok(!calls.some((c) => c[1] === "/api/portfolio/start"));
  assert.equal(page.els["ps-portfolio-report"].open, true);
});

test("Start refused because one is running: the dialog follows that one", async () => {
  const { page, calls } = open({ "/api/portfolio/start": { __status: 409, error: "A portfolio review is already running for this folder", job_id: "j1" } });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  page.els["ps-portfolio-consent"].checked = true;
  page.els["ps-portfolio-consent"].dispatch("change");
  page.els["ps-portfolio-start"].click();
  await settle(30);
  assert.ok(calls.some((c) => c[1] === "/api/status/j1"));
  assert.equal(page.els["ps-portfolio-report"].open, true);
});

test("while a job runs, a tick doesn't ask for an estimate", async () => {
  let finished = false;
  const { page, calls } = open({ "/api/status/j1": () => (finished ? { status: "cancelled" }
    : { status: "running", progress: { stage: "measuring", done: 3, of: 72 } }) });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  page.els["ps-portfolio-open"].click();
  await settle(20);
  page.els["ps-portfolio-consent"].checked = true;
  page.els["ps-portfolio-consent"].dispatch("change");
  page.els["ps-portfolio-start"].click();
  await settle(10);
  const before = calls.filter((c) => c[1] === "/api/portfolio/estimate").length;
  page.els["ps-portfolio-shoots"].dispatch("change", { target: { dataset: { portfolioShoot: "/lib/2026-10-09 A" }, checked: false } });
  await settle(10);
  assert.equal(calls.filter((c) => c[1] === "/api/portfolio/estimate").length, before);
  finished = true;
  await settle(10);
});

test("a large library: the dialog follows the counting job, then shows the estimate", async () => {
  let counted = false;
  const seen = [];
  const { page, calls } = open({
    "/api/portfolio/estimate": () => (counted ? ESTIMATE
      : { ...ESTIMATE, bursts: null, kept: null, measure_cost: null, exceptions_cost: null, not_compared: null,
          to_count: ["a", "b"], counting: "j3" }),
    "/api/status/j3": () => {
      if (!seen.length) { seen.push(1); return { status: "running", progress: { stage: "counting", done: 0, of: 2 } }; }
      counted = true;
      return { status: "done" };
    },
  });
  page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  const status = page.els["ps-portfolio-status"];
  let text = "";
  const shown = [];
  Object.defineProperty(status, "textContent", { get: () => text, set: (v) => { text = String(v); shown.push(text); } });
  page.els["ps-portfolio-open"].click();
  await settle(40);
  assert.ok(calls.some((c) => c[1] === "/api/status/j3"));
  assert.ok(shown.includes("Counting the bursts: shoot 1 of 2\u2026"), shown.join(" | "));
  assert.match(page.els["ps-portfolio-cost"].textContent, /300 bursts to measure/);
});


// ---- the 2.9.0 review's minor: the report's frames ----

const CRITICS_REVIEW = { id: "rv1", critics: [
  { provider: "anthropic", status: "ok", answers: [{ purpose: "stock", score: 8, evidence: "<b>clean</b> space", gain: "room for copy", cost: "a little flat" }] },
  { provider: "openai", status: "ok", answers: [{ purpose: "stock", score: null, abstain_reason: "can't judge the focus" }] },
  { provider: "google", status: "missing", error: "timed out", answers: [] }] };

test("reasonsHtml: each critic's score and reasons for the use, escaped", () => {
  const html = reasonsHtml(CRITICS_REVIEW, "stock");
  assert.match(html, /Claude 8/);
  assert.match(html, /&lt;b&gt;clean&lt;\/b&gt; space/);
  assert.match(html, /GPT abstained: can(&#39;|')t judge the focus/);
  assert.match(html, /Gemini: no answer \(timed out\)/);
  assert.match(reasonsHtml(null, "stock"), /no longer kept/);
});

async function reportOpen(routes = {}) {
  const got = open({ "/api/ai/critics?": { reviews: [{ id: "rv0", critics: [] }, CRITICS_REVIEW] }, ...routes });
  got.page.doc.dispatchEvent({ type: "ps:folder", detail: { path: "/lib" } });
  await settle(10);
  got.page.els["ps-portfolio-open"].click();
  await settle(20);
  got.page.els["ps-portfolio-earlier"].dispatch("click", { target: { closest: (sel) => (sel === "[data-portfolio-review]"
    ? { dataset: { portfolioReview: "r1" } } : null) } });
  await settle(10);
  return got;
}

const on = (dataset, wanted) => ({ target: { closest: (sel) => (sel === wanted ? { dataset } : null) } });

test("a frame worth another look shown large; Escape closes it, not the report", async () => {
  const { page } = await reportOpen();
  assert.match(page.els["ps-portfolio-report-body"].innerHTML, /data-portfolio-large="/);
  page.els["ps-portfolio-report-body"].dispatch("click", on({ portfolioLarge: X.rep }, "[data-portfolio-large]"));
  assert.equal(page.els["ps-portfolio-large"].hidden, false);
  assert.match(page.els["ps-portfolio-large-img"].src, /\/api\/thumbnail\?path=.*DSC_2553\.JPG&size=2000/);
  page.els["ps-portfolio-report"].dispatch("cancel", { preventDefault() {} });
  assert.equal(page.els["ps-portfolio-large"].hidden, true);
  assert.equal(page.els["ps-portfolio-report"].open, true);
  page.els["ps-portfolio-large"].click();                            // (a click on it closes it too)
  assert.equal(page.els["ps-portfolio-report"].open, true);
});

test("Why the critics liked it: the kept review's reasons, under the card", async () => {
  const { page, calls } = await reportOpen();
  assert.match(page.els["ps-portfolio-report-body"].innerHTML, /<summary>Why the critics liked it<\/summary>/);
  page.els["ps-portfolio-report-body"].dispatch("click",
    on({ portfolioReasons: X.rep, review: "rv1", use: "stock", index: "0" }, "[data-portfolio-reasons]"));
  await settle(10);
  assert.ok(calls.some((c) => c[1] === "/api/ai/critics?path=" + encodeURIComponent(X.rep)));
  assert.match(page.els["ps-portfolio-reasons-0"].innerHTML, /Claude 8/);
});


test("the large picture shows once it has loaded (never the previous one)", async () => {
  const { page } = await reportOpen();
  page.els["ps-portfolio-report-body"].dispatch("click", on({ portfolioLarge: X.rep }, "[data-portfolio-large]"));
  assert.equal(page.els["ps-portfolio-large-img"].hidden, true);
  page.els["ps-portfolio-large-img"].dispatch("load");
  assert.equal(page.els["ps-portfolio-large-img"].hidden, false);
});
