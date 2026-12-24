import { test } from "node:test";
import assert from "node:assert/strict";
import {
  hamming, scenesByTime, groupsBySimilarity, bestOf, elsewhere, navigate, keyEdits, applyEdit,
  applyEditResult, shiftXRejects, bestToPick, sceneCounts, rejectsOf,
} from "../../ui/flask/static/js/modules/scenes.js";

let n = 0;
function shot(over = {}) {
  n += 1;
  return { id: `/s/DSC_${n}.JPG`, files: [`/s/jpg/DSC_${n}.JPG`, `/s/raw/DSC_${n}.NEF`], name: `DSC_${n}.JPG`,
           time: null, sharpness: null, hash: null, rating: null, pick: null, ...over };
}
const H = "0000000000000000";
const flip = (hash, bits) => {            // a hash with the first `bits` bits flipped
  let v = BigInt("0x" + hash);
  for (let i = 0; i < bits; i++) v ^= 1n << BigInt(63 - i);
  return v.toString(16).padStart(16, "0");
};

test("hamming counts differing bits; a missing hash is infinitely far", () => {
  assert.equal(hamming(H, flip(H, 5)), 5);
  assert.equal(hamming("ffffffffffffffff", H), 64);
  assert.equal(hamming(null, H), Infinity);
});

test("scenesByTime: bursts, gaps, a change of look, no time, no hash", () => {
  const a = shot({ time: 100, hash: H }), b = shot({ time: 100.1, hash: flip(H, 2) });
  const c = shot({ time: 103, hash: flip(H, 3) });               // 2.9 s later: same scene
  const d = shot({ time: 109, hash: flip(H, 3) });               // 6 s gap: new scene
  const e = shot({ time: 110, hash: flip(H, 20) });              // the look changed: new scene
  const f = shot({ time: 111, hash: null });                     // no hash: splits by time only
  const g = shot({ time: null, hash: flip(H, 20) });             // no time: its own scene
  const h = shot({ time: null, hash: flip(H, 20) });
  const scenes = scenesByTime([a, b, c, d, e, f, g, h], { gap: 5, bits: 10 });
  assert.deepEqual(scenes.map((s) => s.shots.map((x) => x.id)),
                   [[a.id, b.id, c.id], [d.id], [e.id, f.id], [g.id], [h.id]]);
  assert.equal(scenes[0].key, a.id);
  assert.equal(scenesByTime([a, b, c, d], { gap: 10, bits: 10 }).length, 1);
  assert.equal(scenesByTime([a, b], { gap: 5, bits: 1 }).length, 2);
  assert.deepEqual(scenesByTime([], {}), []);
});

function rng(seed) {
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s; };
}
const randomHash = (r) => (r().toString(16).padStart(8, "0") + r().toString(16).padStart(8, "0"));

function allPairs(shots, bits) {        // the reference: every pair compared
  const parent = shots.map((_, i) => i);
  const find = (i) => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  for (let i = 0; i < shots.length; i++) {
    for (let j = i + 1; j < shots.length; j++) {
      if (hamming(shots[i].hash, shots[j].hash) <= bits) parent[find(i)] = find(j);
    }
  }
  const groups = new Map();
  shots.forEach((s, i) => { const k = find(i); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(s.id); });
  return [...groups.values()].map((g) => g.join(",")).sort();
}

test("groupsBySimilarity: hash bands give exactly the all-pairs groups above 1,000 shots", () => {
  const r = rng(7);
  const shots = [];
  for (let i = 0; i < 1500; i++) shots.push(shot({ time: i, hash: randomHash(r) }));
  for (let i = 0; i < 40; i++) {         // planted near-duplicates: 10 and 4 bits away
    shots.push(shot({ time: 2000 + i, hash: flip(shots[i].hash, 10) }));
    shots.push(shot({ time: 3000 + i, hash: flip(shots[100 + i].hash, 4) }));
  }
  shots.push(shot({ time: 5000, hash: null }));
  for (const bits of [10, 4]) {
    const groups = groupsBySimilarity(shots, bits);
    assert.deepEqual(groups.map((g) => g.shots.map((s) => s.id).join(",")).sort(), allPairs(shots, bits));
  }
  const groups = groupsBySimilarity(shots, 10);
  const planted = groups.find((g) => g.shots.some((s) => s.id === shots[0].id));
  assert.ok(planted.shots.length >= 2);
  const times = groups.map((g) => g.shots[0].time ?? Infinity);
  assert.deepEqual(times, [...times].sort((x, y) => x - y));    // ordered by their earliest shot
});

test("groupsBySimilarity: small sets, identical hashes", () => {
  const a = shot({ time: 1, hash: H }), b = shot({ time: 5, hash: flip(H, 3) }), c = shot({ time: 2, hash: flip(H, 40) });
  const d = shot({ time: 3, hash: H });
  const groups = groupsBySimilarity([a, c, d, b], 10);
  assert.deepEqual(groups.map((g) => g.shots.map((s) => s.id)), [[a.id, d.id, b.id], [c.id]]);
});

test("bestOf: the sharpest not rejected, the earlier on a tie, null when unscored", () => {
  const a = shot({ sharpness: 0.4 }), b = shot({ sharpness: 0.6 }), c = shot({ sharpness: 0.6 });
  assert.equal(bestOf({ shots: [a, b, c] }).id, b.id);
  const r = shot({ sharpness: 0.9, rating: -1 });
  assert.equal(bestOf({ shots: [a, r] }).id, a.id);
  assert.equal(bestOf({ shots: [shot(), shot()] }), null);
  assert.equal(bestOf({ shots: [] }), null);
});

