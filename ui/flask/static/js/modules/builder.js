// The pipeline builder: the steps that will run, as an explicit ordered list.
// "+ Add step" puts a step at its canonical place (PS_CONFIG.stepOrder);
// dragging a row, its ↑/↓ buttons or Alt+↑/↓ reorder it, × removes it, and
// clicking its name opens its settings. app.js keeps the hidden checklist as
// the form state and the order (and its warnings); this list draws them.
//
// insertCanonical(), moveStep() and restoreOrder() are pure and unit-tested.

import { escapeHtml } from "./util.js";

// ``order`` with ``key`` put before the first step that comes after it in
// ``canonical`` (unchanged if it's there already). A new list.
export function insertCanonical(order, key, canonical) {
  if (order.includes(key)) return order.slice();
  const rank = (k) => {
    const i = canonical.indexOf(k);
    return i < 0 ? Infinity : i;
  };
  const r = rank(key);
  const at = order.findIndex((k) => rank(k) > r);
  const out = order.slice();
  if (at < 0) out.push(key);
  else out.splice(at, 0, key);
  return out;
}

// ``order`` with the step at ``from`` moved to ``to`` (clamped). A new list.
export function moveStep(order, from, to) {
  if (from < 0 || from >= order.length) return order.slice();
  const out = order.slice();
  const [key] = out.splice(from, 1);
  out.splice(Math.max(0, Math.min(to, out.length)), 0, key);
  return out;
}

// The steps a preset enables, in its saved order (``step_order``); an
// enabled step the order doesn't name goes in at its canonical place, and an
// older preset without an order gets the canonical one.
export function restoreOrder(config, canonical) {
  const enabled = canonical.filter((k) => config[k]);
  let order = [];
  for (const key of config.step_order || []) {
    if (enabled.includes(key) && !order.includes(key)) order.push(key);
  }
  for (const key of enabled) {
    if (!order.includes(key)) order = insertCanonical(order, key, canonical);
  }
  return order;
}

