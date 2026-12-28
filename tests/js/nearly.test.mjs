import { test } from "node:test";
import assert from "node:assert/strict";
import { questionText, tallyLine, shootTallyLine, revealLines, keyVote, initNearly, criticsHtml } from "../../ui/flask/static/js/modules/nearly.js";
import { fakePage, settle } from "./fakepage.mjs";

const REVEAL = {
  round: 1, pick_side: "b", pick: { name: "DSC_2529.JPG", export: "DSC_2529.jpg" },
  challenger: { name: "DSC_2533.JPG", note: "(not exported)", relation: "3 s later in the same burst" },
  chooser: { model_label: "Claude Haiku 5.5", reason: "The lit greenhouse fills the frame." },
  vote: "b", vote_kind: "pick", why: "the reflection carries it",
  critics: { state: "done", use: "fine_art",
             pick: { id: "r1", comparison: { uses: [{ purpose: "fine_art", scores: [{ provider: "anthropic", score: 7 }, { provider: "openai", score: 7 }, { provider: "google", score: 8 }] }] }, critics: [] },
             challenger: { id: "r2", comparison: { uses: [{ purpose: "fine_art", scores: [{ provider: "anthropic", score: 8 }, { provider: "openai", score: 6 }, { provider: "google", score: 7 }] }] }, critics: [] } },
  outcomes: [],
};

test("questionText: the use, lower-case first letter", () => {
  assert.equal(questionText("Fine art or exhibition"), "Which works better for fine art or exhibition?");
  assert.equal(questionText("Book cover, Lake Zurich guide"), "Which works better for book cover, Lake Zurich guide?");
});

test("tallyLine and shootTallyLine", () => {
  assert.equal(tallyLine({ rounds: 10, kept: 7, other: 2, same: 1 }),
               "You kept your pick 7 of 10 \u00b7 chose the other frame 2 \u00b7 about the same 1");
  assert.equal(shootTallyLine({ rounds: 23, kept: 16, other: 5, same: 2 }),
               "In this shoot: 23 rounds \u00b7 kept 16 \u00b7 other 5 \u00b7 same 2");
});

test("revealLines: which was the pick, the other frame as a fact, the chooser, the vote", () => {
  assert.deepEqual(revealLines(REVEAL), [
    "Your pick was B \u2014 DSC_2529 (finished edit).",
    "A is DSC_2533 (not exported), 3 s later in the same burst.",
    "Chosen as the challenger by Claude Haiku 5.5: \u201cThe lit greenhouse fills the frame.\u201d",
    "You chose: B \u00b7 \u201cthe reflection carries it\u201d",
  ]);
  const same = revealLines({ ...REVEAL, vote: "same", why: null, chooser: { fallback: "only one candidate" },
                             pick: { name: "DSC_1.JPG", export: null } });
  assert.equal(same[0], "Your pick was B \u2014 DSC_1.");
  assert.equal(same[2], "Chosen as the challenger by PhotoShell's rules (only one candidate).");
  assert.equal(same[3], "You chose: about the same");
  for (const line of revealLines(REVEAL)) assert.ok(!/reject|passed over|discard/i.test(line));
});

test("keyVote: \u2190 = \u2192", () => {
  assert.equal(keyVote("ArrowLeft"), "a");
  assert.equal(keyVote("="), "same");
  assert.equal(keyVote("ArrowRight"), "b");
  assert.equal(keyVote("x"), null);
});

const ESTIMATE = { shoot: "2026-11-20 Longwood Gardens", picks: 18, rounds: 10, skipped: [], to_score: 228, cost: 2.4,
                   cap: 5, chooser: "Claude Haiku 5.5",
                   providers: [{ provider: "anthropic", label: "Claude", model_label: "Claude Opus 5.6", key: true }] };

function stub(routes) {
  const calls = [];
  globalThis.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null;
    calls.push([opts.method || "GET", url, body]);
    const hit = Object.keys(routes).find((k) => url.startsWith(k));
    const value = hit ? (typeof routes[hit] === "function" ? routes[hit](body, url) : routes[hit]) : {};
    return { ok: !(value && value.__status), status: (value && value.__status) || 200, json: async () => value };
  };
  return calls;
}

