import { test } from "node:test";
import assert from "node:assert/strict";
import { createSelection } from "../../ui/flask/static/js/modules/selection.js";

const ITEMS = [
  { id: "a", folder: "x" }, { id: "b", folder: "x" }, { id: "c", folder: "y" },
  { id: "d", folder: "y" }, { id: "e", folder: "z" },
];

test("plain click selects just that photo", () => {
  const s = createSelection();
  s.click("b", ITEMS);
  s.click("d", ITEMS);
  assert.deepEqual(s.ids(ITEMS), ["d"]);
  assert.equal(s.size(), 1);
});

test("shift-click selects a range forward and backward", () => {
  const s = createSelection();
  s.click("a", ITEMS);
  s.click("d", ITEMS, { shift: true });
  assert.deepEqual(s.ids(ITEMS), ["a", "b", "c", "d"]);
  const t = createSelection();
  t.click("d", ITEMS);
  t.click("b", ITEMS, { shift: true });
  assert.deepEqual(t.ids(ITEMS), ["b", "c", "d"]);
});

test("toggle adds and removes", () => {
  const s = createSelection();
  s.click("a", ITEMS);
  s.click("c", ITEMS, { toggle: true });
  assert.deepEqual(s.ids(ITEMS), ["a", "c"]);
  s.click("a", ITEMS, { toggle: true });
  assert.deepEqual(s.ids(ITEMS), ["c"]);
});

test("select all over a filtered list counts exactly", () => {
  const many = [];
  for (let i = 0; i < 8000; i++) many.push({ id: "p" + i, folder: "f" + (i % 30), missing: i % 2700 === 5 });
  const s = createSelection();
  s.selectAll(many);
  assert.equal(s.size(), 7997);
  s.clear();
  assert.equal(s.size(), 0);
});

test("invert skips missing items", () => {
  const items = ITEMS.map((it) => (it.id === "e" ? { ...it, missing: true } : it));
  const s = createSelection();
  s.click("a", items);
  s.click("c", items, { toggle: true });
  s.invert(items);
  assert.deepEqual(s.ids(items), ["b", "d"]);
});

test("missing items are never selected", () => {
  const items = ITEMS.map((it) => (it.id === "c" ? { ...it, missing: true } : it));
  const s = createSelection();
  s.click("c", items);
  assert.equal(s.size(), 0);
  s.click("a", items);
  s.click("e", items, { shift: true });
  assert.deepEqual(s.ids(items), ["a", "b", "d", "e"]);
  s.click("c", items, { toggle: true });
  assert.equal(s.has("c"), false);
});

test("byFolder groups in visible order", () => {
  const s = createSelection();
  s.selectAll(ITEMS);
  s.click("b", ITEMS, { toggle: true });
  assert.deepEqual(s.byFolder(ITEMS), { x: ["a"], y: ["c", "d"], z: ["e"] });
});

test("retain drops photos no longer listed", () => {
  const s = createSelection();
  s.selectAll(ITEMS);
  s.retain(ITEMS.slice(0, 2));
  assert.deepEqual(s.ids(ITEMS), ["a", "b"]);
});

test("onChange fires once per action that changes the selection", () => {
  const s = createSelection();
  let calls = 0;
  s.onChange(() => { calls += 1; });
  s.selectAll(ITEMS);
  s.selectAll(ITEMS);          // no change
  s.click("a", ITEMS, { shift: true });
  s.clear();
  s.clear();                   // no change
  assert.equal(calls, 3);
});
