// Node tests for markup geometry: arrowheadPath (callout leader tips) and
// cloudBezier (transform-safe revision-cloud scallops, the marked-set twin of
// cloudPath) — plus (#140) hitShape's hole-awareness, the canvas-side half of
// the real cutout fix (lib/cutout.js does the boolean math; this is what lets
// a click into a real hole reach whatever's underneath instead of always
// hitting the condition it was cut out of). No browser, no pdfjs.
// Run: node scripts/test_geometry.mjs   — exits non-zero on any failure.
import { arrowheadPath, cloudBezier, cloudPath, hitShape } from "../frontend/src/lib/geometry.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;

// parse "M{x},{y} L{x},{y} L{x},{y} Z" → { tip, b1, b2 }
const parseHead = (d) => {
  const m = /^M(-?[\d.eE+-]+),(-?[\d.eE+-]+) L(-?[\d.eE+-]+),(-?[\d.eE+-]+) L(-?[\d.eE+-]+),(-?[\d.eE+-]+) Z$/.exec(d);
  if (!m) return null;
  const n = m.slice(1).map(Number);
  return { tip: [n[0], n[1]], b1: [n[2], n[3]], b2: [n[4], n[5]] };
};

console.log("1. arrowheadPath — closed triangle with the tip at (tipX,tipY)");
{
  const d = arrowheadPath(0, 0, 10, 0, 6);
  ok(d.startsWith("M") && d.endsWith("Z"), "path is closed (M…Z)");
  const h = parseHead(d);
  ok(!!h, "path parses as a 3-point triangle", d);
  ok(h && approx(h.tip[0], 10) && approx(h.tip[1], 0), "tip sits at (tipX,tipY)");
}

console.log("2. arrowheadPath — orientation for a horizontal leader");
{
  // leader (0,0)→(10,0), size 6: base center 6 back along the leader at (4,0),
  // base points half-width 3 either side of it
  const h = parseHead(arrowheadPath(0, 0, 10, 0, 6));
  ok(h && approx(h.b1[0], 4) && approx(h.b2[0], 4), "base sits `size` back along the leader");
  ok(h && approx(Math.abs(h.b1[1]), 3) && approx(Math.abs(h.b2[1]), 3), "half-width is size*0.5");
  ok(h && approx(h.b1[1] + h.b2[1], 0), "base points are symmetric about the leader");
}

console.log("3. arrowheadPath — degenerate zero-length leader falls back pointing up");
{
  const h = parseHead(arrowheadPath(5, 5, 5, 5, 6));
  ok(!!h, "degenerate leader still yields a valid triangle");
  ok(h && approx(h.tip[0], 5) && approx(h.tip[1], 5), "tip stays at the target");
  const bc = h && [(h.b1[0] + h.b2[0]) / 2, (h.b1[1] + h.b2[1]) / 2];
  ok(h && approx(bc[0], 5) && approx(bc[1], -1), "fallback direction (0,1): base center at (5,-1)");
  ok(h && h.tip.every(Number.isFinite) && h.b1.every(Number.isFinite) && h.b2.every(Number.isFinite),
    "all points finite");
}

console.log("4. cloudBezier — scallop count matches cloudPath per edge");
{
  // 200×120 rect: r = clamp(6,22,320/22) ≈ 14.545, step r*1.6 → 9 arcs per
  // long edge, 5 per short → 28 total
  const { start, segments } = cloudBezier(10, 20, 210, 140);
  const arcCount = (cloudPath(10, 20, 210, 140).match(/A /g) || []).length;
  ok(segments.length === arcCount, `segment count equals cloudPath arc count (${arcCount})`, `got ${segments.length}`);
  ok(segments.length === 28, "expected 2·(9+5) = 28 scallops", `got ${segments.length}`);
  ok(segments.slice(0, 9).every((s) => s[2][1] === 20), "first 9 endpoints ride the top edge (per-edge split matches)");
  ok(start[0] === 10 && start[1] === 20, "loop starts at the rect origin");
}

console.log("5. cloudBezier — loop closes and every control point is finite");
{
  const { start, segments } = cloudBezier(10, 20, 210, 140);
  const last = segments[segments.length - 1][2];
  ok(approx(last[0], start[0]) && approx(last[1], start[1]), "last endpoint ≈ start (closed loop)");
  ok(segments.every((s) => s.every((p) => p.every(Number.isFinite))), "all control/end points finite");
  const tiny = cloudBezier(0, 0, 4, 4);   // r clamps to 6 > edge length
  ok(tiny.segments.length === 4, "degenerate-small rect still yields one scallop per edge");
  ok(tiny.segments.every((s) => s.every((p) => p.every(Number.isFinite))), "clamped-radius scallops stay finite");
}

console.log("6. cloudBezier — corner-order invariance");
{
  const a = cloudBezier(10, 20, 210, 140);
  const b = cloudBezier(210, 140, 10, 20);   // swapped corners
  const c = cloudBezier(10, 140, 210, 20);   // mixed corners
  ok(JSON.stringify(a) === JSON.stringify(b), "swapped corners produce identical geometry");
  ok(JSON.stringify(a) === JSON.stringify(c), "mixed corners produce identical geometry");
}

console.log("7. hitShape — #140 hole-awareness (no-holes case is byte-identical to before)");
{
  // 100×100 square (normalized 0..1, w=h=100 so px == normalized*100), hole 40..60
  const base = { measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1], [0, 1]] };
  const withHole = { ...base, verts_norm_holes: [[[0.4, 0.4], [0.6, 0.4], [0.6, 0.6], [0.4, 0.6]]] };
  ok(hitShape(base, 50, 50, 100, 100, 3) === true, "no-deduct regression: interior point still hits a plain shape");
  ok(hitShape(withHole, 10, 10, 100, 100, 3) === true, "interior point OUTSIDE the hole still hits the parent");
  ok(hitShape(withHole, 50, 50, 100, 100, 3) === false, "interior point INSIDE the hole does NOT hit the parent — it reads through");
  ok(hitShape(withHole, 40, 50, 100, 100, 1.5) === true, "the hole's own boundary still counts as a hit, same as the outer ring's");
  ok(hitShape(withHole, 0, 50, 100, 100, 1.5) === true, "the outer ring's edges are unaffected by the hole");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
