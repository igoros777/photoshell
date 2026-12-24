// The Cull's logic, without the page: scenes by time and look, near-duplicate
// groups, the best of a scene, moving around, and what a key does to a shot.
// A shot is /api/cull's: {id, files, show, name, time, sharpness, hash, focus,
// rating, pick}. A scene is {key, shots}.

import { editsForKey } from "./editqueue.js";

const POPCOUNT = new Uint8Array(256).map((_, i) => {
  let c = 0;
  for (let v = i; v; v >>= 1) c += v & 1;
  return c;
});

function hashBytes(hash) {
  const out = new Uint8Array(8);
  for (let i = 0; i < 8; i++) out[i] = parseInt(hash.slice(i * 2, i * 2 + 2), 16);
  return out;
}

const bytesCache = new Map();
function bytesOf(hash) {
  let b = bytesCache.get(hash);
  if (!b) {
    if (bytesCache.size > 50000) bytesCache.clear();
    b = hashBytes(hash);
    bytesCache.set(hash, b);
  }
  return b;
}

// The number of bits two 16-hex-digit hashes differ by (Infinity when either is missing).
export function hamming(a, b) {
  if (!a || !b) return Infinity;
  const x = bytesOf(a), y = bytesOf(b);
  let d = 0;
  for (let i = 0; i < 8; i++) d += POPCOUNT[x[i] ^ y[i]];
  return d;
}

// Consecutive shots (in capture order) belong to one scene while they are at
// most `gap` seconds apart and look alike (hashes at most `bits` apart). A shot
// without a time is a scene of its own; one without a hash splits by time only.
export function scenesByTime(shots, { gap = 5, bits = 10 } = {}) {
  const scenes = [];
  let current = null;
  let prev = null;
  for (const s of shots) {
    const apart = !prev || s.time == null || prev.time == null || s.time - prev.time > gap ||
      (s.hash && prev.hash && hamming(prev.hash, s.hash) > bits);
    if (apart) {
      current = { key: s.id, shots: [] };
      scenes.push(current);
    }
    current.shots.push(s);
    prev = s;
  }
  return scenes;
}

function popcount32(x) {
  x -= (x >>> 1) & 0x55555555;
  x = (x & 0x33333333) + ((x >>> 2) & 0x33333333);
  x = (x + (x >>> 4)) & 0x0f0f0f0f;
  return Math.imul(x, 0x01010101) >>> 24;
}

// Bits [from, to) of a hash held as two 32-bit halves (bit 0 is the first); at most 32 bits.
function bitsOf(hi, lo, from, to) {
  const width = to - from;
  if (to <= 32) return (hi >>> (32 - to)) % 2 ** width;
  if (from >= 32) return (lo >>> (64 - to)) % 2 ** width;
  return (hi % 2 ** (32 - from)) * 2 ** (to - 32) + (lo >>> (64 - to));
}

// The connected sets of shots whose hashes are at most `bits` apart, across
// the folder. Above 1,000 distinct hashes, shots are bucketed by bits+1 bands
// of their hash (two hashes at most `bits` apart agree on at least one band)
// and only shots sharing a bucket are compared, unless the buckets would
// compare more pairs than comparing them all; the groups are the same either
// way. Groups come in the order of their first shot, shots in their given order.
export function groupsBySimilarity(shots, bits = 10) {
  const parent = shots.map((_, i) => i);
  const find = (i) => {
    while (parent[i] !== i) { parent[i] = parent[parent[i]]; i = parent[i]; }
    return i;
  };
  const join = (i, j) => { const a = find(i), b = find(j); if (a !== b) parent[Math.max(a, b)] = Math.min(a, b); };
  // the same hash: one group at once, and compared once
  const firstOf = new Map();
  const unique = [];
  shots.forEach((s, i) => {
    if (!s.hash) return;
    if (firstOf.has(s.hash)) join(i, firstOf.get(s.hash));
    else { firstOf.set(s.hash, i); unique.push(i); }
  });
  const m = unique.length;
  const hi = new Uint32Array(m), lo = new Uint32Array(m);
  unique.forEach((i, k) => {
    hi[k] = parseInt(shots[i].hash.slice(0, 8), 16) >>> 0;
    lo[k] = parseInt(shots[i].hash.slice(8, 16), 16) >>> 0;
  });
  const close = (a, b) => popcount32(hi[a] ^ hi[b]) + popcount32(lo[a] ^ lo[b]) <= bits;
  const compareAll = (list) => {
    for (let a = 0; a < list.length; a++) {
      for (let b = a + 1; b < list.length; b++) {
        if (close(list[a], list[b])) join(unique[list[a]], unique[list[b]]);
      }
    }
  };
  const everyone = Array.from({ length: m }, (_, k) => k);
  if (bits >= 1 && m > 1) {
    let buckets = null;
    if (m > 1000 && bits < 63) {
      const bands = bits + 1, width = 64 / bands;
      buckets = [];
      let pairs = 0;
      for (let band = 0; band < bands && buckets; band++) {
        const from = Math.round(band * width), to = Math.round((band + 1) * width);
        const byValue = new Map();
        for (let k = 0; k < m; k++) {
          const v = bitsOf(hi[k], lo[k], from, to);
          const list = byValue.get(v);
          if (list) { pairs += list.length; list.push(k); } else byValue.set(v, [k]);
        }
        for (const list of byValue.values()) if (list.length > 1) buckets.push(list);
        if (pairs >= (m * (m - 1)) / 2) buckets = null;          // no cheaper than every pair
      }
    }
    if (buckets) buckets.forEach(compareAll);
    else compareAll(everyone);
  }
  const groups = new Map();
  shots.forEach((s, i) => {
    const root = find(i);
    let g = groups.get(root);
    if (!g) { g = { key: s.id, shots: [] }; groups.set(root, g); }
    g.shots.push(s);
  });
  return [...groups.values()];
}

