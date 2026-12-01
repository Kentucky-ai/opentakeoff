import assert from "node:assert/strict";
import { canvasAssistantContext, publishAssistantContext, getAssistantContext, viewportNorm, calibrationState, scheduleSelection, publishScheduleSelection, getScheduleSelection } from "../frontend/src/lib/assistantContext.js";
import { newTurn, fromStored } from "../frontend/src/lib/assistantTurns.js";

const shapes = Array.from({ length: 12 }, (_, i) => ({ id: `room-${i}`, sheet_id: `floor-${i % 2}.pdf`, computed: { area_sf: 100 } }));
const ctx = canvasAssistantContext({ projectId: "maple", sheetId: "floor-0.pdf", sheetLabel: "A101",
  selectedIds: [...shapes.map((s) => s.id), "deleted-room"], shapes, activeConditionId: "condition-1", sequence: 42 });
assert.equal(ctx.selectedShapes.length, 8);
assert.equal(ctx.selectedShapeCount, 12, "partial selection context discloses the full selection count");
assert.deepEqual(ctx.selectedShapes[1], { shape_id: "room-1", sheet_id: "floor-1.pdf" });
assert.equal(JSON.stringify(ctx).includes("area_sf"), false, "selection never asserts a quantity");
assert.equal(ctx.sequence, 42);
assert.equal(canvasAssistantContext({ selectedIds: ["deleted-room"], shapes }).selectedShapes.length, 0);
assert.equal(canvasAssistantContext({ sequence: Infinity }).sequence, 0);
publishAssistantContext(ctx);
assert.equal(getAssistantContext().projectId, "maple");
publishAssistantContext(null);
assert.equal(getAssistantContext(), null, "leaving the canvas clears old selection context");
assert.equal(newTurn({ images: [{ thumb: "", name: "addendum.pdf" }] }).hadAttachments, true);
assert.equal(fromStored({ ask: "explain the addendum", had_attachments: true, images: [] }).hadAttachments, true,
  "reloaded PDF turns cannot be retried as text-only");
// 2026-10-17: labels, condition tags, the sheet's scale state, pending counts and the visible region ride along as hints
const labelled = canvasAssistantContext({ projectId: "maple", sheetId: "floor-0.pdf", selectedIds: ["r1"], activeConditionId: "c1",
  shapes: [{ id: "r1", sheet_id: "floor-0.pdf", label: "104 CORRIDOR", condition_id: "c1", origin: { reviewed: false }, computed: { area_sf: 9 } },
           { id: "r2", sheet_id: "floor-0.pdf", condition_id: "c1", origin: { reviewed: true } }],
  conditions: [{ id: "c1", finish_tag: "LVT-1" }], calibration: "unconfirmed", viewport: () => [0, 0, 0.5, 0.5] });
assert.deepEqual(labelled.selectedShapes[0], { shape_id: "r1", sheet_id: "floor-0.pdf", label: "104 CORRIDOR", condition: "LVT-1", pending: true });
assert.equal(labelled.activeConditionTag, "LVT-1");
assert.equal(labelled.calibration, "unconfirmed");
assert.equal(labelled.pendingOnSheet, 1);
assert.equal(labelled.shapesOnSheet, 2);
assert.deepEqual(labelled.viewport(), [0, 0, 0.5, 0.5]);
assert.equal(JSON.stringify(labelled).includes("area_sf"), false, "still no quantities");
assert.deepEqual(viewportNorm({ x: -500, y: -250, scale: 2 }, { clientWidth: 1000, clientHeight: 500 }, { w: 1000, h: 500 }), [0.25, 0.25, 0.75, 0.75]);
assert.equal(viewportNorm({ x: 0, y: 0, scale: 0 }, { clientWidth: 10, clientHeight: 10 }, { w: 10, h: 10 }), null);
assert.equal(calibrationState(0.05, { confirmed: true }), "confirmed");
assert.equal(calibrationState(0.05, { confirmed: false }), "unconfirmed");
assert.equal(calibrationState(0.05, undefined), "set");
assert.equal(calibrationState(0, undefined), "none");
// 2026-10-24: Point at a run: the snapped start, end and passing point ride along (at most three), none by default
assert.deepEqual(canvasAssistantContext({ runPoints: [[0.1, 0.2], [0.4, 0.25], [0.3, 0.22], [0.9, 0.9]] }).runPoints,
  [[0.1, 0.2], [0.4, 0.25], [0.3, 0.22]]);
assert.deepEqual(canvasAssistantContext({}).runPoints, []);
// A schedule row picked in the Schedules workspace rides with the next turn of the same project only, bounded.
const sel = scheduleSelection({ projectId: "maple", sheetId: "a.pdf#4", tableTitle: "DOOR SCHEDULE", rowKey: "D101", column: "HW SET".repeat(30) });
assert.equal(sel.row_key, "D101"); assert.equal(sel.column.length, 60);
assert.equal(scheduleSelection({ projectId: "maple", column: "A" }), null);
publishScheduleSelection(sel);
assert.equal(getScheduleSelection("maple").table_title, "DOOR SCHEDULE");
assert.equal(getScheduleSelection("oak"), null);
publishScheduleSelection(null);
assert.equal(getScheduleSelection("maple"), null);
console.log("Assistant context: bounded live selection references, source sheets, no quantities and clearing passed.");
