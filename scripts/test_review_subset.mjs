// lib/reviewSubset.js — review mode's ticked subset (ported from the contributor's bulk-select review, PR #667):
// tick a smaller group of suggestions, show them together on the plan, keep just that group with one Undo.
// The worked examples are the PR's own (web/test/workSelection.test.ts), in 1.0's terms.
import assert from "node:assert/strict";
import { canLocateShape, reviewSubset, toggleSubset, subsetPaths, subsetBounds, subsetFrame } from "../frontend/src/lib/reviewSubset.js";
import { reviewQueue } from "../frontend/src/lib/suggestions.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const shape = (id, reviewed) => ({ id, condition_id: "tree", sheet_id: "plan", measure_role: "count", verts_norm: [[.2, .3]], computed: { count: 1 },
  origin: { actor: "agent:mcp", method: "mcp_agent_v1", ...(reviewed === undefined ? {} : { reviewed }) } });
const review = (rows, ids, ts = "2026-12-02T10:00:00Z") => applyShapeCommand(rows, { type: "review", ids, ts });

t("stale and duplicate ids drop out; kept work and a legacy record are ticked but never offered to Keep", () => {
  const rows = [shape("one", false), shape("two", false), shape("kept", true), shape("legacy")];
  const before = structuredClone(rows);
  const r = reviewSubset(rows, ["one", "one", "kept", "legacy", "missing"]);
  assert.deepEqual(r.rows.map((s) => s.id), ["one", "kept", "legacy"]);
  assert.deepEqual(r.keepIds, ["one"]);
  assert.deepEqual(r.sheetIds, ["plan"]);
  assert.deepEqual(rows, before, "reading a subset never alters a measurement");
  assert.deepEqual(reviewSubset(rows, []).keepIds, []);
  assert.deepEqual(reviewSubset(null, null), { rows: [], locatable: [], keepIds: [], sheetIds: [] });
});

t("keeping the subset changes only the ticked suggestions, never geometry or quantities; one Undo restores the batch", () => {
  const rows = [shape("one", false), { ...shape("line", false), measure_role: "linear", verts_norm: [[.1, .1], [.4, .1]], computed: { perimeter_lf: 12 } },
    { ...shape("area", false), measure_role: "floor_area", verts_norm: [[.1, .1], [.3, .1], [.3, .3]], computed: { area_sf: 40 } },
    shape("kept", true), shape("unticked", false)];
  const before = structuredClone(rows);
  const sub = reviewSubset(rows, ["one", "line", "area", "kept"]);
  assert.deepEqual(sub.keepIds, ["one", "line", "area"]);
  const kept = review(rows, sub.keepIds);
  assert.deepEqual(kept.shapes.map((s) => s.origin.reviewed), [true, true, true, true, false], "the unticked suggestion stays suggested");
  assert.deepEqual(kept.shapes.map((s) => [s.id, s.verts_norm, s.computed]), rows.map((s) => [s.id, s.verts_norm, s.computed]));
  assert.deepEqual(kept.shapes.slice(3), rows.slice(3), "kept work and the unticked suggestion are the same records");
  assert.equal(kept.shapes[0].origin.accepted_ts, "2026-12-02T10:00:00Z");
  const undone = applyShapeCommand(kept.shapes, kept.inverse);
  assert.deepEqual(undone.shapes, before, "one Undo puts the whole batch back to suggested");
  assert.deepEqual(applyShapeCommand(undone.shapes, undone.inverse).shapes, kept.shapes, "Redo keeps the same batch again");
  assert.deepEqual(rows, before);
});

t("a review command never touches a shape that is not pending, even when its id is passed", () => {
  const rows = [shape("kept", true), shape("legacy"), shape("p", false)];
  const r = review(rows, ["kept", "legacy", "p"]);
  assert.deepEqual(r.shapes.slice(0, 2), rows.slice(0, 2));
  assert.equal(r.inverse.restore.length, 1);
});

t("tick all ticks every suggestion in the (filtered) queue, beyond any visible page", () => {
  const rows = [...Array.from({ length: 75 }, (_, i) => shape(`tree-${i}`, false)), { ...shape("other", false), condition_id: "shrub" }, shape("done", true)];
  const q = reviewQueue(rows, [{ id: "tree", finish_tag: "TREE" }, { id: "shrub", finish_tag: "SHRUB" }], { condId: "tree" });
  assert.equal(q.items.length, 75);
  const sub = reviewSubset(q.items, q.items.map((s) => s.id));
  assert.equal(sub.keepIds.length, 75);
  assert.equal(sub.keepIds.includes("other"), false);
  const r = review(rows, sub.keepIds);
  assert.equal(r.shapes.filter((s) => s.origin.reviewed === true).length, 76, "75 kept + the one already kept");
  assert.equal(r.shapes.find((s) => s.id === "other").origin.reviewed, false);
});

t("the subset is read against the queue: a suggestion kept or dismissed since leaves it", () => {
  const rows = [shape("a", false), shape("b", false), shape("c", false)];
  const after = review(rows, ["b"]).shapes;
  const q = reviewQueue(after, [{ id: "tree", finish_tag: "TREE" }]);
  assert.deepEqual(reviewSubset(q.items, ["a", "b"]).keepIds, ["a"]);
  const gone = applyShapeCommand(rows, { type: "delete", ids: ["a"] }).shapes;
  assert.deepEqual(reviewSubset(reviewQueue(gone, []).items, ["a", "c"]).keepIds, ["c"]);
});

