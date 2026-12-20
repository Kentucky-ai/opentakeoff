// Live test 2026-12-15 (item 14b): every wall the documents did not type went into one "WALL UNTYPED" condition, exterior
// and interior, 4" and 8" alike. Untyped walls the wall model tells apart (its kind, its thickness) now go to a condition
// each; one WALL UNTYPED only when nothing tells them apart; a typed wall keeps its type (lib/cvSuite.js).
import assert from "node:assert/strict";
import { modelView, suiteTakeoff, untypedWallGroup } from "../frontend/src/lib/cvSuite.js";

const wall = (i, kind, extra = {}) => ({ id: `wall:a.pdf:${i}`, sheet: "a.pdf", points: [[0.1, 0.1 * (i + 1)], [0.5, 0.1 * (i + 1)]], kind,
  type: null, score: 0.9, length_ft: 40, ...extra });
const add = (walls) => {
  const v = modelView({ kind: "walls", suite: { walls, types: [], questions: [] }, sheet: "a.pdf", sheetLabel: "A101" });
  return suiteTakeoff({ kind: "walls", view: { ...v, sheet: "a.pdf" } }).map((m) => m.tag);
};

assert.deepEqual(add([wall(0, "exterior", { thickness_in: 8 }), wall(1, "interior", { thickness_in: 4.9 }), wall(2, "interior", { thickness_in: 5 })]),
  ["WALL UNTYPED EXTERIOR 8 IN", "WALL UNTYPED INTERIOR 5 IN", "WALL UNTYPED INTERIOR 5 IN"], "by kind and thickness (to the half inch)");
assert.deepEqual(add([wall(0, "exterior"), wall(1, "interior"), wall(2, "existing_poche")]),
  ["WALL UNTYPED EXTERIOR", "WALL UNTYPED INTERIOR", "WALL UNTYPED EXISTING"], "by kind alone when no thickness is read");
assert.deepEqual(add([wall(0, "interior"), wall(1, "interior")]), ["WALL UNTYPED", "WALL UNTYPED"], "nothing tells them apart: one condition");
assert.deepEqual(add([wall(0, "interior", { type: "WT-1" }), wall(1, "exterior"), wall(2, "interior")]),
  ["WALL WT-1", "WALL UNTYPED EXTERIOR", "WALL UNTYPED INTERIOR"], "a typed wall keeps its type");
assert.equal(untypedWallGroup({}), "");
console.log("untyped walls ok");