function open(routes) {
  const page = fakePage();
  const calls = stub({
    "/api/user_settings": (b) => ({ critics_consent: !!b, critics_uses: ["fine_art"], critics_briefs: [] }),
    "/api/ai/critics/uses": { uses: [{ id: "fine_art", name: "Fine art or exhibition", enabled: true },
                                     { id: "portfolio", name: "Portfolio", enabled: false }] },
    "/api/nearly/estimate": ESTIMATE, "/api/nearly/start": { job_id: "j1" },
    "/api/status/j1": { status: "done", result: { session: "s1", rounds: 3, skipped: [] } },
    "/api/nearly/round": (b) => ({ round: b.round, total: 3, use: "Fine art or exhibition", critics_job: null, skipped: null }),
    "/api/nearly/vote": () => REVEAL,
    "/api/nearly/session": { shoot: "/p/s", use: { id: "fine_art", name: "Fine art or exhibition" },
                             rounds: [{ round: 1, state: "voted", vote: "pick", why: "the light", pick: "DSC_2529.JPG",
                                        pick_path: "originals/jpg/DSC_2529.JPG", challenger: "DSC_2533.JPG",
                                        challenger_path: "originals/jpg/DSC_2533.JPG",
                                        medians: { pick: 7, challenger: 8 } }],
                             tally: { rounds: 1, kept: 1, other: 0, same: 0 }, critics_leaned: { other: 1, of: 1 },
                             shoot_tally: { rounds: 4, kept: 2, other: 1, same: 1 },
                             earlier: [{ id: "s0", created_at: "2026-12-26T21:40:00+00:00", use: "Fine art or exhibition",
                                         tally: { rounds: 3, kept: 1, other: 1, same: 1 } }] },
    ...routes,
  });
  const bodyClasses = new Set();
  page.doc.body.classList = { add: (c) => bodyClasses.add(c), remove: (c) => bodyClasses.delete(c),
                              contains: (c) => bodyClasses.has(c) };
  const overlay = page.doc.getElementById("ps-nearly-overlay");
  overlay.showModal = () => { overlay.open = true; overlay.modal = true; };
  overlay.close = () => { overlay.open = false; };
  initNearly({ store: { get: () => ({ library: "" }) }, legacy: { showToast() {} }, doc: page.doc, win: page.win });
  return { page, calls, bodyClasses };
}

test("the setup: the estimate, consent asked once, Start", async () => {
  const { page, calls } = open({});
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  const els = page.els;
  assert.equal(els["ps-nearly"].open, true);
  const est = calls.find((c) => c[1] === "/api/nearly/estimate");
  assert.deepEqual(est[2], { path: "/p/s", selection: null, use: "fine_art", brief: null, rounds: 10, gap: 5, bits: 10,
                             library: null });
  assert.match(els["ps-nearly-summary"].textContent, /2026-11-20 Longwood Gardens \u00b7 18 picks/);
  assert.match(els["ps-nearly-cost"].textContent, /10 rounds \u00b7 \u2248 \$2\.40 \u00b7 cap \$5\.00/);
  assert.match(els["ps-nearly-cost"].textContent, /228 frames are scored first/);
  assert.equal(els["ps-nearly-start"].disabled, true);                   // (no consent yet)
  els["ps-nearly-consent"].checked = true;
  els["ps-nearly-consent"].dispatch("change");
  assert.equal(els["ps-nearly-start"].disabled, false);
});

