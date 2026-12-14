// Field report 2026-12-05: the canvas Scale menu showed 3/32" = 1'-0" while AI takeoff said the sheet had no confirmed
// scale, and the run's "Set the scale" did nothing. A run now writes the canvas's picked scale before it starts, and
// "Set the scale" arms the scale tool on the open canvas. Fictional sheet names.
import assert from "node:assert/strict";
const listeners = {};
globalThis.window = { addEventListener: (t, f) => { (listeners[t] ||= []).push(f); }, removeEventListener() {},
  dispatchEvent: (e) => { for (const f of listeners[e.type] || []) f(e); return true; } };
globalThis.CustomEvent = class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
const { canvasScales, pushCanvasScales, requestCalibrate } = await import("../frontend/src/lib/assistantContext.js");

assert.deepEqual(canvasScales("p1"), {}, "no canvas open: nothing held");
window.addEventListener("otp:canvas-scales", (e) => {
  if (e.detail.projectId !== "p1") return;
  e.detail.scales = { "set.pdf#7": { upp: 0.074, label: "3/32\" = 1'-0\"", confirmed: true },
                      "set.pdf": { upp: 0.0278, label: "1/4\" = 1'-0\"", confirmed: true },
                      "set.pdf#9": { upp: 0.0278, label: "1/4\" = 1'-0\"", confirmed: false } };
});
const sent = [];
const done = await pushCanvasScales("p1", ["set.pdf#7", "set.pdf#1", "set.pdf#8", "set.pdf#9"], async (pid, sid, label) => sent.push([sid, label]));
assert.deepEqual(done, ["set.pdf#7", "set.pdf#1"], "a picked scale is written; page one matches bare; unscaled and unconfirmed are not");
assert.deepEqual(sent[0], ["set.pdf#7", "3/32\" = 1'-0\""]);
assert.deepEqual(await pushCanvasScales("p2", ["set.pdf#7"], async () => assert.fail("other project")), []);
assert.deepEqual(await pushCanvasScales("p1", ["set.pdf#7"], async () => { throw new Error("offline"); }), [], "a refused write is not counted");

assert.equal(requestCalibrate("p1", "set.pdf#7"), false, "no canvas: the caller navigates with ?calibrate=1");
window.addEventListener("otp:arm-calibrate", (e) => { if (e.detail.projectId === "p1") e.detail.handled = true; });
assert.equal(requestCalibrate("p1", "set.pdf#7"), true, "an open canvas arms the scale tool");
console.log("Canvas scale handoff: picked scales reach the run, Set the scale arms the tool: passed.");
