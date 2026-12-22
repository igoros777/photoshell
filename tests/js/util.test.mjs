import { test } from "node:test";
import assert from "node:assert/strict";
import { middleEllipsis, formatCount, escapeHtml } from "../../ui/flask/static/js/modules/util.js";

test("middleEllipsis leaves short names alone", () => {
  assert.equal(middleEllipsis("a.jpg", 20), "a.jpg");
  assert.equal(middleEllipsis("exactly-twenty.jpg!!", 20), "exactly-twenty.jpg!!");
});

test("middleEllipsis keeps the extension and both ends", () => {
  // 19 characters to share: 9 at the start, 10 at the end (the end keeps the extension)
  const out = middleEllipsis("DSC_4593_LuminarAI-edit.jpg", 20);
  assert.equal(out, "DSC_4593_…I-edit.jpg");
  assert.equal(out.length, 20);
  assert.ok(out.endsWith(".jpg") && out.startsWith("DSC_"));
});

test("middleEllipsis without an extension", () => {
  assert.equal(middleEllipsis("abcdefghijklmnopqrstuvwxyz", 10), "abcd…vwxyz");
});

test("formatCount groups thousands", () => {
  assert.equal(formatCount(1284), "1,284");
  assert.equal(formatCount(7), "7");
  assert.equal(formatCount(1234567), "1,234,567");
});

test("escapeHtml", () => {
  assert.equal(escapeHtml('<a href="x">&\'</a>'), "&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;");
});
