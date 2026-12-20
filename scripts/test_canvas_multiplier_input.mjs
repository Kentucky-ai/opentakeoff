// The condition multiplier on the canvas commits on blur / Enter, never per keystroke (trade check, electrical,
// 2026-11-21): saved on every change and coerced to 1 when empty, clearing the box to type 3 saved ×1, the box
// re-rendered "1", and the 3 made it ×13 — a silent ×13 on the bid. Browser-checked; this pins the source.
// Run: node scripts/test_canvas_multiplier_input.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const at = src.indexOf('aria-label={tx("Multiplier — identical units")}');
assert(at > 0, "found the multiplier input");
const tag = src.slice(src.lastIndexOf("<input", at), src.indexOf("/>", at));
assert(!/onChange=/.test(tag), "no save per keystroke");
assert(/onBlur=/.test(tag) && /defaultValue=/.test(tag), "the typed value is committed on blur");
// the rule (a count: whole units 1..500) is lib/numericInput.js parseMultiplier, pinned in scripts/test_condition_defaults.mjs
assert(/parseMultiplier\(e\.target\.value, \{ count: aCond\.measure_kind === "count" \}\)/.test(tag), "the box reads through the one multiplier rule");
assert(/if \(r\.error\) \{ e\.target\.value = String\(aCond\.multiplier \|\| 1\); setCommitMsg\(/.test(tag), "anything it refuses puts the saved value back, and says why");
assert(/key=\{`mult-\$\{aCond\.id\}-\$\{aCond\.multiplier \|\| 1\}`\}/.test(tag), "keyed by the saved value, so an undo shows");
console.log("canvas multiplier input: ok");
