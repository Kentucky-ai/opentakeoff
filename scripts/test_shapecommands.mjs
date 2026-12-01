// Node tests for the shape-mutation command layer (lib/shapeCommands.js) —
// the ONE chokepoint dispatchShape applies, and the undo/redo substrate.
// Asserts the load-bearing invariants: every command's inverse restores the
// input array DEEP-EQUAL (order, key presence, gids included), unknown types
// throw (the policy-table contract), patch fields are whitelisted, review only
// touches still-pending shapes, matched-nothing commands yield inverse:null,
// and recordCommand's cap + redo branch-discard. Ported from OpenTakeoff's
// shapeCommands suite, adapted: no created_at/updated_at/stampEdit here, geom
// is multi-target and stamps nothing, reassign owns the edits[] append.
// Run: node scripts/test_shapecommands.mjs   — exits non-zero on any failure.
import {
  applyShapeCommand, recordCommand, vertsEqual, geomSnapshot,
  COMMAND_POLICY, UNDO_CAP, PATCH_FIELDS,
} from "../frontend/src/lib/shapeCommands.js";
import { assignShapeLabel } from "../frontend/src/lib/shapeLabels.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const DEPS = { assignShapeLabel };
const apply = (shapes, cmd) => applyShapeCommand(shapes, cmd, DEPS);

const V1 = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]];
const V2 = [[0.5, 0.5], [0.7, 0.5], [0.7, 0.8]];
const mk = (id, extra = {}) => ({
  id, gid: `gid-${id}`, sheet_id: "plan.pdf#1", condition_id: "cnd-a",
  measure_role: "floor_area", verts_norm: V1.map((v) => [...v]),
  computed: { area_sf: 100, perimeter_lf: 40 }, ...extra,
});
const BASE = () => [mk("s1"), mk("s2", { label: "Phase 1" }), mk("s3", { condition_id: "cnd-b" })];

// round-trip helper: apply cmd, apply its inverse, expect the original array
const roundTrip = (name, shapes, cmd) => {
  const fwd = apply(shapes, cmd);
  ok(fwd.inverse != null, `${name}: has an inverse`);
  const back = apply(fwd.shapes, fwd.inverse);
  ok(eq(back.shapes, shapes), `${name}: inverse restores deep-equal`, JSON.stringify(back.shapes).slice(0, 120));
  return fwd;
};

console.log("policy table");
ok(Object.keys(COMMAND_POLICY).length === 17, "seventeen command types (+ wall, lib/wallModel.js; + surround, lib/surround.js; + stack, wall stacks)");
let threw = false;
try { apply([], { type: "mystery" }); } catch { threw = true; }
ok(threw, "unknown type throws (policy row required)");

console.log("sync (#201 live poll)");
{
  const base = BASE();
  const merged = [...base, mk("s4", { origin: { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false } })];
  const res = apply(base, { type: "sync", shapes: merged });
  ok(res.shapes === merged, "the reconciled array lands whole");
  ok(res.inverse === null, "no inverse — reconciliation is not a user action to undo");
  // the timer safety rule: a poll must never be able to empty the canvas
  ok(apply(base, { type: "sync" }).shapes === base, "a missing array is a no-op, NOT a wipe");
  ok(apply(base, { type: "sync", shapes: null }).shapes === base, "a null array is a no-op too");
}

console.log("vertsEqual / geomSnapshot");
ok(vertsEqual(V1, V1.map((v) => [...v])), "structural equality");
ok(!vertsEqual(V1, V2), "different rings differ");
ok(!vertsEqual(V1, [...V1, [0.2, 0.2]]), "length change (midpoint insert) always differs");
{
  const s = mk("x"); const snap = geomSnapshot(s);
  snap.verts_norm[0][0] = 99;
  ok(s.verts_norm[0][0] === 0.1, "snapshot verts are a deep copy");
  const bare = { id: "y", verts_norm: V1 };
  ok(!("computed" in geomSnapshot(bare)), "snapshot is presence-aware on computed");
}

