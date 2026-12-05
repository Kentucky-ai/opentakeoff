// The 3D view (lib/scene3d*.js) — Kevin Murphy's OpenTakeoff 3D builder, ported with the handedness
// fix, and this app's wall / roll / membrane / tile layers. Hand-built geometry only — no client data
// in the repo. Kevin's own cases (his web/test/scene3d.test.ts + the handedness patch's
// view3dHandedness.test.ts) are ported where the function survived the port; the rest are this app's.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as THREE from "../frontend/node_modules/three/build/three.module.js";
import { OrbitControls } from "../frontend/node_modules/three/examples/jsm/controls/OrbitControls.js";
import {
  buildScene, toWorldFt, planPlane, ringCCW, worldWindingCCW, buildRibbon, nudgePath, insetRing, bboxGrid, ftIn,
  NOMINAL_THICKNESS_FT, NOMINAL_BASE_FT, EXCLUDED_COLOR, MITER_LIMIT, RIBBON_HALF_FT, buildShapeRanges, resolveShapeAt, assertNonIndexed, uvPlanar,
} from "../frontend/src/lib/scene3d.js";
import { isolate3D, isolateRooms, unitRoomsOf, hostRoomOf } from "../frontend/src/lib/scene3dScope.js";
import { buildWallLayer, faceFrame, rectsMinusHoles, faceBase, TILE_OFF_FT, TUB_RIM_FT } from "../frontend/src/lib/scene3dWalls.js";
import { buildLaneLayer, lineInside, clipBox } from "../frontend/src/lib/scene3dRolls.js";
import { tileGridOf, piecePolygon, surfaceLayout, TILE_LAYOUT_SCHEMA, groutColorOf, clipRegion, clipPiece } from "../frontend/src/lib/scene3dTile.js";
import { getPattern } from "../frontend/src/lib/tile/tilePatterns/index.js";
import { buildSplineScene } from "../frontend/src/lib/scene3dSpline.js";
import { slabGeometry, ribbonGeometry, planSkinMesh, fitToContent, cameraPreset, quadsGeometry, barsGeometry, flatsGeometry, polysGeometry } from "../frontend/src/lib/scene3dThree.js";
import { buildWallModel } from "../frontend/src/lib/wallModel.js";
import { figureRollPlans, seamLfForStrips, computeRollLayout, rollConfigFromSetup, defaultRollSetup } from "../frontend/src/lib/rollgoods.js";
import { PROFILE_COLORS } from "../frontend/src/lib/wallElevationSvg.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 1e-6) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const test = (name, fn) => { try { fn(); } catch (e) { console.error(`✗ ${name}`); throw e; } };

const SHEET = { widthPx: 1000, heightPx: 2000, upp: 0.05 };
const COND = { id: "c1", finish_tag: "CPT-1", color: "#2f7d54", flooring_type: "carpet" };
const SQ_NORM = [[0, 0], [0.1, 0], [0.1, 0.05], [0, 0.05]];

// ── Kevin's builder cases, on the fixed (+y) mapping ─────────────────────────────────────────
test("toWorldFt / planPlane / winding (handedness fix)", () => {
  eq(toWorldFt(SQ_NORM, SHEET), [[0, 0], [5, 0], [5, 5], [0, 5]], "feet scale, y KEPT (+y = world +Z — a rotation, not a mirror)");
  eq(planPlane(SHEET), { wFt: 50, hFt: 100, cx: 25, cw: 50 }, "plan centred at +hFt/2");
  assert.throws(() => planPlane({ ...SHEET, upp: null }), /scale/i); n++;
  const w = toWorldFt(SQ_NORM, SHEET);
  eq([worldWindingCCW(w), worldWindingCCW(ringCCW(w)), worldWindingCCW(ringCCW([...w].reverse()))], [true, true, true], "no reflection, so no flip; ringCCW normalizes");
  eq(ftIn(7 + 4 / 12), `7'-4"`, "ft-in label"); eq(ftIn(3.5 / 12), `0'-3½"`, "eighths");
});
test("floors: nominal / thickness / holes / deducts", () => {
  const f = { id: "f1", sheet_id: "a", condition_id: "c1", measure_role: "floor_area", verts_norm: SQ_NORM, computed: {} };
  let r = buildScene({ shapes: [f], conditions: [COND], sheet: SHEET });
  eq([r.slabs.length, r.slabs[0].z0, r.slabs[0].z1], [1, 0, NOMINAL_THICKNESS_FT], "nominal slab");
  ok(r.notes.some((x) => x.kind === "nominal-thickness"), "nominal note");
  r = buildScene({ shapes: [f], conditions: [{ ...COND, thickness_in: 0.5 }], sheet: SHEET });
  near(r.slabs[0].z1, 0.5 / 12, "thickness_in/12"); ok(!r.notes.some((x) => x.kind === "nominal-thickness"), "no note");
  const holed = { ...f, verts_norm_holes: [[[0.02, 0.01], [0.04, 0.01], [0.04, 0.02], [0.02, 0.02]]] };
  r = buildScene({ shapes: [holed], conditions: [COND], sheet: SHEET });
  eq(r.slabs[0].holes_ft.length, 1, "hole carried"); ok(!worldWindingCCW(r.slabs[0].holes_ft[0]), "hole wound opposite");
  const recon = { id: "d0", sheet_id: "a", condition_id: "c1", measure_role: "deduct", cuts_shape_id: "f1", verts_norm: SQ_NORM, computed: {} };
  eq(buildScene({ shapes: [f, recon], conditions: [COND], sheet: SHEET }).slabs.length, 1, "a reconciled cutout renders as nothing");
  // #354: a free deduct of the SAME condition inside the floor is its hole, never a red volume
  const own = { id: "d1", sheet_id: "a", condition_id: "c1", measure_role: "deduct", verts_norm: [[0.02, 0.01], [0.04, 0.01], [0.04, 0.02], [0.02, 0.02]], computed: {} };
  r = buildScene({ shapes: [f, own], conditions: [COND], sheet: SHEET });
  eq([r.slabs.length, r.slabs[0].holes_ft.length, r.slabs[0].claimedDeducts], [1, 1, ["d1"]], "claimed as a hole");
  const other = { ...own, id: "d2", verts_norm: [[0.5, 0.5], [0.6, 0.5], [0.6, 0.6], [0.5, 0.6]] };
  r = buildScene({ shapes: [f, other], conditions: [COND], sheet: SHEET });
  const ex = r.slabs.find((s) => s.kind === "excluded");
  ok(ex && ex.color === EXCLUDED_COLOR, "a deduct outside its floor stays an excluded volume");
  // wall faces drawn flat on an elevation are not floors
  r = buildScene({ shapes: [{ ...f, condition_id: "w" }], conditions: [{ id: "w", finish_tag: "WT", labor_class: "wall", flooring_type: "ceramic" }], sheet: SHEET });
  eq([r.slabs.length, r.notes.some((x) => x.kind === "wall-faces-flat")], [0, true], "an elevation face is not a slab");
});
test("stacking: two conditions on one footprint are layers, under-layer first", () => {
  const conds = [{ id: "lvt", finish_tag: "UNIT-LVT A1", flooring_type: "lvt" }, { id: "gyp", finish_tag: "GYP+UNDERLAY-L2-3 A1", flooring_type: "lvt" }];
  const shapes = [{ id: "a", condition_id: "lvt", measure_role: "floor_area", verts_norm: SQ_NORM }, { id: "b", condition_id: "gyp", measure_role: "floor_area", verts_norm: SQ_NORM }];
  const r = buildScene({ shapes, conditions: conds, sheet: SHEET });
  const a = r.slabs.find((s) => s.shapeId === "a"), b = r.slabs.find((s) => s.shapeId === "b");
  eq(b.z0, 0, "the underlayment is on the floor");
  ok(a.z0 >= b.z1, "the LVT sits on it (never z-fights)");
});
test("base, transitions, counts (the app's condition model, no extrude_* fields)", () => {
  const conds = [
    { id: "f", finish_tag: "LVT-1", flooring_type: "lvt", thickness_in: 0.25 },
    { id: "g", finish_tag: "CPT-1", flooring_type: "carpet", thickness_in: 0.5 },
    { id: "rb", finish_tag: "RB-1", flooring_type: "base", height_ft: 4 / 12 },
    { id: "rb0", finish_tag: "RB-2", flooring_type: "base" },
    { id: "tr", finish_tag: "TRN-1", flooring_type: "transition" },
    { id: "cg", finish_tag: "CG-1", flooring_type: "accessory", height_ft: 4 },
    { id: "grd", finish_tag: "GRD", flooring_type: "accessory" },
  ];
  const A = [[0, 0], [0.1, 0], [0.1, 0.05], [0, 0.05]], B = [[0.1, 0], [0.2, 0], [0.2, 0.05], [0.1, 0.05]];
  const shapes = [
    { id: "fa", condition_id: "f", measure_role: "floor_area", verts_norm: A },
    { id: "fb", condition_id: "g", measure_role: "floor_area", verts_norm: B },
    { id: "b1", condition_id: "rb", measure_role: "linear", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.05]], origin: { derived: { from_shape_id: "fa" } } },
    { id: "b2", condition_id: "rb0", measure_role: "linear", verts_norm: [[0, 0.05], [0.1, 0.05]] },
    { id: "t1", condition_id: "tr", measure_role: "linear", verts_norm: [[0.1, 0], [0.1, 0.05]], origin: { derived: { between_shape_ids: ["fa", "fb"] } } },
    { id: "t2", condition_id: "tr", measure_role: "linear", verts_norm: [[0.1, 0.01], [0.1, 0.04]] },
    { id: "p1", condition_id: "cg", measure_role: "count", verts_norm: [[0.05, 0.02]] },
    { id: "p2", condition_id: "grd", measure_role: "count", verts_norm: [[0.05, 0.02]] },
  ];
  const r = buildScene({ shapes, conditions: conds, sheet: SHEET });
  const b1 = r.ribbons.find((x) => x.shapeId === "b1"), b2 = r.ribbons.find((x) => x.shapeId === "b2");
  eq([b1.mode, b1.kind, b1.side], ["vertical", "base", "interior"], "derived base: a vertical ribbon on its room's side");
  near(b1.z1 - b1.z0, 4 / 12, "base height = the condition's height_ft");
  near(b1.z0, 0.25 / 12, "base stands on its floor");
  // nudged INTO room fa: the first segment runs along y=0 (north edge), the room is south (+y)
  ok(b1.path_ft[0][1] > 0, "derived base offset into the room (+y, south)");
  eq([b2.translucent, +(b2.z1 - b2.z0).toFixed(4)], [true, +NOMINAL_BASE_FT.toFixed(4)], "unset base height → nominal 4\", translucent");
  const t1 = r.ribbons.find((x) => x.shapeId === "t1"), t2 = r.ribbons.find((x) => x.shapeId === "t2");
  eq([t1.mode, t1.kind], ["flush", "transition"], "transition → flush strip");
  near(t1.z0, 0.5 / 12, "on the HIGHER of its two floors (id Map, not shapes.find)");
  near(t2.z0, 0.5 / 12, "hand-drawn transition: the higher floor by point samples");
  eq(r.posts.map((p) => p.shapeId), ["p1"], "only a count WITH a height stands up");
});
test("ribbon math (Kevin's): miter clamp, nudge every vertex, degenerate points", () => {
  const r = buildRibbon([[0, 0], [10, 0], [0.2, 0.05]], 0.05);
  const TOL = MITER_LIMIT * 0.05 + 1e-6, xs = r.positions.filter((_, i) => i % 2 === 0), ys = r.positions.filter((_, i) => i % 2 === 1);
  ok(Math.max(...xs) <= 10 + TOL && Math.min(...xs) >= -TOL && Math.max(...ys) <= 0.05 + TOL && Math.min(...ys) >= -TOL, "no miter spike");
  eq(nudgePath([[0, 0], [5, 0]], 0.02), [[0, 0.02], [5, 0.02]], "nudge moves the last vertex too");
  ok(buildRibbon([[0, 0], [0, 0], [5, 0], [5, 0]], 0.05).positions.every(Number.isFinite), "degenerate points filtered");
  const inset = insetRing([[0, 0], [10, 0], [10, 10], [0, 10]], 1);
  ok(inset.every(([x, y]) => x > 0 && x < 10 && y > 0 && y < 10), "insetRing lands inside the room on the fixed frame");
});
test("pick ranges (Kevin's): record + resolve, non-indexed only", () => {
  const g = (k) => ({ attributes: { position: { count: k } }, index: null });
  const ranges = buildShapeRanges([{ shapeId: "a", geometry: g(6) }, { shapeId: "face:x", geometry: g(3) }]);
  eq(ranges, [{ shapeId: "a", start: 0, count: 6 }, { shapeId: "face:x", start: 6, count: 3 }], "ranges accumulate");
  eq([resolveShapeAt(ranges, 0), resolveShapeAt(ranges, 1), resolveShapeAt(ranges, 2), resolveShapeAt(ranges, 3)], ["a", "a", "face:x", null], "faceIndex → pick id");
  assert.throws(() => assertNonIndexed({ index: {} }, "t"), /indexed/); n++;
  eq(uvPlanar([[3, 4]], 1.5), [[2, -4 / 1.5]], "uvPlanar: v grows toward sheet north");
  const grid = bboxGrid([{ id: 1, bbox: [0, 0, 1, 1] }, { id: 2, bbox: [5, 5, 6, 6] }]);
  eq([grid.query(0.5, 0.5).map((x) => x.id), grid.query(5.5, 5.5).map((x) => x.id), grid.query(3, 3).length], [[1], [2], 0], "bbox grid");
});

