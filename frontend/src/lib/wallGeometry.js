// Shared physical wall runs; no tile, profile, shower or framing rules.
// Internal coordinates/heights are feet. Flooring keeps its established output shape.
import { conditionSurfaceHeight } from "./genericConditions.js";
import { resolveCalibration } from "./calibration.js";
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
export function wallRunsFromShapes(shapes, conditions, sheetGeo) {
  const cById = new Map((conditions || []).map((c) => [c.id, c]));
  const runs = [];
  for (const s of shapes || []) {
    if (s.measure_role !== "surface_area") continue;
    const g = sheetGeo?.[s.sheet_id], c = cById.get(s.condition_id);
    if (!g || !(g.w > 0) || !c || resolveCalibration(g).status !== "resolved") continue;
    // lib/shapeMetrics.js: an explicit override wins outright, else the height it was drawn at, else the condition's
    const h = s.height_override === true ? Number(s.height_ft) || 0 : Number(s.height_ft) || conditionSurfaceHeight(c) || 0;
    let pts = (s.verts_norm || []).map(([x, y]) => ({ x: x * g.w * g.upp, y: y * g.h * g.upp }));
    pts = pts.filter((q, i) => i === 0 || dist(q, pts[i - 1]) > 1e-6);
    if (pts.length < 2 || !(h > 0)) continue;
    let wallBlock = s.wall && typeof s.wall === "object" ? s.wall : {};
    // Assisted Drywall owns its openings separately from the Flooring editor.
    // Render the physical openings, including those below a deduction threshold;
    // areaSf remains the measurement engine's policy-controlled quantity.
    if (c.drywall && Array.isArray(s.drywall_openings)) wallBlock = {
      ...wallBlock, openings: s.drywall_openings.map(o => ({
        id: o.id, kind: "opening", u_ft: o.start_ft, width_ft: o.width_ft,
        sill_ft: o.sill_ft, head_ft: o.head_ft,
      })),
    };
    runs.push({ id: s.id, condId: c.id, sheet: s.sheet_id, pts, heightFt: h, wall: wallBlock, baseAff: Math.max(0, Number(wallBlock.base_aff_ft) || 0),
      label: s.label || "", areaSf: Number(s.computed?.area_sf) || 0, pending: s.origin?.reviewed === false, vertsNorm: s.verts_norm });
  }
  return runs;
}
export function runLengths(pts) { const u = [0]; for (let i = 1; i < pts.length; i++) u.push(u[i - 1] + dist(pts[i - 1], pts[i])); return u; }
export function runSegments(run) {
  const u = runLengths(run.pts), segs = [];
  for (let i = 0; i < run.pts.length - 1; i++) {
    const a = run.pts[i], b = run.pts[i + 1], len = dist(a, b);
    if (!(len > 1e-6)) continue;
    const hs = Number(run.wall?.seg_heights?.[i]);
    segs.push({ run, raw: i, a, b, len, runU0: u[i], runU1: u[i + 1], h: hs > 0 ? hs : run.heightFt });
  }
  return segs;
}
