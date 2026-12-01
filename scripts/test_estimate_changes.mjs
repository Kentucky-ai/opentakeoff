// The assistant's pending estimate changes as the Keep / Dismiss card shows them (frontend/src/lib/estimateChanges.js),
// and the chat link that carries them (lib/assistantTurns turnLinks): an agent's estimate write was saved but could be
// neither kept nor dismissed once the project's proposal panel was removed (e2e estimate-proposals).
import { test } from "node:test";
import assert from "node:assert/strict";
import { changeLines, pendingGroups, reviewArgs } from "../frontend/src/lib/estimateChanges.js";
import { turnLinks } from "../frontend/src/lib/assistantTurns.js";

const rows = [
  { id: "p1", group_id: "g1", status: "pending", summary: "LVT-1 area", command: { fields: { area_sf: 44 } }, before_data: { area_sf: 10 } },
  { id: "p2", group_id: "g1", status: "pending", summary: "LVT-1 perimeter", command: { fields: { perimeter_lf: 30 } }, before_data: {} },
  { id: "p3", group_id: "g2", status: "pending", summary: "Labor rate", command: { fields: { rate: 55 } }, before_data: { rate: 50 } },
  { id: "p4", group_id: "g3", status: "accepted", summary: "done" },
];

test("pending changes group by the agent turn; a reply's ids narrow to its own turns", () => {
  assert.deepEqual(pendingGroups(rows).map((g) => [g.id, g.rows.map((r) => r.id)]), [["g1", ["p1", "p2"]], ["g2", ["p3"]]]);
  assert.deepEqual(pendingGroups(rows, ["p3"]).map((g) => g.id), ["g2"]);
  assert.deepEqual(pendingGroups(rows, ["p4"]), [], "already reviewed: nothing waits");
});

test("each change in words, before → after", () => {
  assert.deepEqual(changeLines(rows[0]), [{ name: "area", before: "10", after: "44" }]);
  assert.deepEqual(changeLines(rows[1]), [{ name: "perimeter", before: "none", after: "30" }]);
  // dotted paths read the nested record (regression: "area: none → 30" for an area that was 10)
  assert.deepEqual(changeLines({ command: { fields: { "measure.area_sf": 30 } }, before_data: { measure: { area_sf: 10 } } }),
    [{ name: "area", before: "10", after: "30" }]);
});

test("a whole turn is reviewed as one; a row alone is partial", () => {
  const [g1] = pendingGroups(rows);
  assert.deepEqual(reviewArgs(g1), ["p1", ["p1", "p2"], false]);
  assert.deepEqual(reviewArgs(g1, [g1.rows[1]]), ["p2", ["p2"], true]);
});

test("one card per project in a reply, with every proposal id", () => {
  const turn = { steps: [{ link: { kind: "estimate_proposals", project_id: "x", proposal_ids: ["p1"] } },
    { link: { kind: "estimate_proposals", project_id: "x", proposal_ids: ["p2", "p1"] } }] };
  assert.deepEqual(turnLinks(turn), [{ kind: "estimate_proposals", project_id: "x", proposal_ids: ["p1", "p2"] }]);
});

test("an agent area write reads as one change: its decision-log entry is not a row, and rides with the change", () => {
  // what one MCP scope-measure write saves (backend test_estimate_changes_link: exactly these two proposals)
  const turn = [
    { id: "d1", group_id: "t", status: "pending", command: { kind: "decision", id: "decision-1", fields: { record: { target: "scope_measure", id: "s1", fields: { area_sf: 30 } } } } },
    { id: "m1", group_id: "t", status: "pending", command: { kind: "scope_item", id: "s1", fields: { "measure.area_sf": 30 } }, before_data: { measure: { area_sf: 10 } } },
  ];
  const [g] = pendingGroups(turn);
  assert.deepEqual(g.rows.map((r) => r.id), ["m1"], "one row to review");
  assert.deepEqual(reviewArgs(g), ["m1", ["d1", "m1"], false], "keeping it keeps its log entry too");
  assert.deepEqual(pendingGroups(turn, ["d1"]).length, 1, "a reply naming only the log entry still finds its turn");

  // two changes in a turn: one row alone takes only its own log entry
  const two = [...turn,
    { id: "d2", group_id: "t", status: "pending", command: { kind: "decision", id: "decision-2", fields: { record: { id: "s2" } } } },
    { id: "m2", group_id: "t", status: "pending", command: { kind: "scope_item", id: "s2", fields: { "measure.area_sf": 5 } } }];
  const [g2] = pendingGroups(two);
  assert.deepEqual(g2.rows.map((r) => r.id), ["m1", "m2"]);
  assert.deepEqual(reviewArgs(g2, [g2.rows[1]]), ["m2", ["m2", "d2"], true]);
  // a turn of log entries only still shows them
  assert.deepEqual(pendingGroups([turn[0]])[0].rows.map((r) => r.id), ["d1"]);
});