// The sharpest shot of a scene that isn't rejected (the earlier on a tie), or null.
export function bestOf(scene) {
  let best = null;
  for (const s of (scene && scene.shots) || []) {
    if (s.sharpness == null || s.rating === -1) continue;
    if (!best || s.sharpness > best.sharpness) best = s;
  }
  return best;
}

// The shots in other scenes that look like `shot` (hashes at most `bits` apart).
export function elsewhere(shot, scenes, sceneIndex, bits = 10) {
  if (!shot || !shot.hash) return [];
  const out = [];
  scenes.forEach((scene, i) => {
    if (i === sceneIndex) return;
    for (const s of scene.shots) if (s.hash && hamming(shot.hash, s.hash) <= bits) out.push(s);
  });
  return out;
}

function entry(scenes, index) {
  const scene = scenes[index];
  const best = bestOf(scene);
  return { scene: index, shot: best ? scene.shots.indexOf(best) : 0 };
}

// Where a key moves to: ←/→ within the scene (stopping at its ends), ↑/↓ to
// the previous/next scene's best shot (else its first), Home/End to the first/last scene.
export function navigate(pos, key, scenes) {
  if (!scenes.length) return pos;
  const scene = scenes[pos.scene];
  const count = scene ? scene.shots.length : 0;
  switch (key) {
    case "ArrowLeft": return { scene: pos.scene, shot: Math.max(0, pos.shot - 1) };
    case "ArrowRight": return { scene: pos.scene, shot: Math.min(count - 1, pos.shot + 1) };
    case "ArrowUp": return pos.scene > 0 ? entry(scenes, pos.scene - 1) : pos;
    case "ArrowDown": return pos.scene < scenes.length - 1 ? entry(scenes, pos.scene + 1) : pos;
    case "Home": return entry(scenes, 0);
    case "End": return entry(scenes, scenes.length - 1);
    default: return pos;
  }
}

// What a Lightroom key (0-5, X, P, U) does to a shot: edits on all its files,
// each remembering the shot's stars and pick before it (to put back on failure).
// Without a library there are no picks.
export function keyEdits(key, shot, { library = null } = {}) {
  const before = { rating: shot.rating ?? null, pick: shot.pick ?? null };
  return editsForKey(key, { rating: shot.rating || 0, pick: library ? !!shot.pick : null })
    .map((e) => ({ ...e, paths: shot.files, before }));
}

// The shot as it will be once the edit is saved (shown at once).
export function applyEdit(shot, edit) {
  if (edit.kind === "rating") return { ...shot, rating: edit.fields.rating };
  if (edit.kind === "pick") return { ...shot, pick: edit.pick };
  return shot;
}

// After the server answered: the shot as it is, or, when the edit failed,
// with what the edit changed put back.
export function applyEditResult(shot, edit, result) {
  if (result && result.ok) return shot;
  const before = edit.before || {};
  if (edit.kind === "rating") return { ...shot, rating: before.rating ?? null };
  if (edit.kind === "pick") return { ...shot, pick: before.pick ?? null };
  return shot;
}

// Shift+X: every shot in the scene except the picked ones, or except the
// best one when none is picked (or the focused one when none is scored);
// shots already rejected are left out.
export function shiftXRejects(scene, focused = null) {
  const shots = scene.shots;
  const picked = shots.filter((s) => s.pick);
  const keep = picked.length ? picked : [bestOf(scene) || focused].filter(Boolean);
  if (!keep.length) return [];
  return shots.filter((s) => !keep.includes(s) && s.rating !== -1);
}

// "Pick suggested best": each scene's best that isn't picked yet (with a
// library) or doesn't have 5 stars yet (without one).
export function bestToPick(scenes, { library = null } = {}) {
  const out = [];
  for (const scene of scenes) {
    const best = bestOf(scene);
    if (!best) continue;
    if (library ? !best.pick : best.rating !== 5) out.push(best);
  }
  return out;
}

export function sceneCounts(scene) {
  let picks = 0, rejects = 0;
  for (const s of scene.shots) {
    if (s.pick) picks += 1;
    if (s.rating === -1) rejects += 1;
  }
  return { picks, rejects };
}

export function rejectsOf(shots) {
  return shots.filter((s) => s.rating === -1);
}
