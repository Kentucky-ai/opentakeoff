// Node tests for the DXF export (lib/dxf.js, #316 — OT dxf.ts port): a
// polygon goes out as a closed LWPOLYLINE on a layer named for its condition
// tag and parses back to the same area in feet; a reconciled cutout ships as a
// -HOLE ring on the parent's layer and the deduct receipt is skipped (never
// twice); a legacy curved run flattens through the same lib/curve.js the
// canvas measures with; a three-click arc (lib/arc.js) is already a polygon at
// commit and rides through untouched; the R2000 skeleton is what a strict
// reader wants (stamp, header, tables, EOF). ezdxf's audit is the backend's
// ruler (backend/tests/test_dxf_export.py + scripts/audit_dxf.py).
// Run: node scripts/test_dxf.mjs   — exits non-zero on any failure.
import { buildSheetDxf, dxfLayerName, dxfFileName, parseDxfEntities, DXF_STAMP } from "../frontend/src/lib/dxf.js";
import { flattenCurve } from "../frontend/src/lib/curve.js";
import { flattenArc } from "../frontend/src/lib/arc.js";
import { closedMetrics, openLen, polyWithHolesMetrics } from "../frontend/src/lib/geometry.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const near = (a, b, tol = 0.01) => Math.abs(a - b) <= tol;
const shoelace = (pts) => Math.abs(pts.reduce((a, [x0, y0], i) => { const [x1, y1] = pts[(i + 1) % pts.length]; return a + x0 * y1 - x1 * y0; }, 0)) / 2;
const pathLen = (pts) => pts.reduce((a, p, i) => (i ? a + Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) : 0), 0);

// A 3000×2000 px sheet at 1/36 ft per px (1/8" = 1'-0" rendered at scale 2):
// 83.33 ft × 55.56 ft of drawing.
const DIMS = { w: 3000, h: 2000 };
const UPP = 1 / 36;
const SHEET = "A-101.pdf#1";
const CONDS = [
  { id: "c-lvt", finish_tag: "LVT-1" },
  { id: "c-cpt", finish_tag: "cpt 2 / lobby" },
  { id: "c-rb", finish_tag: "RB-1" },
  { id: "c-wt", finish_tag: "WT-1" },
];
// a 40 ft × 25 ft room: 1440 × 900 px, top-left at (200, 200)
const ROOM = [[200 / 3000, 200 / 2000], [1640 / 3000, 200 / 2000], [1640 / 3000, 1100 / 2000], [200 / 3000, 1100 / 2000]];

console.log("1. dxfLayerName — a tag as an R2000 symbol name");
ok(dxfLayerName("LVT-1") === "OT-LVT-1", "plain tag, prefixed");
ok(dxfLayerName("cpt 2 / lobby") === "OT-CPT 2 - LOBBY", "forbidden chars → dash, upper-cased, spaces kept", dxfLayerName("cpt 2 / lobby"));
ok(dxfLayerName("") === "OT-UNTAGGED" && dxfLayerName(null) === "OT-UNTAGGED", "empty tag never lands on layer 0");
ok(dxfLayerName("LVT-1", "HOLE") === "OT-LVT-1-HOLE", "role suffix");
ok(dxfLayerName("x".repeat(80)).length <= 7 + 48, "48-char cap on the tag part");
ok(dxfLayerName('a<b>c"d:e;f?g*h|i,j=k`l') === "OT-A-B-C-D-E-F-G-H-I-J-K-L", "every forbidden character", dxfLayerName('a<b>c"d:e;f?g*h|i,j=k`l'));

ok(dxfFileName("Harlan Hotel", "A1", "ft") === "Harlan Hotel_A1 - ft.dxf", "units suffix matches the server (' - ft')");
ok(dxfFileName("Harlan Hotel", "A1", "m") === "Harlan Hotel_A1 - m.dxf", "metric suffix");
console.log("2. dxfFileName — filesystem-safe <project>_<sheet>.dxf");
ok(dxfFileName("Harlan Hotel", "A1.1 FINISH PLAN") === "Harlan Hotel_A1.1 FINISH PLAN.dxf", "project + sheet");
ok(dxfFileName("", "") === "takeoff.dxf", "empty falls back");
ok(dxfFileName("a/b:c", "plan.pdf#2") === "a-b-c_plan.pdf#2.dxf", "path separators swept", dxfFileName("a/b:c", "plan.pdf#2"));

