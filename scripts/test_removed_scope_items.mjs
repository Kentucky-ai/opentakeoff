// A condition deleted on the canvas after it was sent leaves the estimate on "Bring in" even when the canvas never got to
// send the removal (frontend/src/lib/dirty.js removedScopeItems): deleted, then the canvas closed within the auto-send's
// settle, its 2 EA hardware set stayed priced in the bid ($1,046.58) and nothing read unsent (doors trade check 2026-11-21).
import assert from "node:assert/strict";
import { removedScopeItems } from "../frontend/src/lib/dirty.js";

const si = (id, tag, measure) => ({ id, finish_tag: tag, measure });
const model = { scope_items: [
  si("SI-hw", "HW-SET-1", { source: "canvas", count: 15 }),          // its condition is on the canvas
  si("SI-tmp", "TMP-1", { source: "canvas", count: 2 }),             // deleted on the canvas: still priced
  si("SI-sf", "gl sf 01", { source: "canvas", area_sf: 259 }),       // tag identity: GL-SF-01 maps to it
  si("SI-doc", "WD-9", { source: "extracted", count: 3 }),           // read off the documents, not the canvas's to remove
  si("SI-done", "OLD-1", { source: "canvas" }),                      // already cleared: nothing priced from the canvas
  si("SI-link", "RENAMED", { source: "canvas", count: 4 }),          // linked explicitly by a condition with another tag
] };
const conditions = [{ id: "c1", finish_tag: "HW-SET-1" }, { id: "c2", finish_tag: "GL-SF-01" }, { id: "c3", finish_tag: "X-1", scope_item_id: "SI-link" }];
assert.deepEqual(removedScopeItems(model, conditions), [{ id: "SI-tmp", tag: "TMP-1", removed: true }]);
assert.deepEqual(removedScopeItems(null, conditions), []);
assert.equal(removedScopeItems(model, [...conditions, { id: "c4", finish_tag: "tmp 1" }]).length, 0);

// a deleted schedule condition's lines with no quantity (CT from a finish schedule, tester 2026-12-15): the measure is
// empty, so only the server can say the canvas made it (priced estimate `canvas_orphans`); still in the model and
// claimed by no condition, it is owed to the estimate as a removal
const withCt = { scope_items: [...model.scope_items, si("SI-ct", "CT", { source: "extracted" })] };
const orphans = [{ id: "SI-ct", tag: "CT" }, { id: "SI-gone", tag: "GONE" }, { id: "SI-tmp", tag: "TMP-1" }];
assert.deepEqual(removedScopeItems(withCt, conditions, orphans),
  [{ id: "SI-tmp", tag: "TMP-1", removed: true }, { id: "SI-ct", tag: "CT", removed: true }]);
// a condition named CT again (the undo) claims it: nothing owed
assert.deepEqual(removedScopeItems(withCt, [...conditions, { id: "c5", finish_tag: "ct" }], orphans),
  [{ id: "SI-tmp", tag: "TMP-1", removed: true }]);
console.log("removed scope items ok");
