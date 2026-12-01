// node scripts/test_keep_gate.mjs — Keep on a sheet with an unconfirmed agent-set scale is stopped up front with a
// Confirm (beta.2 2026-11-21: shapes turned solid, then the save failed 422 and Retry failed the same way).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { unconfirmedSheets, CONFIRM_SCALE_FIRST } from "../frontend/src/lib/keepGate.js";

let n = 0;
const list = [{ id: "a", sheet_id: "A1.pdf" }, { id: "b", sheet_id: "A1.pdf" }, { id: "c", sheet_id: "A2.pdf" }, { id: "d", sheet_id: "A3.pdf" }];
const scales = { "A1.pdf": 0.05, "A2.pdf": 0.05, "A3.pdf": 0 };
const origins = { "A1.pdf": { actor: "agent", confirmed: false }, "A2.pdf": { actor: "human", confirmed: true }, "A3.pdf": { confirmed: false } };
assert.deepEqual(unconfirmedSheets(list, scales, origins), ["A1.pdf"]); n++;          // unscaled A3 is a different refusal
assert.deepEqual(unconfirmedSheets(list.slice(2), scales, origins), []); n++;
assert.match(CONFIRM_SCALE_FIRST, /^Confirm this sheet's scale first/); n++;
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const body = canvas.slice(canvas.indexOf("function acceptBinderShapes"), canvas.indexOf("function acceptBinderShapes") + 1600);
assert.ok(body.indexOf("unconfirmedSheets(") > 0 && body.indexOf("unconfirmedSheets(") < body.indexOf("First-class correction record"),
  "the gate runs before anything is kept"); n++;
assert.ok(/stampScaleOrigin\(k, "confirm_agent_scale"\)/.test(body) && /acceptBinderShapes\(pendingList/.test(body), "Confirm confirms, then keeps"); n++;
console.log(`test_keep_gate: ${n} assertions passed`);
