// Settings: the library folder (the one folder that holds every shoot) and
// its catalog (build, update, prune, remove: app.js's catalog code, which
// works on the #search-dir field). The folder browser it opens is a
// Bootstrap modal, so this dialog is shown non-modally over a backdrop of
// its own (a top-layer modal dialog would cover the folder browser).

import { formatCount } from "./util.js";

// The offline places' state in a sentence
export function placesStatusText(info) {
  if (!info) return "";
  if (info.installed) return `${formatCount(info.count || 0)} places, downloaded ${info.date || "earlier"}.`;
  return info.key ? "Not downloaded: place names come from Geocod.io (the US and Canada only)."
    : "Not downloaded, and there's no GEOCODIO_API_KEY: the geo steps are off until you download them.";
}

// Settings › Places: download, update or remove the offline places; choose the source
function initPlaces({ doc, legacy }) {
  const $ = (id) => doc.getElementById(id);
  const status = $("ps-places-status");
  const download = $("ps-places-download");
  const downloadLabel = $("ps-places-download-label");
  const remove = $("ps-places-remove");
  const mode = $("ps-places-mode");
  const source = $("ps-places-source");
  if (!status) return { refresh() {} };
  let busy = false;

  const changed = () => doc.dispatchEvent(new CustomEvent("ps:places"));

  async function refresh() {
    let info = null;
    try {
      info = await (await fetch("/api/places")).json();
    } catch (e) {
      return;
    }
    if (!busy) status.textContent = placesStatusText(info);
    downloadLabel.textContent = info.installed ? "Update offline places" : "Download offline places";
    remove.hidden = !info.installed;
    mode.value = info.mode || "auto";
    source.textContent = info.places_source ? `In use now: ${info.places_source}.` : "No place names available now.";
  }

  download.addEventListener("click", async () => {
    if (busy) return;
    busy = true;
    download.disabled = true;
    status.textContent = "Downloading from geonames.org\u2026";
    try {
      const res = await fetch("/api/places/download", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't start the download");
      for (;;) {
        const job = await (await fetch("/api/status/" + encodeURIComponent(data.job_id))).json();
        const p = job.progress;
        if (p) status.textContent = `Downloading ${p.file} (${p.i} of ${p.n})\u2026`;
        if (job.status !== "running") {
          if (job.status !== "done") throw new Error("The download failed (see the Log); the places you had are kept");
          break;
        }
        await new Promise((r) => setTimeout(r, 500));
      }
      busy = false;
      await refresh();
      legacy.showToast("Offline places ready", "success");
      changed();
    } catch (e) {
      busy = false;
      await refresh();
      status.textContent = e.message;
    } finally {
      busy = false;
      download.disabled = false;
    }
  });

  remove.addEventListener("click", async () => {
    if (!doc.defaultView.confirm("Remove the offline places? The geo steps then use Geocod.io only.")) return;
    const res = await fetch("/api/places", { method: "DELETE" });
    if (!res.ok) legacy.showToast((await res.json()).error || "Couldn't remove them", "danger");
    await refresh();
    changed();
  });

  mode.addEventListener("change", async () => {
    const res = await fetch("/api/user_settings", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ places: mode.value }),
    });
    if (!res.ok) legacy.showToast("Couldn't save the setting", "danger");
    await refresh();
    changed();
  });

  return { refresh };
}

