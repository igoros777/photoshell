import { test } from "node:test";
import assert from "node:assert/strict";
import { estimateLine, capLine, useRows, worksBest, cropBox, panelHtml, criticsButtonState, PORTFOLIO_TEXT, shotCount,
         initCritics } from "../../ui/flask/static/js/modules/critics.js";
import { fakePage, settle } from "./fakepage.mjs";

const use = (purpose, scores, extra = {}) => ({
  purpose, scores: scores.map(([provider, score]) => ({ provider, score })), median: 7,
  range: Math.max(...scores.map((s) => s[1]).filter((v) => v != null)) - Math.min(...scores.map((s) => s[1]).filter((v) => v != null)),
  flags: [], opposite: [], agreement: "two strong, one conditional", dissent: null, experiment: null, ...extra });

const SPLIT = { opinions: "three opinions", works_best: ["fine_art"], missing: [], uses: [
  use("fine_art", [["anthropic", 8], ["openai", 4], ["google", 7]], { flags: ["split"],
    dissent: { provider: "openai", score: 4, evidence: "The farmhouse nearly disappears", cost: "weather only" },
    experiment: { provider: "openai", text: "crop 20% off the top", crop: { left: 0, top: 0.2, right: 1, bottom: 1 } } }),
  use("stock", [["anthropic", 6], ["openai", 6], ["google", 6]], { flags: ["framing", "opposite"], range: 0,
    opposite: [{ where: "bottom_left", asset: { provider: "anthropic", feature: "lit farmhouse" },
                 problem: { provider: "openai", feature: "farmhouse too small" } }] }),
] };

test("estimateLine: critics × shots, the cost and the cap; answers already given are free", () => {
  assert.equal(estimateLine({ critics: 3, shots: 5, requests: { new: 15, cached: 0 }, cost: 0.9, cap: 5 }),
               "3 critics \u00d7 5 shots = 15 requests \u00b7 \u2248 $0.90 \u00b7 cap $5.00");
  assert.equal(estimateLine({ critics: 3, shots: 5, requests: { new: 9, cached: 6 }, cost: 0.54, cap: 5 }),
               "3 critics \u00d7 5 shots = 15 requests \u00b7 \u2248 $0.54 \u00b7 cap $5.00 \u00b7 6 already answered (free)");
  assert.equal(estimateLine({ critics: 1, shots: 1, requests: { new: 0, cached: 1 }, cost: 0, cap: 5 }),
               "1 critic \u00d7 1 shot = 1 request \u00b7 free \u00b7 cap $5.00 \u00b7 1 already answered (free)");
  assert.equal(capLine({ made: 11, needed: 15, cap: 5 }), "stopped at the $5.00 cap: 11 of 15 requests made");
});

test("useRows: each critic's score (highest first), the range and the flags, never an average", () => {
  const [fine, stock] = useRows(SPLIT);
  assert.equal(fine.name, "Fine art or exhibition");
  assert.equal(fine.scores, "Claude 8 \u00b7 Gemini 7 \u00b7 GPT 4");
  assert.equal(fine.range, "range 4");
  assert.deepEqual(fine.flags, ["\u2691 split"]);
  assert.deepEqual(stock.flags, ["\u2691 framing", "\u2691 opposite reads"]);
  assert.equal(stock.opposite[0], "bottom left \u2014 Claude: asset (lit farmhouse) \u00b7 GPT: problem (farmhouse too small)");
  const abstained = useRows({ uses: [use("travel", [["anthropic", 8], ["openai", null], ["google", 6]])] })[0];
  assert.equal(abstained.scores, "Claude 8 \u00b7 Gemini 6 \u00b7 GPT \u2014");
});