test("a round: blind pictures, a key votes, the reveal, next, stop and the tally", async () => {
  const { page, calls, bodyClasses } = open({});
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  page.els["ps-nearly-consent"].checked = true;
  page.els["ps-nearly-consent"].dispatch("change");
  page.els["ps-nearly-start"].click();
  await settle(20);
  const els = page.els;
  // the rounds own the keyboard: a modal dialog, and the viewer's body class (the Cull, the grid's selection keys
  // and the pipeline's shortcuts all stand down for them), so a key typed during a round never edits a photo
  assert.equal(els["ps-nearly-overlay"].open, true);
  assert.equal(els["ps-nearly-overlay"].modal, true);
  assert.ok(bodyClasses.has("ps-viewer-open"));
  assert.deepEqual(calls.find((c) => c[1] === "/api/nearly/round")[2], { path: "/p/s", session: "s1", round: 1 });
  assert.match(els["ps-nearly-a"].src, /\/api\/nearly\/picture\?.*side=a/);
  assert.match(els["ps-nearly-b"].src, /side=b/);
  assert.equal(els["ps-nearly-head"].textContent, "Round 1 of 3 \u00b7 Fine art or exhibition");
  assert.equal(els["ps-nearly-question"].textContent, "Which works better for fine art or exhibition?");
  assert.equal(els["ps-nearly-reveal"].hidden, true);
  els["ps-nearly-why"].value = "the reflection carries it";
  page.key("ArrowRight");
  await settle(10);
  assert.deepEqual(calls.find((c) => c[1] === "/api/nearly/vote")[2],
                   { path: "/p/s", session: "s1", round: 1, vote: "b", why: "the reflection carries it" });
  assert.equal(els["ps-nearly-reveal"].hidden, false);
  assert.match(els["ps-nearly-reveal"].innerHTML, /Your pick was B/);
  assert.ok(!/reject/i.test(els["ps-nearly-reveal"].innerHTML));
  page.key("ArrowLeft");                                                  // (voted: keys do nothing more)
  await settle(5);
  assert.equal(calls.filter((c) => c[1] === "/api/nearly/vote").length, 1);
  els["ps-nearly-next"].click();
  await settle(10);
  assert.deepEqual(calls.filter((c) => c[1] === "/api/nearly/round").pop()[2], { path: "/p/s", session: "s1", round: 2 });
  els["ps-nearly-stop"].click();
  await settle(10);
  assert.match(els["ps-nearly-tally"].textContent, /You kept your pick 1 of 1/);
  assert.match(els["ps-nearly-tally"].textContent, /In this shoot: 4 rounds/);
  assert.equal(els["ps-nearly-pair"].hidden, true);                     // (the tally replaces the last round)
  assert.equal(els["ps-nearly-ask"].hidden, true);
  assert.match(els["ps-nearly-rounds-list"].innerHTML, /DSC_2529/);                       // (the rounds, named once voted)
  assert.match(els["ps-nearly-tally"].textContent, /The critics leaned to the other frame in 1 of 1/);
  assert.match(els["ps-nearly-rounds-list"].innerHTML, /Earlier sessions/);
  page.key("Escape");
  await settle(5);
  assert.equal(els["ps-nearly-overlay"].open, false);
  assert.ok(!bodyClasses.has("ps-viewer-open"));
});

test("a picture shown large, both in turn; Next is off while a round loads", async () => {
  let release;
  const slow = new Promise((resolve) => { release = resolve; });
  const { page, calls } = open({ "/api/nearly/round": async (b) => {
    if (b.round === 2) await slow;
    return { round: b.round, total: 3, use: "Fine art or exhibition", critics_job: null, skipped: null };
  } });
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  page.els["ps-nearly-consent"].checked = true;
  page.els["ps-nearly-consent"].dispatch("change");
  page.els["ps-nearly-start"].click();
  await settle(20);
  const pair = page.els["ps-nearly-pair"];
  page.els["ps-nearly-a"].click();
  assert.equal(pair.dataset.large, "a");
  page.key(" ");
  assert.equal(pair.dataset.large, "b");
  page.key(" ");
  assert.equal(pair.dataset.large || "", "");
  page.key("ArrowLeft");
  await settle(10);
  page.els["ps-nearly-next"].click();
  await settle(2);
  assert.equal(page.els["ps-nearly-next"].disabled, true);
  page.els["ps-nearly-next"].click();                                   // (a second click while loading: nothing)
  release();
  await settle(10);
  assert.equal(calls.filter((c) => c[1] === "/api/nearly/round" && c[2].round === 2).length, 1);
});


// ---- the 2.8.0 review's minors ----

async function playing(routes = {}) {
  const got = open(routes);
  got.page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  got.page.els["ps-nearly-consent"].checked = true;
  got.page.els["ps-nearly-consent"].dispatch("change");
  got.page.els["ps-nearly-start"].click();
  await settle(20);
  return got;
}