// ── handedness: what the DEFAULT camera shows (the patch's four cases, three's own math) ─────
const H_SHEET = { widthPx: 2000, heightPx: 1000, upp: 0.05 };
const rect = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
function renderDefault(extra = []) {
  const conds = [{ id: "cF", finish_tag: "CPT-1", color: "#2f7d54" }, { id: "cW", finish_tag: "WT-1", height_ft: 4 }, { id: "cP", finish_tag: "CG-1", height_ft: 4 }];
  const shapes = [
    { id: "ne", condition_id: "cF", measure_role: "floor_area", verts_norm: rect(0.7, 0.1, 0.9, 0.3) },
    { id: "sw", condition_id: "cF", measure_role: "floor_area", verts_norm: rect(0.1, 0.7, 0.3, 0.9) },
    { id: "wall", condition_id: "cW", measure_role: "surface_area", verts_norm: [[0.7, 0.1], [0.9, 0.1]], height_ft: 4 },
    { id: "post", condition_id: "cP", measure_role: "count", verts_norm: [[0.8, 0.2]] }, ...extra,
  ];
  const sc = buildScene({ shapes, conditions: conds, sheet: H_SHEET });
  const root = new THREE.Group(), mat = new THREE.MeshBasicMaterial(), byId = {};
  for (const s of sc.slabs) { const m = new THREE.Mesh(slabGeometry(s), mat); root.add(m); byId[s.shapeId] = m; }
  for (const r of sc.ribbons) { const m = new THREE.Mesh(ribbonGeometry(r, RIBBON_HALF_FT), mat); root.add(m); byId[r.shapeId] = m; }
  for (const p of sc.posts) { const o = new THREE.Object3D(); o.position.set(p.pt_ft[0], 0, p.pt_ft[1]); root.add(o); byId[p.shapeId] = o; }
  const camera = new THREE.PerspectiveCamera(45, 1.5, 0.1, 1000);
  const controls = new OrbitControls(camera);
  fitToContent(camera, controls, root);
  camera.updateMatrixWorld(true);
  const ndc = (v) => v.clone().project(camera);
  const centerOf = (o) => { o.updateMatrixWorld(true); if (!o.geometry) return o.getWorldPosition(new THREE.Vector3()); o.geometry.computeBoundingBox(); return o.geometry.boundingBox.getCenter(new THREE.Vector3()).applyMatrix4(o.matrixWorld); };
  return { camera, byId, ndc, centerOf, root, controls };
}
test("handedness: sheet north-east renders screen upper-right, south-west lower-left", () => {
  const { byId, ndc, centerOf } = renderDefault();
  const ne = ndc(centerOf(byId.ne)), sw = ndc(centerOf(byId.sw));
  ok(ne.x > 0.1 && ne.y > 0.1, `NE room at NDC (${ne.x.toFixed(2)}, ${ne.y.toFixed(2)}) — expected upper-right`);
  ok(sw.x < -0.1 && sw.y < -0.1, `SW room at NDC (${sw.x.toFixed(2)}, ${sw.y.toFixed(2)}) — expected lower-left`);
});
test("handedness: a wall on a room's north edge renders above it; a post inside stays inside", () => {
  const { byId, ndc, centerOf } = renderDefault();
  const room = ndc(centerOf(byId.ne)), c = centerOf(byId.wall), wall = ndc(new THREE.Vector3(c.x, 0, c.z)), post = ndc(centerOf(byId.post));
  ok(wall.y > room.y, "north wall above the room");
  ok(Math.abs(post.x - room.x) < 0.02 && Math.abs(post.y - room.y) < 0.02, "post at the room's centre");
});
test("handedness: the default camera looks straight down, screen-up = sheet north (−Z)", () => {
  const { camera } = renderDefault();
  ok(camera.getWorldDirection(new THREE.Vector3()).y < -0.99, "looking down");
  ok(new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion).z < -0.99, "screen-up is world −Z");
});
test("handedness: the plan skin puts each image pixel under the shape traced on it; title block reads upright", () => {
  const { ndc } = renderDefault();
  const mesh = planSkinMesh(H_SHEET, { width: 2000, height: 1000 });
  mesh.updateMatrixWorld(true);
  const flipY = mesh.material.map.flipY;
  const px = (x, z) => {
    const hit = new THREE.Raycaster(new THREE.Vector3(x, 10, z), new THREE.Vector3(0, -1, 0)).intersectObject(mesh)[0];
    return [hit.uv.x * 2000, (flipY ? 1 - hit.uv.y : hit.uv.y) * 1000];
  };
  const close = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 1;
  ok(close(px(80, 10), [1600, 200]), "NE room over its own pixels");
  ok(close(px(20, 40), [400, 800]), "SW room over its own pixels");
  const tl = ndc(new THREE.Vector3(0, 0, 0)), br = ndc(new THREE.Vector3(100, 0, 50));
  ok(tl.x < br.x && tl.y > br.y, "image top-left renders upper-left of its bottom-right (no mirror)");
});
test("camera presets: orbit from the south-east above; an elevation looks square at the face", () => {
  const { camera, controls, root } = renderDefault();
  cameraPreset("orbit", camera, controls, root);
  const d = camera.getWorldDirection(new THREE.Vector3());
  ok(d.y < -0.3 && d.x < 0 && d.z < 0, "orbit looks down, north-west");
  cameraPreset("elevation", camera, controls, root, { center: [80, 2, 5], normal: [0, 0, 1], width: 10, height: 4 });
  const e = camera.getWorldDirection(new THREE.Vector3());
  ok(e.z < -0.999, "looking straight at a south-facing face (−Z)");
});

