// node scripts/test_view3d_gate.mjs — the 3D button on a sheet whose scale the agent set and nobody confirmed asks for the
// confirm (with a Confirm button), not for a scale (demo 2026-11-21).
import assert from "node:assert/strict";
import { view3dGate, CONFIRM_3D, NO_SCALE_3D } from "../frontend/src/lib/view3dGate.js";

assert.deepEqual(view3dGate({ upp: 0.0556, rawUpp: 0.0556, origin: { confirmed: true } }), { ok: true });
assert.deepEqual(view3dGate({ upp: null, rawUpp: 0.0556, origin: { actor: "agent", confirmed: false } }),
  { ok: false, confirm: true, message: CONFIRM_3D });
assert.deepEqual(view3dGate({ upp: null, rawUpp: undefined, origin: undefined }), { ok: false, confirm: false, message: NO_SCALE_3D });
assert.deepEqual(view3dGate({ upp: null, rawUpp: 0.0556, origin: { confirmed: true } }), { ok: false, confirm: false, message: NO_SCALE_3D });
assert.ok(!CONFIRM_3D.includes("Set the sheet scale"));
console.log("test_view3d_gate: 5 assertions passed");
