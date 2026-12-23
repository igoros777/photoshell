// The inspector on the right: the clicked step's settings (app.js moves the
// step's form in) or the clicked photo: a preview, a one-line summary of the
// camera and exposure, headline, caption, keywords and GPS.
//
// curatedLine() and gpsText() are pure and unit-tested.

import { escapeHtml } from "./util.js";

function trimNumber(value) {
  const n = Number(value);
  return Number.isFinite(n) ? String(Math.round(n * 100) / 100) : String(value);
}

// "X-T3 · XF16-55 @ 23mm · f/8 · 1/250 · ISO 160 · 2021-07-04 06:08 · Lewes, DE"
// A rating as stars: 0-5 (rounded; anything above 5 is shown as 5).
export function starText(rating) {
  const n = Math.max(0, Math.min(5, Math.round(Number(rating) || 0)));
  return { n, filled: "\u2605".repeat(n), empty: "\u2606".repeat(5 - n) };
}

export function curatedLine(m) {
  const parts = [];
  if (m.Model) parts.push(String(m.Model).trim());
  const focal = m.FocalLength ? trimNumber(String(m.FocalLength).replace(/\s*mm$/, "")) + "mm" : "";
  if (m.LensModel) parts.push(String(m.LensModel).trim() + (focal ? " @ " + focal : ""));
  else if (focal) parts.push(focal);
  if (m.FNumber) parts.push("f/" + trimNumber(m.FNumber));
  if (m.ExposureTime) {
    const t = String(m.ExposureTime);
    parts.push(t.includes("/") ? t : t + "s");
  }
  if (m.ISO) parts.push("ISO " + m.ISO);
  const date = /^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2})/.exec(String(m.DateTimeOriginal || ""));
  if (date && date[1] !== "0000") parts.push(`${date[1]}-${date[2]}-${date[3]} ${date[4]}:${date[5]}`);
  const place = [m.City, m["Province-State"]].filter(Boolean).join(", ");
  if (place) parts.push(place);
  else if (m["Country-PrimaryLocationName"]) parts.push(m["Country-PrimaryLocationName"]);
  return parts.join(" \u00b7 ");
}

export function gpsText(lat, lon) {
  if (typeof lat !== "number" || typeof lon !== "number") return "";
  return `${Math.abs(lat).toFixed(5)}\u00b0 ${lat < 0 ? "S" : "N"}, ${Math.abs(lon).toFixed(5)}\u00b0 ${lon < 0 ? "W" : "E"}`;
}

function keywordList(value) {
  if (Array.isArray(value)) return value.map(String);
  if (value === undefined || value === null || value === "") return [];
  return String(value).split(",").map((k) => k.trim()).filter(Boolean);
}

