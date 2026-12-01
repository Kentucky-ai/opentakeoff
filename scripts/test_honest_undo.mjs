// Node tests for lib/honestUndo.js — your undo never erases a teammate's later change (collab per-user undo).
// Run: node scripts/test_honest_undo.mjs — exits non-zero on failure.
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";
import { shapeFace, recordForeign, revertIds, stampEntry, teammateChanges, withoutShapes, skippedMessage } from "../frontend/src/lib/honestUndo.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const eq = (a, b, name) => ok(JSON.stringify(a) === JSON.stringify(b), name, `\n    got  ${JSON.stringify(a)}\n    want ${JSON.stringify(b)}`);

const sq = (x) => [[x, 0], [x + 0.1, 0], [x + 0.1, 0.1], [x, 0.1]];
const a = { id: "a", sheet_id: "s1", condition_id: "c1", verts_norm: sq(0) };
const b = { id: "b", sheet_id: "s1", condition_id: "c1", verts_norm: sq(0.5) };

console.log("1. the face ignores server bookkeeping");
ok(shapeFace({ ...a, computed: { area_sf: 1 } }) === shapeFace({ ...a, computed: { area_sf: 9 }, quantity_status: {} }), "computed/quantity_status ignored");
ok(shapeFace(a) !== shapeFace({ ...a, verts_norm: sq(0.2) }), "geometry counts");
ok(shapeFace(null) === null, "absent is null");

console.log("2. foreign writers come from the live channel");
const foreign = new Map();
recordForeign(foreign, [
  { kind: "shape", id: "a", actor: "Dana Estimator", actor_kind: "user", seq: 12, client_op_id: "theirs" },
  { kind: "shape", id: "b", actor: "me", actor_kind: "user", seq: 13, client_op_id: "mine" },
  { kind: "shape", id: "z", actor: "system:refresh", actor_kind: "system", seq: 14 },
  { kind: "shape", id: "y", actor: "agent:mcp", actor_kind: "agent", on_behalf_of: "Dana", seq: 15 },
], (id) => id === "mine");
eq(foreign.get("shape:a"), { by: "Dana Estimator", seq: 12 }, "a teammate's op is remembered");
ok(!foreign.has("shape:b"), "our own echo is not foreign");
ok(!foreign.has("shape:z"), "system bookkeeping is nobody's edit");
eq(foreign.get("shape:y").by, "Assistant for Dana", "an assistant names its person");
recordForeign(foreign, [{ kind: "shape", id: "a", client_op_id: "mine2", seq: 16 }], (id) => id === "mine2");
// (This used to assert the teammate entry was dropped. That erased Dana's protection from MY older undo entries —
// see 2b. An entry recorded after her change still undoes freely: its seenSeq is past her seq.)
eq(foreign.get("shape:a"), { by: "Dana Estimator", seq: 12 }, "a later own write keeps the teammate's latest change on record");

console.log("2b. my own echo never erases a teammate's change from my older undo entries");
{
  const f = new Map(), isOwn = (id) => id === "mine-2";
  const x0 = { id: "X", sheet_id: "s", verts_norm: [[0, 0], [1, 0], [1, 1]] };
  const drew = stampEntry({ kind: "add", revert: { type: "delete", ids: ["X"] } }, [x0], 5);   // I drew X (seq 5)
  recordForeign(f, [{ kind: "shape", entity_id: "X", seq: 8, actor: "Dana", actor_kind: "user", client_op_id: "dana-1" }], isOwn);
  const x1 = { ...x0, verts_norm: [[0, 0], [2, 0], [2, 2]] };   // Dana moved it (seq 8)
  eq(teammateChanges(drew, [x1], f), [{ id: "X", by: "Dana" }], "before my second edit, Dana's move is protected");
  const x2 = { ...x1, label: "L" };
  const relabel = stampEntry({ kind: "label", revert: { type: "label", ids: ["X"] } }, [x2], 8);   // I relabel it (seq 9)
  recordForeign(f, [{ kind: "shape", entity_id: "X", seq: 9, actor: "Me", actor_kind: "user", client_op_id: "mine-2" }], isOwn);
  eq(teammateChanges(relabel, [x2], f), [], "my relabel (seen after Dana's move) undoes freely");
  eq(teammateChanges(drew, [x1], f), [{ id: "X", by: "Dana" }], "after my echo, undoing the drawing still leaves Dana's move");
}