// ── walls from the wall model ──────────────────────────────────────────────────────────────────
const P = (x, y) => ({ x, y });
const wrun = (id, condId, pts, h, wall = {}, extra = {}) => ({ id, condId, sheet: "s1", pts: pts.map(([x, y]) => P(x, y)), heightFt: h, wall, label: "", areaSf: 0, vertsNorm: pts.map(([x, y]) => [x / 100, y / 100]), ...extra });
const wcond = (id, tag, extra = {}) => ({ id, finish_tag: tag, flooring_type: "ceramic", labor_class: "wall", multiplier: 1, color: "#3b82f6", ...extra });
// a 10 × 8 ft restroom; the floor is the room (y down: north wall at y = 10)
const ROOM = [P(10, 10), P(20, 10), P(20, 18), P(10, 18)];
function restroomModel() {
  const conds = [
    wcond("wt", "WT-1", { buildup: [{ role: "trim", item: "Schluter RONDEC edge trim" }], tile_spec: { nominal: { value: { w_in: 12, h_in: 24 } }, joint_in: { value: 0.125 }, pattern: { value: "horizontal stack" }, grout_color: { value: "Biscuit" } } }),
    wcond("ws", "WT-2 wainscot", { buildup: [{ role: "trim", item: "Schluter JOLLY" }] }),
  ];
  const runs = [
    wrun("n", "wt", [[10, 10], [20, 10]], 8, { top: "ceiling", openings: [{ id: "d1", kind: "door", u_ft: 1, width_ft: 3, sill_ft: 0, head_ft: 7 }], niches: [{ id: "n1", u_ft: 6, sill_ft: 4, width_ft: 1, height_ft: 2, depth_ft: 0.3 }] }),
    wrun("e", "wt", [[20, 10], [20, 18]], 8, { top: "ceiling", benches: [{ id: "b1", u_ft: 2, width_ft: 3, depth_ft: 1.5, height_ft: 1.5 }] }),
    // header:false — a 4' wainscot run between two 8' runs otherwise reads as tile over a door (wallModel findHeaders)
    wrun("s", "ws", [[20, 18], [10, 18]], 4, { top: "exposed", header: false }),
    wrun("w", "wt", [[10, 18], [10, 10]], 8, { top: "ceiling" }),
  ];
  const model = buildWallModel({ runs, conditions: conds, floorRingsBySheet: { s1: [ROOM] } });
  model.walls.forEach((w) => { w.sheet_id = "s1"; });
  return { model, conds };
}
test("walls: each face on its tiled side, openings cut, the wainscot trimmed, context above it", () => {
  const { model, conds } = restroomModel();
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds });
  const w = model.walls[0];
  eq([model.walls.length, w.closed, w.faceSide !== 0], [1, true, true], "one closed wall, side known from the floor");
  const north = w.faces.find((f) => f.run.id === "n");
  const fr = faceFrame(north, w.faceSide);
  eq([Math.sign(fr.n[1]), (Math.round(fr.n[0] * 1e6) / 1e6) || 0], [1, 0], "the north wall's tile faces SOUTH (+y), into the room");
  const nq = L.quads.filter((q) => q.pickId === `face:${north.id}` && q.layer === "tile");
  const area = nq.reduce((m, q) => m + Math.hypot(q.pts[1][0] - q.pts[0][0], q.pts[1][2] - q.pts[0][2]) * (q.pts[2][1] - q.pts[1][1]), 0);
  near(area, 10 * 8 - 3 * 7 - 1 * 2, "tile area = gross − door − niche opening", 1e-6);
  ok(nq.every((q) => q.pts.every((p) => Math.abs(p[2] - (10 + TILE_OFF_FT)) < 1e-9)), "the face sits on the wall line, 1/8\" proud, toward the room");
  ok(!nq.some((q) => { const x0 = Math.min(...q.pts.map((p) => p[0])), x1 = Math.max(...q.pts.map((p) => p[0])), y0 = Math.min(...q.pts.map((p) => p[1])); return x0 < 12.9 && x1 > 11.1 && y0 < 6.9; }), "nothing tiled in the door (u 1–4, 0–7')");
  // the wainscot: exposed top trimmed in ITS family's colour, context wall above it to the ceiling
  const south = w.faces.find((f) => f.run.id === "s");
  const topBar = L.bars.find((b) => b.pickId && L.info.get(b.pickId)?.title.includes("top edge") && Math.abs(b.a[1] - 4) < 1e-9 && Math.abs(b.b[1] - 4) < 1e-9);
  ok(topBar && topBar.family === "JOLLY" && topBar.color === PROFILE_COLORS.JOLLY, "wainscot top: a JOLLY bar at 4'-0\"");
  ok(L.quads.some((q) => q.layer === "context" && q.shapeId === "s" && Math.max(...q.pts.map((p) => p[1])) === 8), "context wall above the wainscot to the full-height faces' 8'-0\"");
  ok(L.bars.some((b) => b.family === "RONDEC" && Math.abs(b.a[1] - 4) < 1e-9 && Math.abs(b.b[1] - 8) < 1e-9), "the 4' → 8' step at the corner is an exposed end on the TALLER face, in its family (RONDEC)");
  eq(south.top, "exposed", "wainscot top exposed");
  // sealant lines at the floor and inside corners (no profile named)
  ok(L.lines.some((l) => l.layer === "sealant" && l.a[1] === 0 && l.b[1] === 0), "floor line = sealant");
  eq(L.elevations.length, w.faces.length, "one elevation preset per face");
});
test("walls: niche recessed behind the face, bench standing out of it", () => {
  const { model, conds } = restroomModel();
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds });
  const nq = L.quads.filter((q) => q.pickId?.startsWith("niche:"));
  eq(nq.length, 5, "back + sill + head + two jambs");
  const back = nq[0];
  ok(back.pts.every((p) => Math.abs(p[2] - (10 + TILE_OFF_FT - 0.3)) < 1e-9), "the back sits 0.3' INTO the wall (−y, away from the room)");
  eq([Math.min(...back.pts.map((p) => p[1])), Math.max(...back.pts.map((p) => p[1]))], [4, 6], "sill 4' → head 6'");
  const bq = L.quads.filter((q) => q.pickId?.startsWith("bench:"));
  const front = bq[1];
  ok(front.pts.every((p) => Math.abs(p[0] - (20 - TILE_OFF_FT - 1.5)) < 1e-9), "the bench front stands 1.5' out of the east wall (−x, into the room)");
  eq(Math.max(...bq[0].pts.map((p) => p[1])), 1.5, "bench top at 1'-6\"");
  ok(L.info.get(nq[0].pickId).rows.some(([k, v]) => k === "Returns (tiled)" && v === "1.8 SF"), "niche chip: returns 2 × 0.3 × (1 + 2)");
});
test("walls: tub surround starts at the rim, backsplash at the counter; context under them", () => {
  const conds = [wcond("tub", "UNIT-WT (tub/shower surround)"), wcond("bs", "UNIT-BS backsplash")];
  const runs = [
    wrun("t", "tub", [[0, 0], [0, 2.67], [5, 2.67], [5, 0]], 5 + 10 / 12, { bottom: "tub", base_ft: 1.5 }),
    wrun("k", "bs", [[30, 0], [30, 5.5]], 1.5, { bottom: "none" }),
  ];
  const model = buildWallModel({ runs, conditions: conds, floorRingsBySheet: { s1: [[P(-5, -5), P(40, -5), P(40, 20), P(-5, 20)]] } });
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds });
  const tubFace = model.walls.find((w) => w.runIds.includes("t")).faces[1];
  eq(faceBase(tubFace), { base: 1.5, from: "run", what: "tub rim" }, "the run's base_ft wins");
  const tq = L.quads.filter((q) => q.pickId === `face:${tubFace.id}` && q.layer === "tile");
  eq([Math.min(...tq.flatMap((q) => q.pts.map((p) => p[1]))), +Math.max(...tq.flatMap((q) => q.pts.map((p) => p[1]))).toFixed(4)], [1.5, 7.3333], "tile 1'-6\" → 7'-4\" AFF");
  ok(L.quads.some((q) => q.pickId?.startsWith("tub:")), "a tub drawn as context");
  const bsFace = model.walls.find((w) => w.runIds.includes("k")).faces[0];
  eq(faceBase(bsFace).base, 3, "backsplash carried at the counter, 3'-0\"");
  ok(L.notes.some((x) => /counter/.test(x.text)), "…and says it is assumed");
  eq(faceBase({ ...tubFace, run: { ...tubFace.run, wall: {} } }).base, TUB_RIM_FT, "a tub bottom with no base_ft → the 1'-6\" rim, assumed");
  eq(rectsMinusHoles(10, 8, [[1, 0, 4, 7]]).reduce((m, [a, b, c, d]) => m + (c - a) * (d - b), 0), 80 - 21, "rects minus holes: exact area");
});