console.log("add");
{
  const shapes = BASE();
  const res = apply(shapes, { type: "add", shapes: [{ sheet_id: "plan.pdf#1", condition_id: "cnd-a", measure_role: "linear", verts_norm: V2 }] });
  const added = res.shapes[res.shapes.length - 1];
  ok(res.shapes.length === 4 && added.id?.startsWith("shp-") && added.gid, "mints id + gid when absent");
  const pre = { id: "keep-id", gid: "keep-gid", sheet_id: "p", condition_id: "c", verts_norm: V1 };
  const res2 = apply(shapes, { type: "add", shapes: [pre] });
  ok(res2.shapes[3].id === "keep-id" && res2.shapes[3].gid === "keep-gid", "keeps caller-minted id/gid verbatim");
  const back = apply(res.shapes, res.inverse);
  ok(eq(back.shapes, shapes), "add's inverse delete restores the input");
}

console.log("delete + restore-add (z-order, gid, verbatim)");
{
  const shapes = BASE();
  const fwd = roundTrip("delete middle", shapes, { type: "delete", ids: ["s2"] });
  ok(fwd.shapes.length === 2 && !fwd.shapes.some((s) => s.id === "s2"), "shape removed");
  // interleaved multi-delete restores exact indices
  roundTrip("delete s1+s3 interleaved", shapes, { type: "delete", ids: ["s1", "s3"] });
  const none = apply(shapes, { type: "delete", ids: ["ghost"] });
  ok(none.inverse === null && none.shapes === shapes, "matched-nothing delete → inverse null, same array");
}

console.log("geom (multi-target, symmetric, presence-aware)");
{
  const shapes = BASE();
  const t = (id, verts, computed) => ({ id, verts_norm: verts, ...(computed ? { computed } : {}), prev: geomSnapshot(shapes.find((s) => s.id === id)) });
  const fwd = roundTrip("single vertex drag", shapes, {
    type: "geom", editKind: "vertex",
    targets: [t("s1", V2, { area_sf: 55, perimeter_lf: 30 })],
  });
  ok(eq(fwd.shapes[0].verts_norm, V2) && fwd.shapes[0].computed.area_sf === 55, "geometry + computed applied");
  ok(!("updated_at" in fwd.shapes[0]) && !("edits" in fwd.shapes[0]), "geom stamps NOTHING");
  // multi-target: selection move (computed omitted — translation never re-prices)
  const mv = (id) => ({ id, verts_norm: shapes.find((s) => s.id === id).verts_norm.map(([x, y]) => [x + 0.05, y]), computed: shapes.find((s) => s.id === id).computed, prev: geomSnapshot(shapes.find((s) => s.id === id)) });
  roundTrip("multi-target move", shapes, { type: "geom", editKind: "move", targets: [mv("s1"), mv("s3")] });
  // flip round-trip (multi-target, same mechanism)
  roundTrip("flip selection", shapes, { type: "geom", editKind: "flip", targets: [mv("s2"), mv("s3")] });
  // some ids missing → filtered; all missing → inverse null
  const part = apply(shapes, { type: "geom", editKind: "move", targets: [mv("s1"), { id: "ghost", verts_norm: V2, prev: { verts_norm: V1 } }] });
  ok(part.inverse.targets.length === 1, "missing target filtered from inverse");
  const gone = apply(shapes, { type: "geom", editKind: "move", targets: [{ id: "ghost", verts_norm: V2, prev: { verts_norm: V1 } }] });
  ok(gone.inverse === null, "all targets missing → inverse null");
}