test("worksBest: the use with the highest median, with its scores; one or two replies say so", () => {
  assert.equal(worksBest(SPLIT), "Works best for: Fine art (8 \u00b7 7 \u00b7 4)");
  const single = { opinions: "single opinion", works_best: ["fine_art"], uses: [use("fine_art", [["google", 8]])] };
  assert.equal(worksBest(single), "Works best for: Fine art (8) \u00b7 single opinion");
  const two = { opinions: "two opinions", works_best: ["fine_art", "travel"],
                uses: [use("fine_art", [["anthropic", 8], ["google", 7]]), use("travel", [["anthropic", 7], ["google", 8]])] };
  assert.equal(worksBest(two), "Works best for: Fine art (8 \u00b7 7), Travel (8 \u00b7 7) \u00b7 two opinions");
  assert.equal(worksBest({ opinions: "no opinions", works_best: [], uses: [] }), "No critic answered");
});

test("cropBox: the experiment's crop over the photo as shown", () => {
  assert.deepEqual(cropBox({ left: 0, top: 0.2, right: 1, bottom: 1 }, { left: 10, top: 20, width: 600, height: 400 }),
                   { left: 10, top: 100, width: 600, height: 320 });
  assert.equal(cropBox(null, { left: 0, top: 0, width: 1, height: 1 }), null);
});

test("criticsButtonState: 1 to 20 photos", () => {
  assert.equal(criticsButtonState(0).disabled, true);
  assert.equal(criticsButtonState(1).disabled, false);
  assert.deepEqual(criticsButtonState(21), { disabled: true, title: "Pick 20 or fewer" });
});

const REVIEW = { id: "r1", created_at: "2026-12-26T21:40:00+00:00", rendition: { kind: "camera_preview", source: "DSC_0001.JPG" },
  critics: [{ provider: "anthropic", model: "cloud:anthropic/claude-opus-5-6", status: "ok",
              answers: [{ purpose: "fine_art", score: 8, eye_path: ["lit farmhouse"], evidence: "<b>house</b>", gain: "g",
                          cost: "c", experiment: "e", tradeoff: "t", unknowns: [], features: [], framing: "as_is" }] },
            { provider: "openai", model: "cloud:openai/gpt-5.5", status: "missing", error: "timed out", answers: [] }],
  left_out: [{ provider: "google", reason: "no key" }], round2: [], outcomes: [{ kind: "new_edit" }],
  comparison: SPLIT, argue_estimate: 0.17 };
const GOT = { shoot: "/p/s", show: "DSC_0001.JPG", reviews: [REVIEW], tally: { reviews: 3, changed_pick: 1, new_edit: 1,
  another_use: 0, disagree: 0 }, labels: { anthropic: "Claude", openai: "GPT", google: "Gemini" },
  models: { "cloud:anthropic/claude-opus-5-6": "Claude Opus 5.6" } };

test("panelHtml: the review side by side, flags, argue only on flagged uses, every model text escaped", () => {
  const html = panelHtml(GOT, 0, { shown: "/p/s/DSC_0001.JPG", crop: true });
  assert.match(html, /Camera preview \u00b7 /);
  assert.match(html, /Works best for: Fine art \(8 \u00b7 7 \u00b7 4\)/);
  assert.match(html, /\u2691 split/);
  assert.match(html, /Strongest dissent \u2014 GPT \(4\)/);
  assert.match(html, /GPT: no answer \(timed out\)/);
  assert.match(html, /Gemini: left out \(no key\)/);
  // (both uses are flagged, but in this fixture no critic answered stock: nothing to argue out there)
  assert.equal((html.match(/data-critics-argue=/g) || []).length, 1);
  assert.match(html, /Argue it out \u00b7 \u2248 \$0\.17/);
  assert.match(html, /data-critics-crop="fine_art"/);
  assert.ok(!html.includes("<b>house</b>") && html.includes("&lt;b&gt;house&lt;/b&gt;"));
  assert.match(html, /In this shoot: 3 reviews \u00b7 1 changed a pick \u00b7 1 new edit/);
  assert.match(html, /data-critics-outcome="new_edit" aria-pressed="true"/);
  const calm = panelHtml({ ...GOT, reviews: [{ ...REVIEW, comparison: { ...SPLIT, uses: [{ ...SPLIT.uses[0], flags: [] }] } }] }, 0);
  assert.equal((calm.match(/data-critics-argue=/g) || []).length, 0);
  assert.match(panelHtml({ ...GOT, reviews: [] }, 0), /No review by the critics yet/);
  const argued = panelHtml({ ...GOT, reviews: [{ ...REVIEW, round2: [{ purpose: "fine_art", critics: [
    { provider: "anthropic", status: "ok", answers: [{ opposing_case: "The storm", would_change_if: "x", revised_score: null }] }] }] }] }, 0);
  assert.equal((argued.match(/data-critics-argue=/g) || []).length, 0);    // (argued out: no second button; stock unanswered)
  assert.match(argued, /Round 2<\/strong> \u2014 the opposing case: The storm/);
});

