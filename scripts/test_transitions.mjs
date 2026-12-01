// The shared-boundary geometry behind derive_transitions — this app's copy of the
// contract OpenTakeoff pins in mcp/test/transitions.test.ts. Same rules, feet
// instead of image px (shapes here are normalized and its scale is
// units_per_px, so the rings convert to feet once up front).
//
// The whole tool turns on one distinction, so that is what this pins: two rings
// that TOUCH are a butt joint and become a proposed transition; two rings a wall
// apart are adjacent rooms whose transition is a threshold in a doorway nobody
// can see from the trace record, and must not become one. Wrong in either
// direction ships a wrong number —
//   butt read as wall  → the transition is silently missing from the bid
//   wall read as butt  → 34 LF of threshold appears where a wall is
import assert from "node:assert/strict";
import { sharedRuns, sampleRing, nearestOnRing } from "../frontend/src/lib/transitions.js";

// everything in feet; a 6" wall is 0.5
const rect = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const OPTS = { step_ft: 0.25, touch_ft: 1 / 12, max_gap_ft: 1, min_len_ft: 1 };

let n = 0;
const t = (name, fn) => { fn(); n++; };

t("sampleRing walks the whole closed boundary, corners included", () => {
  const pts = sampleRing(rect(0, 0, 4, 4), 1);
  assert.equal(pts.length, 16, "4 sides x 4 samples");
  assert.deepEqual(pts[0], [0, 0]);
  assert.deepEqual(pts[12], [0, 4]);
});

t("nearestOnRing measures to the BOUNDARY, not the interior", () => {
  const r = rect(0, 0, 10, 10);
  assert.equal(nearestOnRing([5, 5], r).d, 5, "dead centre is 5 from every wall");
  assert.equal(nearestOnRing([5, 0], r).d, 0, "a point on the boundary is 0");
  assert.equal(nearestOnRing([5, -1], r).d, 1, "outside measures in");
});

t("BUTT JOINT: two rooms sharing an edge inside one open space", () => {
  // carpet 0..20 ft, tile 20..40 ft — one lobby, no wall, 12 ft of shared edge
  const runs = sharedRuns(rect(0, 0, 20, 12), rect(20, 0, 40, 12), OPTS);
  assert.equal(runs.length, 1, "one shared run");
  assert.equal(runs[0].kind, "butt");
  assert.ok(runs[0].gap_ft <= 1 / 12, `gap ${runs[0].gap_ft} within an inch`);
  assert.ok(Math.abs(runs[0].length_ft - 12) <= OPTS.step_ft * 2, `${runs[0].length_ft} ft ≈ 12`);
  assert.deepEqual(runs[0].at.map((v) => Math.round(v)), [20, 6], "midpoint sits on the joint");
});

t("WALL-SEPARATED: the same two rooms across a 6-inch partition", () => {
  const runs = sharedRuns(rect(0, 0, 20, 12), rect(20.5, 0, 40, 12), OPTS);
  assert.equal(runs.length, 1);
  assert.equal(runs[0].kind, "wall", "a partition is NOT a butt joint");
  assert.ok(Math.abs(runs[0].gap_ft * 12 - 6) < 0.5, `median gap ${runs[0].gap_ft * 12}" ≈ 6"`);
});

t("a wall thicker than max_gap_ft is not adjacency at all", () => {
  assert.deepEqual(sharedRuns(rect(0, 0, 20, 12), rect(21.5, 0, 40, 12), OPTS), []);
});

t("rooms that only clip at a corner produce no run", () => {
  // Distance alone does NOT reject this: A's right wall runs within a foot of
  // B's corner for two feet. The perpendicularity rule is what has to, and this
  // is the case that proves it — A heads STRAIGHT AT the corner it is near.
  assert.deepEqual(sharedRuns(rect(0, 0, 12, 12), rect(12, 12, 24, 24), OPTS), [],
    "pointing at a corner is not running alongside it");
});

t("ONE outlier does not turn a wall into a butt joint", () => {
  // why the kind is decided on the MEDIAN: two rooms across a partition whose
  // corners pinch together at one end would average their way under the touch
  // threshold and propose a phantom transition
  const b = [[20.5, 0], [40, 0], [40, 12], [20, 12]];   // splays from touching to 6"
  const runs = sharedRuns(rect(0, 0, 20, 12), b, OPTS);
  assert.equal(runs.length, 1);
  assert.equal(runs[0].kind, "wall", "most of the run is a wall, so the run is a wall");
});

t("a run that wraps the ring's start vertex is ONE run, not two", () => {
  // ring A starts at its top-left corner; B hugs the left AND top walls, so a
  // naive scan reports the head and tail of the sample list separately — and an
  // estimator gets "a 3 LF and a 9 LF transition" on one piece of floor
  const b = [[-6, -6], [12, -6], [12, 0], [0, 0], [0, 12], [-6, 12]];
  const runs = sharedRuns(rect(0, 0, 12, 12), b, OPTS);
  assert.equal(runs.length, 1, "stitched back together across the seam");
  assert.equal(runs[0].kind, "butt");
  assert.ok(runs[0].length_ft > 21, `${runs[0].length_ft} ft covers both walls, not one`);
});