console.log("reassign (edits[] decision trail)");
{
  const shapes = BASE();
  const fwd = roundTrip("reassign s1", shapes, { type: "reassign", ids: ["s1"], condition_id: "cnd-b", ts: "2026-07-21T00:00:00.000Z" });
  const s1 = fwd.shapes[0];
  ok(s1.condition_id === "cnd-b", "condition set");
  ok(s1.edits?.length === 1 && s1.edits[0].field === "condition_id" && s1.edits[0].from === "cnd-a" && s1.edits[0].to === "cnd-b" && s1.edits[0].ts === "2026-07-21T00:00:00.000Z", "edits[] entry appended (reassignSelected's exact shape)");
  const back = apply(fwd.shapes, fwd.inverse);
  ok(!("edits" in back.shapes[0]), "undo pops the edits entry (key absent again)");
  // pre-existing edits ride through restore
  const seeded = [mk("e1", { edits: [{ field: "condition_id", from: null, to: "cnd-a", ts: "t0" }] })];
  roundTrip("reassign with prior edits", seeded, { type: "reassign", ids: ["e1"], condition_id: "cnd-b", ts: "t1" });
}

console.log("label (vocabulary non-edit, key-absence restore)");
{
  const shapes = BASE();
  const fwd = roundTrip("label s1", shapes, { type: "label", ids: ["s1"], value: "Phase 2" });
  ok(fwd.shapes[0].label === "Phase 2", "label set");
  const clr = roundTrip("clear s2's label", shapes, { type: "label", ids: ["s2"], value: null });
  ok(!("label" in clr.shapes[1]), "cleared = key absent, never empty string");
}

console.log("review (accept gate)");
{
  const pend = (id) => mk(id, { origin: { method: "room_binder_v1", reviewed: false, proposed_ts: "t0", proposed_verts_norm: V1, proposed_condition_id: "cnd-a" } });
  const shapes = [pend("p1"), mk("ink1"), pend("p2"), pend("p3")];
  const corr = { p2: { geometry_moved: true, accepted_ts: "T" } };
  const fwd = roundTrip("accept 2 of 3 pending", shapes, { type: "review", ids: ["p1", "p2", "ink1"], ts: "T", labelValue: "Phase 9", corrections: corr });
  const p1 = fwd.shapes[0], ink = fwd.shapes[1], p2 = fwd.shapes[2], p3 = fwd.shapes[3];
  ok(p1.origin.reviewed === true && p1.origin.accepted_ts === "T", "pending named shape accepted");
  ok(p1.label === "Phase 9", "active label stamps onto unlabeled accepts");
  ok(p2.origin.correction?.geometry_moved === true, "correction rides per-id");
  ok(!("correction" in p1.origin), "clean accept carries no correction key");
  ok(eq(ink, shapes[1]), "already-ink named shape untouched");
  ok(p3.origin.reviewed === false, "unnamed pending shape untouched");
  const none = apply([mk("ink1")], { type: "review", ids: ["ink1"], ts: "T" });
  ok(none.inverse === null, "nothing pending → inverse null");
  // redo-of-undo re-accepts verbatim (same ts, correction, label): undo yields
  // an inverse that is restore-rows of the ACCEPTED state — applying it redoes.
  const undoRes = apply(fwd.shapes, fwd.inverse);
  const redoRes = apply(undoRes.shapes, undoRes.inverse);
  ok(eq(redoRes.shapes, fwd.shapes), "redo-of-undo re-accepts verbatim (ts + correction + label)");
}

console.log("patch (whitelist + presence)");
{
  const shapes = BASE();
  const fwd = roundTrip("set height override", shapes, { type: "patch", id: "s1", set: { height_ft: 9, height_override: true }, computed: { area_sf: 360 } });
  ok(fwd.shapes[0].height_ft === 9 && fwd.shapes[0].height_override === true && fwd.shapes[0].computed.area_sf === 360, "fields + computed set");
  const back = apply(fwd.shapes, fwd.inverse);
  ok(!("height_ft" in back.shapes[0]) && !("height_override" in back.shapes[0]), "undo removes keys that were absent");
  let threw2 = false;
  try { apply(shapes, { type: "patch", id: "s1", set: { condition_id: "cnd-x" } }); } catch { threw2 = true; }
  ok(threw2, `non-whitelisted patch field throws (whitelist: ${PATCH_FIELDS.join(",")})`);
}