console.log("3. a room → closed LWPOLYLINE on OT-<TAG>, CAD area = takeoff SF, Y up");
{
  const shape = { id: "s1", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM };
  const r = buildSheetDxf({ sheet_id: SHEET, label: "A-101", dims: DIMS, upp: UPP, shapes: [shape], conditions: CONDS });
  ok(r.dxf.startsWith(`999\n${DXF_STAMP} — sheet A-101 — units feet`), "first line is the stamp");
  ok(/\$ACADVER\n1\nAC1015\n/.test(r.dxf) && /\$INSUNITS\n70\n2\n/.test(r.dxf), "R2000, feet");
  ok(r.dxf.trimEnd().endsWith("\n0\nEOF"), "ends with EOF");
  ok(r.layers.length === 1 && r.layers[0] === "OT-LVT-1", "one layer, named for the tag", r.layers.join());
  ok(r.entities === 1 && r.shapes === 1 && r.skipped.length === 0, "one entity from one shape");
  const [ring] = parseDxfEntities(r.dxf);
  ok(ring.type === "LWPOLYLINE" && ring.layer === "OT-LVT-1" && ring.closed && ring.pts.length === 4, "closed 4-vertex polyline on the tag layer");
  ok(near(shoelace(ring.pts), 1000), `CAD area 1000 SF (got ${shoelace(ring.pts).toFixed(3)})`);
  const canvas = computeShapeMetrics(shape, DIMS, UPP, CONDS[0]);
  ok(near(shoelace(ring.pts), canvas.area_sf, 0.02), `equals computeShapeMetrics area_sf ${canvas.area_sf}`);
  // the sheet's top edge (y = 200 px) is the HIGHER CAD Y: origin bottom-left, Y up
  const ys = ring.pts.map((p) => p[1]);
  ok(near(Math.max(...ys), (2000 - 200) / 36) && near(Math.min(...ys), (2000 - 1100) / 36), "Y flipped: origin at the sheet's bottom-left");
  ok(near(Math.min(...ring.pts.map((p) => p[0])), 200 / 36), "X unchanged");
  ok(r.extents && near(r.extents.min[0], 200 / 36) && near(r.extents.max[1], 1800 / 36), "extents match the ring", JSON.stringify(r.extents));
  ok(new RegExp(`\\$EXTMIN\\n10\\n${(200 / 36).toFixed(4).replace(/0+$/, "")}`).test(r.dxf), "header $EXTMIN carries the extents");
}

console.log("4. metres — $INSUNITS 6, area scales by 0.3048²");
{
  const shape = { id: "s1", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM };
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [shape], conditions: CONDS }, { units: "m" });
  ok(/\$INSUNITS\n70\n6\n/.test(r.dxf) && /units metres/.test(r.dxf.split("\n")[1]), "metres header + stamp");
  const [ring] = parseDxfEntities(r.dxf);
  ok(near(shoelace(ring.pts), 1000 * 0.3048 * 0.3048, 1e-4), "area in m²");
}

console.log("5. cutout — the parent's hole ships as a -HOLE ring; the reconciled deduct receipt is skipped, never twice");
{
  const hole = [[600 / 3000, 500 / 2000], [900 / 3000, 500 / 2000], [900 / 3000, 800 / 2000], [600 / 3000, 800 / 2000]];   // 300×300 px = 69.44 SF
  const parent = { id: "p", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM, verts_norm_holes: [hole] };
  const receipt = { id: "d", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "deduct", verts_norm: hole, cuts_shape_id: "p" };
  const freeDeduct = { id: "d2", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "deduct", verts_norm: [[0.7, 0.7], [0.75, 0.7], [0.75, 0.75]] };
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [parent, receipt, freeDeduct], conditions: CONDS });
  ok(r.layers.join() === "OT-LVT-1,OT-LVT-1-HOLE,OT-LVT-1-DEDUCT", "outer, hole and stand-alone deduct layers", r.layers.join());
  ok(r.entities === 3 && r.shapes === 2, `3 entities from 2 shapes (got ${r.entities}/${r.shapes})`);
  ok(r.skipped.length === 1 && r.skipped[0].id === "d" && /reconciled into p/.test(r.skipped[0].reason), "the receipt is named as skipped, with why");
  const ents = parseDxfEntities(r.dxf);
  const outer = ents.find((e) => e.layer === "OT-LVT-1");
  const holeE = ents.find((e) => e.layer === "OT-LVT-1-HOLE");
  ok(outer.closed && holeE.closed && holeE.pts.length === 4, "both rings closed");
  ok(near(shoelace(holeE.pts), 300 * 300 / 36 / 36), `hole area ${shoelace(holeE.pts).toFixed(2)} SF`);
  // net = outer − hole equals the canvas's polyWithHolesMetrics (what the panel prices)
  const px = (ring) => ring.map(([nx, ny]) => [nx * DIMS.w, ny * DIMS.h]);
  const met = polyWithHolesMetrics(px(ROOM), [px(hole)]);
  ok(near(shoelace(outer.pts) - shoelace(holeE.pts), met.area * UPP * UPP, 0.02), "outer − hole = the canvas's holed area");
  ok(/\n62\n8\n/.test(r.dxf), "hole layer wears ACI 8 (grey) so it reads as a void");
}