function stubFetch(routes) {
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null;
    calls.push([opts.method || "GET", url, body]);
    const hit = Object.keys(routes).find((k) => url.startsWith(k));
    const value = hit ? (typeof routes[hit] === "function" ? routes[hit](body, url) : routes[hit]) : {};
    return { ok: !(value && value.__status >= 400), json: async () => value };
  };
  return calls;
}

const SETTINGS = { critics_uses: ["fine_art", "travel"], critics_consent: false, critics_briefs: [], critics_cap: 5 };
const ESTIMATE = { shots: [{ show: "/p/s/a.jpg", rendition: "camera_preview", reason: null }],
                   requests: { new: 2, cached: 0 }, cost: 0.19, cap: 5, round2_max: 0.5,
                   providers: [{ provider: "anthropic", label: "Claude", model_label: "Claude Opus 5.6", key: true },
                               { provider: "openai", label: "GPT", model_label: "GPT-5.5", key: true },
                               { provider: "google", label: "Gemini", model_label: "Gemini 3.1 Pro", key: false }] };

function openDialog(routes) {
  const page = fakePage();
  const calls = stubFetch({ "/api/user_settings": SETTINGS, "/api/ai/critics/estimate": ESTIMATE, ...routes });
  const viewer = { onPhoto() {}, current: () => null, showCrop() {} };
  initCritics({ store: { get: () => ({}) }, legacy: { showToast() {} }, viewer, doc: page.doc, win: page.win });
  page.doc.dispatchEvent(new CustomEvent("ps:critics", { detail: { paths: ["/p/s/a.jpg"] } }));
  return { page, calls };
}

test("the dialog: last time's uses ticked, Portfolio disabled, the estimate, consent asked once", async () => {
  const { page, calls } = openDialog({});
  await settle();
  const els = page.els;
  assert.equal(els["ps-critics"].open, true);
  assert.equal(els["ps-critics-use-fine_art"].checked, true);
  assert.equal(els["ps-critics-use-travel"].checked, true);
  assert.equal(els["ps-critics-use-stock"].checked, false);
  assert.equal(els["ps-critics-use-portfolio"].disabled, true);
  assert.equal(els["ps-critics-use-portfolio-label"].textContent, PORTFOLIO_TEXT);
  assert.equal(PORTFOLIO_TEXT, "Portfolio or sequence \u2014 needs neighbouring frames (not yet available)");
  assert.equal(els["ps-critics-estimate"].textContent, "2 critics \u00d7 1 shot = 2 requests \u00b7 \u2248 $0.19 \u00b7 cap $5.00");
  assert.match(els["ps-critics-who"].textContent, /Gemini: no key \u2014 left out/);
  assert.equal(els["ps-critics-sent"].textContent, "Sent to Anthropic and OpenAI: 1 picture, resized, without metadata");
  const estimate = calls.find((c) => c[1] === "/api/ai/critics/estimate");
  assert.deepEqual(estimate[2], { files: ["/p/s/a.jpg"], uses: ["fine_art", "travel"], brief: null,
                                  rendition: "camera_preview", round2: "none" });
  assert.equal(els["ps-critics-consent-row"].hidden, false);
  assert.equal(els["ps-critics-go"].disabled, true);                   // (no consent yet)
  els["ps-critics-consent"].checked = true;
  els["ps-critics-consent"].dispatch("change");
  assert.equal(els["ps-critics-go"].disabled, false);
});

