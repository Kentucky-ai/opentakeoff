// Openings on a linear run keep the condition's rise / drop (Linear tool check 2026-12-16). The openings box wrote
// origin.derived = { openings_lf } on an ordinary run, and linearVerticalFt dropped the legs of any run with an
// origin.derived: a 13.23 LF plan run with a 6.56 ft rise (19.79 LF) read 11.23 with "2" typed, not 17.79, and 13.23 again
// once the openings were set back to 0 (the box left origin.derived = {}). Only a run derived from other takeoff (a base
// from a room, a transition) is floor-level by construction; the box keeps an ordinary run's openings on origin.openings.
import { test } from "node:test";
import assert from "node:assert/strict";
import { computeShapeMetrics, isDerivedRun, linearVerticalFt, runOpeningsLf, runOpeningsText, runOriginWithOpenings, parseOpenings }
  from "../frontend/src/lib/shapeMetrics.js";
import { requireSimpleRunCut, copyManualShape } from "../frontend/src/lib/manualTakeoff.js";

const DIMS = { w: 1000, h: 800 };
const UPP = 0.05;   // 20 px per foot
const run = { id: "r", measure_role: "linear", verts_norm: [[0.1, 0.1], [0.1 + 13.23 * 20 / 1000, 0.1]] };   // 13.23 LF plan
const cond = { rise_ft: 6.56 };
const lf = (s) => +computeShapeMetrics(s, DIMS, UPP, cond).perimeter_lf.toFixed(2);
const typed = (s, text) => ({ ...s, origin: runOriginWithOpenings(s, parseOpenings(text, { linear: true }).lf, text) });

test("the repro: openings come off the plan, the rise stays, and 0 gives the rise back", () => {
  assert.equal(lf(run), 19.79);
  const two = typed(run, "2");
  assert.equal(lf(two), 17.79);
  assert.equal(two.origin.derived, undefined, "openings never mark the run derived");
  assert.deepEqual(two.origin.openings, { lf: 2, text: "2", by: "hand" });
  assert.equal(runOpeningsLf(two), 2);
  assert.equal(runOpeningsText(two), "2");
  const zero = typed(two, "0");
  assert.equal(lf(zero), 19.79);
  assert.deepEqual(zero.origin, {});
  assert.equal(lf(typed(run, "2@3")), 13.79);
});

test("runs saved by the old box count their rise again", () => {
  // cleared openings left an empty origin.derived
  assert.equal(lf({ ...run, origin: { derived: {} } }), 19.79);
  // openings saved on origin.derived still come off, and the rise still goes on
  const old = { ...run, origin: { method: "manual", derived: { openings_lf: 2, openings_by: "hand", openings_text: "2" } } };
  assert.equal(lf(old), 17.79);
  assert.deepEqual(linearVerticalFt(old, cond), { rise: 6.56, drop: 0 });
  assert.equal(runOpeningsText(old), "2");
  // the next edit moves them off origin.derived
  const moved = typed(old, "3");
  assert.deepEqual(moved.origin, { method: "manual", openings: { lf: 3, text: "3", by: "hand" } });
  assert.equal(lf(moved), 16.79);
});

test("a derived run (a base from a room, a transition) still never takes a leg, and keeps its stated doors", () => {
  const base = { ...run, origin: { method: "mcp_agent_v1", derived: { from_shape_id: "room-1", openings_lf: 3 } } };
  const transition = { ...run, origin: { derived: { between_shape_ids: ["a", "b"], length_lf: 13.23 } } };
  const linked = { ...run, origin: { method: "derive_transitions_v1", derived: { link_version: 1, source_shape_ids: ["a", "b"] } } };
  assert.ok(isDerivedRun(base) && isDerivedRun(transition) && isDerivedRun(linked));
  assert.ok(!isDerivedRun(run) && !isDerivedRun({ origin: { derived: {} } }) && !isDerivedRun({ origin: { derived: { openings_lf: 2 } } }));
  assert.equal(lf(base), 10.23);
  assert.equal(lf(transition), 13.23);
  assert.equal(lf(linked), 13.23);
  // the box on a derived base edits the doors derive_base stated, where they always were
  const edited = typed(base, "2@3");
  assert.deepEqual(edited.origin.derived, { from_shape_id: "room-1", openings_lf: 6, openings_by: "hand", openings_text: "2@3" });
  assert.equal(edited.origin.openings, undefined);
  assert.equal(lf(edited), 7.23);
});

test("a run with typed openings still refuses a blind cut and copies them along", () => {
  const two = typed(run, "2");
  assert.throws(() => requireSimpleRunCut(two), /openings/);
  assert.deepEqual(copyManualShape(two).origin, { openings: { lf: 2, text: "2", by: "hand" } });
});
