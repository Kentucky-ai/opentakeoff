// Reproducible, invented examples, independent of the named trade fixtures.
// No symbol id or vocabulary is provided to the engine.
import assert from "node:assert/strict";
import { canvasSeed, computeSweep } from "../frontend/src/lib/canvasSweep.ts";

let state = 41379;
function random() {
  state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
  return state / 4294967296;
}
const page = () => ({ segs: [], meta: [], lum: [], spans: [] });
const designs = Array.from({ length: 48 }, (_, i) => {
  const n = 5 + (i % 8);
  const points = Array.from({ length: n }, (_, k) => {
    const a = ((k + 0.27 * random()) * 2 * Math.PI) / n;
    const r = 17 + 6 * random();
    return [r * Math.cos(a), r * Math.sin(a)];
  });
  points.push(points[0]);
  return {
    points,
    mark: [
      [-10, -9 + 4 * random()],
      [-4 + 6 * random(), 9],
      [10, -3],
    ],
    pen: i % 2 ? 0 : 132,
  };
});
function plot(sheet, g, x, y, angle, mirror, noise, variant = "") {
  const transform = ([u, v]) => [
    x + mirror * u * Math.cos(angle) - v * Math.sin(angle),
    y + mirror * u * Math.sin(angle) + v * Math.cos(angle),
  ];
  function draw(path, pen = g.pen, flag = 32) {
    for (let i = 1; i < path.length; i++) {
      sheet.segs.push(...transform(path[i - 1]), ...transform(path[i]));
      sheet.lum.push(pen);
      sheet.meta.push(flag);
    }
  }
  const ink = variant === "screened" ? 132 - g.pen : g.pen;
  draw(g.points, ink);
  if (variant !== "empty") draw(g.mark, ink);
  if (variant === "extra")
    draw([
      [-12, 2],
      [12, 2],
    ]);
  // A crossing can be a solid run, disconnected reversed dashes, a curved
  // wire or multiple layers of different shades and stroke weights.
  if (noise === 1 || noise === 4) {
    for (let k = -6; k < 6; k++)
      draw(
        [
          [k * 9, 4 + k * 2],
          [k * 9 + 9, 6 + k * 2],
        ],
        noise === 4 ? 0 : g.pen,
      );
  }
  if (noise === 2 || noise === 4) {
    for (const k of [1, -2, 3, -5, 4, -4, 2, -1, -3, 0]) {
      draw(
        [
          [8 - k * 3, k * 10 + 8],
          [10 - k * 3, k * 10],
        ],
        k % 2 ? g.pen : 16,
        k % 2 ? 32 : 64,
      );
    }
  }
  if (noise === 3 || noise === 4) {
    draw(
      Array.from({ length: 15 }, (_, i) => [(i - 7) * 8, -10 + 0.36 * (i - 7) ** 2]),
      g.pen,
      33,
    );
  }
}
const target = page();
for (const [i, g] of designs.entries()) {
  for (let j = 0; j < 8; j++)
    plot(
      target,
      g,
      100 + 150 * j,
      100 + 150 * i,
      j * 0.63,
      j % 2 ? -1 : 1,
      j % 5,
      ["empty", "extra", "screened"][j - 5],
    );
}
const rect = [
  [125, 125],
  [75, 75],
];
const totals = {};
function check(mode, matches, expected) {
  const row = (totals[mode] ??= { tp: 0, fp: 0, fn: 0 });
  const left = [...expected];
  for (const {
    at: [x, y],
  } of matches || []) {
    const i = left.findIndex(([a, b]) => Math.hypot(x - a, y - b) < 1);
    if (i < 0) row.fp++;
    else {
      row.tp++;
      left.splice(i, 1);
    }
  }
  row.fn += left.length;
}
let reviewed = 0;
for (const [i, g] of designs.entries()) {
  const seed = page();
  // Dense hatching next to the symbol cannot consume the crossing
  // trace budget. It stays outside the dragged rectangle.
  if (i % 3 === 0) {
    for (let k = 0; k < 350; k++) {
      const y = 75 + k / 7;
      seed.segs.push(139, y, 154, y);
      seed.meta.push(16);
      seed.lum.push(140);
    }
  }
  plot(seed, g, 100, 100, 0, 1, i % 5);
  // Opening review on a reference-only sheet must still work.
  const isolated = computeSweep({ ...seed, rect, engine: "v2" });
  assert(isolated.ok);
  assert.equal(isolated.matches.length, 0);
  const r = canvasSeed({ ...seed, rect });
  function across(sheet) {
    if (!r.ok) return;
    const out = computeSweep({
      ...sheet,
      rect,
      kind: "across",
      canvas: true,
      key: "floor",
      sourceKey: "legend",
      fp: structuredClone(r.fp),
      seedFill: r.seedFill,
      seedWord: r.seedWord,
    });
    return out.r?.sheets[0];
  }
  const all = across(target);
  const y = 100 + 150 * i;
  check(
    "mixed sheet",
    all?.matches,
    Array.from({ length: 5 }, (_, j) => [100 + 150 * j, y]),
  );
  if (all?.withheld.some((q) => q.hold === "pen" && Math.hypot(q.at[0] - 1150, q.at[1] - y) < 1)) reviewed++;
  // The target plotter split the symbol edges at intersections.
  // Compare both directions so the example can be the split copy too.
  const split = page();
  const subdivide = (path) =>
    path.flatMap(([x, y], j) =>
      j
        ? [
            [x * 0.35 + path[j - 1][0] * 0.65, y * 0.35 + path[j - 1][1] * 0.65],
            [x, y],
          ]
        : [[x, y]],
    );
  const fragmented = { ...g, points: subdivide(g.points), mark: subdivide(g.mark) };
  plot(split, fragmented, 300, 100, 1.15, 1, 4);
  check("split copy", across(split)?.matches, [[300, 100]]);
  const reversed = page();
  plot(reversed, fragmented, 100, 100, 0, 1, 4);
  plot(reversed, g, 300, 100, -0.32, 1, 0);
  check("split example", computeSweep({ ...reversed, rect, engine: "v2" }).matches, [[300, 100]]);
  const small = page();
  plot(small, g, 300, 100, 0.81, -1, 4);
  check("isolated on another sheet", across(small)?.matches, [[300, 100]]);
  for (const k of ["segs", "lum", "meta"]) small[k].push(...seed[k]);
  check("same sheet", computeSweep({ ...small, rect, engine: "v2" }).matches, [[300, 100]]);
}
console.table(totals);
console.log("Changed symbol pen held for review", reviewed, "of", designs.length);
for (const row of Object.values(totals)) assert.equal(row.fp + row.fn, 0);
assert.equal(reviewed, designs.length);