test("the dialog: an estimate over the cap disables Ask and says so", async () => {
  const { page } = openDialog({ "/api/user_settings": { ...SETTINGS, critics_consent: true },
                                "/api/ai/critics/estimate": { ...ESTIMATE, cost: 7.5 } });
  await settle();
  assert.equal(page.els["ps-critics-go"].disabled, true);
  assert.match(page.els["ps-critics-status"].textContent, /over the \$5\.00 cap/);
});

test("Ask: remembers the uses, sends the run's body, shows each critic's progress", async () => {
  let polls = 0;
  const { page, calls } = openDialog({
    "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
    "/api/ai/critics": (body) => ({ job_id: "j1" }),
    "/api/status/j1": () => (++polls < 2
      ? { status: "running", progress: { anthropic: [1, 1], openai: [0, 1] }, result: { shots: [null] } }
      : { status: "done", progress: { anthropic: [1, 1], openai: [1, 1] },
          result: { shots: [{ show: "/p/s/a.jpg", review: { id: "r1" } }], spent: 0.15, stopped_at_cap: false,
                    kept: true, requests: { made: 2, needed: 2, cached: 0 } } }),
  });
  await settle();
  page.els["ps-critics-use-stock"].checked = true;
  page.els["ps-critics-use-stock"].dispatch("change");
  await settle();
  page.els["ps-critics-go"].click();
  await settle(4);
  assert.match(page.els["ps-critics-status"].textContent, /Claude 1\/1 \u00b7 GPT 0\/1/);
  await new Promise((r) => setTimeout(r, 1100));
  await settle();
  const saved = calls.find((c) => c[0] === "POST" && c[1] === "/api/user_settings");
  assert.deepEqual(saved[2], { critics_uses: ["fine_art", "stock", "travel"] });
  const run = calls.find((c) => c[0] === "POST" && c[1] === "/api/ai/critics");
  assert.deepEqual(run[2], { files: ["/p/s/a.jpg"], uses: ["fine_art", "stock", "travel"], brief: null,
                             rendition: "camera_preview", round2: "none" });
  assert.match(page.els["ps-critics-status"].textContent, /1 shot reviewed/);
});

function panelPage(routes) {
  const page = fakePage();
  const calls = stubFetch({ "/api/ai/critics?": GOT, ...routes });
  let onPhoto = null;
  const viewer = { onPhoto(fn) { onPhoto = fn; }, current: () => ({ path: "/p/s/DSC_0001.JPG" }), showCrop() {} };
  initCritics({ store: { get: () => ({}) }, legacy: { showToast() {} }, viewer, doc: page.doc, win: page.win });
  return { page, calls, show: (path) => onPhoto({ path }) };
}

const clickOn = (el, dataset) => el.dispatch("click", { target: { closest: (sel) => {
  const name = sel.replace(/^\[data-|\]$/g, "").replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  return name in dataset ? { dataset, getAttribute: (k) => (k === "aria-pressed" ? dataset.pressed || "false" : null) } : null;
} } });

test("the viewer's panel: the shown shot's review, and the outcome buttons", async () => {
  const { page, calls, show } = panelPage({ "/api/ai/critics/outcome": { outcomes: [{ kind: "new_edit" }, { kind: "another_use" }],
    tally: { reviews: 3, changed_pick: 1, new_edit: 1, another_use: 1, disagree: 0 } } });
  show("/p/s/DSC_0001.JPG");
  await settle();
  const body = page.els["ps-viewer-critics-body"];
  assert.equal(page.els["ps-viewer-critics"].hidden, false);
  assert.match(body.innerHTML, /\u2691 split/);
  clickOn(body, { criticsOutcome: "another_use" });
  await settle();
  const posted = calls.find((c) => c[1] === "/api/ai/critics/outcome");
  assert.deepEqual(posted[2], { review_id: "r1", file: "/p/s/DSC_0001.JPG", kind: "another_use", on: true, note: null });
  assert.match(body.innerHTML, /1 another use/);
});

