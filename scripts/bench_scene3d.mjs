// Bench the 3D view's pure path at 100 / 500 / 2,000 rooms — the fixture of tutorial-review scope 04's
// P2-5 bench (a grid of rooms, each with a derived base, a transition, a wall run and a count), plus
// This app's layers: every room's wall run through the wall model, and the three.js batch build.
//   node scripts/bench_scene3d.mjs [--kevin <kevin checkout>/web/src/lib]   (compare upstream's isolate3D, same machine)
// Numbers only; no client data.
import { buildScene } from "../frontend/src/lib/scene3d.js";
import { isolate3D } from "../frontend/src/lib/scene3dScope.js";
import { buildSplineScene } from "../frontend/src/lib/scene3dSpline.js";
import { buildWallModel } from "../frontend/src/lib/wallModel.js";
import { slabsGeometry, ribbonsGeometry, quadsGeometry, barsGeometry } from "../frontend/src/lib/scene3dThree.js";
import { RIBBON_HALF_FT, FLUSH_HALF_FT } from "../frontend/src/lib/scene3d.js";

const args = process.argv.slice(2);
const kdir = args.includes("--kevin") ? args[args.indexOf("--kevin") + 1] : null;
const K = kdir ? { scope: await import(`${kdir}/scene3dScope.js`), scene: await import(`${kdir}/scene3d.js`) } : null;
const best = (fn, n = 3) => { let b = Infinity, out; for (let i = 0; i < n; i++) { const t = performance.now(); out = fn(); b = Math.min(b, performance.now() - t); } return [b, out]; };
const f1 = (v) => v.toFixed(1).padStart(7);
console.log("| rooms | shapes | buildScene | isolate3D | isolate3D (Kevin) | walls + scene (Premium) | three batches | wall faces |");
console.log("|---:|---:|---:|---:|---:|---:|---:|---:|");
for (const N of [100, 500, 2000]) {
  const conditions = [
    { id: "f", finish_tag: "CPT-1", color: "#3a7", thickness_in: 0.25, flooring_type: "lvt" },
    { id: "b", finish_tag: "RB-1", color: "#456", flooring_type: "base", height_ft: 1 / 3, extrude_h_ft: 1 / 3 },
    { id: "t", finish_tag: "TR-1", color: "#c64", flooring_type: "transition", extrude_mode: "flush", thickness_in: 0.125 },
    { id: "w", finish_tag: "WT-1", color: "#24f", flooring_type: "ceramic", labor_class: "wall", height_ft: 4 },
    { id: "g", finish_tag: "CG-1", color: "#0ae", flooring_type: "accessory", height_ft: 4, extrude_h_ft: 4 },
  ];
  const shapes = [], side = Math.ceil(Math.sqrt(N)), d = 0.9 / side;
  for (let i = 0; i < N; i++) {
    const x = (i % side) * d + 0.05, y = Math.floor(i / side) * d + 0.05;
    const r = [[x, y], [x + d * 0.95, y], [x + d * 0.95, y + d * 0.95], [x, y + d * 0.95]];
    shapes.push({ id: "F" + i, sheet_id: "s", condition_id: "f", measure_role: "floor_area", verts_norm: r, label: "R" + i, computed: { area_sf: 100 } });
    shapes.push({ id: "B" + i, sheet_id: "s", condition_id: "b", measure_role: "linear", verts_norm: [...r, r[0]], origin: { derived: { from_shape_id: "F" + i } } });
    if (i > 0) shapes.push({ id: "T" + i, sheet_id: "s", condition_id: "t", measure_role: "linear", verts_norm: [[x, y], [x, y + d]], origin: { derived: { between_shape_ids: ["F" + i, "F" + (i - 1)] } } });
    shapes.push({ id: "W" + i, sheet_id: "s", condition_id: "w", measure_role: "surface_area", verts_norm: [[x, y], [x + d * 0.9, y]], height_ft: 4 });
    shapes.push({ id: "G" + i, sheet_id: "s", condition_id: "g", measure_role: "count", verts_norm: [[x + 0.001, y + 0.001]] });
  }
  const sheet = { widthPx: 6048, heightPx: 4320, upp: 0.0555 };
  const [tb] = best(() => buildScene({ shapes, conditions, sheet }));
  const [ti] = best(() => isolate3D("F" + Math.floor(N / 2), shapes));
  const [tk] = K ? best(() => K.scope.isolate3D("F" + Math.floor(N / 2), shapes), 1) : [NaN];
  const runs = shapes.filter((s) => s.measure_role === "surface_area").map((s) => ({ id: s.id, condId: "w", sheet: "s", heightFt: 4, wall: {}, label: "", areaSf: 0,
    pts: s.verts_norm.map(([nx, ny]) => ({ x: nx * sheet.widthPx * sheet.upp, y: ny * sheet.heightPx * sheet.upp })) }));
  const [tw, sc] = best(() => {
    const wallModel = buildWallModel({ runs, conditions, floorRingsBySheet: {} });
    return buildSplineScene({ shapes, conditions, sheetId: "s", sheet, wallModel });
  }, 1);
  const [tg] = best(() => {
    const parts = [slabsGeometry(sc.slabs.filter((s) => s.kind === "floor")), ribbonsGeometry(sc.ribbons, (r) => (r.mode === "flush" ? FLUSH_HALF_FT : RIBBON_HALF_FT)),
      quadsGeometry(sc.walls.quads), barsGeometry(sc.walls.bars)];
    for (const p of parts) p.geometry.dispose();
  }, 1);
  console.log(`| ${N} | ${shapes.length} | ${f1(tb)} ms | ${f1(ti)} ms | ${K ? `${f1(tk)} ms` : "—"} | ${f1(tw)} ms | ${f1(tg)} ms | ${sc.stats.faces} |`);
}
