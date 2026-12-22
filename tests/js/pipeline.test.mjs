import { test } from "node:test";
import assert from "node:assert/strict";
import { runLabel } from "../../ui/flask/static/js/modules/pipeline.js";
import { curatedLine, gpsText } from "../../ui/flask/static/js/modules/inspector.js";

test("runLabel with no steps asks for one", () => {
  assert.equal(runLabel({ steps: 0, selected: 3, folderTotal: 21 }), "Select a step to run");
});

test("runLabel on the whole folder", () => {
  assert.equal(runLabel({ steps: 1, selected: 0, folderTotal: 21 }), "Run 1 step on 21 photos");
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 1 }), "Run 2 steps on 1 photo");
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 0 }), "Run 2 steps");
});

test("runLabel on a selection", () => {
  assert.equal(runLabel({ steps: 2, selected: 3, folderTotal: 21 }), "Run 2 steps on 3 photos");
  assert.equal(runLabel({ steps: 1, selected: 1, folderTotal: 21 }), "Run 1 step on 1 photo");
});

test("runLabel formats thousands", () => {
  assert.equal(runLabel({ steps: 2, selected: 0, folderTotal: 1284 }), "Run 2 steps on 1,284 photos");
  assert.equal(runLabel({ steps: 3, selected: 12000, folderTotal: 20000 }), "Run 3 steps on 12,000 photos");
});

test("curatedLine joins what's known, in a fixed order", () => {
  assert.equal(curatedLine({
    Model: "X-T3", LensModel: "XF16-55mmF2.8 R LM WR", FocalLength: "23.0 mm", FNumber: 8.0,
    ExposureTime: "1/250", ISO: 160, DateTimeOriginal: "2021:07:04 06:08:50",
    City: "Lewes", "Province-State": "DE", "Country-PrimaryLocationName": "USA",
  }), "X-T3 · XF16-55mmF2.8 R LM WR @ 23mm · f/8 · 1/250 · ISO 160 · 2021-07-04 06:08 · Lewes, DE");
  assert.equal(curatedLine({ Model: "iPhone 15", FNumber: 1.78, ExposureTime: "0.5" }), "iPhone 15 · f/1.78 · 0.5s");
  assert.equal(curatedLine({ FocalLength: "35.0 mm", Country: "USA" }), "35mm");
  assert.equal(curatedLine({ "Country-PrimaryLocationName": "Iceland" }), "Iceland");
  assert.equal(curatedLine({}), "");
});

test("gpsText rounds to 5 places and names the hemisphere", () => {
  assert.equal(gpsText(38.7745612, -75.1393), "38.77456° N, 75.13930° W");
  assert.equal(gpsText(-33.9, 18.4), "33.90000° S, 18.40000° E");
  assert.equal(gpsText(undefined, 1), "");
});