test("Argue it out starts round 2 for that use, then shows it", async () => {
  const { page, calls, show } = panelPage({ "/api/ai/critics/argue": { job_id: "j2" },
                                            "/api/status/j2": { status: "done", result: {} } });
  show("/p/s/DSC_0001.JPG");
  await settle();
  clickOn(page.els["ps-viewer-critics-body"], { criticsArgue: "fine_art" });
  await settle(10);
  const argue = calls.find((c) => c[1] === "/api/ai/critics/argue");
  assert.deepEqual(argue[2], { review_id: "r1", file: "/p/s/DSC_0001.JPG", purpose: "fine_art" });
  assert.ok(calls.filter((c) => c[1].startsWith("/api/ai/critics?")).length >= 2);     // (reloaded after)
});

test("show crop only over the picture the critics judged, and only where it can be drawn", () => {
  const edit = { ...GOT, reviews: [{ ...REVIEW, rendition: { kind: "finished_edit", source: "processed/full/lewes_0001.jpg" } }] };
  assert.match(panelHtml(edit, 0, { shown: "/p/s/processed/full/lewes_0001.jpg", crop: true }), /data-critics-crop=/);
  const other = panelHtml(edit, 0, { shown: "/p/s/DSC_0001.JPG", crop: true });
  assert.ok(!/data-critics-crop=/.test(other));
  assert.match(other, /a crop of the finished edit/);
  assert.ok(!/data-critics-crop=/.test(panelHtml(GOT, 0, { shown: "/p/s/DSC_0001.JPG" })));     // (the Cull's drawer)
});