console.log("patch: a stair block rides with its recomputed quantities");
{
  const shapes = BASE();
  const fwd = roundTrip("set stair", shapes, { type: "patch", id: "s1", set: { stair: { kind: "flight", treads: 19 } }, computed: { area_sf: 80, stair: { treads: 19 } } });
  ok(fwd.shapes[0].stair.treads === 19 && fwd.shapes[0].computed.stair.treads === 19, "stair + computed.stair set");
  ok(!("stair" in apply(fwd.shapes, fwd.inverse).shapes[0]), "undo removes the stair block");
}

console.log("surround (the builder's Apply: geometry + height + wall block, one entry)");
{
  const shapes = BASE();
  const set = { verts_norm: [[0, 0.1], [0, 0], [0.1, 0], [0.1, 0.1]], computed: { area_sf: 60.28, perimeter_lf: 10.33 }, height_ft: 5.83, height_override: true,
    wall: { bottom: "tub", base_aff_ft: 1.5, surround: { kind: "tub" } } };
  const fwd = roundTrip("apply a surround", shapes, { type: "surround", id: "s1", set });
  ok(fwd.shapes[0].verts_norm.length === 4 && fwd.shapes[0].wall.surround.kind === "tub" && fwd.shapes[0].height_override === true, "verts, height and wall set together");
  const back = apply(fwd.shapes, fwd.inverse);
  ok(eq(back.shapes[0], shapes[0]), "undo restores the run exactly (absent keys removed)");
  ok(fwd.shapes[1] === shapes[1], "other shapes untouched (same object)");
}

console.log("replace");
{
  const res = apply(BASE(), { type: "replace", shapes: [mk("fresh")] });
  ok(res.shapes.length === 1 && res.inverse === null, "replace swaps wholesale, inverse null");
}

console.log("recordCommand (cap + branch discard)");
{
  let undo = [];
  for (let i = 0; i < UNDO_CAP + 10; i++) ({ undo } = recordCommand(undo, { cmd: { n: i }, inverse: null }));
  ok(undo.length === UNDO_CAP, `undo capped at ${UNDO_CAP}`);
  ok(undo[0].cmd.n === 10, "oldest entries fell off");
  const { redo } = recordCommand(undo, { cmd: { n: "new" }, inverse: null });
  ok(Array.isArray(redo) && redo.length === 0, "a recorded command clears redo (branch discard)");
}

console.log("ruleApply (#88 port)");
{
  const base = [{ id: "shp-m1", gid: "g-m1", sheet_id: "s1", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1]] }];
  const drafts = [1, 2].map((i) => ({
    sheet_id: "s1", condition_id: "c1", measure_role: "deduct",
    verts_norm: [[0.1 * i, 0.1], [0.2 * i, 0.1], [0.2 * i, 0.2]],
    computed: { area_sf: 12.5 },
    origin: { method: "rule_v1", actor: "rule", reviewed: true, rule_id: "rule-1", seed_shape_id: "shp-seed" },
  }));
  const before = structuredClone(base);
  const fwd = applyShapeCommand(base, { type: "ruleApply", shapes: drafts.map((d) => structuredClone(d)) });
  ok(JSON.stringify(base) === JSON.stringify(before), "apply does not mutate its input");
  ok(fwd.shapes.length === 3, "batch lands");
  const added = fwd.shapes.slice(1);
  ok(added.every((s) => s.id && s.gid), "ids + gids minted");
  ok(added.every((s) => s.origin.method === "rule_v1" && s.origin.rule_id === "rule-1" && s.origin.seed_shape_id === "shp-seed"), "every propagated shape traces to rule + seed");
  ok(fwd.inverse.type === "delete" && fwd.inverse.ids.length === 2, "ONE delete inverse for the whole batch");
  const back = applyShapeCommand(fwd.shapes, fwd.inverse);
  ok(JSON.stringify(back.shapes) === JSON.stringify(before), "inverse restores the input exactly");
}

