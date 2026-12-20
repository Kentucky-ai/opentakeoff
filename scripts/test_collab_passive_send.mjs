// A teammate's canvas that did nothing writes nothing when someone else's work arrives (three-person run N3b,
// 2026-11-01). Sam drew two rects on Dana's CNC-1; Dana deleted CNC-1 (confirm) and undid it. Sam's canvas still held
// "CNC-1 is mine" from his rects, so once Dana's undo brought the condition back unsent, Sam's idle canvas auto-sent the
// estimate: model_setting, estimate_line, audit rows, decisions and the condition's committed_fp/committed_at, all as
// Sam Rivera. A claim ends when the condition leaves or when its work is all in the estimate (lib/autosend.js
// releasedByTeammates / pruneOwnConditions); the person who undid is the one whose canvas sends. The browser proof is
// the FIX6 three-person run.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { autoSendKey, ownedConditionIds, touchedConditions, releasedByTeammates, pruneOwnConditions } from "../frontend/src/lib/autosend.js";
import { dirtyConditionIds, stampCommitted } from "../frontend/src/lib/dirty.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const rect = (id, cond, area = 300) => ({ id, condition_id: cond, sheet_id: "p.pdf#13", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]], computed: { area_sf: area, perimeter_lf: 70 } });
const cnc = { id: "cnd-cnc1", finish_tag: "CNC-1", flooring_type: "carpet_tile", multiplier: 1 };
const samOps = new Set(["sam-1", "sam-2"]);
const isSam = (cid) => samOps.has(cid);
const isDana = (cid) => cid.startsWith("dana-");

t("a teammate's condition delete or restore ends this person's claim; their own echo and other kinds do not", () => {
  const own = new Set(["cnd-cnc1", "cnd-cpt1"]);
  assert.equal(releasedByTeammates(own, [{ kind: "condition", id: "cnd-cnc1", op: "delete", client_op_id: "sam-1" }], isSam), own, "own echo keeps the claim");
  assert.equal(releasedByTeammates(own, [{ kind: "condition", id: "cnd-cnc1", op: "update", client_op_id: "dana-1", fields: { color: "#f00" } }], isSam), own, "a teammate's recolour is not a delete");
  assert.equal(releasedByTeammates(own, [{ kind: "shape", id: "s9", op: "delete", client_op_id: "dana-1" }], isSam), own, "a shape op is not a condition delete");
  assert.equal(releasedByTeammates(own, [{ kind: "condition", id: "cnd-other", op: "delete", client_op_id: "dana-1" }], isSam), own, "unowned: unchanged object");
  const gone = releasedByTeammates(own, [{ kind: "condition", entity_id: "cnd-cnc1", op: "delete", client_op_id: "dana-1" }], isSam);
  assert.deepEqual([...gone], ["cnd-cpt1"]);
  assert.deepEqual([...own].sort(), ["cnd-cnc1", "cnd-cpt1"], "input is not mutated");
  const back = releasedByTeammates(own, [{ kind: "condition", id: "cnd-cnc1", op: "create", client_op_id: "dana-2" }], isSam);
  assert.deepEqual([...back], ["cnd-cpt1"], "a teammate's restore is theirs to send");
  assert.equal(releasedByTeammates(new Set(), [{ kind: "condition", id: "x", op: "delete" }], isSam).size, 0);
});

t("a claim lapses when the condition is gone or all its work is in the estimate; it holds while unsent", () => {
  const shapes = [rect("s1", "cnd-cnc1"), rect("s2", "cnd-cpt1")];
  const conds = [cnc, { ...cnc, id: "cnd-cpt1", finish_tag: "CPT-1" }];
  const own = new Set(["cnd-cnc1", "cnd-cpt1"]);
  assert.equal(pruneOwnConditions(own, conds, dirtyConditionIds(conds, shapes)), own, "both unsent: unchanged object");
  const sentByDana = stampCommitted(conds, shapes, [{ cond_ids: ["cnd-cpt1"] }], "now");
  assert.deepEqual([...pruneOwnConditions(own, sentByDana, dirtyConditionIds(sentByDana, shapes))], ["cnd-cnc1"], "a teammate's Send covered CPT-1");
  assert.deepEqual([...pruneOwnConditions(own, [conds[1]], dirtyConditionIds([conds[1]], shapes))], ["cnd-cpt1"], "CNC-1 deleted");
  assert.equal(pruneOwnConditions(new Set(), conds, new Set()).size, 0);
});

