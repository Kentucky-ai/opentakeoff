// Reviewed schedule room mappings attach only to flooring conditions of the active work package, and the count the
// canvas reports is the rooms actually kept. Regression: on a General project the schedule import created typed
// "general" conditions, attached nothing, and still said "retained 4 reviewed room mappings for Propose rooms".
import { test } from "node:test";
import assert from "node:assert/strict";
import { attachScheduleRooms } from "../frontend/src/lib/scheduleRooms.js";

const rooms = [
  { number: "101", finish_tags: ["CPT-1", "RB-1"], source_sheet: "A1" },
  { number: "102", finish_tags: ["VCT 1"], source_sheet: "A1" },
  { number: "104", finish_tags: ["SC-1"], source_sheet: "A1" },
];

test("typed-trade conditions take no rooms and the kept count is zero", () => {
  const conds = [{ id: "a", finish_tag: "CPT-1", trade: "general" }, { id: "b", finish_tag: "VCT-1", trade: "general" }];
  const r = attachScheduleRooms(conds, rooms, { sourceSheet: "A1" });
  assert.equal(r.kept, 0);
  assert.ok(r.conditions.every((c) => !c.schedule_rooms));
});

test("flooring conditions take their rooms by normalised tag; each room counts once", () => {
  const conds = [{ id: "a", finish_tag: "CPT1", flooring_type: "carpet" }, { id: "b", finish_tag: "RB-1", flooring_type: "base" },
    { id: "c", finish_tag: "VCT-1", flooring_type: "vct" }, { id: "d", finish_tag: "SC-1", work_package_id: "other" }];
  const r = attachScheduleRooms(conds, rooms, { sourceSheet: "A1", workPackageId: "" });
  assert.equal(r.kept, 2);   // 101 (on two conditions) and 102; 104's condition is another package's
  assert.deepEqual(r.conditions.map((c) => (c.schedule_rooms || []).map((x) => x.number)), [["101"], ["101"], ["102"], []]);
});

test("a re-import replaces that sheet's rooms and keeps other sheets'", () => {
  const conds = [{ id: "a", finish_tag: "CPT-1", schedule_rooms: [{ number: "9", source_sheet: "A1" }, { number: "201", source_sheet: "A2" }] }];
  const r = attachScheduleRooms(conds, rooms, { sourceSheet: "A1" });
  assert.deepEqual(r.conditions[0].schedule_rooms.map((x) => x.number), ["201", "101"]);
  assert.equal(attachScheduleRooms(conds, [], {}).conditions, conds);
});
