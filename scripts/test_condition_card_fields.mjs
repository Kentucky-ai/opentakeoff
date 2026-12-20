// The canvas condition card edits a condition's own waste % and keeps a decimal multiplier (trade check 2026-11-21:
// waste could only be changed in the docked materials editor; ×1.5 was cut to ×1 without a word).
import fs from "node:fs";
import assert from "node:assert/strict";
const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
// (the field is plumbing's WasteInput since the trade merges: out-of-range refused with a message, never clamped; it
// renders the label as its input's aria-label)
assert(/<WasteInput label=\{tx\("Condition waste percent"\)\}/.test(src), "the card has a waste % field");
assert(/<WasteInput label=\{tx\("Condition waste percent"\)\}[\s\S]{0,600}setFinishWaste\(String\(fraction \* 100\)\)/.test(src), "it writes through setFinishWaste (the condition's own waste)");
const panel = fs.readFileSync(new URL("../frontend/src/components/TakeoffsPanel.jsx", import.meta.url), "utf8");
assert(/export function WasteInput\(\{ name, label, saved, onSave, width \}\)[\s\S]{0,1200}aria-label=\{label\}/.test(panel), "WasteInput names its input");
assert(/aria-label=\{tx\("Multiplier — identical units"\)\}/.test(src), "the card has the multiplier");
assert(!/updateCond\(\{ multiplier: Math\.max\(1, parseInt/.test(src), "the multiplier is no longer truncated to a whole number");
// it reads through parseMultiplier (W4: the bounded rule; a decimal is still kept, scripts/test_condition_defaults.mjs)
assert(/parseMultiplier\(e\.target\.value, \{ count: aCond\.measure_kind === "count" \}\)/.test(src), "it reads through parseMultiplier");
console.log("condition card waste and multiplier: ok");

// Cut works on the active condition by default (a door cut out of a wall cut the ceiling and the trim under it too)
assert(/const \[eraseTarget,setEraseTarget\]=useState\("active"\)/.test(src), "Cut defaults to the active condition");
assert(/aria-label=\{tx\("Cut target"\)\} value=\{activeCond \? eraseTarget : "all"\}/.test(src), "with nothing active it reads All conditions");
console.log("cut defaults to the active condition: ok");
