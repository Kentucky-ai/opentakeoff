// Fictional devices, with independent positions and hard negatives.
// node scripts/test_sweep_accuracy.mjs
import assert from "node:assert/strict";
import { extractVectorGeometry } from "../frontend/src/lib/oneclick.js";
import {
  computeSweep,
  canvasSeed,
  computeCanvasSweepAcross,
  textSymbolSweep,
} from "../frontend/src/lib/canvasSweep.ts";
import { planSweepSet } from "../frontend/src/lib/sweepSet.js";
import { answerQuestion, reopenQuestion, toggleMatch } from "../frontend/src/lib/sweepReview.js";

{
  // A PDF.js chunk boundary inside a path must not lose the next edge,
  // close to the wrong point, or treat a clip as visible linework.
  const ops = { constructPath: 1, moveTo: 2, lineTo: 3, closePath: 4, clip: 5, endPath: 6, stroke: 7 };
  const geo = extractVectorGeometry(
    {
      fnArray: [1, 1, 1, 5, 6, 1, 7],
      argsArray: [
        [[2], [1, 2]],
        [[3], [3, 4]],
        [
          [3, 4],
          [5, 1],
        ],
        null,
        null,
        [[3], [9, 10]],
        null,
      ],
    },
    [1, 0, 0, 1, 0, 0],
    ops,
  );
  assert.deepEqual(geo.segs, [1, 2, 3, 4, 3, 4, 5, 1, 5, 1, 1, 2]);
  assert(geo.meta.every((f) => f & 2));
  assert.equal(geo.subpaths[0].closed, true);
}
function plan() {
  const segs = [],
    meta = [],
    lum = [],
    spans = [];
  function draw(x, y, points, flag = 32, pen = 0) {
    for (let i = 1; i < points.length; i++) {
      segs.push(points[i - 1][0] + x, points[i - 1][1] + y, points[i][0] + x, points[i][1] + y);
      meta.push(flag);
      lum.push(pen);
    }
  }
  return { segs, meta, lum, spans, draw };
}
const ring = Array.from({ length: 33 }, (_, i) => [
  10 * Math.cos((i * Math.PI) / 16),
  10 * Math.sin((i * Math.PI) / 16),
]);
const letter = (x, y, str) => ({ str, x0: x - 2, x1: x + 2, y0: y - 3, y1: y + 3 });
const rect = [
  [62, 62],
  [38, 38],
];
{
  const p = plan(),
    expected = [];
  for (let i = 0; i < 180; i++) {
    const x = 50 + (i % 20) * 40,
      y = 50 + Math.floor(i / 20) * 40;
    p.draw(x, y, ring, 33);
    if (i) expected.push([x, y]);
  }
  // A different weight, grey ink, interior line, opaque fill, interior
  // text and a clip-only path must never become silent placements.
  p.draw(50, 500, ring, 49);
  p.draw(90, 500, ring, 33, 120);
  p.draw(130, 500, ring, 33);
  p.draw(130, 500, [
    [-10, 0],
    [10, 0],
  ]);
  p.draw(170, 500, ring, 33);
  p.draw(170, 500, ring, 37, 112);
  p.draw(210, 500, ring, 33);
  p.spans.push(letter(210, 500, "B"));
  p.draw(250, 500, ring, 35);
  const input = { segs: p.segs, meta: p.meta, lum: p.lum, spans: p.spans, rect };
  const out = computeSweep({ ...input, engine: "v2" });
  assert(out.ok);
  assert.deepEqual(
    out.matches.map((m) => m.at),
    expected,
  );
  assert(out.matches.every((m) => m.method === "compact"));
  assert.deepEqual(
    [...new Set(out.questions.map((q) => q.hold))].sort(),
    ["fill", "interior", "pen", "lettering"].sort(),
  );
  const seed = canvasSeed(input);
  assert(seed.ok);
  const across = computeSweep({
    kind: "across",
    canvas: true,
    ...input,
    fp: structuredClone(seed.fp),
    key: "B",
    sourceKey: "A",
  });
  assert.equal(across.r.sheets[0].matches.length, 180);
}
{
  const p = plan();
  const body = [
    [-9, -9],
    [9, -9],
    [4, 9],
    [-9, -9],
  ];
  const expected = [];
  for (let i = 0; i < 1700; i++) {
    const x = 50 + (i % 50) * 40,
      y = 50 + Math.floor(i / 50) * 40;
    const points = body.map(([a, b]) => {
      if (i % 2) a = -a;
      for (let j = 0; j < (i >> 1) % 4; j++) [a, b] = [-b, a];
      return [a, b];
    });
    p.draw(x, y, points);
    if (i) expected.push([x, y]);
  }
  const out = computeSweep({ ...p, engine: "v2", rect });
  assert.deepEqual(
    out.matches.map((m) => m.at),
    expected,
  );
  assert(out.matches.some((m) => m.mirrored));
  assert(out.matches.some((m) => m.rotation === 90));
}
{
  const p = plan();
  p.draw(50, 50, ring, 33);
  const seed = canvasSeed({ ...p, spans: [letter(50, 50, "S")], rect });
  assert.equal(seed.seedWord, "S");
  const request = {kind:"across", canvas:true, key:"b", sourceKey:"a", rect, textSource:[letter(50,50,"S")]};
  assert.equal(computeSweep({...request,spans:[]}).ok,false);
  const textResult=computeSweep({...request,spans:[letter(60,110,"S"),letter(120,110,"D")]});
  assert.deepEqual(textResult.r.sheets[0].matches.map(m=>m.at),[[60,110]]);
  const target = plan();
  target.draw(150, 50, ring, 33);
  const sweep = (spans) => computeCanvasSweepAcross({ ...seed, rect, target: { ...target, spans } });
  assert.equal(sweep([]).matches.length, 0);
  assert.equal(sweep([letter(150, 50, "D")]).matches.length, 0);
  assert.equal(sweep([letter(39, 50, "D"), letter(150, 50, "S")]).matches.length, 1);
  assert.equal(
    textSymbolSweep([letter(50, 50, "S")], rect, [letter(90, 50, "S"), letter(130, 50, "D")]).matches.length,
    1,
  );
}
{
  const a = {
    key: "a",
    dims: { w: 100, h: 100 },
    matches: [{ at: [20, 20] }, { at: [80, 80] }],
    withheld: [],
    checked: true,
    source: true,
  };
  const b = {
    key: "b",
    dims: { w: 200, h: 100 },
    matches: [{ at: [60, 70] }],
    withheld: [{ at: [130, 30] }],
    checked: true,
  };
  const s = toggleMatch({ ...a, seed: { center: [50, 50] }, seedCounted: true, seedRect: rect }, 1);
  const shapes = [{ sheet_id: "a", condition_id: "x", measure_role: "count", verts_norm: [[0.2, 0.2]] }];
  const batch = { rows: [a, b, { ...b, key: "scan", error: "unreadable" }] };
  const review = planSweepSet(batch, s, shapes, "x");
  assert.deepEqual([review.count, review.skipped, review.open, review.selected], [2, 1, 1, 2]);
  assert.equal(planSweepSet(batch, s, shapes, "y").count, 3);
  const countedOnB={ ...shapes[0],sheet_id:"b",verts_norm:[[.3,.7]] };
  const recount=planSweepSet(batch,{...s,recount:true},[...shapes,countedOnB],"x");
  assert.equal(recount.rows[0].n,2);
  assert.equal(recount.rows[1].n,0,"request to recount the original sheet must not duplicate other sheets");
  const accepted = answerQuestion(b, "accepted");
  const legend = { rows: [a, accepted], legend: true };
  assert.equal(planSweepSet(legend, s, shapes, "x").count, 2);
  assert.equal(planSweepSet({ ...legend, rows: [a, reopenQuestion(accepted, 0)] }, s, shapes, "x").count, 1);
  assert.equal(
    planSweepSet(legend, s, [...shapes, { ...shapes[0], sheet_id: "b", verts_norm: [[0.65, 0.3]] }], "x").count,
    1,
  );
}
// Outer rings occupy nearly the entire signature. A missing center
// cross and a heavy pen over the same two strokes must go to review,
// even when only three of the eleven placements are exact copies.
{
  const p = plan();
  for (let j = 0; j < 12; j++) {
    const x = 50 + j * 42;
    for (const scale of [1, 0.98, 0.51, 0.49])
      p.draw(x, 50, ring.map(([u, v]) => [u * scale, v * scale]), 16);
    if (j >= 8) continue;
    const pen = j < 4 ? 16 : 48;
    p.draw(x, 50, [[-1.3, 0], [1.3, 0]], pen);
    p.draw(x, 50, [[0, -1.3], [0, 1.3]], pen);
  }
  for (let j = 0; j < 4000; j++) p.draw(50, 180 + j, [[0, 0], [100, 0]], 16);
  const input = { segs: p.segs, meta: p.meta, lum: p.lum, spans: [], rect };
  const result = computeSweep({ ...input, engine: "v2" });
  assert(result.ok);
  assert.deepEqual(result.matches.map((m) => m.at[0]), [92, 134, 176]);
  assert.equal(result.questions.length, 8);
  assert(result.questions.every((q) => q.hold === "interior"));
  const seed = canvasSeed(input);
  assert(seed.ok);
  const other = computeCanvasSweepAcross({ fp: structuredClone(seed.fp), rect, target: input });
  assert(other.ok);
  assert.equal(other.matches.length, 4);
  assert.equal(other.questions.length, 8);
}
// Saturated hatch signatures can conceal an additional layer in a
// different pen. One light through-line alone should not change a count.
{
  const p = plan();
  for (let j = 0; j < 12; j++) {
    const x = 50 + j * 42;
    for (let k = -20; k <= 20; k++) {
      const path = [[-9, k / 2], [9, k / 2]];
      p.draw(x, 50, path, 16);
      if (j > 8) p.draw(x, 50, path, 48);
    }
    if (j === 1) p.draw(x, 50, [[-50, -5], [50, 4]], 32);
  }
  for (let j = 0; j < 4600; j++) p.draw(50, 180 + j, [[0, 0], [100, 0]], 16);
  const result = computeSweep({
    segs: p.segs, meta: p.meta, lum: p.lum, spans: [], rect: [[39, 39], [61, 61]], engine: "v2",
  });
  assert(result.ok);
  assert.equal(result.matches.length, 8);
  assert.equal(result.questions.length, 3);
  assert(result.questions.every((q) => q.hold === "interior"));
}
console.log("Sweep accuracy checks passed");
