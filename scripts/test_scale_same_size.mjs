// lib/scaleCheck.js sameSizeScaleTargets: after the first scale, "Use this scale on the other N sheets with the same sheet size?"
// covers only unscaled sheets of the same page size whose printed scale does not disagree; the canvas offers it once per project.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { sameSizeScaleTargets, sameSizeOfferKey, sameSizeUnconfirmed } from "../frontend/src/lib/scaleCheck.js";
import { STANDARD_SCALES } from "../frontend/src/lib/sheets.js";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const eighth = STANDARD_SCALES.find((s) => s.label.startsWith("1/8")).upp;
const quarter = STANDARD_SCALES.find((s) => s.label.startsWith("1/4")).upp;
const D = { w: 2592, h: 1728 };   // 36 x 24 in
const sizes = { "a.pdf": D, "a.pdf#2": D, "a.pdf#3": { w: 2592.5, h: 1728.4 }, "a.pdf#4": { w: 1224, h: 792 }, "a.pdf#5": { w: 1728, h: 2592 },
  "a.pdf#6": D, "a.pdf#7": D, "a.pdf#8": D, "a.pdf#9": D, "b.pdf": D };
const keys = ["a.pdf#2", "a.pdf#3", "a.pdf#4", "a.pdf#5", "a.pdf#6", "a.pdf#7", "a.pdf#8", "a.pdf#9", "b.pdf", "c.pdf"];
const scaled = new Set(["a.pdf#6"]);
const detected = {
  "a.pdf#7": { upp: quarter, label: "1/4\"" },
  "a.pdf#2": { upp: eighth, label: "1/8\"" },
  "a.pdf#9": { upp: eighth, label: "1/8\"", multi: true },
};
const nts = { "a.pdf#8": true };

const got = sameSizeScaleTargets("a.pdf", { keys, sizes, isScaled: (k) => scaled.has(k), detected, nts, upp: eighth });
assert.deepEqual(got, ["a.pdf#2", "a.pdf#3", "b.pdf"],
  "same size (within 1%) and unscaled; not smaller (#4), not turned (#5), not already scaled (#6), not printed at another scale (#7), not NTS (#8), not multi-scale (#9), not unknown size (c.pdf)");
assert.deepEqual(sameSizeScaleTargets("a.pdf", { keys, sizes, isScaled: (k) => scaled.has(k), detected, nts: new Set(["a.pdf#8"]), upp: eighth }),
  ["a.pdf#2", "a.pdf#3", "b.pdf"], "nts accepts a Set too");
assert.ok(!got.includes("a.pdf"), "never the sheet itself");
assert.deepEqual(sameSizeScaleTargets("a.pdf", { keys, sizes, upp: 0 }), [], "no scale, no offer");
assert.deepEqual(sameSizeScaleTargets("z.pdf", { keys, sizes, upp: eighth }), [], "the sheet's own size unknown: no offer");
assert.deepEqual(sameSizeScaleTargets("a.pdf", { keys: [], sizes, upp: eighth }), []);
// several printed scales (the Plan Indexer's list) are left for a person too; one printed scale is not several
assert.deepEqual(sameSizeScaleTargets("a.pdf", { keys, sizes, isScaled: (k) => scaled.has(k), detected, nts, upp: eighth,
  printed: { "a.pdf#3": ["1/8\" = 1'-0\"", "1/4\" = 1'-0\""], "b.pdf": ["1/8\" = 1'-0\""] } }), ["a.pdf#2", "b.pdf"]);
// a target with no scale read off it is set unconfirmed (it carries the confirm flag); one whose printed scale agrees is confirmed
assert.equal(sameSizeUnconfirmed("a.pdf#3", detected), true);
assert.equal(sameSizeUnconfirmed("a.pdf#2", detected), false);
assert.equal(sameSizeOfferKey("p_1"), "otp.scale-same-size-offered:p_1");

// the canvas wires it: every single-sheet scale (preset, detected, calibrate) can offer it, once per project, as one bulk set,
// guarded against unmount/project-switch cancellation, excluding NTS/multi-scale sheets, and avoiding unbounded PDF downloads
const canvas = fs.readFileSync(path.join(root, "frontend/src/pages/TakeoffCanvas.jsx"), "latin1");
assert.match(canvas, /offerSameSizeRef\.current\?\.\(key, upp, label\)/, "after a scale is chosen");
assert.match(canvas, /offerSameSizeRef\.current\?\.\(pa\.key, calibratedUpp/, "after a calibration");
assert.match(canvas, /localStorage\.setItem\(store, "1"\)/, "once per project");
assert.match(canvas, /via: "same_size", upp, bulk: true, bulk_first: i === 0, bulk_count: live\.length/, "one bulk scale_set");
assert.match(canvas, /sameSizeGenRef/, "cancelled on unmount or project switch");
assert.match(canvas, /nts:\s*ntsSheetsRef\.current/, "NTS sheets excluded");
assert.match(canvas, /MAX_UNCACHED_PDFS/, "caps uncached PDF fetches");
assert.match(canvas, /printed: printedScalesRef\.current/, "sheets printing several scales excluded");
assert.match(canvas, /!sameSizeUnconfirmed\(k, detectedScalesRef\.current\)\)/, "a sheet with no reading is stamped unconfirmed");
console.log("same-size scale offer: ok");