// ── roll lanes, seams, pattern phase, one piece ─────────────────────────────────────────────────
function rollFixture(setup) {
  const cond = { id: "cpt", finish_tag: "CPT-1", flooring_type: "carpet", roll_setup: { ...defaultRollSetup("carpet"), ...setup }, color: "#aa7744" };
  const ringN = rect(0, 0, 0.2, 0.2);           // 20 × 20 ft on a 100 ft sheet — two lanes of a 12' roll
  const S = { widthPx: 1000, heightPx: 1000, upp: 0.1 };
  const shapes = [{ id: "r1", sheet_id: "s1", condition_id: "cpt", measure_role: "floor_area", verts_norm: ringN, computed: { area_sf: 400 } }];
  const rooms = [{ id: "r1", condId: "cpt", name: "", ring: toWorldFt(ringN, S).map(([x, y]) => ({ x, y })), holes: [], areaSf: 400 }];
  const plans = figureRollPlans([cond], rooms);
  return { cond, S, shapes, plans, sheetOf: { r1: "s1" } };
}
test("rolls: lanes clipped to the room, seams drawn = seams priced", () => {
  const { cond, S, shapes, plans, sheetOf } = rollFixture({ direction: "ew" });
  const sc = buildSplineScene({ shapes, conditions: [cond], sheetId: "s1", sheet: S, rollPlan: { plans, sheetOf } });
  const strips = plans[0].layout.strips.filter((s) => !s.copy);
  eq(sc.rolls.stats.lanes, strips.length, "one lane per strip");
  ok(sc.rolls.flats.filter((f) => f.kind !== "seam").every((f) => f.ring.every(([x, y]) => x >= -1e-9 && x <= 20 + 1e-9 && y >= -1e-9 && y <= 20 + 1e-9)), "lanes stay in the room");
  ok(sc.stats.seamLfDrawn > 0, "the room seams");
  near(sc.stats.seamLfDrawn, seamLfForStrips(strips), "drawn seam LF = the engine's priced seam LF", 0.011);
  ok(sc.seamCheck.every((x) => x.ok), "seam check passes");
  const tones = new Set(sc.rolls.flats.filter((f) => f.kind !== "seam").map((f) => f.color));
  ok(tones.size >= 2 || strips.length === 1, "lanes alternate tones");
});
test("rolls: pattern ticks on each drop, phased by its own offset (half-drop)", () => {
  const { cond, S, shapes, plans, sheetOf } = rollFixture({ direction: "ew", pattern_repeat_length_in: 24, pattern_repeat_width_in: 12, pattern_match: "half_drop" });
  const L = buildLaneLayer({ plans, sheetId: "s1", sheetOf, slabBySrc: new Map(buildScene({ shapes, conditions: [cond], sheet: S }).slabs.map((s) => [s.shapeId, s])), condById: new Map([["cpt", cond]]) });
  const strips = plans[0].layout.strips.filter((s) => !s.copy && s.patternRepeats > 0);
  ok(strips.length >= 2, "two matched drops");
  const ticks = L.lines.filter((l) => l.kind === "tick");
  const at = (st) => ticks.filter((t) => t.a[2] > st.coverMin - 1e-6 && t.a[2] < st.coverMax - 1e-6).map((t) => t.a[0]).sort((a, b) => a - b);
  const s0 = strips.find((s) => !s.patternOffset), s1 = strips.find((s) => s.patternOffset);
  const t0 = at(s0), t1 = at(s1);
  near(t0[0], s0.runMin + 2, "straight drop: first repeat line at the head + R", 1e-6);
  near(t1[0], s1.runMin + 1, "half-drop lane: first repeat line at the head + R/2", 1e-6);
  near(t0[1] - t0[0], 2, "ticks every R", 1e-6);
});
test("rolls: a one-piece room and a hole (claimed deduct) are honoured", () => {
  const cond = { id: "cpt", finish_tag: "CPT-1", flooring_type: "carpet", roll_setup: { ...defaultRollSetup("carpet"), one_piece_to_roll_width: true, wall_overage_in: 6 } };
  const S = { widthPx: 1000, heightPx: 1000, upp: 0.1 };
  const ring = rect(0, 0, 0.3, 0.118);          // 30 × 11.8 ft — fits the 12' roll in one piece
  const shapes = [{ id: "r1", sheet_id: "s1", condition_id: "cpt", measure_role: "floor_area", verts_norm: ring, computed: { area_sf: 354 } },
    { id: "d1", sheet_id: "s1", condition_id: "cpt", measure_role: "deduct", verts_norm: rect(0.1, 0.03, 0.12, 0.06), computed: { area_sf: 6 } }];
  const rooms = [{ id: "r1", condId: "cpt", ring: toWorldFt(ring, S).map(([x, y]) => ({ x, y })), holes: [toWorldFt(rect(0.1, 0.03, 0.12, 0.06), S).map(([x, y]) => ({ x, y }))], areaSf: 348 }];
  const plans = figureRollPlans([cond], rooms);
  const sc = buildSplineScene({ shapes, conditions: [cond], sheetId: "s1", sheet: S, rollPlan: { plans, sheetOf: { r1: "s1", d1: "s1" } } });
  ok(plans[0].layout.strips.some((s) => s.onePiece), "the engine laid it in one piece");
  eq(sc.rolls.stats.onePiece, 1, "…and the view flags it");
  ok(sc.rolls.flats.some((f) => f.holes.length === 1), "the lane carries the deduct as a hole");
  eq(lineInside([[0, 0], [10, 0], [10, 10], [0, 10]], [[[4, 4], [6, 4], [6, 6], [4, 6]]], 0, 5, 0, 10), [[0, 4], [6, 10]], "a line through a hole splits");
  eq(clipBox([[0, 0], [10, 0], [10, 10], [0, 10]], 0, 2, 5).length, 4, "clipBox");
});
test("membranes: floor drops with their end splices", () => {
  const S = { widthPx: 1000, heightPx: 1000, upp: 0.1 };
  const cond = { id: "sh", finish_tag: "TL-1", flooring_type: "ceramic" };
  const ring = rect(0, 0, 0.1, 0.05);
  const shapes = [{ id: "f", sheet_id: "s1", condition_id: "sh", measure_role: "floor_area", verts_norm: ring }];
  const strip = { id: "f:0", srcId: "f", laneIndex: 0, laneCount: 1, laneAxis: "y", laneMin: 0, laneMax: 3.28, coverMin: 0, coverMax: 3.28, runMin: 0, runMax: 10, minOverageFt: 0, maxOverageFt: 0, splices: [{ atFt: 6, widthFt: 3.28 }] };
  const plan = { key: "k", conditionId: "sh", rowItem: "Schluter KERDI", layout: { strips: [strip] }, rolls: [], orderSf: 40 };
  const sc = buildSplineScene({ shapes, conditions: [cond], sheetId: "s1", sheet: S, membranePlan: { plans: [plan], sheetOf: { f: "s1" } } });
  eq(sc.membranes.stats.lanes, 1, "one drop");
  const sp = sc.membranes.lines.filter((l) => l.kind === "splice");
  eq(sp.length, 1, "one splice"); near(sp[0].a[0], 6, "the splice sits 6' from the cut's head");
  ok(sc.membranes.flats[0].y > sc.slabs[0].z1, "the drop lies on the slab");
});