// Settings › RAW edits: sidecars for ingested shoots, or inside the RAW file
function initRawEdits({ doc, legacy }) {
  const select = doc.getElementById("ps-raw-edits-mode");
  if (!select) return { refresh() {} };
  const protect = doc.getElementById("ps-raw-protect");
  const shoots = doc.getElementById("ps-raw-shoots");

  // the shoots that allow sidecars or edits inside DNGs, each switch can be turned off here
  function renderShoots(list) {
    shoots.textContent = "";
    if (!list.length) return;
    const head = doc.createElement("p");
    head.className = "ps-dialog-help";
    head.textContent = "Shoots where Protect RAW originals allows more:";
    shoots.appendChild(head);
    for (const item of list) {
      const row = doc.createElement("div");
      row.className = "ps-raw-shoot";
      const name = doc.createElement("span");
      name.className = "ps-raw-shoot-name";
      name.textContent = item.shoot;
      name.title = item.shoot;
      row.appendChild(name);
      for (const [key, label] of [["sidecars", "Sidecars for older RAWs"], ["dng_inside", "Edits inside DNGs"]]) {
        const box = doc.createElement("label");
        box.className = "ps-raw-shoot-switch";
        const input = doc.createElement("input");
        input.type = "checkbox";
        input.checked = !!item[key];
        input.addEventListener("change", async () => {
          await fetch("/api/raw/shoots", { method: "POST", headers: { "Content-Type": "application/json" },
                                           body: JSON.stringify({ path: item.shoot, [key]: input.checked }) });
          refresh();
        });
        box.append(input, " " + label);
        row.appendChild(box);
      }
      shoots.appendChild(row);
    }
  }

  async function refresh() {
    try {
      const settings = await (await fetch("/api/user_settings")).json();
      if (settings.raw_edits) select.value = settings.raw_edits;
      if (protect) {
        protect.checked = settings.raw_protect === true;
        select.disabled = protect.checked;          // (protected files are never written inside)
      }
      if (shoots) renderShoots((await (await fetch("/api/raw/shoots")).json()).shoots || []);
    } catch (e) { /* the controls keep what they show */ }
  }
  if (protect) {
    protect.addEventListener("change", async () => {
      const res = await fetch("/api/user_settings", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ raw_protect: protect.checked, raw_protect_notice: false }),
      });
      if (!res.ok) legacy.showToast("Couldn't save the setting", "danger");
      else legacy.showToast(protect.checked ? "Protect RAW originals is on: camera files are never changed"
                                            : "Protect RAW originals is off", "success");
      refresh();
    });
  }
  doc.addEventListener("ps:raw-settings", refresh);
  select.addEventListener("change", async () => {
    const res = await fetch("/api/user_settings", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ raw_edits: select.value }),
    });
    if (!res.ok) legacy.showToast("Couldn't save the setting", "danger");
    else legacy.showToast(select.value === "inside" ? "RAW edits go inside the file (existing sidecars are still used)"
                                                     : "RAW edits of ingested shoots go to XMP sidecars", "success");
    refresh();
  });
  return { refresh };
}

// What a provider's key row says (status from /api/ai/keys; never the key itself)
export function keyStatusText(status) {
  if (!status || !status.set) return "No key";
  if (status.source === "env") return `From the environment ${status.hint} (a saved key would be used instead)`;
  return `Saved ${status.hint}`;
}

