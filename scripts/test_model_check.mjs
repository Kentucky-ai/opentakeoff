// The Floors & Rooms and HVAC cards open ready to run, with a note, when looking up the sheet's last run fails (live test
// 2026-12-14: the Floors & Rooms card opened on a red "Could not check the sheet"); a failed run is still a failure.
// The AI takeoff launcher says why no sheet is offered. Run: node scripts/test_model_check.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { checkFailed } from "../frontend/src/lib/modelCheck.js";

const s = checkFailed({ status: 503, detail: { message: "The Floors & Rooms model could not be reached just now." } }, "fallback");
assert.equal(s.state, "not_started", "the card offers the run, not a red failure");
assert.equal(s.check_failed, true);
assert.equal(s.message, "The Floors & Rooms model could not be reached just now. You can still run it on this sheet.");
assert.equal(checkFailed({}, "The model couldn't be reached.").message, "The model couldn't be reached. You can still run it on this sheet.");
for (const f of ["FloorModelPanel.jsx", "HvacModelPanel.jsx"]) {
  const src = readFileSync(new URL(`../frontend/src/components/${f}`, import.meta.url), "utf8");
  assert.match(src, /else if \(!submit && !ACTIVE\.has\(lastState\.current\)\) setStatus\(checkFailed\(/, `${f}: only an opening check, never a running job's poll`);
  assert.match(src, /else setError\(plainError\(e,/, `${f}: a failed run is still said as a failure`);
}
const launcher = readFileSync(new URL("../frontend/src/components/AiTakeoffLauncher.jsx", import.meta.url), "utf8");
assert.match(launcher, /scope\.why_none \|\|/, "the launcher says why no sheet is offered");
console.log("model check ok");