export function initInspector({ store, legacy, viewer = null, doc = document }) {
  const app = doc.getElementById("ps-app");
  const toggle = doc.getElementById("ps-inspector-toggle");
  const scroller = doc.querySelector(".ps-canvas");
  const photoPanel = doc.getElementById("ps-inspector-photo");
  const hint = doc.getElementById("ps-inspector-hint");
  let current = null;            // the photo shown
  let request = 0;

  function render() {
    const open = store.get().inspectorOpen;
    const keep = scroller.scrollTop;           // collapsing must not move the photos
    app.classList.toggle("ps-inspector-collapsed", !open);
    scroller.scrollTop = keep;
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    const action = open ? "Hide inspector" : "Show inspector";
    toggle.setAttribute("aria-label", action);
    toggle.title = action;
  }
  store.subscribe(["inspectorOpen"], render);
  render();
  toggle.addEventListener("click", () => store.set({ inspectorOpen: !store.get().inspectorOpen }));

  function setHint() {
    hint.hidden = !!current || !!legacy.activeStep();
  }

  function clearPhoto() {
    current = null;
    photoPanel.hidden = true;
    photoPanel.textContent = "";
    setHint();
  }

  async function showPhoto(item) {
    legacy.closeInspector();
    current = item;
    const mine = ++request;
    photoPanel.hidden = false;
    setHint();
    store.set({ inspectorOpen: true });
    const thumb = "/api/thumbnail?path=" + encodeURIComponent(item.path) + "&size=400";
    photoPanel.innerHTML = `
      <img class="ps-inspector-thumb" src="${thumb}" alt="${escapeHtml(item.name)}">
      <div class="ps-inspector-name" title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</div>
      <div class="ps-inspector-line" aria-live="polite">Reading metadata\u2026</div>
      <div class="ps-inspector-fields"></div>
      <button type="button" class="btn btn-secondary-ps ps-inspector-open"><i class="bi bi-arrows-fullscreen" aria-hidden="true"></i> Open</button>`;
    photoPanel.querySelector(".ps-inspector-open").addEventListener("click", () => {
      if (!(viewer && viewer.openPath(item.path))) legacy.openPhotoPreview(item.list || [item.path], item.index || 0);
    });
    let meta = {};
    try {
      const library = store.get().library;
      const res = await fetch("/api/file_metadata?group=summary&path=" + encodeURIComponent(item.path) +
                              (library ? "&library=" + encodeURIComponent(library) : ""));
      const data = await res.json();
      meta = data.metadata || {};
      meta.pick = data.pick;
    } catch (e) {
      meta = {};
    }
    if (mine !== request) return;           // another photo was clicked meanwhile
    const line = curatedLine(meta);
    photoPanel.querySelector(".ps-inspector-line").textContent = line || "No camera details";
    const rows = [];
    const rating = Number(meta.Rating);
    const flags = [];
    if (meta.pick) flags.push('<span class="ps-flag-picked"><i class="bi bi-flag-fill" aria-hidden="true"></i> Picked</span>');
    if (rating === -1) flags.push('<span class="ps-flag-rejected"><i class="bi bi-x-circle-fill" aria-hidden="true"></i> Rejected</span>');
    else if (rating >= 1) {
      const { n, filled, empty } = starText(rating);
      flags.push(`<span class="ps-stars-static" aria-label="${n} star${n === 1 ? "" : "s"}">${filled}<span class="ps-muted">${empty}</span></span>`);
    }
    if (flags.length) rows.push(["Rating", flags.join(" ")]);
    if (meta.Headline) rows.push(["Headline", escapeHtml(meta.Headline)]);
    if (meta["Caption-Abstract"]) rows.push(["Caption", escapeHtml(meta["Caption-Abstract"])]);
    const keywords = keywordList(meta.Keywords);
    if (keywords.length) {
      rows.push(["Keywords", keywords.map((k) => `<span class="ps-chip-static">${escapeHtml(k)}</span>`).join(" ")]);
    }
    const gps = gpsText(meta.GPSLatitude, meta.GPSLongitude);
    rows.push(["GPS", gps ? escapeHtml(gps) : '<span class="ps-muted">none</span>']);
    if (meta.ImageSize) rows.push(["Size", escapeHtml(String(meta.ImageSize).replace("x", " \u00d7 ")) +
                                   (meta.FileSize ? " \u00b7 " + escapeHtml(meta.FileSize) : "")]);
    photoPanel.querySelector(".ps-inspector-fields").innerHTML = rows.map(([k, v]) =>
      `<div class="ps-inspector-row"><div class="ps-inspector-key">${k}</div><div class="ps-inspector-value">${v}</div></div>`).join("");
  }

  doc.addEventListener("ps:photo", (e) => showPhoto(e.detail));
  // an edit of the photo shown (stars from the grid's keys, the viewer): show it again
  doc.addEventListener("ps:edited", (e) => {
    if (current && (e.detail.paths || []).includes(current.path)) showPhoto(current);
  });
  doc.addEventListener("ps:step", (e) => {
    if (e.detail.key) {
      clearPhoto();
      store.set({ inspectorOpen: true });
    }
    setHint();
  });
  doc.addEventListener("ps:folder", () => clearPhoto());
  setHint();

  return {
    showPhoto,
    showStep: (key) => legacy.showStep(key),
    clearPhoto,
  };
}