console.log("6. legacy curved run — flattened through lib/curve.js, LF = the canvas's");
{
  const ctrl = [[0.1, 0.5], [0.2, 0.3], [0.35, 0.55], [0.5, 0.4]];
  const shape = { id: "r", sheet_id: SHEET, condition_id: "c-rb", measure_role: "linear", curved: true, verts_norm: ctrl };
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [shape], conditions: CONDS });
  const [run] = parseDxfEntities(r.dxf);
  ok(run.layer === "OT-RB-1-LINEAR" && !run.closed, "open polyline on the -LINEAR layer");
  const flat = flattenCurve(ctrl.map(([nx, ny]) => [nx * DIMS.w, ny * DIMS.h]));
  ok(run.pts.length === flat.length && run.pts.length > ctrl.length, `vertex count is the flattened curve's (${run.pts.length})`);
  const lf = openLen(flat) * UPP;
  ok(near(pathLen(run.pts), lf, 0.05), `LF ${pathLen(run.pts).toFixed(2)} = computeShapeMetrics ${computeShapeMetrics(shape, DIMS, UPP, CONDS[2]).perimeter_lf}`);
  // a straight run is NOT flattened (curved absent) — 2 vertices in, 2 out
  const straight = { id: "r2", sheet_id: SHEET, condition_id: "c-rb", measure_role: "linear", verts_norm: [[0.1, 0.1], [0.4, 0.1]] };
  const r2 = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [straight], conditions: CONDS });
  const [s2] = parseDxfEntities(r2.dxf);
  ok(s2.pts.length === 2 && near(pathLen(s2.pts), 0.3 * 3000 / 36), "straight run: 2 vertices, 25 ft");
}

console.log("7. three-click arc — already a polygon at commit, rides through with its area intact");
{
  // a room whose right wall is a bow: corners in px, the arc flattened exactly
  // as the canvas commits it (lib/arc.js interior points), then normalized
  const a = [1640, 200], m = [1900, 650], b = [1640, 1100];
  const ringPx = [[200, 200], a, ...flattenArc(a, m, b), b, [200, 1100]];
  ok(ringPx.length > 8, `arc flattened to ${ringPx.length - 4} interior points`);
  const verts = ringPx.map(([x, y]) => [x / DIMS.w, y / DIMS.h]);
  const shape = { id: "arc", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: verts };
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [shape], conditions: CONDS });
  const [ring] = parseDxfEntities(r.dxf);
  ok(ring.closed && ring.pts.length === verts.length, "every arc vertex written, ring closed");
  const canvasSf = closedMetrics(ringPx).area * UPP * UPP;
  ok(near(shoelace(ring.pts), canvasSf, 0.02), `CAD area ${shoelace(ring.pts).toFixed(2)} = canvas ${canvasSf.toFixed(2)} (> the 1000 SF box)`);
  ok(shoelace(ring.pts) > 1000, "the bow adds area beyond the straight box");
  // the bow's mid click is ON the polyline (arc.js emits m exactly)
  const mx = m[0] / 36, my = (2000 - m[1]) / 36;
  ok(ring.pts.some(([x, y]) => near(x, mx, 1e-3) && near(y, my, 1e-3)), "the clicked bow point is a vertex");
}