// ── tile: the grid stand-in and the laid-piece contract ─────────────────────────────────────────
test("tile: grout grid from tile_spec (documents) or the build-up, the laid-piece contract", () => {
  const g = tileGridOf({ tile_spec: { nominal: { value: { w_in: 12, h_in: 24 } }, joint_in: { value: 0.125 }, pattern: { value: "horizontal stack" }, grout_color: { value: "Biscuit 14" } } });
  eq([g.wFt, g.hFt, g.pattern, g.from, g.grout.stated], [2, 1, "stacked", "documents", true], "12x24 horizontal stack → 24\" along the wall");
  const b = tileGridOf({ buildup: [{ role: "finish", item: "Brand X 12x24 vertical offset" }, { role: "sundry", grout: { joint_in: 0.0625 } }] });
  eq([b.wFt, b.hFt, b.pattern, b.jointIn, /build-up/.test(b.from)], [1, 2, "running", 0.0625, true], "the build-up's size, labelled as such");
  eq(tileGridOf({ finish_tag: "WT" }), null, "no size anywhere → no grid (finish colour only)");
  eq(groutColorOf("Mapei Frost").stated, true, "grout words → a swatch");
  const q = piecePolygon({ cx: 1, cy: 1, w: 2, h: 1, rot: 0 });
  eq(q, [[0, 0.5], [2, 0.5], [2, 1.5], [0, 1.5]], "Kevin's TileQuad → outline");
  const { model, conds } = restroomModel();
  const faceId = model.walls[0].faces.find((f) => f.run.id === "w").id;
  const layout = { schema: TILE_LAYOUT_SCHEMA, faces: { [faceId]: { joint_in: 0.125, grout_color: "white", pieces: [{ poly: [[0, 0], [2, 0], [2, 1], [0, 1]], cls: "full" }, { cx: 3, cy: 0.5, w: 2, h: 1, cls: "cut" }] } } };
  eq(surfaceLayout(layout, "face", faceId).pieces.length, 2, "both piece forms read");
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds, tileLayout: layout });
  const pcs = L.pieces.filter((p) => p.pickId === `face:${faceId}`);
  eq(pcs.length, 2, "laid pieces drawn on their face");
  // the west run goes (10,18) → (10,10): s = 0 at y = 18, climbing north; v up from the floor
  ok(pcs[0].poly3.some((p) => Math.abs(p[2] - 18) < 1e-9 && p[1] === 0) && pcs[0].poly3.some((p) => Math.abs(p[2] - 16) < 1e-9 && p[1] === 1), "piece (s,v) → the face's own frame");
  ok(L.quads.filter((q) => q.pickId === `face:${faceId}`).every((q) => q.color === groutColorOf("white").color), "the face behind laid pieces is grout");
  ok(L.quads.some((q) => q.grid === "wt"), "faces without a layout carry the grout grid");
});
// ── laid pieces are CUT to their surface (fix/herringbone-3d: the demo's herringbone ran past the room) ──
const shoelace = (r) => Math.abs(r.reduce((a, [x, y], i) => { const [u, v] = r[(i + 1) % r.length]; return a + x * v - u * y; }, 0)) / 2;
const pipR = (x, y, r) => { let c = false; for (let i = 0, j = r.length - 1; i < r.length; j = i++) { const [xi, yi] = r[i], [xj, yj] = r[j]; if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c; } return c; };
const onOrIn = (x, y, r, eps = 1e-6) => pipR(x, y, r) || r.some(([ax, ay], i) => { const [bx, by] = r[(i + 1) % r.length], L2 = (bx - ax) ** 2 + (by - ay) ** 2, t = L2 ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / L2)) : 0; return Math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)) <= eps; });
test("tile clip: a piece is cut to the ring minus its holes (inside, across an edge, around a hole, outside)", () => {
  const R = clipRegion([[0, 0], [10, 0], [10, 5], [5, 5], [5, 10], [0, 10]], [[[2, 2], [3, 2], [3, 3], [2, 3]]]);
  const inside = [[1, 1], [2, 1], [2, 1.5], [1, 1.5]];
  eq(clipPiece(inside, R), [{ poly: inside }], "wholly inside: drawn as laid, no overlay op");
  const edge = clipPiece([[9.5, 4.5], [10.5, 4.5], [10.5, 5.5], [9.5, 5.5]], R);
  near(shoelace(edge[0].poly), 0.25, "across the room's corner: only the quarter inside", 1e-9);
  const notch = clipPiece([[4, 4], [6, 4], [6, 6], [4, 6]], R);
  near(shoelace(notch[0].poly), 3, "across the L's inside corner: the L-shaped 3 SF", 1e-9);
  const ring = clipPiece([[1.5, 1.5], [3.5, 1.5], [3.5, 3.5], [1.5, 3.5]], R);
  eq([ring.length, ring[0].holes?.length], [1, 1], "a hole smaller than the tile stays a hole in it");
  eq(clipPiece([[7, 7], [8, 7], [8, 8], [7, 8]], R), [], "in the L's missing corner: not drawn");
  eq(clipPiece([[20, 20], [21, 20], [21, 21], [20, 21]], R), [], "far outside: not drawn");
  const g = polysGeometry([{ pickId: "x", poly3: ring[0].poly.map(([x, z]) => [x, 0, z]), holes3: ring[0].holes.map((h) => h.map(([x, z]) => [x, 0, z])) }]);
  const pos = g.geometry.attributes.position.array;
  let a = 0;
  for (let i = 0; i < pos.length; i += 9) a += Math.abs((pos[i + 3] - pos[i]) * (pos[i + 8] - pos[i + 2]) - (pos[i + 6] - pos[i]) * (pos[i + 5] - pos[i + 2])) / 2;
  near(a, 4 - 1, "the renderer triangulates the piece AROUND its hole", 1e-6);
});
test("tile 3D: a herringbone floor is cut to the room — nothing past the ring, no gap in the field", () => {
  const S = { widthPx: 1000, heightPx: 1000, upp: 0.02 };                       // 20' × 20' sheet
  const cond = { id: "pt", finish_tag: "PT-1", color: "#56595e", flooring_type: "porcelain" };
  const vn = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.3], [0.3, 0.3], [0.3, 0.45], [0.1, 0.45]];   // an L: 8' × 4' + 4' × 3'
  const hole = [[0.15, 0.15], [0.2, 0.15], [0.2, 0.2], [0.15, 0.2]];                       // a 1' column
  const shapes = [{ id: "f", sheet_id: "s1", condition_id: "pt", measure_role: "floor_area", verts_norm: vn, verts_norm_holes: [hole] }];
  const ringFt = toWorldFt(vn, S), holeFt = toWorldFt(hole, S);
  // 3×12 herringbone, 1/8" joint, laid over the room's bbox and past it — the whole tiles the engine hands over
  const quads = getPattern("herringbone").generate({ bounds: { minX: 1, minY: 1, maxX: 11, maxY: 9 }, w_ft: 1, h_ft: 0.25, joint_ft: 0.125 / 12, origin: [0, 0], rotation_deg: 0, skuId: "s" });
  const tileLayout = { schema: TILE_LAYOUT_SCHEMA, floors: { f: { joint_in: 0.125, pieces: quads.map((q) => ({ cx: q.cx, cy: q.cy, w: q.w, h: q.h, rot: q.rot, cls: "full" })) } }, faces: {} };
  const sc = buildSplineScene({ shapes, conditions: [cond], sheetId: "s1", sheet: S, tileLayout });
  const drawn = sc.floorPieces.map((p) => p.poly3.map(([x, , z]) => [x, z]));
  ok(drawn.length > 100, `pieces drawn (${drawn.length})`);
  ok(drawn.every((q) => q.every(([x, y]) => onOrIn(x, y, ringFt))), "every drawn vertex is on or inside the room ring (the field no longer runs past the room)");
  const [hx0, hy0] = holeFt[0], [hx1, hy1] = holeFt[2], E = 1e-6;
  ok(drawn.every((q) => q.every(([x, y]) => !(x > hx0 + E && x < hx1 - E && y > hy0 + E && y < hy1 - E))), "nothing drawn inside the column");
  const net = shoelace(ringFt) - shoelace(holeFt), laid = drawn.reduce((m, q) => m + shoelace(q), 0);
  // a 3×12 at a 1/8" joint covers 36 / (3.125 × 12.125) = 95.0 % of its cell — the rest is grout, not a gap
  ok(laid <= net + 1e-6 && laid / net > 0.94, `the drawn tile is the field less its grout: ${laid.toFixed(2)} of ${net.toFixed(2)} SF (${(laid / net).toFixed(3)})`);
});
test("tile 3D: a wall face's pieces are cut to the face and its openings / niche, turned pieces stay turned", () => {
  const { model, conds } = restroomModel();
  const w = model.walls[0], north = w.faces.find((f) => f.run.id === "n");
  // a diagonal field over the whole face and past it: 12×24 at 45°
  const quads = getPattern("diagonal").generate({ bounds: { minX: -2, minY: -2, maxX: north.len + 2, maxY: north.h + 2 }, w_ft: 2, h_ft: 1, joint_ft: 0.125 / 12, origin: [0, 0], rotation_deg: 45, skuId: "s" });
  const layout = { schema: TILE_LAYOUT_SCHEMA, faces: { [north.id]: { joint_in: 0.125, pieces: quads.map((q) => ({ cx: q.cx, cy: q.cy, w: q.w, h: q.h, rot: q.rot, cls: "full" })) } }, floors: {} };
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds, tileLayout: layout });
  const fr = faceFrame(north, w.faceSide), el = L.elevations.find((e) => e.id === north.id), b0 = el.center[1] - north.h / 2;
  const drawn = L.pieces.filter((p) => p.pickId === `face:${north.id}`).map((p) => p.poly3.map(([x, y, z]) => [(x - fr.o[0]) * fr.t[0] + (z - fr.o[1]) * fr.t[1], y - b0]));
  ok(drawn.length > 20, `pieces drawn on the face (${drawn.length})`);
  const E = 1e-6;
  ok(drawn.every((q) => q.every(([s, v]) => s >= -E && s <= north.len + E && v >= -E && v <= north.h + E)), "every drawn vertex is on the face (nothing past its ends, the floor or the ceiling)");
  const holes = [...north.openings.map((o) => [o.u0 - north.u0, o.sill, o.u1 - north.u0, o.head]), ...north.niches.map((n) => [n.u0 - north.u0, n.sill, n.u1 - north.u0, n.sill + n.h])];
  ok(holes.length === 2 && drawn.every((q) => q.every(([s, v]) => !holes.some(([a, b, c, d]) => s > a + E && s < c - E && v > b + E && v < d - E))), "nothing drawn across the door or the niche mouth");
  const diag = drawn.filter((q) => q.length === 4 && Math.abs(shoelace(q) - 2) < 1e-6);
  ok(diag.length > 3 && diag.every((q) => { const [a, b] = q; return Math.abs(Math.abs(b[0] - a[0]) - Math.abs(b[1] - a[1])) < 1e-6; }), "a full diagonal piece is drawn as the turned 12×24, not the upright box around it");
});
test("three batches: quads / bars / flats are non-indexed with pick ranges", () => {
  const { model, conds } = restroomModel();
  const L = buildWallLayer({ model, sheetId: "s1", conditions: conds });
  const q = quadsGeometry(L.quads.filter((x) => x.layer === "tile"), [2.0104, 1.0104]);
  ok(!q.geometry.index && q.ranges.length > 0 && q.geometry.attributes.uv, "quads: non-indexed, ranged, UVs");
  const b = barsGeometry(L.bars);
  eq(b.geometry.attributes.position.count, L.bars.length * 36, "a bar = 12 triangles");
  const f = flatsGeometry([{ pickId: "x", ring: [[0, 0], [4, 0], [4, 4], [0, 4]], holes: [[[1, 1], [2, 1], [2, 2], [1, 2]]], y: 0.1 }]);
  ok(f.geometry.attributes.position.count > 0 && f.ranges[0].shapeId === "x", "flat with a hole triangulates");
});

