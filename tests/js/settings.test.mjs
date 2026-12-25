import { test } from "node:test";
import assert from "node:assert/strict";
import { placesStatusText } from "../../ui/flask/static/js/modules/settings.js";

test("placesStatusText: what's installed, and where place names come from without it", () => {
  assert.equal(placesStatusText({ installed: true, count: 141234, date: "2026-12-23" }),
               "141,234 places, downloaded 2026-12-23.");
  assert.equal(placesStatusText({ installed: false, key: true }),
               "Not downloaded: place names come from Geocod.io (the US and Canada only).");
  assert.equal(placesStatusText({ installed: false, key: false }),
               "Not downloaded, and there's no GEOCODIO_API_KEY: the geo steps are off until you download them.");
  assert.equal(placesStatusText(null), "");
});

import { keyStatusText } from "../../ui/flask/static/js/modules/settings.js";

test("keyStatusText: what a provider's key row says", () => {
  assert.equal(keyStatusText({ set: true, source: "stored", hint: "\u2022\u2022\u2022\u2022WXYZ" }), "Saved \u2022\u2022\u2022\u2022WXYZ");
  assert.equal(keyStatusText({ set: true, source: "env", hint: "\u2022\u2022\u2022\u20221234" }),
               "From the environment \u2022\u2022\u2022\u20221234 (a saved key would be used instead)");
  assert.equal(keyStatusText({ set: false, source: null, hint: null }), "No key");
  assert.equal(keyStatusText(null), "No key");
});
