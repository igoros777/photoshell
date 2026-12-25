import { test } from "node:test";
import assert from "node:assert/strict";
import { cloudEstimate, cloudGroups, initCloudModels } from "../../ui/flask/static/js/modules/cloudai.js";
import { fakePage, settle } from "./fakepage.mjs";

const HAIKU = { id: "cloud:anthropic/claude-haiku-5-5", label: "Claude Haiku 5.5", provider: "anthropic", tier: "fast",
                image_tokens: 2128, price: { in: 0.10, out: 0.50 } };
const MINI = { id: "cloud:openai/gpt-5.4-mini", label: "GPT-5.4 mini", provider: "openai", tier: "fast",
               image_tokens: 1941, price: { in: 0.75, out: 4.50 } };

test("cloudEstimate: one request per photo, image tokens + prompt in, answer out", () => {
  const e = cloudEstimate({ photos: 482, model: HAIKU });
  assert.equal(e.tokensIn, 482 * (2128 + 500));
  assert.equal(e.tokensOut, 482 * 300);
  assert.ok(Math.abs(e.dollars - (e.tokensIn * 0.10 + e.tokensOut * 0.50) / 1e6) < 1e-9);
  assert.equal(e.text, "About 482 photos \u00b7 \u2248 $0.20 with Claude Haiku 5.5 (estimate)");
  assert.equal(cloudEstimate({ photos: 3, model: HAIKU }).text, "About 3 photos \u00b7 under $0.01 with Claude Haiku 5.5 (estimate)");
  assert.equal(cloudEstimate({ photos: 1, model: MINI }).text, "About 1 photo \u00b7 under $0.01 with GPT-5.4 mini (estimate)");
  assert.equal(cloudEstimate({ photos: 4000, model: MINI }).text.startsWith("About 4,000 photos \u00b7 \u2248 $"), true);
});

test("cloudGroups: a group per provider, in the providers' order", () => {
  const groups = cloudGroups([MINI, HAIKU], { anthropic: "Anthropic", openai: "OpenAI", google: "Google" });
  assert.deepEqual(groups.map((g) => g.label), ["Cloud \u2014 Anthropic", "Cloud \u2014 OpenAI"]);
  assert.deepEqual(groups[0].options, [{ value: HAIKU.id, text: "Claude Haiku 5.5 (fast)" }]);
});

function startModels({ selected = 0 } = {}) {
  const page = fakePage();
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ cloud: [HAIKU, MINI], keys: { anthropic: true, openai: true },
                                                                    providers: { anthropic: "Anthropic", openai: "OpenAI" } }) });
  const store = { get: () => ({ scope: "folder" }), subscribe() {} };
  const grid = { selection: { size: () => selected } };
  initCloudModels({ store, grid, doc: page.doc });
  return page;
}

test("the Annotate menus get the cloud models, and a cloud model shows the run's estimate", async () => {
  const page = startModels();
  await settle();
  const select = page.els["desc-model-select"];
  const groups = select.children.filter((c) => c.dataset.cloud);
  assert.deepEqual(groups.map((g) => g.label), ["Cloud \u2014 Anthropic", "Cloud \u2014 OpenAI"]);
  const estimate = page.els["desc-cloud-estimate"];
  assert.equal(estimate.hidden, true);                                    // a local model is chosen
  page.doc.dispatchEvent({ type: "ps:summary", detail: { summary: { total: 482 }, scope: "folder" } });
  select.value = HAIKU.id;
  select.dispatch("change");
  assert.equal(estimate.hidden, false);
  assert.equal(estimate.textContent, "About 482 photos \u00b7 \u2248 $0.20 with Claude Haiku 5.5 (estimate)");
  // a refill of the local models (Ollama's list) keeps the cloud groups: they're added again, once
  page.doc.dispatchEvent({ type: "ps:models-filled", detail: {} });
  assert.equal(select.children.filter((c) => c.dataset.cloud).length, 2);
});

test("with a selection, the estimate counts the selected photos", async () => {
  const page = startModels({ selected: 12 });
  await settle();
  const select = page.els["kw-model-select"];
  select.value = MINI.id;
  select.dispatch("change");
  assert.match(page.els["kw-cloud-estimate"].textContent, /^About 12 photos/);
});