// ── isolation (Kevin's membership cases, then the speed) ──────────────────────────────────────
const sq = ([cx, cy], h) => [[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]];
const ROOM_A = { id: "fA", label: "A", measure_role: "floor_area", verts_norm: [[0, 0], [0.2, 0], [0.2, 0.2], [0, 0.2]] };
const ROOM_B = { id: "fB", label: "B", measure_role: "floor_area", verts_norm: [[0.2, 0], [0.4, 0], [0.4, 0.2], [0.2, 0.2]] };
const IN_A = [0.1, 0.1], IN_B = [0.3, 0.1], ON_WALL = [0.199, 0.1], NO_ROOM = [0.6, 0.6];
test("isolate3D: Kevin's membership cases, unchanged", () => {
  const legacy = [
    { id: "f1", label: "112", measure_role: "floor_area", verts_norm: [] },
    { id: "b1", label: "112", measure_role: "linear", verts_norm: [], origin: { derived: { from_shape_id: "f1" } } },
    { id: "f2", label: "114", measure_role: "floor_area", verts_norm: [] },
    { id: "w1", measure_role: "surface_area", verts_norm: [] },
  ];
  const v0 = isolate3D("f1", legacy);
  eq([v0.has("f1"), v0.has("b1"), v0.has("w1"), v0.has("f2"), isolate3D(null, legacy)], [true, true, true, false, null], "floor + derived + label; unlinked stays; other drops");
  const vis = (shape, extra = []) => isolate3D("fA", [ROOM_A, ROOM_B, shape, ...extra]).has(shape.id);
  eq(vis({ id: "d1", measure_role: "deduct", verts_norm: sq(IN_A, 0.02) }), true, "deduct in the room joins");
  eq(vis({ id: "d2", measure_role: "deduct", verts_norm: sq(IN_B, 0.02) }), false, "deduct in another room drops");
  eq(vis({ id: "d3", measure_role: "deduct", verts_norm: sq(ON_WALL, 0.001) }), true, "deduct on the shared wall stays");
  eq(vis({ id: "d4", measure_role: "deduct", verts_norm: sq(NO_ROOM, 0.02) }), true, "deduct in no room stays");
  eq(vis({ id: "fx", measure_role: "floor_area", verts_norm: sq(IN_B, 0.02) }), false, "unlabeled floor in another room drops");
  eq(vis({ id: "fy", measure_role: "floor_area", verts_norm: sq(IN_A, 0.02) }), true, "unlabeled floor in the room joins");
  eq(vis({ id: "l1", measure_role: "linear", verts_norm: sq(IN_B, 0.02), origin: { derived: { from_shape_id: "fA" } } }), true, "graph admission wins");
  eq([vis({ id: "c1", measure_role: "count", verts_norm: [IN_A] }), vis({ id: "c2", measure_role: "count", verts_norm: [IN_B] }), vis({ id: "c3", measure_role: "count", verts_norm: [ON_WALL] })], [true, false, true], "counts: join / drop / stay");
  eq([vis({ id: "r1", measure_role: "linear", verts_norm: [[0, 0.05], [0, 0.15]] }), vis({ id: "r2", measure_role: "surface_area", verts_norm: [[0.25, 0.05], [0.3, 0.05]] }), vis({ id: "r3", measure_role: "linear", verts_norm: [[0.1, 0.1], [0.3, 0.1]] }), vis({ id: "r4", measure_role: "surface_area", verts_norm: [] })], [true, false, true, true], "runs: own wall joins, other room drops, straddle stays, empty stays");
  const tr = { id: "tr1", measure_role: "linear", verts_norm: [[0.19, 0.19], [0.21, 0.19]], origin: { derived: { between_shape_ids: ["fA", "fB"] } } };
  const v2 = isolate3D("tr1", [ROOM_A, ROOM_B, tr, { id: "dA", measure_role: "deduct", verts_norm: sq(IN_A, 0.02) }, { id: "dB", measure_role: "deduct", verts_norm: sq(IN_B, 0.02) }]);
  eq([v2.has("dA"), v2.has("dB")], [true, true], "a transition resolves both rooms");
  const holed = { ...ROOM_A, verts_norm_holes: [[[0.198, 0.05], [0.2, 0.05], [0.2, 0.15], [0.198, 0.15]]] };
  eq(isolate3D("fA", [holed, ROOM_B, { id: "cH", measure_role: "count", verts_norm: [[0.199, 0.1]] }]).has("cH"), false, "a shape in the room's hole drops");
  const straddle = isolate3D("fa", [{ id: "fa", measure_role: "floor_area", verts_norm: sq([0.25, 0.25], 0.15) }, { id: "fb", measure_role: "floor_area", verts_norm: sq([0.55, 0.25], 0.15) }, { id: "fc", measure_role: "floor_area", verts_norm: sq([0.4, 0.25], 0.03) }]);
  eq([straddle.has("fb"), straddle.has("fc")], [false, true], "disjoint drops, straddler stays");
});
test("isolation: a unit (unit_type key, else connected rooms of the same ×N); a wall run's host room", () => {
  const conds = [{ id: "u1", unit_type: "UNIT A1 x66", multiplier: 66 }, { id: "u2", unit_type: "UNIT A1 x66", multiplier: 44 }, { id: "cor", multiplier: 1 }, { id: "k", multiplier: 2 }];
  const shapes = [
    { id: "a", sheet_id: "s", condition_id: "u1", measure_role: "floor_area", verts_norm: rect(0, 0, 0.1, 0.1) },
    { id: "b", sheet_id: "s", condition_id: "u2", measure_role: "floor_area", verts_norm: rect(0.1, 0, 0.2, 0.1) },
    { id: "c", sheet_id: "s", condition_id: "cor", measure_role: "floor_area", verts_norm: rect(0.2, 0, 0.3, 0.1) },
    { id: "w", sheet_id: "s", condition_id: "u1", measure_role: "surface_area", verts_norm: [[0.02, 0.02], [0.08, 0.02]] },
  ];
  const u = unitRoomsOf("a", shapes, conds);
  eq([u.by, [...u.roomIds].sort()], ["unit_type", ["a", "b"]], "the unit's rooms by unit_type");
  const v = isolateRooms(u.roomIds, shapes);
  eq([v.has("a"), v.has("b"), v.has("c"), v.has("w")], [true, true, false, true], "…and what is in them");
  // no key: rooms 0.5 ft apart (a partition) connect when the ×N matches
  const s2 = [
    { id: "x", sheet_id: "s", condition_id: "k", measure_role: "floor_area", verts_norm: rect(0, 0, 0.1, 0.1) },
    { id: "y", sheet_id: "s", condition_id: "k", measure_role: "floor_area", verts_norm: rect(0.105, 0, 0.2, 0.1) },
    { id: "z", sheet_id: "s", condition_id: "cor", measure_role: "floor_area", verts_norm: rect(0.205, 0, 0.3, 0.1) },
  ];
  const u2 = unitRoomsOf("x", s2, conds);
  eq([u2.by, [...u2.roomIds].sort()], ["connected", ["x", "y"]], "connected, same ×N");
  eq(hostRoomOf("w", shapes), "a", "a hand-traced wall run's room");
});
test("isolation speed: 2,000 rooms (Kevin measured 1,627 ms)", () => {
  const shapes = [];
  const N = 2000, G = Math.ceil(Math.sqrt(N)), step = 1 / G;
  for (let i = 0; i < N; i++) {
    const x = (i % G) * step, y = Math.floor(i / G) * step, h = step * 0.45, c = [x + step / 2, y + step / 2];
    shapes.push({ id: `f${i}`, measure_role: "floor_area", verts_norm: sq(c, h) });
    shapes.push({ id: `b${i}`, measure_role: "linear", verts_norm: sq(c, h), origin: { derived: { from_shape_id: `f${i}` } } });
    shapes.push({ id: `t${i}`, measure_role: "linear", verts_norm: [[c[0] + h, c[1]], [c[0] + h + 0.1 * step, c[1]]], origin: { derived: { between_shape_ids: [`f${i}`] } } });
    shapes.push({ id: `w${i}`, measure_role: "surface_area", verts_norm: [[c[0] - h, c[1] - h], [c[0] + h, c[1] - h]] });
    shapes.push({ id: `c${i}`, measure_role: "count", verts_norm: [c] });
  }
  const t0 = performance.now();
  const v = isolate3D("f1000", shapes);
  const ms = performance.now() - t0;
  eq([v.has("f1000"), v.has("w1000"), v.has("c1000"), v.has("f999"), v.has("c999")], [true, true, true, false, false], "right answers at 10,000 shapes");
  ok(ms < 400, `isolate3D at 2,000 rooms in ${ms.toFixed(0)} ms (budget 400 ms on CI; Kevin's: 1,627)`);
});

