// The search bar's query language, parsed into the body /api/query expects.
//
//   in:2025 in:"Longwood Gardens"      folder limits (all must appear in the folder path)
//   camera:X-T3 lens:16-55 kw:sunset   text fields (contains)
//   iso:>3200 f:2.8..5.6 focal:35      numbers (> >= < <= =, or a..b)
//   date:2025-06  date:a..b           dates (prefix, or range)
//   has:gps  !caption  type:video      presence, absence, media type
//   tag:EXIF:LensModel=X  tag:Name~re  any metadata field (exact or regex)
//   exif:word  iptc:word               free text limited to EXIF or IPTC fields
//   /regex/  "quoted text"  words      free text
//
// Pure: no DOM, so Node can test it.

const TEXT_FIELDS = ["camera", "lens", "kw", "caption", "headline", "description", "place", "file"];
const NUMBER_FIELDS = ["iso", "f", "focal", "rating"];
const IS_FLAGS = { reject: "rejected", pick: "picked" };
const HAS_FIELDS = ["gps", "caption", "keywords", "headline", "description", "rating"];

// Split on spaces, keeping "double quoted" parts together (quotes stay in
// the raw token; an unterminated quote runs to the end).
function tokenize(text) {
  const out = [];
  let current = "";
  let quoted = false;
  for (const ch of String(text)) {
    if (ch === '"') quoted = !quoted;
    if (!quoted && /\s/.test(ch)) {
      if (current) out.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  if (current) out.push(current);
  return out;
}

function unquote(value) {
  let v = value;
  if (v.startsWith('"')) v = v.slice(1);
  if (v.endsWith('"')) v = v.slice(0, -1);
  return v;
}

function parseNumberFilter(field, value) {
  const range = value.match(/^(-?[\d.]+)\.\.(-?[\d.]+)$/);
  if (range) {
    const min = Number(range[1]);
    const max = Number(range[2]);
    if (Number.isFinite(min) && Number.isFinite(max)) return { field, op: "range", min, max };
    return null;
  }
  const cmp = value.match(/^(>=|<=|>|<|=)?(-?\d+(?:\.\d+)?)$/);
  if (!cmp) return null;
  return { field, op: cmp[1] || "=", value: Number(cmp[2]) };
}

function parseDateFilter(value) {
  const range = value.match(/^(\d{4}(?:-\d{2}){0,2})\.\.(\d{4}(?:-\d{2}){0,2})$/);
  if (range) return { field: "date", op: "range", min: range[1], max: range[2] };
  const cmp = value.match(/^(>=|<=|>|<)(\d{4}(?:-\d{2}){0,2})$/);
  if (cmp) return { field: "date", op: cmp[1], value: cmp[2] };
  if (/^\d{4}(?:-\d{2}){0,2}$/.test(value)) return { field: "date", op: "prefix", value };
  return null;
}

export function parseQuery(text) {
  const q = {
    in: [], text: [], regex: [], filters: [], has: [], missing: [], type: null, tags: [], is: [],
    groups: { exif: [], iptc: [] }, errors: [], tokens: [],
  };
  const keep = (raw) => q.text.push(unquote(raw));

  for (const raw of tokenize(text)) {
    if (raw.length > 2 && raw.startsWith("/") && raw.endsWith("/")) {
      q.regex.push(raw.slice(1, -1));
      q.tokens.push({ kind: "regex", label: raw, token: raw });
      continue;
    }
    if (raw.startsWith("!") && raw.length > 1) {
      const field = raw.slice(1).toLowerCase();
      if (HAS_FIELDS.includes(field)) {
        q.missing.push(field);
        q.tokens.push({ kind: "missing", label: "no " + field, token: raw });
        continue;
      }
    }
    const colon = raw.indexOf(":");
    if (colon <= 0 || raw.startsWith('"')) {
      keep(raw);
      continue;
    }
    const key = raw.slice(0, colon).toLowerCase();
    const value = unquote(raw.slice(colon + 1));
    if (key === "in") {
      if (value) {
        q.in.push(value);
        q.tokens.push({ kind: "in", label: "in: " + value, token: raw });
      }
    } else if (key === "has") {
      if (HAS_FIELDS.includes(value.toLowerCase())) {
        q.has.push(value.toLowerCase());
        q.tokens.push({ kind: "has", label: "has " + value.toLowerCase(), token: raw });
      } else {
        q.errors.push("unknown has: " + value);
        keep(raw);
      }
    } else if (key === "type") {
      const t = value.toLowerCase();
      if (t === "video" || t === "photo") {
        q.type = t;
        q.tokens.push({ kind: "type", label: t + "s", token: raw });
      } else {
        q.errors.push("unknown type: " + value);
        keep(raw);
      }
    } else if (key === "is") {
      const flag = value.toLowerCase();
      if (IS_FLAGS[flag]) {
        q.is.push(flag);
        q.tokens.push({ kind: "is", label: IS_FLAGS[flag], token: raw });
      } else {
        q.errors.push("unknown is: " + value);
        keep(raw);
      }
    } else if (key === "tag") {
      const m = value.match(/^([^=~]+)([=~])(.*)$/);
      if (m) {
        q.tags.push({ tag: m[1], op: m[2] === "=" ? "eq" : "re", value: m[3] });
        q.tokens.push({ kind: "tag", label: m[1] + (m[2] === "=" ? ": " : " ~ ") + m[3], token: raw });
      } else {
        q.errors.push("tag needs Name=value or Name~regex: " + value);
        keep(raw);
      }
    } else if (key === "exif" || key === "iptc") {
      if (value) {
        q.groups[key].push(value);
        q.tokens.push({ kind: key, label: key + ": " + value, token: raw });
      }
    } else if (TEXT_FIELDS.includes(key)) {
      q.filters.push({ field: key, op: "contains", value });
      q.tokens.push({ kind: "filter", label: key + ": " + value, token: raw });
    } else if (NUMBER_FIELDS.includes(key)) {
      const f = parseNumberFilter(key, value);
      if (f) {
        q.filters.push(f);
        q.tokens.push({ kind: "filter", label: key + ": " + value, token: raw });
      } else {
        q.errors.push("not a number: " + raw);
        keep(raw);
      }
    } else if (key === "date") {
      const f = parseDateFilter(value);
      if (f) {
        q.filters.push(f);
        q.tokens.push({ kind: "filter", label: "date: " + value, token: raw });
      } else {
        q.errors.push("not a date: " + raw);
        keep(raw);
      }
    } else {
      q.errors.push("unknown field: " + key);
      keep(raw);
    }
  }
  return q;
}

// Chips for the structured tokens (folder limits, filters, has/!), in order.
export function describeQuery(parsed) {
  return parsed.tokens.filter((t) => ["in", "filter", "has", "missing", "type", "tag", "exif", "iptc", "regex", "is"]
    .includes(t.kind)).map(({ kind, label, token }) => ({ kind: kind === "has" ? "has" : kind, label, token }));
}

// The query text without one exact token (as tokenize() splits it).
export function removeToken(text, token) {
  const parts = tokenize(text);
  const i = parts.indexOf(token);
  if (i !== -1) parts.splice(i, 1);
  return parts.join(" ");
}
