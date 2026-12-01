// Stairs in 3D (frontend/src/suites/flooring/lib/scene3dStairs.js): the stair card's flights and
// landings stood up as steps. Hand-built geometry only — no client data in the repo.
import assert from "node:assert/strict";
import { buildStairLayer, stairFrame, NOMINAL_RISER_IN } from "../frontend/src/suites/flooring/lib/scene3dStairs.js";
import { flightRect, stairMetrics } from "../frontend/src/suites/flooring/lib/stairs.js";
import { buildSplineScene } from "../frontend/src/lib/scene3dSpline.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepStrictEqual(a, b, m); n++; };
const near = (a, b, m, tol = 1e-6) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };

// a 100' × 100' sheet: verts_norm × 100 = feet
const sheet = { widthPx: 1000, heightPx: 1000, upp: 0.1 };
const rect = (x0, y0, x1, y1) => [[x0 / 100, y0 / 100], [x1 / 100, y0 / 100], [x1 / 100, y1 / 100], [x0 / 100, y1 / 100]];
const cond = { id: "st", finish_tag: "RT-1", flooring_type: "stairs", color: "#335577" };
const shape = (id, verts, stair, label = "") => ({ id, sheet_id: "S", condition_id: "st", measure_role: "floor_area", verts_norm: verts, stair, label, computed: {} });

// ── one straight flight: 16 treads @ 11" over 17 risers @ 7", 4' wide, on the floor ──────────
{
  const run = (16 * 11) / 12;
  const fl = shape("f1", rect(10, 10, 10 + run, 14), { kind: "flight", treads: 16, risers: 17, tread_in: 11, riser_in: 7, sides: ["wall", "open"], top_nosing: true });
  const L = buildStairLayer({ shapes: [fl], conditions: [cond], sheet, sheetId: "S" });
  const stair = L.quads.filter((q) => q.layer === "stair" && q.color === cond.color);
  eq(stair.length, 17 + 16, "17 risers + 16 treads drawn");
  eq(L.bars.length, 16 + 1, "a nosing per tread + the top landing's");
  near(L.topFt, (17 * 7) / 12, "climbs 17 × 7\" = 9'-11\"", 0.01);
  const zs = stair.flatMap((q) => q.pts.map((p) => p[1]));
  near(Math.min(...zs), 0, "starts on the floor");
  ok(L.quads.some((q) => q.layer === "context"), "the wall side is drawn as context");
  ok(L.quads.some((q) => q.layer === "stair" && q.color === "#6b6f76"), "the open side gets a stringer");
  eq(L.stairIds.has("f1"), true, "the flight is claimed (no flat slab)");
  ok(L.info.get("shape:f1").rows.some(([k, v]) => k === "Steps" && v === "16 treads · 17 risers"), "the chip states the card's counts");
  // the counts are the card's — the 3D never recounts
  const m = stairMetrics(fl.stair, flightRect(fl.verts_norm.map(([x, y]) => [x * 100, y * 100])));
  eq([m.treads, m.risers, m.nosing_count], [16, 17, 17], "stairMetrics agrees");
  // flipped: climbs the other way, same counts
  const F = buildStairLayer({ shapes: [{ ...fl, stair: { ...fl.stair, flip: true } }], conditions: [cond], sheet, sheetId: "S" });
  const lowRiser = (Q) => Q.quads.find((q) => q.layer === "stair" && q.pts.every((p) => p[1] <= 7 / 12 + 1e-9) && q.pts.some((p) => p[1] > 0));
  ok(Math.abs(lowRiser(L).pts[0][0] - lowRiser(F).pts[0][0]) > run - 0.5, "flip moves the bottom riser to the other end");
}

// ── a U stair: flight · landing · flight — the landing and the second flight find their datums ──
{
  const f1 = shape("a", rect(0, 0, 10, 4), { kind: "flight", treads: 10, risers: 11, tread_in: 12, riser_in: 6, sides: ["wall", "wall"] }, "up 1");
  const land = shape("l", rect(10, 0, 14, 8.5), { kind: "landing" }, "mid landing");
  const f2 = shape("b", rect(0, 4.5, 10, 8.5), { kind: "flight", treads: 10, risers: 11, tread_in: 12, riser_in: 6, sides: ["wall", "wall"], flip: true }, "up 2");
  const L = buildStairLayer({ shapes: [f1, land, f2], conditions: [cond], sheet, sheetId: "S" });
  const landTop = L.quads.find((q) => q.shapeId === "l" && q.pts.every((p) => Math.abs(p[1] - q.pts[0][1]) < 1e-9) && q.pts[0][1] > 0);
  near(landTop.pts[0][1], (11 * 6) / 12, "the landing sits at the top of flight 1 (5'-6\")");
  near(L.topFt, (22 * 6) / 12, "flight 2 starts on the landing and arrives at 11'-0\"");
  ok(L.info.get("shape:b").rows.some(([k, v]) => k === "Climbs" && /mid landing/.test(v)), "flight 2 says it starts on the landing");
}

// ── no riser height: drawn at the nominal and flagged; no counts: flat + flagged ──────────────
{
  const a = shape("n1", rect(0, 0, 10, 4), { kind: "flight", treads: 10, tread_in: 12, sides: ["wall", "wall"] });
  const b = shape("n2", rect(20, 0, 30, 4), { kind: "flight", sides: ["wall", "wall"] });
  const L = buildStairLayer({ shapes: [a, b], conditions: [cond], sheet, sheetId: "S" });
  near(L.topFt, (11 * NOMINAL_RISER_IN) / 12, "nominal 7\" risers", 0.01);
  ok(L.notes.some((x) => /nominal/.test(x.text)), "…flagged");
  ok(L.notes.some((x) => /no tread count/.test(x.text)), "a flight with no counts is flagged");
}

// ── the frame: a stair drawn on a rotated plan measures true ───────────────────────────────
{
  const c = Math.cos(0.5), s = Math.sin(0.5);
  const ring = [[0, 0], [12, 0], [12, 4], [0, 4]].map(([x, y]) => [20 + x * c - y * s, 20 + x * s + y * c]);
  const st = { kind: "flight", treads: 12, tread_in: 12 };
  const f = stairFrame(ring, st, stairMetrics(st, flightRect(ring)));
  near(f.run, 12, "rotated run", 1e-6);
  near(f.width, 4, "rotated width", 1e-6);
}

// ── in the scene: the stair replaces its flat slab ─────────────────────────────────────────
{
  const fl = shape("f9", rect(10, 10, 20, 14), { kind: "flight", treads: 10, risers: 11, tread_in: 12, riser_in: 7, sides: ["wall", "wall"] });
  const sc = buildSplineScene({ shapes: [fl], conditions: [cond], sheetId: "S", sheet });
  ok(!sc.slabs.some((x) => x.shapeId === "f9" && x.kind === "floor"), "no flat floor slab under a stair flight");
  ok(sc.stairs.quads.length > 0 && sc.info.has("shape:f9"), "the steps and their chip are in the scene");
}

console.log(`test_stairs3d: ${n} checks passed`);

// guard: View3D must add every built layer group to the scene (b178880d dropped it and 3D rendered blank)
{
  const fs = await import("node:fs");
  const src = fs.readFileSync(new URL("../frontend/src/components/View3D.jsx", import.meta.url), "utf8");
  if (!/for \(const \[k, g\] of groups\) \{[^}]*e\.scene\.add\(g\)/.test(src)) {
    console.error("View3D: layer groups are never added to the scene"); process.exit(1);
  }
  console.log("test_stairs3d: View3D adds its layer groups to the scene");
}