console.log("8. walls, counts, labels, several conditions — layer per bucket, colour per condition");
{
  const shapes = [
    { id: "f1", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM, label: "Phase 1" },
    { id: "f2", sheet_id: SHEET, condition_id: "c-cpt", measure_role: "floor_area", verts_norm: [[0.6, 0.6], [0.9, 0.6], [0.9, 0.9], [0.6, 0.9]] },
    { id: "w1", sheet_id: SHEET, condition_id: "c-wt", measure_role: "surface_area", verts_norm: [[0.1, 0.1], [0.3, 0.1]], height_ft: 8 },
    { id: "n1", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "count", verts_norm: [[0.5, 0.5]] },
    { id: "other", sheet_id: "B-101.pdf", condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM },
    { id: "bad", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.2, 0.2]] },
    { id: "noRole", sheet_id: SHEET, condition_id: "c-lvt", verts_norm: [[0.05, 0.05], [0.08, 0.05], [0.08, 0.08]] },
  ];
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes, conditions: CONDS });
  ok(r.layers.join() === "OT-LVT-1,OT-LABELS,OT-CPT 2 - LOBBY,OT-WT-1-WALL,OT-LVT-1-COUNT", "layers in first-use order", r.layers.join());
  ok(r.entities === 6 && r.shapes === 5, `6 entities from 5 shapes (got ${r.entities}/${r.shapes})`);
  ok(r.skipped.length === 1 && r.skipped[0].id === "bad" && /fewer than 3/.test(r.skipped[0].reason), "a 2-vertex ring is skipped with why");
  const ents = parseDxfEntities(r.dxf);
  ok(ents.filter((e) => e.type === "LWPOLYLINE").length === 4 && ents.some((e) => e.type === "CIRCLE") && ents.some((e) => e.type === "TEXT"), "4 polylines + circle + text");
  const wall = ents.find((e) => e.layer === "OT-WT-1-WALL");
  ok(wall && !wall.closed && wall.pts.length === 2, "wall run is an OPEN polyline");
  const text = ents.find((e) => e.type === "TEXT");
  ok(text.text === "Phase 1" && text.layer === "OT-LABELS", "shape label as TEXT on OT-LABELS");
  ok(near(text.pts[0][0], 920 / 36) && near(text.pts[0][1], (2000 - 650) / 36), "label at the ring's centroid");
  ok(!/B-101/.test(r.dxf) && ents.length === 6, "another sheet's shape is not on this drawing");
  // the layer table: two conditions → two different ACI colours
  const colours = [...r.dxf.matchAll(/\n2\n(OT-[^\n]+)\n70\n0\n62\n(\d+)\n/g)].map((m) => [m[1], Number(m[2])]);
  const byLayer = Object.fromEntries(colours);
  ok(byLayer["OT-LVT-1"] === 5 && byLayer["OT-CPT 2 - LOBBY"] === 3 && byLayer["OT-LVT-1-COUNT"] === 5, "per-condition ACI colour, suffix layers share it", JSON.stringify(byLayer));
}

console.log("9. refusals and the R2000 skeleton");
{
  const shape = { id: "s1", sheet_id: SHEET, condition_id: "c-lvt", measure_role: "floor_area", verts_norm: ROOM };
  let threw = "";
  try { buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: 0, shapes: [shape], conditions: CONDS }); } catch (e) { threw = e.message; }
  ok(/no scale/.test(threw), "no scale refuses (pixels in a DXF are worse than none)");
  threw = "";
  try { buildSheetDxf({ sheet_id: SHEET, dims: { w: 0, h: 0 }, upp: UPP, shapes: [shape], conditions: CONDS }); } catch (e) { threw = e.message; }
  ok(/no image dimensions/.test(threw), "no dims refuses");
  const empty = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [], conditions: CONDS });
  ok(empty.entities === 0 && empty.extents === null && empty.layers.length === 0 && empty.dxf.includes("\nEOF"), "an empty sheet still writes a valid (empty) drawing");
  const r = buildSheetDxf({ sheet_id: SHEET, dims: DIMS, upp: UPP, shapes: [shape], conditions: CONDS });
  for (const sec of ["HEADER", "CLASSES", "TABLES", "BLOCKS", "ENTITIES", "OBJECTS"]) {
    ok(new RegExp(`\\n0\\nSECTION\\n2\\n${sec}\\n`).test(r.dxf), `SECTION ${sec}`);
  }
  for (const tbl of ["VPORT", "LTYPE", "LAYER", "STYLE", "VIEW", "UCS", "APPID", "DIMSTYLE", "BLOCK_RECORD"]) {
    ok(new RegExp(`\\n0\\nTABLE\\n2\\n${tbl}\\n`).test(r.dxf), `TABLE ${tbl}`);
  }
  ok(/\n0\nBLOCK\n[\s\S]*\*Model_Space[\s\S]*\*Paper_Space/.test(r.dxf), "both layout blocks");
  ok(/ACAD_PLOTSTYLENAME/.test(r.dxf) && /ACDBPLACEHOLDER/.test(r.dxf), "plot-style placeholder the layers point at");
  // every handle unique (group 5 / 105 after the HEADER — $HANDSEED itself rides group 5 there)
  const body = r.dxf.slice(r.dxf.indexOf("\n2\nCLASSES\n"));
  const handles = [...body.matchAll(/\n(?:5|105)\n([0-9A-F]+)\n/g)].map((m) => m[1]);
  ok(new Set(handles).size === handles.length, `${handles.length} handles, all unique`);
  const seed = /\$HANDSEED\n5\n([0-9A-F]+)/.exec(r.dxf)[1];
  ok(handles.every((h) => parseInt(h, 16) < parseInt(seed, 16)), "$HANDSEED above every handle");
  ok(!/\n-0\n/.test(r.dxf), "no negative zero written");
}

if (failed) { console.error(`\n${failed} failure(s)`); process.exit(1); }
console.log("\nall dxf tests passed");