t("a shared edge at awkward coordinates stays ONE run (the coincidence epsilon)", () => {
  // Found by driving a real sheet, not by reasoning: rings that share an edge
  // project onto each other at ~1e-16, not 0. At that magnitude the direction
  // vector is rounding noise and its angle to the tangent is random, so an
  // exact `=== 0` coincidence test rejected a scattering of samples along a
  // perfectly good joint — this exact 13.2 ft joint came back as 1.25 + 1.99 +
  // 7.47 LF. The fixtures above missed it because their coordinates project
  // exactly; these are the drive's real numbers, which do not.
  const a = [[6.8123, 8.8071], [20.4137, 8.8071], [20.4137, 22.0019], [6.8123, 22.0019]];
  const b = [[20.4137, 8.8071], [34.0091, 8.8071], [34.0091, 22.0019], [20.4137, 22.0019]];
  const runs = sharedRuns(a, b, OPTS);
  assert.equal(runs.length, 1, `one joint, not fragments (got ${runs.map((r) => r.length_ft.toFixed(2)).join(" + ")})`);
  assert.equal(runs[0].kind, "butt");
  const shared = 22.0019 - 8.8071;
  assert.ok(Math.abs(runs[0].length_ft - shared) <= OPTS.step_ft * 2,
    `${runs[0].length_ft.toFixed(2)} ≈ ${shared.toFixed(2)} — the WHOLE shared edge`);
});

t("degenerate rings are ignored rather than throwing", () => {
  assert.deepEqual(sharedRuns([[0, 0], [1, 1]], rect(0, 0, 10, 10), OPTS), []);
  assert.deepEqual(sharedRuns(rect(0, 0, 10, 10), [], OPTS), []);
  assert.deepEqual(sharedRuns(null, rect(0, 0, 10, 10), OPTS), []);
});

t("ENDPOINT REFINEMENT: a partial joint whose ends fall between samples measures full length (OT #350 parity)", () => {
  // A 1 ft joint from y=1.07 to y=2.07 on A's right edge, sampled every 0.25:
  // the samples alone keep y=1.25..2.00 — 0.75 ft — and a 0.99 min_len gate
  // silently drops a real transition. Refinement bisects each open end toward
  // its rejected neighbour and finds the true endpoints.
  const a = rect(0, 0, 1, 4);
  const b = rect(1, 1.07, 2, 2.07);
  const runs = sharedRuns(a, b, { step_ft: 0.25, touch_ft: 1 / 12, max_gap_ft: 0.12, min_len_ft: 0.99 });
  assert.equal(runs.length, 1, "the partial joint survives the min_len gate");
  assert.equal(runs[0].kind, "butt");
  assert.ok(Math.abs(runs[0].length_ft - 1) < 1e-4,
    `run length ${runs[0].length_ft} ≈ 1 ft (samples alone measured 0.75)`);
  const ys = runs[0].path.map((p) => p[1]);
  assert.ok(Math.abs(Math.min(...ys) - 1.07) < 1e-4, `head refined to y=1.07, got ${Math.min(...ys)}`);
  assert.ok(Math.abs(Math.max(...ys) - 2.07) < 1e-4, `tail refined to y=2.07, got ${Math.max(...ys)}`);
});

t("ENDPOINT REFINEMENT: an aligned joint is unchanged — refinement adds no phantom length", () => {
  const a = rect(0, 0, 1, 4);
  const b = rect(1, 1, 2, 2);
  const runs = sharedRuns(a, b, { step_ft: 0.25, touch_ft: 1 / 12, max_gap_ft: 0.12, min_len_ft: 0.5 });
  assert.equal(runs.length, 1);
  assert.ok(Math.abs(runs[0].length_ft - 1) < 1e-4, `aligned run stays ${runs[0].length_ft} ≈ 1 ft`);
});

t("ENDPOINT REFINEMENT: a doorway notch splits the joint and both halves measure true, without overlap", () => {
  // A's right edge at x=1 except a 0.5 ft-deep recess between y=1.80..2.30
  // (deeper than max_gap, so the joint truly splits). True halves:
  // y=0.57..1.80 (1.23 ft) and y=2.30..3.57 (1.27 ft) — combined 2.50 exactly.
  const notchedA = [[0, 0], [1, 0], [1, 1.8], [0.5, 1.8], [0.5, 2.3], [1, 2.3], [1, 4], [0, 4]];
  const b = rect(1, 0.57, 2, 3.57);
  const runs = sharedRuns(notchedA, b, { step_ft: 0.25, touch_ft: 1 / 12, max_gap_ft: 0.12, min_len_ft: 0.2 });
  assert.equal(runs.length, 2, "the recess splits the joint in two");
  const tot = runs.reduce((s, r) => s + r.length_ft, 0);
  assert.ok(Math.abs(tot - 2.5) < 1e-3, `combined ${tot} ≈ 2.50 ft — refined ends meet the true gap, never each other`);
});

t("sampleRing refuses a non-positive step instead of spinning forever (OT #351 parity)", () => {
  // step=0 made n = Infinity and the per-segment loop never terminated.
  const r = rect(0, 0, 10, 10);
  assert.deepEqual(sampleRing(r, 0), []);
  assert.deepEqual(sampleRing(r, -1), []);
  assert.deepEqual(sampleRing(r, NaN), []);
  // and sharedRuns degrades to "no runs" rather than hanging the caller
  assert.deepEqual(sharedRuns(r, rect(10, 0, 20, 10), { ...OPTS, step_ft: 0 }), []);
});

t("sampleRing bounds the sample COUNT, not just the step (OT #352 parity)", () => {
  const r = rect(0, 0, 10, 10);
  // a subnormal step passes `> 0` but len / step overflows to Infinity
  assert.deepEqual(sampleRing(r, Number.MIN_VALUE), []);
  // garbage-scale coordinates want a finite but astronomical sample count —
  // finite is not bounded; the whole ring refuses, never partial sampling
  assert.deepEqual(sampleRing(rect(0, 0, 1e308, 1e308), 0.25), []);
  // and a real walk is untouched
  assert.ok(sampleRing(rect(0, 0, 40, 30), 0.25).length > 0, "a legit ring still samples");
});

console.log(`transitions: ${n} tests passed`);