console.log("3. a move I made, then Dana reshaped it: undo leaves Dana's work");
const moved = applyShapeCommand([a, b], { type: "geom", targets: [{ id: "a", verts_norm: sq(0.3) }] });
ok(moved.inverse?.type === "geom", "geom inverse");
eq(revertIds(moved.inverse), ["a"], "the revert targets a");
const entry = stampEntry({ apply: {}, revert: moved.inverse, kind: "geom" }, moved.shapes, 10);
ok(entry.faces.a && entry.seenSeq === 10, "stamped with the face and the sequence");
const danaShapes = moved.shapes.map((s) => (s.id === "a" ? { ...s, verts_norm: sq(0.7) } : s));
const f2 = recordForeign(new Map(), [{ kind: "shape", id: "a", actor: "Dana Estimator", actor_kind: "user", seq: 11 }]);
eq(teammateChanges(entry, danaShapes, f2), [{ id: "a", by: "Dana Estimator" }], "Dana's later change is protected");
eq(withoutShapes(moved.inverse, ["a"]), null, "nothing left: the entry is skipped whole");
eq(teammateChanges(entry, moved.shapes, f2), [], "changed and changed back: nothing to protect, undo proceeds");
const old = recordForeign(new Map(), [{ kind: "shape", id: "a", actor: "Dana Estimator", actor_kind: "user", seq: 9 }]);
eq(teammateChanges(entry, danaShapes, old), [], "a change from BEFORE my edit is mine to undo over");

console.log("4. partial: two shapes deleted, Dana re-created one of them since — the other comes back");
const del = applyShapeCommand([a, b], { type: "delete", ids: ["a", "b"] });
const ids = revertIds(del.inverse);
ok(ids.includes("a") && ids.includes("b"), `delete's inverse restores both (${del.inverse?.type})`);
const delEntry = stampEntry({ revert: del.inverse }, del.shapes, 20);
eq(delEntry.faces, { a: null, b: null }, "after the delete neither exists");
const recreated = [{ ...a, verts_norm: sq(0.9) }];
const f3 = recordForeign(new Map(), [{ kind: "shape", id: "a", actor: "Dana Estimator", actor_kind: "user", seq: 21 }]);
const skip = teammateChanges(delEntry, recreated, f3);
eq(skip, [{ id: "a", by: "Dana Estimator" }], "the shape Dana brought back is hers now");
const reduced = withoutShapes(del.inverse, skip.map((s) => s.id));
ok(reduced && revertIds(reduced).length === 1 && revertIds(reduced)[0] === "b", "only b is restored");
const res = applyShapeCommand(recreated, reduced);
eq(res.shapes.map((s) => s.id).sort(), ["a", "b"], "b restored beside Dana's a");
ok(JSON.stringify(res.shapes.find((s) => s.id === "a").verts_norm) === JSON.stringify(sq(0.9)), "a keeps Dana's outline");

console.log("5. adds: undoing an add I made never deletes what Dana did to it");
const added = applyShapeCommand([], { type: "add", shapes: [a, b] });
const addEntry = stampEntry({ revert: added.inverse }, added.shapes, 30);
const f4 = recordForeign(new Map(), [{ kind: "shape", id: "b", actor: "Dana Estimator", actor_kind: "user", seq: 31 }]);
const now = added.shapes.map((s) => (s.id === "b" ? { ...s, condition_id: "c2" } : s));
const skipAdd = teammateChanges(addEntry, now, f4);
eq(skipAdd.map((s) => s.id), ["b"], "Dana reassigned b");
const reducedAdd = withoutShapes(added.inverse, ["b"]);
const after = applyShapeCommand(now, reducedAdd).shapes;
eq(after.map((s) => s.id), ["b"], "only my untouched a is removed");

console.log("6. the message");
eq(skippedMessage([{ id: "a", by: "Dana Estimator" }], () => "CPT-1 area"), "Left CPT-1 area as Dana Estimator changed it after you — your undo did not erase their work.", "one");
eq(skippedMessage([{ id: "a", by: "Dana" }, { id: "b", by: "Sam" }]), "Left 2 shapes as Dana and Sam changed them after you — your undo did not erase their work.", "two people");
eq(skippedMessage([]), "", "nothing skipped, nothing said");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nhonest undo ok");