console.log("cutout (#140 — mint the deduct + patch its parent as ONE command)");
{
  const parent = () => mk("floor1", {
    verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]],
    computed: { area_sf: 100, perimeter_lf: 40 },
  });
  const draft = { sheet_id: "plan.pdf#1", condition_id: "cnd-a", measure_role: "deduct",
    verts_norm: [[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]], computed: { area_sf: 4, perimeter_lf: 8 },
    cuts_shape_id: "floor1", origin: { method: "cutout_v1", cuts_shape_id: "floor1", parent_prev: { verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]], computed: { area_sf: 100, perimeter_lf: 40 } } } };
  const parentNext = { verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]], verts_norm_holes: [[[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]]], computed: { area_sf: 96, perimeter_lf: 48 } };

  const shapes = [parent(), mk("s2", { label: "Phase 1" })];
  const fwd = roundTrip("draw a cutout", shapes, { type: "cutout", shape: structuredClone(draft), parentId: "floor1", parentNext: structuredClone(parentNext) });
  const patched = fwd.shapes.find((s) => s.id === "floor1");
  const minted = fwd.shapes[fwd.shapes.length - 1];
  ok(patched.verts_norm_holes?.length === 1, "parent gained the real hole ring");
  ok(patched.computed.area_sf === 96 && patched.computed.perimeter_lf === 48, "parent's own computed nets the hole out (not naive SF subtraction)");
  ok(minted.id?.startsWith("shp-") && minted.gid && minted.cuts_shape_id === "floor1", "deduct shape minted, linked back to its parent");
  ok(fwd.shapes.length === 3, "ONE new shape lands — no orphan second overlay");

  // undo restores the parent to its PRE-cut state and removes the deduct —
  // a plain "delete" of the deduct would never know to do the parent half.
  const back = apply(fwd.shapes, fwd.inverse);
  ok(!back.shapes.some((s) => s.id === minted.id), "undo removes the minted deduct");
  ok(!("verts_norm_holes" in back.shapes.find((s) => s.id === "floor1")), "undo restores the parent to holeless (key absent, not an empty array)");

  // explicit delete of an already-committed cutout uses the SAME restore
  // form (TakeoffCanvas.deleteSelected's #140 special case) — symmetric with undo.
  const del = apply(fwd.shapes, { type: "cutout", restore: true, deductId: minted.id, parentId: "floor1", parentPrev: draft.origin.parent_prev });
  ok(!del.shapes.some((s) => s.id === minted.id) && del.shapes.find((s) => s.id === "floor1").computed.area_sf === 100, "explicit delete (not undo) reverts the parent the same way");

  // vanished parent → refuse rather than mint an orphaned deduct
  const orphan = apply([mk("s2")], { type: "cutout", shape: structuredClone(draft), parentId: "gone", parentNext: structuredClone(parentNext) });
  ok(orphan.inverse === null && orphan.shapes.length === 1, "parent missing → inverse null, nothing minted");
}