test("elsewhere: near-duplicates in other scenes", () => {
  const a = shot({ hash: H }), b = shot({ hash: flip(H, 2) }), c = shot({ hash: flip(H, 3) }), d = shot({ hash: flip(H, 30) });
  const scenes = [{ key: "1", shots: [a, b] }, { key: "2", shots: [c, d] }];
  assert.deepEqual(elsewhere(a, scenes, 0, 10).map((s) => s.id), [c.id]);
  assert.deepEqual(elsewhere(d, scenes, 1, 10), []);
  assert.deepEqual(elsewhere(shot(), scenes, 0, 10), []);
});

test("navigate: within a scene, between scenes (to the best), Home/End", () => {
  const s1 = { shots: [shot({ sharpness: 0.1 }), shot({ sharpness: 0.9 })] };
  const s2 = { shots: [shot(), shot(), shot()] };
  const s3 = { shots: [shot({ sharpness: 0.2 }), shot({ sharpness: 0.1 })] };
  const scenes = [s1, s2, s3];
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "ArrowRight", scenes), { scene: 0, shot: 1 });
  assert.deepEqual(navigate({ scene: 0, shot: 1 }, "ArrowRight", scenes), { scene: 0, shot: 1 });
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "ArrowLeft", scenes), { scene: 0, shot: 0 });
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "ArrowDown", scenes), { scene: 1, shot: 0 });
  assert.deepEqual(navigate({ scene: 1, shot: 2 }, "ArrowUp", scenes), { scene: 0, shot: 1 });
  assert.deepEqual(navigate({ scene: 0, shot: 1 }, "ArrowUp", scenes), { scene: 0, shot: 1 });
  assert.deepEqual(navigate({ scene: 2, shot: 0 }, "ArrowDown", scenes), { scene: 2, shot: 0 });
  assert.deepEqual(navigate({ scene: 1, shot: 1 }, "Home", scenes), { scene: 0, shot: 1 });
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "End", scenes), { scene: 2, shot: 0 });
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "x", scenes), { scene: 0, shot: 0 });
  assert.deepEqual(navigate({ scene: 0, shot: 0 }, "ArrowDown", []), { scene: 0, shot: 0 });
});

test("keyEdits: on both files; X on a picked shot with a library also unpicks", () => {
  const s = shot({ rating: 2, pick: true });
  const edits = keyEdits("x", s, { library: "/lib" });
  assert.deepEqual(edits.map((e) => [e.kind, e.fields || e.pick, e.paths]),
                   [["rating", { rating: -1 }, s.files], ["pick", false, s.files]]);
  assert.deepEqual(edits[0].before, { rating: 2, pick: true });
  assert.deepEqual(keyEdits("x", shot({ rating: 2, pick: null }), { library: null }).map((e) => e.kind), ["rating"]);
  assert.deepEqual(keyEdits("p", shot({ pick: null }), { library: null }), []);      // no library: no pick
  assert.deepEqual(keyEdits("p", shot({ pick: false }), { library: "/lib" }).map((e) => e.pick), [true]);
  assert.deepEqual(keyEdits("3", shot({ rating: 3 }), {}), []);
});

test("applyEdit is optimistic; applyEditResult keeps it or puts the shot back", () => {
  const s = shot({ rating: 2, pick: false });
  const [rate] = keyEdits("4", s, { library: "/lib" });
  const after = applyEdit(s, rate);
  assert.equal(after.rating, 4);
  assert.equal(applyEditResult(after, rate, { ok: true }).rating, 4);
  assert.equal(applyEditResult(after, rate, { error: "no" }).rating, 2);
  const [flag] = keyEdits("p", s, { library: "/lib" });
  const picked = applyEdit(s, flag);
  assert.equal(picked.pick, true);
  const back = applyEditResult(picked, flag, { error: "busy" });
  assert.equal(back.pick, false);
  assert.equal(back.rating, 2);
});

test("shiftXRejects: all but the picked, else the best, else the focused; not the rejected ones", () => {
  const a = shot({ sharpness: 0.2 }), b = shot({ sharpness: 0.8 }), c = shot({ sharpness: 0.5, rating: -1 });
  const d = shot({ sharpness: 0.1, pick: true });
  assert.deepEqual(shiftXRejects({ shots: [a, b, c, d] }).map((s) => s.id), [a.id, b.id]);
  assert.deepEqual(shiftXRejects({ shots: [a, b, c] }).map((s) => s.id), [a.id]);
  const u1 = shot(), u2 = shot();
  assert.deepEqual(shiftXRejects({ shots: [u1, u2] }, u2).map((s) => s.id), [u1.id]);
  assert.deepEqual(shiftXRejects({ shots: [u1, u2] }), []);              // nothing to keep: nothing rejected
});

test("bestToPick: each scene's best not yet picked (library) or not 5 stars (none)", () => {
  const s1 = { shots: [shot({ sharpness: 0.3 }), shot({ sharpness: 0.7, pick: true, rating: 5 })] };
  const s2 = { shots: [shot({ sharpness: 0.9, pick: false, rating: 5 }), shot({ sharpness: 0.1 })] };
  const s3 = { shots: [shot()] };
  assert.deepEqual(bestToPick([s1, s2, s3], { library: "/lib" }).map((s) => s.id), [s2.shots[0].id]);
  assert.deepEqual(bestToPick([s1, s2, s3], { library: null }), []);
  s2.shots[0].rating = 3;
  assert.deepEqual(bestToPick([s1, s2, s3], { library: null }).map((s) => s.id), [s2.shots[0].id]);
});

test("sceneCounts and rejectsOf", () => {
  const shots = [shot({ pick: true }), shot({ rating: -1 }), shot({ rating: -1 }), shot()];
  assert.deepEqual(sceneCounts({ shots }), { picks: 1, rejects: 2 });
  assert.equal(rejectsOf(shots).length, 2);
});