// Settings › AI: a key per provider (Save, Test, Remove), and the models AI search and Rank with AI use.
// A change of keys is announced as ps:ai-keys (the model menus list the cloud models of the providers with a key).
function initAi({ doc, legacy }) {
  const $ = (id) => doc.getElementById(id);
  const rows = [...doc.querySelectorAll(".ps-ai-key")];
  const searchModel = $("ps-ai-search-model");
  const rankModel = $("ps-ai-rank-model");
  const changed = () => doc.dispatchEvent(new CustomEvent("ps:ai-keys"));

  function fillSelect(select, models, value, firstLabel) {
    select.textContent = "";
    const first = doc.createElement("option");
    first.value = "";
    first.textContent = firstLabel;
    select.appendChild(first);
    for (const m of models) {
      const option = doc.createElement("option");
      option.value = m.id;
      option.textContent = `${m.label} (${m.tier})`;
      select.appendChild(option);
    }
    select.value = models.some((m) => m.id === value) ? value : "";
  }

  async function refresh() {
    let keys = {};
    let models = { cloud: [] };
    let settings = {};
    try {
      [keys, models, settings] = await Promise.all(["/api/ai/keys", "/api/ai/models", "/api/user_settings"]
        .map(async (url) => (await fetch(url)).json()));
    } catch (e) {
      return;
    }
    for (const row of rows) {
      $("ps-ai-key-status-" + row.dataset.provider).textContent = keyStatusText(keys[row.dataset.provider]);
      row.querySelector('[data-ai-action="remove"]').disabled = !(keys[row.dataset.provider] || {}).source
        || keys[row.dataset.provider].source !== "stored";
    }
    fillSelect(searchModel, models.cloud || [], settings.ai_search_model || "", "The local model (Ollama)");
    fillSelect(rankModel, models.cloud || [], settings.ai_rank_model || "", "The best model of a provider with a key");
  }

  async function saveSetting(patch) {
    const res = await fetch("/api/user_settings", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch),
    });
    if (!res.ok) legacy.showToast((await res.json()).error || "Couldn't save the setting", "danger");
  }
  searchModel.addEventListener("change", () => saveSetting({ ai_search_model: searchModel.value }));
  rankModel.addEventListener("change", () => saveSetting({ ai_rank_model: rankModel.value }));

  for (const row of rows) {
    const provider = row.dataset.provider;
    const input = $("ps-ai-key-" + provider);
    const status = $("ps-ai-key-status-" + provider);
    row.addEventListener("click", async (e) => {
      const button = e.target.closest("button[data-ai-action]");
      if (!button) return;
      const action = button.dataset.aiAction;
      button.disabled = true;
      try {
        if (action === "save") {
          const res = await fetch("/api/ai/keys/" + provider, {
            method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key: input.value }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.error || "Couldn't save the key");
          input.value = "";
          changed();
        } else if (action === "remove") {
          if (!doc.defaultView.confirm("Remove the saved key?")) return;
          await fetch("/api/ai/keys/" + provider, { method: "DELETE" });
          changed();
        } else if (action === "test") {
          status.textContent = "Testing\u2026";
          const data = await (await fetch("/api/ai/keys/" + provider + "/test", { method: "POST" })).json();
          await refresh();
          status.textContent = data.ok ? `Works: ${formatCount(data.models)} models` : `Doesn't work: ${data.error}`;
          return;
        }
        await refresh();
      } catch (err) {
        legacy.showToast(err.message, "danger");
      } finally {
        button.disabled = false;
      }
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        row.querySelector('[data-ai-action="save"]').click();
      }
    });
  }
  return { refresh };
}

export function initSettings({ store, legacy, doc = document }) {
  const $ = (id) => doc.getElementById(id);
  const dialog = $("ps-settings");
  const field = $("search-dir");
  const openButton = $("ps-settings-button");
  const backdrop = doc.createElement("div");
  backdrop.className = "ps-dialog-backdrop";
  backdrop.hidden = true;
  doc.body.appendChild(backdrop);
  let onClose = null;
  const places = initPlaces({ doc, legacy });
  const rawEdits = initRawEdits({ doc, legacy });
  const ai = initAi({ doc, legacy });

  function open(callback) {
    onClose = callback || null;
    field.value = store.get().library || "";
    legacy.checkCatalogStatus();
    places.refresh();
    rawEdits.refresh();
    ai.refresh();
    backdrop.hidden = false;
    dialog.show();
    field.focus();
  }

  function close() {
    if (!dialog.open) return;
    const value = field.value.trim();
    if (!field.classList.contains("is-invalid")) store.set({ library: value });
    dialog.close();
    backdrop.hidden = true;
    openButton.focus();
    const cb = onClose;
    onClose = null;
    if (cb) cb();
  }

  openButton.addEventListener("click", () => open());
  $("ps-settings-close").addEventListener("click", close);
  $("ps-settings-done").addEventListener("click", close);
  backdrop.addEventListener("click", close);
  dialog.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !doc.querySelector(".modal.show")) {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  });

  return { open, close };
}