// ── the default path is unchanged for everyone who never opens 3D ────────────────────────────────
test("default path: one lazy canvas button, hidden in Quick mode; no seeds, toasts or row controls", () => {
  const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  ok(!/from ["']three/.test(src) && !/import View3D/.test(src), "the canvas never imports three or View3D statically");
  ok(/import Lazy3D from "\.\.\/components\/Lazy3D\.jsx"/.test(src), "only the lazy doorway");
  ok(/\{!quick && \(\s*<button name="view-3d"/.test(src), "the 3D button is gated on !quick");
  ok(!/extrude_h_ft|extrude_mode|Set installed height/.test(src), "no 3D fields, no height toasts");
  const lazy = readFileSync(new URL("../frontend/src/components/Lazy3D.jsx", import.meta.url), "utf8");
  ok(/lazy\(\(\) => import\("\.\/View3D\.jsx"\)\)/.test(lazy), "View3D is a dynamic import");
  const panel = readFileSync(new URL("../frontend/src/components/TakeoffsPanel.jsx", import.meta.url), "utf8");
  ok(!/3D H|extrude/.test(panel), "no 3D controls on the condition rows");
});

test("proposal and unrendered count disclosure follows this sheet's real shapes", () => {
  const floor = { id: "review-floor", sheet_id: "review", condition_id: "c1", measure_role: "floor_area", verts_norm: SQ_NORM, origin: { reviewed: false } };
  const count = { id: "review-count", sheet_id: "review", condition_id: "ct", measure_role: "count", verts_norm: [[.2, .2]], origin: { reviewed: true } };
  const args = { shapes: [floor, count, { ...floor, id: "other", sheet_id: "other" }], conditions: [COND, { id: "ct", finish_tag: "DOOR" }], sheetId: "review", sheet: SHEET };
  const scene = buildSplineScene(args);
  ok(scene.notes.some(n => n.kind === "pending-review" && n.text.startsWith("1 unreviewed proposal is")), "pending scope disclosed without counting other sheets");
  ok(scene.notes.some(n => n.kind === "flat-count" && n.text.startsWith("1 count marker has")), "EA with no height is disclosed, not fabricated as a post");
  eq(scene.posts.length, 0, "no invented installed height");
  const kept = buildSplineScene({ ...args, shapes: [{ ...floor, origin: { reviewed: true } }, count], conditions: [COND, { id: "ct", height_ft: 7 }] });
  ok(!kept.notes.some(n => n.kind === "pending-review" || n.kind === "flat-count"), "accepted geometry and a supported count height clear the disclosures");
});

test("3D discloses missing accepted manual quantities and the actual review state", () => {
  const floor = { id: "accepted-floor", sheet_id: "scope", condition_id: "c1", measure_role: "floor_area", verts_norm: SQ_NORM, computed: { area_sf: 25 }, origin: { reviewed: true, actor: "agent:mcp" } };
  const args = { shapes: [floor], conditions: [{ ...COND, buildup: [
    { basis: "manual", manual_qty: 200 }, { basis: "manual", manual_qty: 0 },
    { basis: "manual" }, { basis: "manual", origin: { op: "add", reviewed: false } },
  ] }, { id: "other", buildup: [{ basis: "manual" }] }], sheetId: "scope", sheet: SHEET };
  const scene = buildSplineScene(args);
  ok(scene.notes.some(n => n.kind === "unmeasured-scope" && n.text.startsWith("1 quantity row is")), "fixed stock, explicit zero, pending adds and other sheets are not missing accepted quantities");
  ok(scene.info.get("shape:accepted-floor").rows.some(([k,v]) => k === "Review" && v === "Accepted"), "agent proposer does not hide accepted review state");
});

test("generic authored wall faces retain elevations, review and surface labels", () => {
  const cond = { id: "dw", finish_tag: "S8B-LOWER", trade: "drywall", height_ft: 10, color: "#888" };
  const model = buildWallModel({ runs: [wrun("dw-run", "dw", [[10,10],[20,10]], 10)], conditions: [cond] });
  model.walls.forEach(w => { w.sheet_id = "s1"; });
  const shape = { id: "dw-run", sheet_id: "s1", condition_id: "dw", measure_role: "surface_area", verts_norm: [[.1,.1],[.2,.1]], height_ft: 10, origin: { reviewed: true, actor: "agent:mcp" } };
  const scene = buildSplineScene({ shapes: [shape], conditions: [cond], sheetId: "s1", sheet: SHEET, wallModel: model });
  eq(scene.elevations.length, 1, "saved generic surface has an elevation");
  eq(tileGridOf({ ...cond, buildup: [{ role: "finish", item: "Gypsum board 4x8" }] }), null, "board purchase module is not a tile size");
  ok(!scene.notes.some(n => n.kind === "ceiling"), "generic wall does not invent ceiling context above its scope limit");
  const chip = [...scene.info.values()].find(c => c.shapeId === shape.id);
  ok(chip.rows.some(([k,v]) => k === "Review" && v === "Accepted"), "wall chip distinguishes review from proposer");
  ok(chip.rows.some(([k]) => k === "Face area") && !chip.rows.some(([k]) => k === "Tiled"), "drywall area is not described as tile");
  ok(chip.rows.some(([k,v]) => k === "Top" && v.startsWith("drawn scope limit")), "generic height does not invent a wainscot trim requirement");
});

test("paint and drywall share a physical wall without a duplicate tile-scope claim", () => {
  const conditions = [{id:"dw",trade:"drywall",finish_tag:"GYP",flooring_type:"ceramic"},{id:"pt",trade:"paint",finish_tag:"PT",labor_class:"wall"}];
  const model = buildWallModel({ runs: [wrun("dw-run","dw",[[10,10],[20,10]],10),wrun("pt-run","pt",[[10,10],[20,10]],10)], conditions });
  ok(model.walls.every(w => w.warnings.some(n => n.code === "trade_layers") && !w.warnings.some(n => n.code === "stack_overlap")), "API and elevation model distinguish different trade layers from duplicate bands");
  eq(model.profiles.length,0,"generic wall layers do not invent tile profile products");
  model.walls.forEach(w => { w.sheet_id = "s1"; });
  const scene = buildSplineScene({ shapes: [], conditions, sheetId:"s1", sheet:SHEET, wallModel:model });
  ok(scene.notes.some(n => n.kind.startsWith("trade-layers-") && n.text.includes("quantities remain separate")), "explicit trades retain separate layered scope");
  ok(!scene.notes.some(n => n.text.includes("counted twice")), "coating on board is not described as duplicate tile base");
});

test("ceiling is an authored elevated surface, never a floor stack or floor grid", () => {
  const ceiling = {id:'ceiling',finish_tag:'C-1',trade:'ceiling',measure_kind:'area',params:{elevation_ft:8.5},color:'#aaa'};
  const floor = {id:'floor',sheet_id:'a',condition_id:'c1',measure_role:'floor_area',verts_norm:SQ_NORM,computed:{area_sf:25}};
  const upper = {...floor,id:'upper',condition_id:'ceiling',origin:{reviewed:true}};
  const hole = {id:'cut',sheet_id:'a',condition_id:'ceiling',measure_role:'deduct',verts_norm:[[.02,.01],[.04,.01],[.04,.02],[.02,.02]]};
  const snapshot=JSON.stringify({floor,upper,hole,ceiling});
  const scene = buildSplineScene({shapes:[floor,upper,hole],conditions:[COND,ceiling],sheetId:'a',sheet:SHEET});
  const slab=scene.slabs.find(s=>s.shapeId==='upper');
  eq(slab.kind,'ceiling','explicit trade is ceiling');near(slab.z0,8.5,'authored underside elevation');
  eq(slab.holes_ft.length,1,'same-condition ceiling deduct remains a hole');
  near(scene.slabs.find(s=>s.shapeId==='floor').z0,0,'floor does not stack on ceiling');
  eq([scene.stats.floors,scene.stats.ceilings],[1,1],'floor and ceiling counts distinct');
  ok(!scene.notes.some(n=>n.kind==='stacked'),'shared footprint is not a floor stack');
  ok(scene.info.get('shape:upper').rows.some(([k,v])=>k==='Ceiling underside'&&v.includes("8'-6")),'picked ceiling reports authored AFF');
  ok(!scene.info.get('shape:upper').rows.some(([k])=>k==='Layer'),'ceiling never claims stacked floor layer');
  eq(JSON.stringify({floor,upper,hole,ceiling}),snapshot,'3D never mutates quantities or source inputs');
  // the open-source rule (OpenTakeoff scene3dCeilings.js): with no height the ceiling stands at a FLAGGED 9'-0"
  // allowance — never on the floor, never silently omitted
  for(const value of [undefined,0,-1,NaN,'8.5']) {
    const missing={...ceiling,params:{elevation_ft:value}};
    const drawn=buildScene({shapes:[upper],conditions:[missing],sheet:SHEET});
    eq(drawn.slabs.length,1,'a ceiling with no height is still drawn');
    near(drawn.slabs[0].z0,9,'missing/untyped height stands at the 9\'-0" allowance, never the floor');
    ok(drawn.slabs[0].ceiling.allowance,'the allowance is flagged on the slab');
    ok(drawn.notes.some(n=>n.kind==='ceiling-allowance'),'missing elevation disclosed');
  }
});

test("ceilings: height from the area's own tag, a soffit cut out of its host with drops, ACT grid (OpenTakeoff 3D ceilings)", () => {
  const act = {id:'act',finish_tag:'ACT-1',name:'Acoustical ceiling tile',color:'#ddd'};
  const big = [[.01,.01],[.09,.01],[.09,.09],[.01,.09]], small = [[.03,.03],[.05,.03],[.05,.05],[.03,.05]];
  const host = {id:'host',sheet_id:'a',condition_id:'act',measure_role:'floor_area',verts_norm:big,label:"9'-0\" AFF",computed:{area_sf:64}};
  const sof = {id:'sof',sheet_id:'a',condition_id:'act',measure_role:'floor_area',verts_norm:small,label:"8'-0\" AFF",computed:{area_sf:4}};
  const scene = buildSplineScene({shapes:[host,sof],conditions:[act],sheetId:'a',sheet:SHEET});
  const H = scene.slabs.find(s=>s.shapeId==='host'), S = scene.slabs.find(s=>s.shapeId==='sof');
  eq([H.kind,S.kind],['ceiling','ceiling'],'an ACT condition is a ceiling by its tag');
  near(H.z0,9,'host from the area label');near(S.z0,8,'soffit from its label');
  eq(H.holes_ft.length,1,'the soffit is cut out of the higher host ceiling');
  eq(scene.ceilings.quads.length,4,'one drop face per soffit edge');
  ok(scene.ceilings.quads.every(q=>q.pts.some(p=>Math.abs(p[1]-9)<1e-9)&&q.pts.some(p=>Math.abs(p[1]-8)<1e-9)),'drops run from the soffit up to the host');
  eq(scene.stats.soffits,1,'soffit counted');
  ok(H.grid==='act','ACT carries its grid');
  ok(scene.info.get('shape:sof').rows.some(([k,v])=>k==='Soffit'&&v.includes("1'-0")),'soffit chip says how far it drops');
  ok(scene.info.get('shape:host').rows.some(([k,v])=>k==='Grid'&&v.includes('assumed')),'the assumed 2x2 grid is labelled');
});

test("a framed wall run stands up at its condition's height, on the condition or in its params", () => {
  const run = (cond) => buildScene({ sheet: SHEET, conditions: [cond],
    shapes: [{ id: "w", condition_id: cond.id, measure_role: "linear", verts_norm: [[0, 0], [0.1, 0]] }] }).ribbons.find(r => r.shapeId === "w");
  const top = run({ id: "f1", finish_tag: "INTERIOR WALL", trade: "framing", measure_kind: "linear", height_ft: 10 });
  eq([top.mode, top.kind, top.z1, top.translucent], ["vertical", "wall", 10, false], "height_ft on the condition");
  const par = run({ id: "f2", finish_tag: "Existing to remain", trade: "framing", measure_kind: "linear", params: { height_ft: 9 } });
  eq([par.mode, par.z1, par.translucent], ["vertical", 9, false], "params.height_ft (add-condition) stands it up too");
  const none = run({ id: "f3", finish_tag: "W-1", trade: "framing", measure_kind: "linear" });
  ok(none.mode === "vertical" && none.translucent, "no height: nominal, translucent");
});

test("a fur-down / soffit run hangs from its documented underside up to the ceiling, never from the floor", () => {
  const run = (cond) => buildScene({ sheet: SHEET, conditions: [cond],
    shapes: [{ id: "fd", condition_id: cond.id, measure_role: "linear", verts_norm: [[0, 0], [0.1, 0]] }] });
  const sc = run({ id: "fd1", finish_tag: "Fur-down / soffit framing", trade: "framing", measure_kind: "linear",
    params: { bottom_ft: 6 + 8 / 12, height_ft: 10 } });
  const r = sc.ribbons.find(x => x.shapeId === "fd");
  eq([r.mode, r.kind, r.translucent], ["vertical", "soffit", false], "a soffit band, solid with a ceiling height");
  near(r.z0, 6 + 8 / 12, "underside at 6'-8\" AFF"); near(r.z1, 10, "up to the ceiling height");
  const noTop = run({ id: "fd2", finish_tag: "Fur-down / soffit framing", trade: "framing", measure_kind: "linear", params: { bottom_ft: 7 } });
  const r2 = noTop.ribbons.find(x => x.shapeId === "fd");
  ok(r2.z0 === 7 && r2.z1 > 7 && r2.translucent, "no ceiling height: a nominal band above the underside, translucent");
  ok(noTop.notes.some(x => x.text.includes("underside at")), "the nominal band is said");
});

console.log(`test_scene3d: ${n} assertions passed`);
