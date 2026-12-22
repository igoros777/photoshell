// Small pure helpers shared by the workspace modules.

// "DSC_4593_LuminarAI-edit.jpg" -> "DSC_4593_…I-edit.jpg" (max 20): the
// start gets half the room, the end (with the extension) the rest.
export function middleEllipsis(name, max) {
  const text = String(name);
  if (text.length <= max) return text;
  const room = Math.max(2, max - 1);
  const head = Math.floor(room / 2);
  const tail = room - head;
  return text.slice(0, head) + "\u2026" + text.slice(text.length - tail);
}

export function formatCount(n) {
  return Number(n).toLocaleString("en-US");
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}