console.log("erase (eraser-v2 — patch every touched parent + delete the fully-erased, ONE entry; the only thing it mints is the far side of a cut RUN)");
{
  const left = () => mk("left", { verts_norm: [[0, 0], [0.4, 0], [0.4, 0.4], [0, 0.4]] });
  const right = () => mk("right", { verts_norm: [[0.5, 0], [0.9, 0], [0.9, 0.4], [0.5, 0.4]] });
  const tiny = () => mk("tiny", { verts_norm: [[0.42, 0.1], [0.48, 0.1], [0.48, 0.2], [0.42, 0.2]] });
  const shapes = [left(), right(), tiny(), mk("bystander")];
  const cmd = {
    type: "erase",
    targets: [
      { id: "left", next: { verts_norm: [[0, 0], [0.4, 0], [0.4, 0.4], [0, 0.4]], verts_norm_holes: [[[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]]], computed: { area_sf: 90, perimeter_lf: 48 } } },
      { id: "right", next: { verts_norm: [[0.55, 0], [0.9, 0], [0.9, 0.4], [0.55, 0.4]], computed: { area_sf: 80, perimeter_lf: 36 } } },
    ],
    deleteIds: ["tiny"],
  };
  const fwd = roundTrip("multi-parent erase", shapes, cmd);
  ok(fwd.shapes.length === 3, "the fully-erased shape is GONE and nothing was minted");
  const l = fwd.shapes.find((s) => s.id === "left"), r = fwd.shapes.find((s) => s.id === "right");
  ok(l.verts_norm_holes?.length === 1 && l.computed.area_sf === 90, "hole-cut parent patched");
  ok(!("verts_norm_holes" in r) && r.computed.area_sf === 80, "notch-cut parent patched, no phantom holes key");
  ok(eq(fwd.shapes.find((s) => s.id === "bystander"), mk("bystander")), "untouched shapes byte-identical");

  // undo resurrects the erased shape at its ORIGINAL index (z-order restored)
  const back = apply(fwd.shapes, fwd.inverse);
  ok(back.shapes.findIndex((s) => s.id === "tiny") === 2, "undo resurrects the deleted shape at its old index");

  // redo-of-undo re-erases verbatim
  const redo = apply(back.shapes, back.inverse);
  ok(eq(redo.shapes, fwd.shapes), "redo restores the erased state verbatim");

  // every target vanished → nothing to do, inverse null (never a phantom entry)
  const ghost = apply([mk("bystander")], { type: "erase", targets: [{ id: "gone", next: { verts_norm: V1, computed: { area_sf: 1, perimeter_lf: 4 } } }], deleteIds: ["also-gone"] });
  ok(ghost.inverse === null && ghost.shapes.length === 1, "all targets vanished → inverse null, array untouched");

  // a cut through the MIDDLE of a wall run: the head stays on the original
  // shape, the far side lands as its own — one entry, one ⌘Z
  const wall = mk("wall", { measure_role: "surface_area", height_ft: 8, label: "WT-1 wet wall",
    verts_norm: [[0, 0.5], [1, 0.5]], computed: { area_sf: 160, perimeter_lf: 20 } });
  const splitCmd = {
    type: "erase",
    targets: [{ id: "wall", next: { verts_norm: [[0, 0.5], [0.4, 0.5]], computed: { area_sf: 64, perimeter_lf: 8 } } }],
    deleteIds: [],
    mint: [{ ...wall, id: undefined, gid: undefined, verts_norm: [[0.6, 0.5], [1, 0.5]], computed: { area_sf: 64, perimeter_lf: 8 } }],
  };
  const sp = roundTrip("run split", [wall, mk("bystander")], splitCmd);
  const pieces = sp.shapes.filter((x) => x.measure_role === "surface_area");
  ok(pieces.length === 2, "the run comes back in two pieces");
  ok(pieces[1].id?.startsWith("shp-") && pieces[1].gid && pieces[1].id !== "wall", "the far side is a real new shape with its own id + gid");
  ok(pieces[1].height_ft === 8 && pieces[1].label === "WT-1 wet wall" && pieces[1].condition_id === pieces[0].condition_id,
    "and it carries the condition, the height and the label that made it");
  ok(pieces[0].computed.area_sf + pieces[1].computed.area_sf === 128, "the two pieces total what survived the cut, not the original 160");

  const undone = apply(sp.shapes, sp.inverse);
  ok(undone.shapes.filter((x) => x.measure_role === "surface_area").length === 1, "undo takes the minted piece back out");
  ok(undone.shapes.find((x) => x.id === "wall").computed.area_sf === 160, "and puts the original run back whole");
  const redone = apply(undone.shapes, undone.inverse);
  ok(eq(redone.shapes, sp.shapes), "redo re-splits verbatim — same ids, same order");
}


