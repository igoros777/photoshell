import { test } from "node:test";
import assert from "node:assert/strict";
import { rankingRows, pickEdit, pickForCull, rankButtonState, heatColor, rankEstimate } from "../../ui/flask/static/js/modules/ranking.js";

const RESULT = {
  order: ["/s/b.jpg", "/s/a.jpg"],
  photos: {
    "/s/a.jpg": { label: "A", scores: { composition: 6, light: 7, moment: 5, technical: 8 }, overall: 6, reason: "Ra" },
    "/s/b.jpg": { label: "B", scores: { composition: 9, light: 8, moment: 7, technical: 8 }, overall: 9, reason: "Rb" },
  },
  summary: "B wins.", model: "cloud:anthropic/claude-opus-5-6", model_label: "Claude Opus 5.6", left_out: [],
};

test("rankingRows: the photos in rank order with their scores", () => {
  assert.deepEqual(rankingRows(RESULT), [
    { path: "/s/b.jpg", rank: 1, label: "B", name: "b.jpg", overall: 9, reason: "Rb",
      scores: { composition: 9, light: 8, moment: 7, technical: 8 } },
    { path: "/s/a.jpg", rank: 2, label: "A", name: "a.jpg", overall: 6, reason: "Ra",
      scores: { composition: 6, light: 7, moment: 5, technical: 8 } },
  ]);
});

test("pickEdit: the P flag in a library, else five stars (the Cull's rule); a shot's files together", () => {
  assert.deepEqual(pickEdit(RESULT, "/lib"), { kind: "pick", pick: true, paths: ["/s/b.jpg"] });
  assert.deepEqual(pickEdit(RESULT, null), { kind: "rating", fields: { rating: 5 }, paths: ["/s/b.jpg"] });
  const files = { "/s/b.jpg": ["/s/b.jpg", "/s/raw/b.NEF"] };
  assert.deepEqual(pickEdit(RESULT, "", (p) => files[p] || [p]).paths, ["/s/b.jpg", "/s/raw/b.NEF"]);
});

test("pickForCull: the 10 sharpest shots that aren't rejected, unscored last (as the server's rule)", () => {
  const shots = [];
  for (let i = 0; i < 10; i++) shots.push({ show: `/s/${String(i).padStart(2, "0")}.jpg`, sharpness: i / 100, rating: 0 });
  shots.push({ show: "/s/r1.jpg", sharpness: 0.99, rating: -1 });
  for (let i = 0; i < 3; i++) shots.push({ show: `/s/u${i}.jpg`, sharpness: null, rating: 0 });
  const { chosen, leftOut } = pickForCull(shots);
  assert.deepEqual(chosen, Array.from({ length: 10 }, (_, i) => `/s/${String(9 - i).padStart(2, "0")}.jpg`));
  assert.deepEqual(leftOut, ["/s/u0.jpg", "/s/u1.jpg", "/s/u2.jpg"]);
});

test("rankButtonState: 2 to 10 photos", () => {
  assert.deepEqual(rankButtonState(1), { disabled: true, title: "Select 2 to 10 photos of one scene to rank them" });
  assert.equal(rankButtonState(2).disabled, false);
  assert.equal(rankButtonState(10).disabled, false);
  assert.deepEqual(rankButtonState(11), { disabled: true, title: "Pick 10 or fewer" });
});

test("heatColor: one hue, higher scores lighter on the dark surface, text that stays readable", () => {
  const low = heatColor(1), mid = heatColor(5), high = heatColor(10);
  assert.notEqual(low.bg, high.bg);
  const lum = (hex) => parseInt(hex.slice(1, 3), 16) + parseInt(hex.slice(3, 5), 16) + parseInt(hex.slice(5, 7), 16);
  assert.ok(lum(low.bg) < lum(mid.bg) && lum(mid.bg) < lum(high.bg));
  assert.equal(high.fg, "#0e1a2b");                 // dark ink on the light cells
  assert.equal(low.fg, "#f2f6fb");                  // light ink on the dark ones
  assert.deepEqual(heatColor(0), heatColor(1));     // clamped
});

test("rankEstimate: one request with every photo", () => {
  const model = { label: "Claude Opus 5.6", image_tokens: 2128, price: { in: 4, out: 20 } };
  const e = rankEstimate({ photos: 6, model });
  assert.equal(e.tokensIn, 6 * (2128 + 150) + 900);
  assert.equal(e.text, "6 photos \u00b7 \u2248 $0.10 with Claude Opus 5.6 (estimate)");
});

import { failureText } from "../../ui/flask/static/js/modules/ranking.js";

test("failureText: the job's reason from its log (a string of lines), else a pointer to the Log", () => {
  assert.equal(failureText({ log: "Rank with AI\nCouldn't rank the photos: no usable preview\n" }),
               "Couldn't rank the photos: no usable preview");
  assert.equal(failureText({ log: ["x", "Couldn't rank the photos: y"] }), "Couldn't rank the photos: y");
  assert.equal(failureText({ log: "" }), "Couldn't rank the photos (see the Log)");
  assert.equal(failureText({}), "Couldn't rank the photos (see the Log)");
});

import { rankModelFor } from "../../ui/flask/static/js/modules/ranking.js";

test("rankModelFor: Settings' model when its provider has a key, else the default", () => {
  const models = { cloud: [{ id: "cloud:anthropic/claude-opus-5-6" }], rank_default: "cloud:anthropic/claude-opus-5-6" };
  assert.equal(rankModelFor({ ai_rank_model: "cloud:openai/gpt-5.5" }, models).id, "cloud:anthropic/claude-opus-5-6");
  assert.equal(rankModelFor({ ai_rank_model: "" }, models).id, "cloud:anthropic/claude-opus-5-6");
  assert.equal(rankModelFor({}, { cloud: [], rank_default: null }), null);
});

test("rankingRows: scores are numbers 1-10 whatever a kept file says (it travels with the photos)", () => {
  const evil = { order: ["/s/a.jpg"], photos: { "/s/a.jpg": { label: "A", overall: "<img src=x onerror=alert(1)>",
    scores: { composition: "9<script>", light: 42, moment: -3, technical: null }, reason: "r" } } };
  const [row] = rankingRows(evil);
  assert.equal(row.overall, 1);
  assert.deepEqual(row.scores, { composition: 1, light: 10, moment: 1, technical: 1 });
});
