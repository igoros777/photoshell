import { test } from "node:test";
import assert from "node:assert/strict";
import { summaryRows, cullFolder, formatRate, etaText, doneText, recentShoots, cameraInputs } from "../../ui/flask/static/js/modules/ingest.js";

const S = "/lib/2026-10-10 Winterthur/originals/photo_cameras";
const FILES = [
  { src: "/c/DCIM/1/DSC_1.NEF", dest: S + "/Z9/photos/raw/DSC_1.NEF", action: "copy", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "raw", size: 60 },
  { src: "/c/DCIM/1/DSC_1.JPG", dest: S + "/Z9/photos/jpg/DSC_1.JPG", action: "copy", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "jpg", size: 30 },
  { src: "/c/DCIM/1/DSC_2.NEF", dest: S + "/Z9/photos/raw/DSC_2 (2).NEF", action: "clash", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "raw", size: 61 },
  { src: "/c/DCIM/1/DSC_3.JPG", dest: S + "/Z9/photos/jpg/DSC_3.JPG", action: "skip", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "jpg", size: 31 },
  { src: "/c/DCIM/1/DSC_4.MOV", dest: S + "/Z9/videos/original/DSC_4.MOV", action: "copy", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "video", size: 500 },
  { src: "/c/DCIM/2/IMG_1.JPG", dest: S + "/EOSR5/photos/jpg/IMG_1.JPG", action: "copy", camera: "Canon EOS R5", equipment: "photo_cameras/EOSR5", kind: "jpg", size: 20, camera_unknown: true },
  { src: "/c/DCIM/1/DSC_5.DNG", dest: S + "/Z9/photos/dng/DSC_5.DNG", action: "copy", camera: "NIKON Z 9", equipment: "photo_cameras/Z9", kind: "dng", size: 40 },
  { src: "/c/NIKON001.DSC", dest: null, action: "other", camera: null, equipment: null, kind: "other", size: 128 },
];

test("summaryRows: per camera what will be copied (RAW, JPG, video), what's there, the bytes; then the others", () => {
  assert.deepEqual(summaryRows({}, FILES), [
    { camera: "Canon EOS R5", equipment: "photo_cameras/EOSR5", unknown: true, raw: 0, jpg: 1, video: 0, other: 0, skip: 0, bytes: 20 },
    { camera: "NIKON Z 9", equipment: "photo_cameras/Z9", unknown: false, raw: 3, jpg: 1, video: 1, other: 0, skip: 1, bytes: 691 },
    { camera: null, equipment: null, unknown: false, raw: 0, jpg: 0, video: 0, other: 1, skip: 0, bytes: 0 },
  ]);
  assert.deepEqual(summaryRows({}, []), []);
});

test("cullFolder: the photos folder that got the most stills", () => {
  assert.equal(cullFolder(FILES), S + "/Z9/photos");
  // everything already there: where those stills are
  assert.equal(cullFolder(FILES.map((f) => ({ ...f, action: f.action === "other" ? "other" : "skip" }))), S + "/Z9/photos");
  assert.equal(cullFolder([FILES[4], FILES[7]]), null);            // a video only
  assert.equal(cullFolder([]), null);
});

test("formatRate: MB/s (GB/s above a thousand), empty before the first second", () => {
  assert.equal(formatRate(142e6, 1), "142 MB/s");
  assert.equal(formatRate(142.4e6 * 3, 3), "142 MB/s");
  assert.equal(formatRate(5.25e6, 1), "5.3 MB/s");
  assert.equal(formatRate(1.5e9, 1), "1.5 GB/s");
  assert.equal(formatRate(1e6, 0), "");
  assert.equal(formatRate(0, 5), "0 MB/s");
});

test("etaText: what's left at the rate so far", () => {
  assert.equal(etaText(50e6, 200e6, 10), "about 30 s left");
  assert.equal(etaText(10e6, 2000e6, 10), "about 33 min left");
  assert.equal(etaText(0, 200e6, 10), "");
  assert.equal(etaText(200e6, 200e6, 10), "");
});

test("doneText: pairs and videos copied and checked, skipped, failed", () => {
  assert.equal(doneText(FILES, { copied: 6, failed: 0 }, { skip: 1 }),
               "1 pair, 2 RAW, 1 JPG and 1 video copied and checked \u00b7 1 already there");
  assert.equal(doneText(FILES.slice(0, 2), { copied: 2 }, { skip: 0 }), "1 pair copied and checked");
  assert.equal(doneText([], { copied: 0 }, { skip: 7 }), "Nothing new on the card \u00b7 7 already there");
  assert.equal(doneText(FILES.slice(0, 2), { copied: 1, failed: 1 }, { skip: 0 }),
               "1 file copied and checked \u00b7 1 failed (see the Log)");
});

test("recentShoots: dated folders, newest first", () => {
  const dirs = [{ name: "2025-05-01 Longwood", path: "/l/2025-05-01 Longwood" }, { name: "misc", path: "/l/misc" },
                { name: "2026-10-10 Winterthur", path: "/l/2026-10-10 Winterthur" }];
  assert.deepEqual(recentShoots(dirs).map((d) => d.name), ["2026-10-10 Winterthur", "2025-05-01 Longwood", "misc"]);
});

test("cameraInputs: a camera the config doesn't list asks where it goes, and keeps the answer across previews", () => {
  const rows = summaryRows({}, FILES);
  assert.deepEqual(cameraInputs(rows, new Map()), [{ model: "Canon EOS R5", value: "photo_cameras/EOSR5" }]);
  // after the user typed R5 and previewed again, the camera is mapped (not unknown): still shown, with the answer
  const mapped = rows.map((r) => (r.camera === "Canon EOS R5" ? { ...r, unknown: false, equipment: "photo_cameras/R5" } : r));
  assert.deepEqual(cameraInputs(mapped, new Map([["Canon EOS R5", "photo_cameras/R5"]])),
                   [{ model: "Canon EOS R5", value: "photo_cameras/R5" }]);
  assert.deepEqual(cameraInputs(mapped, new Map()), []);
});

import { copiedBytes } from "../../ui/flask/static/js/modules/ingest.js";

test("copiedBytes: the finished files' bytes, or further into a large file", () => {
  assert.equal(copiedBytes({ bytes_copied: 100 }, null), 100);
  assert.equal(copiedBytes({ bytes_copied: 100 }, { i: 2, n: 3, bytes: 16777316 }), 16777316);
  assert.equal(copiedBytes({ bytes_copied: 500 }, { i: 2, n: 3, bytes: 300 }), 500);
  assert.equal(copiedBytes({}, undefined), 0);
});