t("a missing or malformed location stays ticked but cannot be shown or kept from the group", () => {
  for (const patch of [{ sheet_id: "" }, { sheet_id: null }, { verts_norm: [] }, { verts_norm: null }, { verts_norm: [[NaN, .2]] }, { verts_norm: [[.1]] }, { verts_norm: [[.1, Infinity]] }]) {
    const r = reviewSubset([{ ...shape("bad", false), ...patch }], ["bad"]);
    assert.equal(r.rows.length, 1, JSON.stringify(patch));
    assert.equal(r.locatable.length, 0);
    assert.deepEqual(r.keepIds, []);
    assert.deepEqual(r.sheetIds, []);
  }
  assert.equal(canLocateShape(null), false);
  assert.equal(canLocateShape(shape("ok", false)), true);
});

t("toggling: a row on and off; a group all-on, then all-off; a partly ticked group fills in", () => {
  assert.deepEqual(toggleSubset([], ["a"]), ["a"]);
  assert.deepEqual(toggleSubset(["a"], ["a"]), []);
  assert.deepEqual(toggleSubset(["x", "a"], ["a", "b", "c"]), ["x", "a", "b", "c"]);
  assert.deepEqual(toggleSubset(["x", "a", "b", "c"], ["a", "b", "c"]), ["x"]);
  assert.deepEqual(toggleSubset(null, ["a", "a"]), ["a"], "duplicates are ticked once");
  assert.deepEqual(toggleSubset(["a"], []), ["a"], "an empty group changes nothing");
  const big = Array.from({ length: 50000 }, (_, i) => `s${i}`);
  const t0 = Date.now();
  assert.equal(toggleSubset([], big).length, 50000);
  assert.equal(toggleSubset(big, big).length, 0);
  assert.ok(Date.now() - t0 < 1000, "a 50,000-row group ticks in linear time");
});

t("framing uses each sheet's own size and its side-by-side offset", () => {
  const rows = [{ ...shape("a", false), verts_norm: [[.1, .1]] }, { ...shape("b", false), sheet_id: "other", measure_role: "linear", verts_norm: [[.2, .3], [.4, .5]] }];
  const panels = [{ key: "plan", img: { w: 100, h: 100 }, xOffset: 0 }, { key: "other", img: { w: 100, h: 200 }, xOffset: 200 }];
  assert.deepEqual(subsetBounds(rows, panels), { x0: 10, y0: 10, x1: 240, y1: 100 });
  assert.equal(subsetBounds(rows, panels.slice(0, 1)), null, "a sheet not laid out yet: wait, never frame half the group");
  assert.equal(subsetBounds(rows, [panels[0], { key: "other", img: { w: 0, h: 0 }, xOffset: 0 }]), null);
  assert.equal(subsetBounds([], panels), null);
  assert.deepEqual(subsetPaths({ ...rows[0], verts_norm_holes: [[[.2, .2], [.3, .3]]] }, panels[0]), [[[10, 10]], [[20, 20], [30, 30]]]);
});

t("a curved run frames on the renderer's flattened curve without changing its stored vertices", () => {
  const row = { ...shape("curve", false), measure_role: "linear", curved: true, verts_norm: [[0, 0], [.5, .8], [1, 0]] };
  const before = structuredClone(row);
  const panel = { key: "plan", img: { w: 100, h: 100 }, xOffset: 0 };
  const [path] = subsetPaths(row, panel);
  assert.ok(path.length > row.verts_norm.length);
  assert.deepEqual(path[0], [0, 0]);
  assert.deepEqual(path.at(-1), [100, 0]);
  assert.ok(subsetBounds([row], [panel]).y1 >= 80);
  assert.deepEqual(row, before);
});

t("a very long run frames without spreading its vertices into function arguments", () => {
  const row = { ...shape("many", false), measure_role: "linear", verts_norm: Array.from({ length: 150000 }, (_, i) => [i / 149999, .5]) };
  assert.deepEqual(subsetBounds([row], [{ key: "plan", img: { w: 100, h: 100 }, xOffset: 0 }]), { x0: 0, y0: 50, x1: 100, y1: 50 });
});

t("the frame fits the whole box inside the viewport, centred, and never zooms past the cap", () => {
  const f = subsetFrame({ x0: 0, y0: 0, x1: 1000, y1: 500 }, 1096, 596, { margin: 48 });
  assert.equal(f.scale, 1);
  assert.deepEqual([f.x, f.y], [48, 48]);
  const lone = subsetFrame({ x0: 500, y0: 500, x1: 500, y1: 500 }, 1000, 800);
  assert.equal(lone.scale, 2.5, "a single count: capped, not infinite");
  assert.deepEqual([lone.x + 500 * lone.scale, lone.y + 500 * lone.scale], [500, 400], "and centred");
  const wide = subsetFrame({ x0: 0, y0: 0, x1: 100000, y1: 10 }, 1000, 800);
  assert.equal(wide.scale, 0.03, "a group wider than the canvas can zoom out to: the canvas's own floor");
  const four = subsetFrame({ x0: 0, y0: 0, x1: 24000, y1: 4000 }, 1000, 800);
  assert.ok(four.x + 0 * four.scale >= 48 - 1e-9 && four.x + 24000 * four.scale <= 1000 - 48 + 1e-9, "four sheets side by side fit");
  assert.equal(subsetFrame(null, 1000, 800), null);
  assert.equal(subsetFrame({ x0: 0, y0: 0, x1: 1, y1: 1 }, 0, 800), null);
});

console.log(`review subset: ${pass} passed`);