t("a stale claim no longer sends a teammate's later change in this person's name", () => {
  // Sam drew on CPT-1; Dana pressed Send (everything, Sam's rect included); later tester adds a room to CPT-1.
  const cpt = { ...cnc, id: "cnd-cpt1", finish_tag: "CPT-1" };
  const s1 = [rect("s1", "cnd-cpt1")];
  let own = new Set(["cnd-cpt1"]);
  const sent = stampCommitted([cpt], s1, [{ cond_ids: ["cnd-cpt1"] }], "now");
  own = pruneOwnConditions(own, sent, dirtyConditionIds(sent, s1));
  const s2 = [...s1, rect("s-terry", "cnd-cpt1", 120)];
  assert.equal(autoSendKey(ownedConditionIds(dirtyConditionIds(sent, s2), own), sent, s2), "", "a tester's room is a tester's to send");
});

t("N3b: Dana deletes CNC-1 holding Sam's rects and undoes it — Sam's canvas has nothing to send, Dana's does", () => {
  const before = [rect("shp-a", "cnd-cnc1"), rect("shp-b", "cnd-cnc1")];
  // Sam's canvas: his two draws claimed CNC-1
  const samDraws = [{ kind: "shape", id: "shp-a", op: "create", fields: { condition_id: "cnd-cnc1" } }, { kind: "shape", id: "shp-b", op: "create", fields: { condition_id: "cnd-cnc1" } }];
  let samOwn = touchedConditions(samDraws, new Map(before.map((s) => [s.id, s])));
  assert.deepEqual([...samOwn], ["cnd-cnc1"]);
  // Dana's confirmed delete reaches Sam (one packet: the takeoffs and the condition)
  const del = [{ kind: "shape", id: "shp-a", op: "delete", client_op_id: "dana-d1" }, { kind: "shape", id: "shp-b", op: "delete", client_op_id: "dana-d2" },
    { kind: "condition", id: "cnd-cnc1", op: "delete", client_op_id: "dana-d3" }];
  samOwn = releasedByTeammates(samOwn, del, isSam);
  samOwn = pruneOwnConditions(samOwn, [], new Set());
  // Dana's undo: the condition and both rects come back, unsent (Sam's second rect never reached the estimate)
  const undo = [{ kind: "condition", id: "cnd-cnc1", op: "create", client_op_id: "dana-u1", fields: { ...cnc } },
    { kind: "shape", id: "shp-a", op: "create", client_op_id: "dana-u2", fields: before[0] }, { kind: "shape", id: "shp-b", op: "create", client_op_id: "dana-u3", fields: before[1] }];
  samOwn = releasedByTeammates(samOwn, undo, isSam);
  const conds = [cnc];
  const dirty = dirtyConditionIds(conds, before);
  assert.ok(dirty.has("cnd-cnc1"), "the restored condition is unsent");
  samOwn = pruneOwnConditions(samOwn, conds, dirty);
  assert.equal(autoSendKey(ownedConditionIds(dirty, samOwn), conds, before), "", "Sam's idle canvas sends nothing");
  // Dana's canvas: the undo is HER outgoing ops, so the condition is hers to send — and her echo keeps the claim
  let danaOwn = touchedConditions(undo, new Map(before.map((s) => [s.id, s])));
  danaOwn = releasedByTeammates(danaOwn, undo, isDana);
  danaOwn = pruneOwnConditions(danaOwn, conds, dirty);
  assert.ok(autoSendKey(ownedConditionIds(dirty, danaOwn), conds, before).startsWith("cnd-cnc1:"), "Dana's canvas sends the restore");
});

