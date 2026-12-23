// A condition's measure after it was made (live test 60, lib/measureChange.js): any measure while it has no takeoff;
// with takeoff only where every shape converts without guessing (area <-> volume, a plain outline -> its perimeter run,
// a closed run -> its outline), and never to or from a count. The canvas offers it in the condition's settings, with
// the reason a measure is unavailable, and a reload in review frames a suggestion without selecting it.
// Run: node scripts/test_measure_change.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { conditionMeasure, measureChangeBlock, measureOptions, measurePatch, convertMeasure } from "../frontend/src/lib/measureChange.js";

const cond = { id: "c1", finish_tag: "P-1", trade: "painting", measure_kind: "area" };
const room = { id: "s1", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]] };
const other = { id: "s9", condition_id: "c9", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1]] };

// 1. no takeoff: every measure the trade offers
assert.deepEqual(measureOptions(cond, [other]).map((o) => [o.measure, o.current, o.block]),
  [["area", true, ""], ["linear", false, ""], ["count", false, ""], ["volume", false, ""]]);
assert.deepEqual(measurePatch(cond, "count"), { measure_kind: "count" });

// 2. with takeoff: area -> linear is its perimeter run, closed on its first point; back again is the outline
const toLinear = convertMeasure(cond, "linear", [room, other]);
assert.equal(toLinear.converted, 1);
assert.deepEqual(toLinear.shapes[0], { ...room, measure_role: "linear", verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]] });
assert.equal(toLinear.shapes[1], other, "another condition's shapes are untouched");
const lin = { ...cond, measure_kind: "linear" };
const back = convertMeasure(lin, "area", toLinear.shapes);
assert.deepEqual(back.shapes[0], room);
// area <-> volume: the same outlines, nothing moves
assert.deepEqual(convertMeasure(cond, "volume", [room]), { shapes: [room], converted: 0 });

// 3. refused, with a reason
// an Area condition's reason is said about its outlines, not "A count marks points…" (QA walk 2026-12-15)
assert.match(measureChangeBlock(cond, "count", [room]), /^This condition's takeoff is outlines, and a count is points/);
assert.match(measureChangeBlock({ ...cond, measure_kind: "linear" }, "count", [{ id: "r", condition_id: "c1", measure_role: "linear", verts_norm: [[0, 0], [1, 0]] }]), /^This condition's takeoff is runs/);
assert.match(measureChangeBlock({ ...cond, measure_kind: "count" }, "area", [{ id: "k", condition_id: "c1", measure_role: "count", verts_norm: [[0, 0]] }]), /count marks points/);
assert.match(measureChangeBlock(cond, "linear", [{ ...room, verts_norm_holes: [[[0.2, 0.2], [0.4, 0.2], [0.4, 0.4]]] }]), /holes/);
assert.match(measureChangeBlock(cond, "linear", [{ ...room, measure_role: "deduct" }]), /cutouts/);
const openRun = { id: "r", condition_id: "c1", measure_role: "linear", verts_norm: [[0, 0], [1, 0], [1, 1]] };
assert.match(measureChangeBlock(lin, "area", [openRun]), /closes on its own start point/);
assert.throws(() => convertMeasure(lin, "area", [openRun]), /closes/);
assert.match(measureChangeBlock(cond, "volume", [{ ...room, measure_role: "surface_area" }]), /Wall areas/);
// a flooring condition: area <-> count while empty; its type decides the rest
const floor = { id: "f1", finish_tag: "CPT-1", flooring_type: "carpet" };
assert.equal(conditionMeasure(floor), "area");
assert.equal(measureChangeBlock(floor, "count", []), "");
assert.deepEqual(measurePatch(floor, "count"), { measure_kind: "count" });
assert.deepEqual(measurePatch({ ...floor, measure_kind: "count" }, "area"), { measure_kind: undefined });
assert.match(measureChangeBlock(floor, "linear", []), /follows its type/);
assert.match(measureChangeBlock(floor, "count", [{ id: "x", condition_id: "f1", measure_role: "floor_area", verts_norm: room.verts_norm }]), /takeoff is outlines/);

// 4. the canvas: the settings row, the confirmed conversion, the reload in review
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /<select value=\{conditionMeasure\(aCond\)\} aria-label=\{tx\("Condition measure"\)\}/);
assert.match(canvas, /<option key=\{o\.measure\} value=\{o\.measure\} disabled=\{!o\.current && !!o\.block\}>/, "an unavailable measure is greyed");
assert.match(canvas, /why\.map\(\(w\) => <span key=\{w\} data-measure-why/, "and every reason is shown");
assert.match(canvas, /const \{ shapes: next, converted \} = convertMeasure\(c, to, shapes\);\n\s+const ok = await confirmDialog\(/, "a conversion asks first");
assert.match(canvas, /focusSuggestion\(sid, \{ select: !restored \}\)/, "a reload in review frames without selecting");
assert.match(canvas, /const openReview = \(condId = "", sheet = ""\) => \{\n\s+reviewFromUrlRef\.current = false;/, "opening review by hand still selects");
console.log("measure change: empty any measure, convertible takeoff behind a confirm, refusals with reasons, no selection over a reload passed");
