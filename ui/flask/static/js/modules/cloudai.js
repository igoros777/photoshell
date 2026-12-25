// Cloud models in the Annotate steps' Model menus, and what a run would cost.
//
// The menus list the local (Ollama) models app.js fills in, then a group per
// provider with a key (Settings › AI): Claude, GPT, Gemini models
// (cloud:<provider>/<model>). A step set to a cloud model shows, under its
// menu, an estimate for the run: one request per photo, whichever Annotate
// steps use that model (they share it), from the photos the run covers (the
// selection, else what the grid covers) and the model's image tokens and
// today's prices (/api/ai/models).
//
// cloudEstimate() and cloudGroups() are pure and unit-tested; initCloudModels()
// wires the page.

import { formatCount } from "./util.js";

export const STEPS = ["desc", "kw", "hl"];
const PROMPT_TOKENS = 500;          // the request's text: the photo's details and the tasks
const ANSWER_TOKENS = 300;          // caption, keywords and headline

export function cloudEstimate({ photos, model }) {
  const tokensIn = photos * ((model.image_tokens || 0) + PROMPT_TOKENS);
  const tokensOut = photos * ANSWER_TOKENS;
  const dollars = (tokensIn * model.price.in + tokensOut * model.price.out) / 1e6;
  const cost = dollars < 0.01 ? "under $0.01" : `\u2248 $${dollars.toFixed(2)}`;
  const text = `About ${formatCount(photos)} photo${photos === 1 ? "" : "s"} \u00b7 ${cost} with ${model.label} (estimate)`;
  return { tokensIn, tokensOut, dollars, text };
}

// [{label, options: [{value, text}]}]: a group per provider, in the providers' order
export function cloudGroups(models, providers = {}) {
  const order = Object.keys(providers).length ? Object.keys(providers) : ["anthropic", "openai", "google"];
  const groups = [];
  for (const provider of order) {
    const mine = models.filter((m) => m.provider === provider);
    if (!mine.length) continue;
    groups.push({ label: `Cloud \u2014 ${providers[provider] || provider}`,
                  options: mine.map((m) => ({ value: m.id, text: `${m.label} (${m.tier})` })) });
  }
  return groups;
}

export function initCloudModels({ store, grid, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const steps = STEPS.map((prefix) => ({ select: $(prefix + "-model-select"), estimate: $(prefix + "-cloud-estimate") }))
    .filter((s) => s.select);
  let models = [];
  let providers = {};
  let summary = null;

  function fill() {
    const groups = cloudGroups(models, providers);
    for (const { select } of steps) {
      const chosen = select.value;
      for (const child of [...(select.children || [])]) {
        if (child.dataset && child.dataset.cloud) select.removeChild(child);
      }
      for (const group of groups) {
        const el = doc.createElement("optgroup");
        el.label = group.label;
        el.dataset.cloud = "1";
        for (const o of group.options) {
          const option = doc.createElement("option");
          option.value = o.value;
          option.textContent = o.text;
          el.appendChild(option);
        }
        select.appendChild(el);
      }
      if (chosen) select.value = chosen;
    }
    render();
  }

  function photos() {
    const selected = grid && grid.selection ? grid.selection.size() : 0;
    return selected || (summary && summary.total) || 0;
  }

  function render() {
    for (const { select, estimate } of steps) {
      if (!estimate) continue;
      const model = models.find((m) => m.id === select.value);
      estimate.hidden = !model;
      if (!model) continue;
      const n = photos();
      estimate.textContent = n ? cloudEstimate({ photos: n, model }).text
        : `${model.label}: one request per photo (open a folder for an estimate)`;
    }
  }

  async function load() {
    try {
      const data = await (await fetch("/api/ai/models")).json();
      models = data.cloud || [];
      providers = data.providers || {};
    } catch (e) {
      models = [];
    }
    fill();
  }

  for (const { select } of steps) select.addEventListener("change", render);
  doc.addEventListener("ps:ai-keys", load);                  // a key saved or removed in Settings › AI
  doc.addEventListener("ps:models-filled", fill);            // app.js refilled the local models
  doc.addEventListener("ps:summary", (e) => {
    if (!e.detail || e.detail.scope !== store.get().scope) return;
    summary = e.detail.summary || null;
    render();
  });
  doc.addEventListener("ps:selection", render);
  doc.addEventListener("ps:folder", () => { summary = null; render(); });
  load();
  return { load, render, models: () => models };
}
