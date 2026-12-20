// Copy to another sheet whose scale is only suggested (live test 56): the copy stops with a coded error the canvas turns
// into an offer to confirm / use that scale; the scale chip says "unconfirmed" in words; a calibrated scale that is not
// exactly standard reads "≈ …" on the chip; and Calibrate's own line is not overwritten by a stale "confirmed scale" warning.
// Run: node scripts/test_copy_destination_scale.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { copyManualShape, placePhysicalCopies, destinationScaleOffer } from "../frontend/src/lib/manualTakeoff.js";
import { chipScaleText } from "../frontend/src/lib/scaleCheck.js";
import { STANDARD_SCALES } from "../frontend/src/lib/sheets.js";

const quarter = STANDARD_SCALES.find((s) => s.label.startsWith("1/4"));
const src = { w: 1000, h: 800, units_per_px: quarter.upp, scale_origin: { confirmed: true } };
const room = { sheet_id: "a", condition_id: "c1", measure_role: "floor_area", verts_norm: [[.1, .1], [.2, .1], [.2, .2], [.1, .2]] };
const copied = copyManualShape(room, src);

// 1. a destination whose scale is set but unconfirmed: coded error, and the offer is the Scale menu's confirm
const unconfirmed = { w: 1000, h: 800, units_per_px: quarter.upp, scale_origin: { confirmed: false, via: "same_size" } };
let err;
try { placePhysicalCopies([copied], "b", unconfirmed); } catch (e) { err = e; }
assert.equal(err?.code, "destination_scale");
assert.equal(err.status, "unconfirmed");
assert.equal(err.sheet_id, "b");
assert.doesNotMatch(err.message, /Load and calibrate/);
assert.deepEqual(destinationScaleOffer({ upp: quarter.upp, origin: unconfirmed.scale_origin }), { kind: "confirm", upp: quarter.upp });
// once confirmed, the same copy places at its physical size
const placed = placePhysicalCopies([copied], "b", { ...unconfirmed, scale_origin: { confirmed: true } });
assert.equal(placed.length, 1);
assert.equal(placed[0].sheet_id, "b");

// 2. no scale, one read off the sheet: coded error, offer "Use …"
err = null;
try { placePhysicalCopies([copied], "b", { w: 1000, h: 800 }); } catch (e) { err = e; }
assert.equal(err?.code, "destination_scale");
assert.equal(err.status, "missing");
assert.deepEqual(destinationScaleOffer({ detected: { upp: quarter.upp, label: quarter.label } }), { kind: "use", upp: quarter.upp, label: quarter.label, ai: false });
// nothing to offer: no suggestion at all, or a scale already confirmed
assert.equal(destinationScaleOffer({}), null);
assert.equal(destinationScaleOffer({ upp: quarter.upp, origin: { confirmed: true } }), null);

// 3. the chip: an exact standard names itself; a calibrated scale 0.3% off reads approximately, not as the old label
assert.equal(chipScaleText(quarter.upp, STANDARD_SCALES, { via: "calibrate" }), quarter.label);
assert.equal(chipScaleText(quarter.upp * 1.003, STANDARD_SCALES, { via: "calibrate" }), `≈ ${quarter.label}`);
assert.equal(chipScaleText(quarter.upp * 1.003, STANDARD_SCALES, { via: "standard_select" }), quarter.label);

// 4. the canvas wiring
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
assert.match(canvas, /if \(offerCopyScale\(error, \(\) => pasteRef\.current\?\.\(offset\)\)\) return;/, "paste offers the suggested scale");
assert.match(canvas, /if\(offerCopyScale\(error,\(\)=>dropZoneRef\.current\?\.\(p\)\)\)return;/, "placing a copy offers the suggested scale");
assert.match(canvas, /onSelect: \(\) => confirmSheetScale\(focusPanel\.key\)/, "the Scale menu and the copy offer share one confirm");
assert.match(canvas, /className="cv-scale-unconfirmed">\{tx\("unconfirmed"\)\}/, "the chip says unconfirmed in words");
assert.doesNotMatch(css, /data-confirmed="false"\] \.cv-tile-text b::after/, "no bare ? for an unconfirmed scale");
assert.match(css, /\[data-topbar\] \.cv-scale-chip\[data-state="set"\]\[data-confirmed="false"\] \.cv-tile \{ color: var\(--c-warning\); \}/,
  "the top bar's green set-scale colour no longer hides the unconfirmed warning");
assert.match(canvas, /scaleToldRef\.current\.add\(pa\.key\);/, "Calibrate reports its own change");
assert.match(canvas, /if \(\[\.\.\.changed\]\.every\(\(k\) => told\.has\(k\)\)\) return;/, "the scale-change line stays quiet after Calibrate");
assert.match(canvas, /const unresolved = \[\.\.\.changed\]\.some\(\(k\) => resolveCalibration\(calibrationFor\(k\)\)\.status === "unconfirmed"\);/,
  "the confirmed-scale warning only while a sheet is still unconfirmed");
console.log("copy to a sheet with a suggested scale: coded refusal, confirm/use offer, unconfirmed chip, calibrated chip, quiet calibrate passed");