test("a run announces every file of its shots, again when it ends; a shot no critic answered says so", async () => {
  const done = { status: "done", progress: {}, result: { spent: 0.1, stopped_at_cap: false, kept: true,
    requests: { made: 6, needed: 6, cached: 0 },
    shots: [{ show: "/p/s/jpg/a.jpg", files: ["/p/s/jpg/a.jpg", "/p/s/raw/a.NEF"], review: { id: "r1" } },
            { show: "/p/s/jpg/b.jpg", files: ["/p/s/jpg/b.jpg"], review: { id: null }, kept: false,
              failed: "no critic answered (Claude: 401; GPT: 401; Gemini: 401)" }] } };
  const { page } = openDialog({ "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
                                "/api/ai/critics": () => ({ job_id: "j3" }), "/api/status/j3": () => done });
  const announced = [];
  page.doc.addEventListener("ps:critics-updated", (ev) => announced.push(ev.detail.paths));
  await settle();
  page.els["ps-critics-go"].click();
  await settle(10);
  assert.ok(announced.length >= 2);                                   // (as the shots came, and at the end)
  assert.ok(announced[announced.length - 1].includes("/p/s/raw/a.NEF"));
  const status = page.els["ps-critics-status"].textContent;
  assert.match(status, /^1 shot reviewed/);
  assert.match(status, /b\.jpg: no critic answered \(Claude: 401/);
});


// ---- the 2.7.0 review's minors ----

test("worksBest: every critic abstained says so", () => {
  const abstained = { opinions: "three opinions", works_best: [],
                      uses: [use("fine_art", [["anthropic", null], ["openai", null], ["google", null]])] };
  assert.equal(worksBest(abstained), "Every critic abstained");
  assert.equal(worksBest({ opinions: "no opinions", works_best: [], uses: [] }), "No critic answered");
});

test("the fallback reads (no finished edit), once", () => {
  const html = panelHtml({ ...GOT, reviews: [{ ...REVIEW, rendition: { kind: "camera_preview", source: "DSC_0001.JPG",
                                                                       fallback: "no finished edit" } }] }, 0);
  assert.match(html, /\(no finished edit\)/);
  assert.ok(!/no finished edit found/.test(html));
});

const TWO_ANSWERED = { ...REVIEW, critics: [REVIEW.critics[0], { ...REVIEW.critics[0], provider: "openai",
                                                                  model: "cloud:openai/gpt-5.5" }] };

test("Argue it out stays offered while a critic missed round 2", () => {
  const missed = panelHtml({ ...GOT, reviews: [{ ...TWO_ANSWERED, round2: [{ purpose: "fine_art", critics: [
    { provider: "anthropic", status: "ok", answers: [{ opposing_case: "a", would_change_if: "x", revised_score: null }] },
    { provider: "openai", status: "missing", error: "overloaded", answers: [] }] }] }] }, 0);
  assert.match(missed, /data-critics-argue="fine_art"/);
  const all = panelHtml({ ...GOT, reviews: [{ ...TWO_ANSWERED, round2: [{ purpose: "fine_art", critics: [
    { provider: "anthropic", status: "ok", answers: [{ opposing_case: "a", would_change_if: "x", revised_score: null }] },
    { provider: "openai", status: "ok", answers: [{ opposing_case: "b", would_change_if: "x", revised_score: null }] }] }] }] }, 0);
  assert.ok(!/data-critics-argue="fine_art"/.test(all));
});

test("arguing on an earlier review keeps that review shown", async () => {
  const older = { ...REVIEW, id: "r0", created_at: "2026-12-20T09:15:00+00:00" };
  const two = { ...GOT, reviews: [REVIEW, older] };
  const { page, calls, show } = panelPage({ "/api/ai/critics?": two, "/api/ai/critics/argue": { job_id: "j9" },
                                            "/api/status/j9": { status: "done", result: {} } });
  show("/p/s/DSC_0001.JPG");
  await settle();
  const body = page.els["ps-viewer-critics-body"];
  clickOn(body, { criticsReview: "1" });
  await settle();
  const shown = body.innerHTML;
  clickOn(body, { criticsArgue: "fine_art" });
  await settle(10);
  assert.equal(calls.find((c) => c[1] === "/api/ai/critics/argue")[2].review_id, "r0");
  assert.equal(body.innerHTML, shown);                                // (r0 still shown, not the latest)
});

test("shotCount: a RAW beside its JPG is one shot", () => {
  assert.equal(shotCount(["a/raw/DSC_1.NEF", "a/jpg/DSC_1.JPG", "a/jpg/DSC_2.JPG"]), 2);
  const pairs = [];
  for (let i = 1; i <= 20; i++) pairs.push(`a/raw/DSC_${i}.NEF`, `a/jpg/DSC_${i}.JPG`);
  assert.equal(shotCount(pairs), 20);
  assert.equal(criticsButtonState(shotCount(pairs)).disabled, false);
});

test("the dialog says when capture details couldn't be read", async () => {
  const { page } = openDialog({ "/api/ai/critics/estimate": { ...ESTIMATE, unread: 2 } });
  await settle();
  assert.match(page.els["ps-critics-status"].textContent,
               /2 photos' capture details couldn't be read: their history is kept by file name/);
});

test("closing the dialog during a run leaves it going, and the panel hears when it ends", async () => {
  let polls = 0;
  const done = { status: "done", progress: {}, result: { spent: 0.1, stopped_at_cap: false, kept: true,
    requests: { made: 3, needed: 3, cached: 0 }, shots: [{ show: "/p/s/a.jpg", files: ["/p/s/a.jpg"], review: { id: "r1" } }] } };
  const { page, calls } = openDialog({
    "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
    "/api/ai/critics": () => ({ job_id: "j4" }),
    "/api/status/j4": () => (++polls < 2 ? { status: "running", progress: { anthropic: [0, 1] }, result: { shots: [null] } } : done),
  });
  const announced = [];
  page.doc.addEventListener("ps:critics-updated", (ev) => announced.push(ev.detail.paths));
  await settle();
  page.els["ps-critics-go"].click();
  await settle(4);
  page.els["ps-critics-close"].click();
  await new Promise((r) => setTimeout(r, 1100));
  await settle();
  assert.ok(!calls.some((c) => c[1].startsWith("/api/cancel/")));    // (still running: nothing stopped it)
  assert.ok(announced.some((paths) => paths.includes("/p/s/a.jpg")));
});


test("reopened on the same photos during a run: the dialog follows it, Ask stays off", async () => {
  let polls = 0;
  const done = { status: "done", progress: {}, result: { spent: 0.1, stopped_at_cap: false, kept: true,
    requests: { made: 3, needed: 3, cached: 0 }, shots: [{ show: "/p/s/a.jpg", files: ["/p/s/a.jpg"], review: { id: "r1" } }] } };
  const { page, calls } = openDialog({
    "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
    "/api/ai/critics": () => ({ job_id: "j5" }),
    "/api/status/j5": () => (++polls < 3 ? { status: "running", progress: { anthropic: [0, 1] }, result: { shots: [null] } } : done),
  });
  await settle();
  page.els["ps-critics-go"].click();
  await settle(4);
  page.els["ps-critics-close"].click();
  page.doc.dispatchEvent(new CustomEvent("ps:critics", { detail: { paths: ["/p/s/a.jpg"] } }));
  await settle(10);
  assert.equal(page.els["ps-critics-go"].disabled, true);
  assert.equal(page.els["ps-critics-cancel"].textContent, "Stop");
  await new Promise((r) => setTimeout(r, 2300));
  await settle();
  assert.equal(calls.filter((c) => c[0] === "POST" && c[1] === "/api/ai/critics").length, 1);   // (never twice)
  assert.match(page.els["ps-critics-status"].textContent, /1 shot reviewed/);
});

test("reopened on another photo while a run starts: the new dialog inherits nothing", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const { page } = openDialog({
    "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
    "/api/ai/critics": async () => { await gate; return { job_id: "j6" }; },
    "/api/status/j6": { status: "done", progress: {}, result: { shots: [], spent: 0, kept: true, requests: {} } },
  });
  await settle();
  page.els["ps-critics-go"].click();
  await settle(4);
  page.els["ps-critics-close"].click();
  page.doc.dispatchEvent(new CustomEvent("ps:critics", { detail: { paths: ["/p/s/b.jpg"] } }));
  await settle(10);
  release();
  await settle(10);
  assert.notEqual(page.els["ps-critics-cancel"].textContent, "Stop");
  assert.equal(page.els["ps-critics-go"].disabled, false);
});

