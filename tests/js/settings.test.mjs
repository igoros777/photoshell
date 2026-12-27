import { test } from "node:test";
import assert from "node:assert/strict";
import { placesStatusText } from "../../ui/flask/static/js/modules/settings.js";

test("placesStatusText: what's installed, and where place names come from without it", () => {
  assert.equal(placesStatusText({ installed: true, count: 141234, date: "2026-12-23" }),
               "141,234 places, downloaded 2026-12-23.");
  assert.equal(placesStatusText({ installed: false, key: true }),
               "Not downloaded: place names come from Geocod.io (the US and Canada only).");
  assert.equal(placesStatusText({ installed: false, key: false }),
               "Not downloaded, and there's no GEOCODIO_API_KEY: the geo steps are off until you download them.");
  assert.equal(placesStatusText(null), "");
});

import { keyStatusText } from "../../ui/flask/static/js/modules/settings.js";

test("keyStatusText: what a provider's key row says", () => {
  assert.equal(keyStatusText({ set: true, source: "stored", hint: "\u2022\u2022\u2022\u2022WXYZ" }), "Saved \u2022\u2022\u2022\u2022WXYZ");
  assert.equal(keyStatusText({ set: true, source: "env", hint: "\u2022\u2022\u2022\u20221234" }),
               "From the environment \u2022\u2022\u2022\u20221234 (a saved key would be used instead)");
  assert.equal(keyStatusText({ set: false, source: null, hint: null }), "No key");
  assert.equal(keyStatusText(null), "No key");
});

import { initCriticsSettings, openBriefForm } from "../../ui/flask/static/js/modules/settings.js";
import { fakePage, settle } from "./fakepage.mjs";

const SETUP = { uses: [{ id: "fine_art", name: "Fine art or exhibition", examine: "Visual hierarchy", decision: "Identify", enabled: true },
                       { id: "stock", name: "Commercial stock", examine: "Readable", decision: "Name", enabled: true },
                       { id: "portfolio", name: "Portfolio", examine: "x", decision: "y", enabled: false }],
                aspects: ["free", "3:2", "2:3"],
                defaults: { anthropic: { id: "cloud:anthropic/claude-opus-5-6", label: "Claude Opus 5.6" },
                            openai: { id: "cloud:openai/gpt-5.5", label: "GPT-5.5" },
                            google: { id: "cloud:google/gemini-3.1-pro-preview", label: "Gemini 3.1 Pro" } },
                models: [{ id: "cloud:google/gemini-3.8-flash", label: "Gemini 3.8 Flash", provider: "google", tier: "fast" },
                         { id: "cloud:openai/gpt-5.4-mini", label: "GPT-5.4 mini", provider: "openai", tier: "fast" }] };
const CRITICS = { critics_models: { anthropic: "", openai: "cloud:openai/gpt-5.4-mini", google: "" }, critics_threshold: 3,
                  critics_cap: 5, critics_consent: true, critics_uses: ["fine_art", "stock"],
                  critics_briefs: [{ name: "Cover", audience: "", placement: "", aspect: "2:3", must: "" }],
                  critics_rubric: { fine_art: { examine: "Mine" }, stock: { decision: "x" } } };

function criticsPage() {
  const page = fakePage();
  const posts = [];
  globalThis.fetch = async (url, opts = {}) => {
    if (opts.method === "POST") {
      const body = JSON.parse(opts.body);
      posts.push([url, body]);
      return { ok: true, json: async () => ({ ...CRITICS, ...body }) };
    }
    return { ok: true, json: async () => (url === "/api/ai/critics/uses" ? SETUP : CRITICS) };
  };
  const events = [];
  page.doc.addEventListener("ps:critics-settings", () => events.push("changed"));
  const critics = initCriticsSettings({ doc: page.doc, legacy: { showToast() {} } });
  return { page, posts, events, critics };
}

test("Settings › AI › Critics: a model saved changes only that provider's", async () => {
  const { page, posts, critics } = criticsPage();
  await critics.refresh();
  const google = page.els["ps-critics-model-google"];
  assert.equal(google.children[0].textContent, "Default (Gemini 3.1 Pro)");
  google.value = "cloud:google/gemini-3.8-flash";
  google.dispatch("change");
  await settle();
  assert.deepEqual(posts, [["/api/user_settings", { critics_models: { anthropic: "", openai: "cloud:openai/gpt-5.4-mini",
                                                                       google: "cloud:google/gemini-3.8-flash" } }]]);
});

test("Settings › AI › Critics: Reset to the default removes that use's own text", async () => {
  const { page, posts, critics } = criticsPage();
  await critics.refresh();
  const box = page.els["ps-critics-rubric"];
  assert.match(box.innerHTML, /placeholder="Visual hierarchy"/);
  box.dispatch("click", { target: { closest: (sel) => (sel === "[data-rubric-reset]" ? { dataset: { rubricReset: "fine_art" } } : null) } });
  await settle();
  assert.deepEqual(posts, [["/api/user_settings", { critics_rubric: { stock: { decision: "x" } } }]]);
});

test("a brief added is saved and the critics' dialog hears of it", async () => {
  const { page, posts, events } = criticsPage();
  const form = page.doc.getElementById("ps-critics-brief-dialog");
  form.showModal = () => { form.open = true; };
  form.close = () => { form.open = false; };
  const done = openBriefForm(page.doc);
  await settle();
  page.els["ps-critics-brief-name"].value = "Lake Zurich guide";
  page.els["ps-critics-brief-aspect"].value = "4:5";
  page.els["ps-critics-brief-save"].click();
  const saved = await done;
  assert.equal(saved.name, "Lake Zurich guide");
  assert.deepEqual(posts[0][1].critics_briefs.map((b) => [b.name, b.aspect]), [["Cover", "2:3"], ["Lake Zurich guide", "4:5"]]);
  assert.deepEqual(events, ["changed"]);
  assert.equal(page.els["ps-critics-brief-dialog"].open, false);
});

test("Settings › AI › Critics: the challenger chooser is saved", async () => {
  const { page, posts, critics } = criticsPage();
  await critics.refresh();
  const chooser = page.els["ps-critics-chooser"];
  assert.match(chooser.children[0].textContent, /^Default/);
  chooser.value = "cloud:google/gemini-3.8-flash";
  chooser.dispatch("change");
  await settle();
  assert.deepEqual(posts, [["/api/user_settings", { critics_chooser: "cloud:google/gemini-3.8-flash" }]]);
});

test("Settings › AI › Critics: the portfolio review's cap", async () => {
  const { page, posts, critics } = criticsPage();
  await critics.refresh();
  const cap = page.els["ps-portfolio-cap"];
  assert.equal(cap.value, "15.00");
  cap.value = "20";
  cap.dispatch("change");
  await settle();
  assert.deepEqual(posts, [["/api/user_settings", { portfolio_cap: 20 }]]);
});