t("the same delete and undo arriving in ONE packet still leave the restore to Dana", () => {
  const samOwn = releasedByTeammates(new Set(["cnd-cnc1"]), [{ kind: "condition", id: "cnd-cnc1", op: "delete", client_op_id: "dana-d" }, { kind: "condition", id: "cnd-cnc1", op: "create", client_op_id: "dana-u" }], isSam);
  assert.equal(samOwn.size, 0);
});

t("an undo that restores a condition that was in the estimate is the undoer's to send, even though it reads clean", () => {
  // tester sent CNC-8 (699 SF), deleted it (his canvas sent the removal: the scope item read "no takeoff yet"), undid.
  const c8 = { ...cnc, id: "cnd-c8", finish_tag: "CNC-8" };
  const s8 = [rect("s8", "cnd-c8", 699)];
  const restored = stampCommitted([c8], s8, [{ cond_ids: ["cnd-c8"] }], "then");   // the record as it was before the delete
  const dirty = dirtyConditionIds(restored, s8);
  assert.equal(dirty.size, 0, "the restored record carries its old send stamp");
  assert.equal(autoSendKey(dirty, restored, s8), "", "without `restored` nobody sends and the estimate stays empty");
  const terry = autoSendKey(ownedConditionIds(dirty, new Set()), restored, s8, [], ["cnd-c8"]);
  assert.equal(terry, "cnd-c8:restored", "a tester's canvas (the undoer) sends it back");
  assert.equal(autoSendKey(ownedConditionIds(dirty, new Set()), restored, s8), "", "a teammate's canvas holds no restore list: nothing");
  assert.equal(autoSendKey(new Set(), [], s8, [], ["cnd-c8"]), "", "deleted again: nothing to restore");
  const moved = [...s8, rect("s8b", "cnd-c8", 50)];
  const both = autoSendKey(dirtyConditionIds(restored, moved), restored, moved, [], ["cnd-c8"]);
  assert.equal(both.split("\n").length, 1, "an unsent edit on it already sends it: listed once");
  assert.ok(both.startsWith("cnd-c8:") && !both.endsWith(":restored"));
});

t("the canvas wires both: the live-ops fold-in releases, an effect prunes on every claim/condition change", () => {
  const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  const sub = src.slice(src.indexOf('sync.subscribe("*"'), src.indexOf('sync.subscribe("status"'));
  assert.match(sub, /setOwnConds\(\(have\) => releasedByTeammates\(have, ops, sync\.isOwn\)\)/, "teammates' condition deletes/restores end the claim");
  assert.match(src, /if \(!collabModeRef\.current \|\| !hydrated\.current\) return;\n\s*setOwnConds\(\(have\) => pruneOwnConditions\(have, conditions, dirtyConds\)\);\n\s*\}, \[conditions, dirtyConds, ownConds\]\)/,
    "stale claims lapse once hydrated, re-checked when a claim is added");
  const restore = src.slice(src.indexOf("function restoreDeletedConditions(e)"), src.indexOf("async function deleteCondition(cid)"));
  assert.match(restore, /e\.before\.conditions\.filter\(\(b\) => del\.has\(b\.id\) && b\.committed_fp\)/, "the undo marks the restored, previously sent conditions");
  assert.match(restore, /setRestoredUnsent\(/);
  assert.match(src, /autoSendKey\(collabModeRef\.current \? ownedConditionIds\(dirtyConds, ownConds\) : dirtyConds, conditions, shapes, removedUnsent, restoredUnsent\)/);
  // a send clears the restores that landed; one the server's reply does not name stays owed (bug 79)
  assert.match(src, /setRestoredUnsent\(\(ids\) => ids\.filter\(\(x\) => !restoredUnsent\.includes\(x\) \|\| notLanded\.includes\(x\)\)\);/, "a send clears them");
});

console.log(`collab passive send: ${pass} checks passed`);