// An independent lead stops at the center of an existing stroke. A
// shorter, internal tick is intentional and must survive. An unrelated
// line on an empty frame cannot stand in for the selected horizontal bar.
{
  const sheet = page();
  const framed = {
    points: [
      [-21, -18],
      [21, -18],
      [21, 18],
      [-21, 18],
      [-21, -18],
    ],
    mark: [
      [-21, 0],
      [21, 0],
    ],
    pen: 0,
  };
  const wire = (x, points) => {
    for (let i = 1; i < points.length; i++) {
      sheet.segs.push(x + points[i - 1][0], 100 + points[i - 1][1], x + points[i][0], 100 + points[i][1]);
      sheet.lum.push(0);
      sheet.meta.push(32);
    }
  };
  for (const x of [100, 250, 400, 550, 700]) plot(sheet, framed, x, 100, 0, 1, 0, x === 700 ? "empty" : "");
  wire(100, [
    [0, 0],
    [2, 8],
    [9, 16],
    [14, 32],
  ]);
  wire(250, [
    [-42, -9],
    [-16, -6],
    [0, 0],
  ]);
  wire(550, [
    [0, 0],
    [2, 8],
    [9, 16],
  ]);
  wire(700, [
    [-47, 0],
    [-21, 0],
    [21, 0],
    [47, 0],
  ]);
  const result = computeSweep({ ...sheet, engine: "v2", rect });
  assert(result.ok);
  assert.equal(result.seed.cropped?.segments, 2);
  assert(result.seed.cropped.share > 0 && result.seed.cropped.share < 1);
  assert.deepEqual(
    result.matches.map((m) => Math.round(m.at[0])).sort((a, b) => a - b),
    [250, 400],
  );
}

// The wall ends exactly at the corners and resumes on the far side.
// Dropping the triangle's bottom edge here would destroy the example.
{
  const sheet = page();
  const triangle = {
    points: [
      [-20, 12],
      [20, 12],
      [4, -21],
      [-20, 12],
    ],
    mark: [],
    pen: 0,
  };
  for (let i = 0; i < 5000; i++) {
    sheet.segs.push(30, 300 + i, 90, 300 + i);
    sheet.lum.push(110);
    sheet.meta.push(16);
  }
  for (const x of [100, 250, 400, 550]) {
    plot(sheet, triangle, x, 100, 0, 1, 0);
    if (x !== 250) {
      sheet.segs.push(x - 45, 112, x - 20, 112, x + 20, 112, x + 45, 112);
      sheet.lum.push(114, 114);
      sheet.meta.push(16, 16);
    }
  }
  const out = computeSweep({ ...sheet, engine: "v2", rect });
  assert(out.ok);
  assert(out.matches.every((m) => m.method === "device"));
  assert.deepEqual(
    out.matches.map((m) => Math.round(m.at[0])).sort((a, b) => a - b),
    [250, 400, 550],
  );
}
