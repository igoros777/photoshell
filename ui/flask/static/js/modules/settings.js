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
  async function refresh() {
    try {
      const settings = await (await fetch("/api/user_settings")).json();
      if (settings.raw_edits) select.value = settings.raw_edits;
    } catch (e) { /* the select keeps what it shows */ }
  }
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

  function open(callback) {
    onClose = callback || null;
    field.value = store.get().library || "";
    legacy.checkCatalogStatus();
    places.refresh();
    rawEdits.refresh();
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