test("at the cap, the reveal shows the reviews there are", () => {
  const html = criticsHtml({ ...REVEAL, critics: { ...REVEAL.critics, state: "stopped_at_cap", challenger: null } });
  assert.match(html, /<td>7<\/td>/);                                   // (the pick's scores)
  assert.match(html, /stopped at the cap/);
  assert.match(criticsHtml({ ...REVEAL, critics: { state: "stopped_at_cap", pick: null, challenger: null } }),
               /stopped at the cap: no critics for this round/);
});

test("a brief whose name has a colon; the Use list never blank", async () => {
  const { page, calls } = open({
    "/api/user_settings": (b) => ({ critics_consent: !!b, critics_uses: ["wildlife"],
                                    critics_briefs: [{ name: "Lake Zurich: cover" }] }) });
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  assert.equal(page.els["ps-nearly-use"].value, "fine_art");           // (wildlife isn't offered: the first is)
  page.els["ps-nearly-use"].value = "brief:Lake Zurich: cover";
  page.els["ps-nearly-use"].dispatch("change");
  await settle(10);
  const est = calls.filter((c) => c[1] === "/api/nearly/estimate").pop()[2];
  assert.equal(est.use, "brief");
  assert.equal(est.brief, "Lake Zurich: cover");
});

test("over the cap: choose 10 rounds or raise the cap", async () => {
  const { page } = open({ "/api/nearly/estimate": { ...ESTIMATE, cost: 6 } });
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  page.els["ps-nearly-rounds-all"].checked = true;                    // (every pick: 10 rounds would cost less)
  page.els["ps-nearly-rounds-all"].dispatch("change");
  await settle(10);
  assert.match(page.els["ps-nearly-status"].textContent,
               /over the \$5\.00 cap: choose 10 rounds or raise the cap in Settings \u203a AI \u203a Critics/);
});

test("Escape in the why box leaves the box, not the session", async () => {
  const { page } = await playing();
  const why = page.els["ps-nearly-why"];
  let blurred = false;
  why.blur = () => { blurred = true; };
  page.key("Escape", { target: why });
  await settle(5);
  assert.equal(page.els["ps-nearly-overlay"].open, true);
  assert.ok(blurred);
});

test("a picture gone mid-round says so; voting off, Next on", async () => {
  const { page } = await playing();
  page.els["ps-nearly-a"].dispatch("error");
  await settle(5);
  assert.equal(page.els["ps-nearly-note"].textContent, "This picture is no longer there");
  for (const id of ["ps-nearly-vote-a", "ps-nearly-vote-same", "ps-nearly-vote-b"]) assert.equal(page.els[id].disabled, true);
  assert.equal(page.els["ps-nearly-next"].disabled, false);
  assert.equal(page.els["ps-nearly-next"].hidden, false);
  page.els["ps-nearly-next"].click();
  await settle(10);
  for (const id of ["ps-nearly-vote-a", "ps-nearly-vote-same", "ps-nearly-vote-b"]) assert.equal(page.els[id].disabled, false);
});


test("at the cap with both frames partly reviewed: some critics weren't asked", () => {
  const html = criticsHtml({ ...REVEAL, critics: { ...REVEAL.critics, state: "stopped_at_cap" } });
  assert.match(html, /stopped at the cap: some critics weren't asked/);
  assert.ok(!/wasn't reviewed/.test(html));
});

test("over the cap with 10 rounds chosen: raise the cap", async () => {
  const { page } = open({ "/api/nearly/estimate": { ...ESTIMATE, cost: 6 } });
  page.doc.dispatchEvent(new CustomEvent("ps:nearly", { detail: { path: "/p/s" } }));
  await settle(10);
  page.els["ps-nearly-rounds-10"].checked = true;
  page.els["ps-nearly-rounds-10"].dispatch("change");
  await settle(10);
  const text = page.els["ps-nearly-status"].textContent;
  assert.match(text, /over the \$5\.00 cap: raise the cap in Settings \u203a AI \u203a Critics/);
  assert.ok(!/choose 10 rounds/.test(text));
});