test("ticking a use during a run keeps its result line", async () => {
  let polls = 0;
  const done = { status: "done", progress: {}, result: { spent: 0.1, stopped_at_cap: false, kept: true,
    requests: { made: 3, needed: 3, cached: 0 }, shots: [{ show: "/p/s/a.jpg", files: ["/p/s/a.jpg"], review: { id: "r1" } }] } };
  const { page, calls } = openDialog({
    "/api/user_settings": (body) => (body ? { ...SETTINGS, ...body } : { ...SETTINGS, critics_consent: true }),
    "/api/ai/critics": () => ({ job_id: "j7" }),
    "/api/status/j7": () => (++polls < 2 ? { status: "running", progress: { anthropic: [0, 1] }, result: { shots: [null] } } : done),
  });
  await settle();
  page.els["ps-critics-go"].click();
  await settle(4);
  const before = calls.filter((c) => c[1] === "/api/ai/critics/estimate").length;
  page.els["ps-critics-use-stock"].checked = true;
  page.els["ps-critics-use-stock"].dispatch("change");
  await new Promise((r) => setTimeout(r, 1100));
  await settle();
  assert.equal(calls.filter((c) => c[1] === "/api/ai/critics/estimate").length, before);   // (no estimate mid-run)
  assert.match(page.els["ps-critics-status"].textContent, /1 shot reviewed/);
});
