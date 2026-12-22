// The pipeline column's Run button: it says what will happen ("Run 2 steps
// on 3 photos") and is disabled, with the reason, when nothing would run.
//
// runLabel() is pure and unit-tested; initPipeline() wires the DOM.

import { formatCount } from "./util.js";

function photos(n) {
  return `${formatCount(n)} photo${n === 1 ? "" : "s"}`;
}

export function runLabel({ steps, selected = 0, folderTotal = 0 }) {
  if (!steps) return "Select a step to run";
  const what = steps === 1 ? "1 step" : `${steps} steps`;
  if (selected) return `Run ${what} on ${photos(selected)}`;
  if (folderTotal) return `Run ${what} on ${photos(folderTotal)}`;
  return `Run ${what}`;
}

export function initPipeline({ legacy, doc = document }) {
  const button = doc.getElementById("btn-run");
  const label = doc.getElementById("btn-run-label");
  const state = { steps: legacy.stepCount(), selected: 0, folderTotal: 0, running: false };

  function render() {
    const text = runLabel(state);
    label.textContent = text;
    button.title = state.steps ? text + " (R)" : "Select a step to run";
    button.disabled = state.running || !state.steps;
  }

  doc.addEventListener("ps:steps", (e) => { state.steps = e.detail.count; render(); });
  doc.addEventListener("ps:folder", (e) => { state.folderTotal = e.detail.total || 0; render(); });
  doc.addEventListener("ps:selection", (e) => { state.selected = e.detail.count || 0; render(); });
  doc.addEventListener("ps:job-started", () => { state.running = true; render(); });
  // app.js re-enables Run right after announcing the end: render after it
  doc.addEventListener("ps:job-finished", () => { state.running = false; setTimeout(render, 0); });
  render();
  return { render, state };
}