export function initBuilder({ legacy, doc = document, config = window.PS_CONFIG || {} }) {
  const list = doc.getElementById("ps-builder");
  const empty = doc.getElementById("ps-builder-empty");
  const addButton = doc.getElementById("ps-add-step-button");
  const menu = doc.getElementById("ps-add-step");
  const canonical = config.stepOrder || [];
  let activeStep = "";            // the data-step whose settings are open
  let dragged = null;             // key of the row being dragged

  const steps = () => legacy.steps();
  const ordered = (all) => all.filter((s) => s.checked && s.position >= 0).sort((a, b) => a.position - b.position);
  const order = () => ordered(steps()).map((s) => s.key);

  function setOrder(keys, focusKey) {
    legacy.setStepOrder(keys);
    if (focusKey) {
      const row = list.querySelector(`[data-key="${focusKey}"] .ps-bstep-label`);
      if (row) row.focus();
    }
  }

  function move(key, delta) {
    const keys = order();
    const from = keys.indexOf(key);
    if (from < 0) return;
    setOrder(moveStep(keys, from, from + delta), key);
  }

  function add(key) {
    if (!legacy.setStepEnabled(key, true)) return;
    setOrder(insertCanonical(order().filter((k) => k !== key), key, canonical));
  }

  function remove(key) {
    legacy.setStepEnabled(key, false);
  }

  function button(cls, label, icon, onClick) {
    const b = doc.createElement("button");
    b.type = "button";
    b.className = cls;
    b.setAttribute("aria-label", label);
    b.title = label;
    b.innerHTML = `<i class="bi ${icon}" aria-hidden="true"></i>`;
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      onClick();
    });
    return b;
  }

  function render() {
    const rows = ordered(steps());
    list.textContent = "";
    empty.hidden = rows.length > 0;
    rows.forEach((step, i) => {
      const li = doc.createElement("li");
      li.className = "ps-bstep" + (step.warn ? " ps-bstep-warn" : "") + (step.dataStep === activeStep ? " ps-bstep-active" : "");
      li.dataset.key = step.key;
      li.draggable = true;
      li.innerHTML = `
        <span class="ps-bstep-handle" aria-hidden="true" title="Drag to reorder"><i class="bi bi-grip-vertical"></i></span>
        <span class="ps-bstep-num" aria-hidden="true">${i + 1}</span>`;
      const label = doc.createElement("button");
      label.type = "button";
      label.className = "ps-bstep-label";
      label.innerHTML = `${step.icon ? `<i class="${escapeHtml(step.icon)}" aria-hidden="true"></i> ` : ""}${escapeHtml(step.label)}`;
      label.setAttribute("aria-label", `Step ${i + 1}: ${step.label}. Open its settings (Alt+Up or Alt+Down moves it)`);
      if (step.warn) label.title = "This order has a warning (see below)";
      label.addEventListener("click", () => legacy.showStep(step.dataStep));
      label.addEventListener("keydown", (e) => {
        if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
          e.preventDefault();
          move(step.key, e.key === "ArrowUp" ? -1 : 1);
        }
      });
      li.appendChild(label);
      const tools = doc.createElement("span");
      tools.className = "ps-bstep-tools";
      if (step.doc) tools.appendChild(button("ps-bstep-btn", `Documentation for ${step.label}`, "bi-book", () => legacy.openDocs(step.doc)));
      const up = button("ps-bstep-btn", `Move ${step.label} up`, "bi-arrow-up", () => move(step.key, -1));
      up.disabled = i === 0;
      const down = button("ps-bstep-btn", `Move ${step.label} down`, "bi-arrow-down", () => move(step.key, 1));
      down.disabled = i === rows.length - 1;
      tools.append(up, down, button("ps-bstep-btn ps-bstep-remove", `Remove ${step.label}`, "bi-x-lg", () => remove(step.key)));
      li.appendChild(tools);
      wireDrag(li, step.key);
      list.appendChild(li);
    });
    if (!menu.hidden) renderMenu();
  }

  // ---- drag and drop (native) ----

  function dropIndex(e, li) {
    const keys = order();
    const box = li.getBoundingClientRect();
    const below = e.clientY > box.top + box.height / 2;
    return keys.indexOf(li.dataset.key) + (below ? 1 : 0);
  }

  function clearMarks() {
    list.querySelectorAll(".ps-drop-before, .ps-drop-after").forEach((n) => n.classList.remove("ps-drop-before", "ps-drop-after"));
  }

  function wireDrag(li, key) {
    li.addEventListener("dragstart", (e) => {
      dragged = key;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", key);
      li.classList.add("ps-bstep-dragging");
    });
    li.addEventListener("dragend", () => {
      dragged = null;
      li.classList.remove("ps-bstep-dragging");
      clearMarks();
    });
    li.addEventListener("dragover", (e) => {
      if (!dragged) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      clearMarks();
      const box = li.getBoundingClientRect();
      li.classList.add(e.clientY > box.top + box.height / 2 ? "ps-drop-after" : "ps-drop-before");
    });
    li.addEventListener("drop", (e) => {
      if (!dragged) return;
      e.preventDefault();
      const keys = order();
      const from = keys.indexOf(dragged);
      let to = dropIndex(e, li);
      if (from < to) to -= 1;                 // the row leaves its old place first
      const key = dragged;
      dragged = null;
      clearMarks();
      if (from >= 0 && to !== from) setOrder(moveStep(keys, from, to), key);
    });
  }

  // ---- "+ Add step" ----

  function renderMenu() {
    const all = steps();
    const groups = [];
    for (const step of all) {
      let group = groups.find((g) => g.name === step.group);
      if (!group) groups.push((group = { name: step.group, steps: [] }));
      group.steps.push(step);
    }
    menu.innerHTML = groups.map((g) => `
      <div class="ps-add-group" role="group" aria-label="${escapeHtml(g.name)}">
        <div class="ps-add-group-name">${escapeHtml(g.name)}</div>
        ${g.steps.map((s) => `
          <button type="button" class="ps-add-item" data-key="${escapeHtml(s.key)}" aria-pressed="${s.checked ? "true" : "false"}"
                  ${s.disabled && !s.checked ? 'aria-disabled="true"' : ""}>
            <i class="bi ${s.checked ? "bi-check-square-fill" : "bi-square"} ps-add-tick" aria-hidden="true"></i>
            <span class="ps-add-text">
              <span class="ps-add-name">${escapeHtml(s.label)}</span>
              <span class="ps-add-desc">${escapeHtml(s.disabled && !s.checked ? s.reason : s.description)}</span>
            </span>
          </button>`).join("")}
      </div>`).join("") +
      '<div class="ps-add-footer"><button type="button" class="btn btn-secondary-ps btn-sm" data-close>Done</button></div>';
  }

  function openMenu(open) {
    menu.hidden = !open;
    addButton.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) {
      renderMenu();
      const first = menu.querySelector(".ps-add-item:not([aria-disabled])");
      if (first) first.focus();
    }
  }

  addButton.addEventListener("click", (e) => {
    e.stopPropagation();
    openMenu(menu.hidden);
  });
  menu.addEventListener("click", (e) => {
    e.stopPropagation();
    if (e.target.closest("[data-close]")) {
      openMenu(false);
      addButton.focus();
      return;
    }
    const item = e.target.closest(".ps-add-item");
    if (!item || item.getAttribute("aria-disabled") === "true") return;
    const key = item.dataset.key;
    if (item.getAttribute("aria-pressed") === "true") remove(key);
    else add(key);
    renderMenu();
    const again = menu.querySelector(`.ps-add-item[data-key="${key}"]`);
    if (again) again.focus();
  });
  menu.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();            // Esc here must not cancel a running pipeline
      openMenu(false);
      addButton.focus();
    }
  });
  doc.addEventListener("click", (e) => {
    if (!menu.hidden && !menu.contains(e.target) && e.target !== addButton) openMenu(false);
  });

  doc.addEventListener("ps:steps", render);
  doc.addEventListener("ps:step", (e) => {
    activeStep = e.detail.key || "";
    list.querySelectorAll(".ps-bstep").forEach((li) => {
      const step = steps().find((s) => s.key === li.dataset.key);
      li.classList.toggle("ps-bstep-active", !!step && step.dataStep === activeStep);
    });
  });
  render();

  return { render, add, remove, move, openMenu };
}
