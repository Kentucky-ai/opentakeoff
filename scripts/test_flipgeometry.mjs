// Node tests for flip/mirror geometry (lib/flipGeometry.js) — the Select-tool
// Flip H / Flip V ops. Asserts the load-bearing invariants: mirror math about
// the combined bbox center, area/perimeter preservation (via the same
// closedMetrics/openLen the canvas computes quantities with), involution,
// relative-layout mirroring for multi-shape selections, and the
// normalized-frame equivalence the canvas relies on (flip in 0–1 verts ==
// flip in panel px). No browser, no pdfjs.
// Run: node scripts/test_flipgeometry.mjs   — exits non-zero on any failure.
import { bboxOf, flipAboutBbox } from "../frontend/src/lib/flipGeometry.js";
import { closedMetrics, openLen } from "../frontend/src/lib/geometry.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol;
const ptsApprox = (a, b, tol = 1e-9) =>
  a.length === b.length && a.every((p, i) => approx(p[0], b[i][0], tol) && approx(p[1], b[i][1], tol));

// an asymmetric pentagon — no accidental mirror symmetry to hide sign bugs
const PENT = [[2, 1], [9, 2], [11, 7], [5, 10], [1, 6]];
// an open polyline (a linear run)
const RUN = [[0, 0], [4, 1], [7, 5], [12, 5]];

console.log("1. bboxOf — combined bbox over several point sets");
{
  ok(JSON.stringify(bboxOf([PENT])) === JSON.stringify([1, 1, 11, 10]), "single-set bbox", JSON.stringify(bboxOf([PENT])));
  ok(JSON.stringify(bboxOf([PENT, RUN])) === JSON.stringify([0, 0, 12, 10]), "two-set combined bbox");
  ok(bboxOf([]) === null && bboxOf([[]]) === null, "empty input → null");
  ok(bboxOf([[[NaN, 3]], [[2, 4]]])?.join(",") === "2,4,2,4", "non-finite points are skipped");
}

console.log("2. flip H — mirror across the VERTICAL centerline (x moves, y frozen)");
{
  const [f] = flipAboutBbox([PENT], "h");
  const cx = (1 + 11) / 2;
  ok(f.every((p, i) => approx(p[0], 2 * cx - PENT[i][0])), "x' = 2·cx − x");
  ok(f.every((p, i) => p[1] === PENT[i][1]), "y untouched");
  const b0 = bboxOf([PENT]), b1 = bboxOf([f]);
  ok(JSON.stringify(b0) === JSON.stringify(b1), "bbox is preserved");
}

console.log("3. flip V — mirror across the HORIZONTAL centerline (y moves, x frozen)");
{
  const [f] = flipAboutBbox([PENT], "v");
  const cy = (1 + 10) / 2;
  ok(f.every((p, i) => approx(p[1], 2 * cy - PENT[i][1])), "y' = 2·cy − y");
  ok(f.every((p, i) => p[0] === PENT[i][0]), "x untouched");
}

console.log("4. area & perimeter unchanged by either flip (closed shape)");
{
  const before = closedMetrics(PENT);
  for (const axis of ["h", "v"]) {
    const after = closedMetrics(flipAboutBbox([PENT], axis)[0]);
    ok(approx(after.area, before.area), `area preserved (${axis})`, `${before.area} → ${after.area}`);
    ok(approx(after.perim, before.perim), `perimeter preserved (${axis})`, `${before.perim} → ${after.perim}`);
  }
}

console.log("5. run length unchanged (open polyline / linear)");
{
  const before = openLen(RUN);
  for (const axis of ["h", "v"]) {
    ok(approx(openLen(flipAboutBbox([RUN], axis)[0]), before), `openLen preserved (${axis})`);
  }
}

console.log("6. involution — flipping twice restores the original exactly");
{
  for (const axis of ["h", "v"]) {
    const twice = flipAboutBbox(flipAboutBbox([PENT, RUN], axis), axis);
    ok(ptsApprox(twice[0], PENT) && ptsApprox(twice[1], RUN), `double flip ${axis.toUpperCase()} = identity`);
  }
}

console.log("7. multi-shape: mirrored about the COMBINED bbox — relative layout mirrors");
{
  const left = [[0, 0], [2, 0], [2, 2], [0, 2]];     // square on the left
  const right = [[8, 0], [10, 0], [10, 2], [8, 2]];  // square on the right
  const dot = [[5, 1]];                              // a count marker in the middle
  const [fl, fr, fd] = flipAboutBbox([left, right, dot], "h");   // combined bbox x: 0..10, cx=5
  ok(ptsApprox([...fl].sort(), [[8, 0], [10, 0], [10, 2], [8, 2]].sort()), "left square lands where the right one was");
  ok(ptsApprox([...fr].sort(), [[0, 0], [2, 0], [2, 2], [0, 2]].sort()), "right square lands where the left one was");
  ok(approx(fd[0][0], 5) && approx(fd[0][1], 1), "the centered count marker stays put");
  const one = flipAboutBbox([left], "h")[0];   // alone, a shape mirrors about ITS OWN bbox
  ok(ptsApprox([...one].sort(), [...left].sort()), "a lone axis-symmetric shape maps onto itself");
}

console.log("8. normalized-frame equivalence — flip in 0–1 verts == flip in panel px");
{
  // the canvas flips verts_norm directly; prove that equals mapping to panel
  // pixels (w≠h, the general case), flipping there, and mapping back
  const w = 3840, h = 2160;
  const norm = PENT.map(([x, y]) => [x / 12, y / 12]);
  const viaNorm = flipAboutBbox([norm], "h")[0].map(([nx, ny]) => [nx * w, ny * h]);
  const viaPx = flipAboutBbox([norm.map(([nx, ny]) => [nx * w, ny * h])], "h")[0];
  ok(ptsApprox(viaNorm, viaPx, 1e-6), "flip commutes with the per-axis panel scaling (H)");
  const viaNormV = flipAboutBbox([norm], "v")[0].map(([nx, ny]) => [nx * w, ny * h]);
  const viaPxV = flipAboutBbox([norm.map(([nx, ny]) => [nx * w, ny * h])], "v")[0];
  ok(ptsApprox(viaNormV, viaPxV, 1e-6), "flip commutes with the per-axis panel scaling (V)");
  // and the px-frame quantities are unchanged, which is what the takeoff reads
  const px = norm.map(([nx, ny]) => [nx * w, ny * h]);
  ok(approx(closedMetrics(viaPx).area, closedMetrics(px).area, 1e-6), "px-frame area unchanged after a norm-frame flip");
}

console.log("9. inputs are never mutated; degenerate sets pass through");
{
  const snapshot = JSON.stringify([PENT, RUN]);
  flipAboutBbox([PENT, RUN], "h");
  flipAboutBbox([PENT, RUN], "v");
  ok(JSON.stringify([PENT, RUN]) === snapshot, "source arrays untouched");
  const [e1, e2] = flipAboutBbox([[], [[4, 4]]], "h");
  ok(e1.length === 0, "empty set stays empty");
  ok(approx(e2[0][0], 4) && approx(e2[0][1], 4), "a single point (its own bbox center) stays put");
  ok(flipAboutBbox([], "h").length === 0, "no sets → no sets");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