// ── rollcut (port of OpenTakeoff #136) ───────────────────────────────────────
{
  const shapes = [
    { id: "a", condition_id: "c1", verts_norm: [[0, 0], [1, 0], [1, 1]] },
    { id: "b", condition_id: "c1", verts_norm: [[0, 0], [1, 0], [1, 1]], roll_layout: { laneCount: 2, lanes: { 0: { seq: 1 } } } },
  ];
  const rl = { laneCount: 2, lanes: { 1: { runMin: 0, runMax: 12 } } };
  // set on a — inverse row carries NO roll_layout key (clear on undo)
  const r1 = applyShapeCommand(shapes, { type: "rollcut", rows: [{ id: "a", roll_layout: rl }] });
  ok(JSON.stringify(r1.shapes[0].roll_layout) === JSON.stringify(rl), "rollcut sets roll_layout");
  ok(JSON.stringify(r1.inverse) === JSON.stringify({ type: "rollcut", rows: [{ id: "a" }] }), "inverse row clears the key");
  const undone = applyShapeCommand(r1.shapes, r1.inverse);
  ok(JSON.stringify(undone.shapes) === JSON.stringify(shapes), "undo restores verbatim, key absence included");
  // clear on b — inverse carries the prior layout
  const r2 = applyShapeCommand(shapes, { type: "rollcut", rows: [{ id: "b" }] });
  ok(!("roll_layout" in r2.shapes[1]), "row without roll_layout clears the key");
  ok(JSON.stringify(r2.inverse.rows) === JSON.stringify([{ id: "b", roll_layout: shapes[1].roll_layout }]), "clear's inverse restores the layout");
  // prev (grab-time rows) builds the inverse when a live preview already wrote
  // the final state — the drag path
  const previewed = applyShapeCommand(shapes, { type: "rollcut", rows: [{ id: "a", roll_layout: rl }] }).shapes;
  const r3 = applyShapeCommand(previewed, { type: "rollcut", rows: [{ id: "a", roll_layout: rl }], prev: [{ id: "a" }] });
  ok(JSON.stringify(applyShapeCommand(r3.shapes, r3.inverse).shapes) === JSON.stringify(shapes), "prev-built inverse undoes past the preview");
  // multi-row (a reorder) is ONE command with one exact inverse
  const cmd = { type: "rollcut", rows: [
    { id: "a", roll_layout: { laneCount: 1, lanes: { 0: { seq: 0 } } } },
    { id: "b", roll_layout: { laneCount: 2, lanes: { 0: { seq: 1 } } } },
  ] };
  const r4 = applyShapeCommand(shapes, cmd);
  ok(JSON.stringify(applyShapeCommand(r4.shapes, r4.inverse).shapes) === JSON.stringify(shapes), "multi-row reorder round-trips as one entry");
}

// ── wall (lib/wallModel.js metadata on a Surface run) ────────────────────────────────────────
{
  const shapes = [
    { id: "w", condition_id: "c1", measure_role: "surface_area", verts_norm: [[0, 0], [1, 0]], height_ft: 8 },
    { id: "v", condition_id: "c1", measure_role: "surface_area", verts_norm: [[0, 0], [1, 0]], height_ft: 8, wall: { top: "ceiling" } },
  ];
  const blk = { openings: [{ id: "o1", kind: "door", u_ft: 1, width_ft: 3, sill_ft: 0, head_ft: 7 }] };
  const r1 = applyShapeCommand(shapes, { type: "wall", rows: [{ id: "w", wall: blk }, { id: "v" }] });
  ok(JSON.stringify(r1.shapes[0].wall) === JSON.stringify(blk), "wall sets the block");
  ok(!("wall" in r1.shapes[1]), "a row without wall clears the key");
  ok(JSON.stringify(r1.shapes[0].verts_norm) === JSON.stringify(shapes[0].verts_norm) && r1.shapes[0].height_ft === 8, "geometry and height untouched");
  const undone = applyShapeCommand(r1.shapes, r1.inverse);
  ok(JSON.stringify(undone.shapes) === JSON.stringify(shapes), "one undo restores both, key absence included");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
