// Mixed plan fixture for the browser's precise, manual Symbol Sweep.
// These invented symbols test visual repetition, not trade classification.
import assert from "node:assert/strict";
import { computeSweep, canvasSeed, sweepSpan } from "../frontend/src/lib/canvasSweep.ts";

const box = (x, y, w, h) => [
  [x, y],
  [x + w, y],
  [x + w, y + h],
  [x, y + h],
  [x, y],
];
const oval = (x, y, rx, ry = rx) =>
  Array.from({ length: 25 }, (_, i) => [
    x + rx * Math.cos((i * Math.PI) / 12),
    y + ry * Math.sin((i * Math.PI) / 12),
  ]);
const line = (x, y, u, v) => [
  [x, y],
  [u, v],
];
const rect = box(-24, -24, 48, 48),
  circle = oval(0, 0, 24),
  diamond = [
    [0, 24],
    [24, 0],
    [0, -24],
    [-24, 0],
    [0, 24],
  ];
const cross = [line(-24, -24, 24, 24), line(-24, 24, 24, -24)];
const bars = [line(-7, -35, -7, 25), line(7, -35, 7, 25)];
const group = [];
function add(trade, name, paths, text = "") {
  const xs = paths.flat().map((p) => p[0]),
    ys = paths.flat().map((p) => p[1]);
  group.push({
    trade,
    name,
    paths,
    text,
    rx: Math.max(...xs.map(Math.abs)) + 2,
    ry: Math.max(...ys.map(Math.abs)) + 2,
  });
}
for (const [name, paths] of Object.entries({
  duplex: [circle, ...bars],
  quad: [circle, ...bars, line(-35, -7, 25, -7), line(-35, 7, 25, 7)],
  dedicated: [circle, line(0, -24, 0, 24)],
  split: [circle, line(-24, 0, 24, 0), line(0, 0, 0, -24)],
  floorBox: [rect, circle, ...bars],
  disconnect: [rect, line(-24, 24, 24, -24), oval(-12, -12, 4)],
  transformer: [rect, oval(0, -8, 13), oval(0, 8, 13)],
  panel: [box(-34, -15, 68, 30), box(-28, -9, 56, 18)],
}))
  add("power", name, paths);
for (const [name, paths] of Object.entries({
  supply: [rect, ...cross],
  return: [rect, cross[0]],
  exhaust: [rect, ...cross, oval(0, 0, 15)],
  fourWay: [rect, ...cross, box(-12, -12, 24, 24)],
  transfer: [box(-36, -10, 72, 20), box(-32, -6, 64, 12)],
  grille: [rect, ...[-16, -8, 0, 8, 16].map((x) => line(x, -24, x, 24))],
  register: [rect, ...[-16, -8, 0, 8, 16].map((x) => line(x, -24, x, 24)), line(-24, 0, 24, 0)],
  damper: [box(-30, -16, 60, 32), line(-30, -16, 30, 16), oval(0, 0, 6)],
  fan: [circle, oval(0, 0, 5), ...cross],
  slot: [box(-40, -6, 80, 12), line(-40, 0, 40, 0)],
}))
  add("air", name, paths);
for (const [name, paths] of Object.entries({
  floorDrain: [rect, oval(0, 0, 16), line(-16, 0, 16, 0), line(0, -16, 0, 16)],
  cleanout: [circle, box(-9, -9, 18, 18)],
  sink: [box(-35, -25, 70, 50), box(-30, -20, 60, 40), oval(0, 5, 4)],
  doubleSink: [box(-45, -25, 90, 50), box(-40, -20, 37, 40), box(3, -20, 37, 40), oval(-21, 0, 4), oval(21, 0, 4)],
  lavatory: [oval(0, 0, 30, 22), oval(0, 0, 24, 16), oval(0, 6, 3), line(0, -22, 0, -10)],
  closet: [box(-20, -36, 40, 14), oval(0, 7, 18, 29), oval(0, 10, 13, 21)],
  urinal: [box(-18, -25, 36, 10), oval(0, 3, 17, 18), oval(0, -4, 4)],
  shower: [box(-32, -32, 64, 64), line(-32, -32, 32, 32), line(32, -32, -32, 32), oval(0, 0, 6)],
  bathtub: [box(-50, -26, 100, 52), box(-45, -21, 90, 42), oval(-35, 0, 4)],
  valve: [
    [
      [-24, -18],
      [24, 18],
      [24, -18],
      [-24, 18],
      [-24, -18],
    ],
    line(0, 0, 0, -24),
  ],
}))
  add("plumbing", name, paths);
for (const [name, paths] of Object.entries({
  downlight: [circle, oval(0, 0, 13)],
  pendant: [circle, ...cross],
  troffer: [box(-40, -20, 80, 40), line(-40, -20, 40, 20)],
  emergencyTroffer: [box(-40, -20, 80, 40), line(-40, -20, 40, 20), line(40, -20, -40, 20)],
  strip: [box(-45, -9, 90, 18), line(-35, 0, 35, 0)],
  sconce: [circle, line(-24, -24, -24, 24), line(-24, 0, 0, 0)],
  track: [box(-40, -6, 80, 12), oval(-24, 0, 6), oval(0, 0, 6), oval(24, 0, 6)],
  flood: [diamond, line(-24, 0, 24, 0), oval(0, 0, 10)],
}))
  add("lighting", name, paths);
for (const [trade, codes, shape] of [
  ["alarm", ["F", "H", "S", "SD", "CO", "HD"], circle],
  ["alarm", ["F", "HS", "ST", "CM", "MM", "TS"], rect],
  ["controls", ["OS", "DL", "T", "P", "VS"], circle],
  ["controls", ["J", "PL", "CR", "DC", "RX"], rect],
  ["communications", ["WAP", "AP", "TV", "AV", "SP", "CC"], diamond],
])
  for (const code of codes) add(trade, code + (shape === rect ? "-box" : ""), [shape], code);

const sheet = { segs: [], meta: [], lum: [], spans: [] };
function draw(path, x, y, angle, reflection, pen = 0, flag = 32) {
  const c = Math.cos(angle),
    s = Math.sin(angle);
  let prev;
  for (const [dx, dy] of path) {
    const p = [x + c * dx * reflection - s * dy, y + s * dx * reflection + c * dy];
    if (prev) {
      sheet.segs.push(...prev, ...p);
      sheet.meta.push(flag);
      sheet.lum.push(pen);
    }
    prev = p;
  }
}
for (const [n, g] of group.entries()) {
  g.at = [];
  for (let i = 0; i < 13; i++) {
    const x = 110 + i * 180,
      y = 110 + n * 165;
    // The drawing contains repeated objects at cardinal and arbitrary angles,
    // mirrored views, connections and long background lines. Text stays upright.
    const angle = ([0, 90, 180, 270, 0, 90, 180, 270, 30, 45, 120, 210, 315][i] * Math.PI) / 180;
    for (const p of g.paths) draw(p, x, y, angle, i >= 4 && i <= 7 ? -1 : 1);
    if (g.text) sheet.spans.push({ str: g.text, x0: x - 8, x1: x + 8, y0: y - 5, y1: y + 5 });
    if (i > 0) {
      draw(line(-85, -10, 85, 15), x, y, 0, 1, 150, 16);
      draw(line(17, 9, 120, 26 + i), x, y, angle, 1);
    }
    g.at.push([x, y]);
  }
}
// The same page plotted at three scales. Each query searches a mixed
// population of positives and 63 other designs on its own sheet.
const totals = new Map();
const errors = [];
for (const scale of [0.6, 1, 1.7]) {
  const plotted = {
    ...sheet,
    segs: sheet.segs.map((x) => x * scale),
    spans: sheet.spans.map(({ str, x0, y0, x1, y1 }) => ({
      str,
      x0: x0 * scale,
      y0: y0 * scale,
      x1: x1 * scale,
      y1: y1 * scale,
    })),
  };

  for (const g of group) {
    const [[x, y], ...others] = g.at.map((pt) => pt.map((x) => x * scale));
    const rx = ["duplex", "quad", "floorBox"].includes(g.name) ? 26 : g.rx;
    const ry = ["duplex", "quad", "floorBox"].includes(g.name) ? 26 : g.ry;
    const rect = [
      [x - rx * scale, y - ry * scale],
      [x + rx * scale, y + ry * scale],
    ];
    const result = computeSweep({ ...plotted, engine: "v2", rect });
    const row = totals.get(g.trade) || { symbols: 0, tp: 0, fp: 0, fn: 0 };
    totals.set(g.trade, row);
    if (scale === 1) row.symbols++;
    let extra = 0;
    const remaining = others.slice();
    for (const m of result.matches || []) {
      const i = remaining.findIndex(([u, v]) => Math.hypot(u - m.at[0], v - m.at[1]) < 3);
      if (i === -1) extra++;
      else remaining.splice(i, 1);
    }
    row.tp += others.length - remaining.length;
    row.fp += extra;
    row.fn += remaining.length;
    if (extra || remaining.length)
      errors.push([
        scale,
        g.name,
        result.matches?.[0]?.method,
        remaining.map(([x]) => Math.round((x / scale - 110) / 180)),
        extra,
        result.refusal,
      ]);
  }
}
console.table(Object.fromEntries(totals));
assert.deepEqual(errors, []);

assert.equal(group.length, 64);
assert.equal(
  [...totals.values()].reduce((n, r) => n + r.tp, 0),
  64 * 12 * 3,
);

// The PDF baseline points up the page. An upright bounding box would put
// this code in the adjacent device.
assert.deepEqual(sweepSpan("CR", [0, -8, -8, 0, 120, 40], 12, 8), { str: "CR", x0: 112, x1: 120, y0: 28, y1: 40 });
assert.deepEqual(sweepSpan("OS", [8, 0, 0, -8, 120, 40], 12, 8), { str: "OS", x0: 120, x1: 132, y0: 32, y1: 40 });

// An outlet on a sparse legend sheet, with its two bars extending past
// the selection. The target sheet has a plain circle, a quad, a boxed
// duplex, a screened existing outlet, one rotated duplex and the seed.
{
  const { segs, meta, lum, spans } = sheet;
  for (const a of [segs, meta, lum, spans]) a.length = 0;
  const duplex = [circle, ...bars];
  for (const [i, paths] of [
    duplex,
    [circle],
    group.find((g) => g.name === "quad").paths,
    [rect, ...duplex],
    duplex,
    duplex,
  ].entries()) {
    for (const path of paths) draw(path, 100 + i * 100, 100, i === 5 ? Math.PI / 6 : 0, 1, i === 4 ? 140 : 0);
  }
  const rectSeed = [
    [74, 74],
    [126, 126],
  ];
  const single = computeSweep({ ...sheet, rect: rectSeed, engine: "v2" });
  assert(single.ok);
  assert.equal(single.matches.length, 1);
  assert(Math.abs(single.matches[0].at[0] - 600) < 0.1);
  assert(single.questions.some((q) => q.hold === "pen"));
  const seed = canvasSeed({ ...sheet, rect: rectSeed });
  assert(seed.ok);
  const across = computeSweep({
    ...sheet,
    rect: rectSeed,
    kind: "across",
    canvas: true,
    fp: structuredClone(seed.fp),
    key: "plan",
    sourceKey: "legend",
  });
  assert.equal(across.r.sheets[0].matches.length, 2);
}

// A clipped corner and a split edge in a lettered camera frame. A muted
// drawing of the block must be reviewed. A different code is a different item.
{
  for (const a of [sheet.segs, sheet.meta, sheet.lum, sheet.spans]) a.length = 0;
  const hex = [
    [-15, 0],
    [-8, -13],
    [0, -13],
    [8, -13],
    [15, 0],
    [8, 13],
    [-8, 13],
    [-15, 0],
  ];
  for (let i = 0; i < 8; i++) {
    const x = 60 + i * 70;
    draw(hex, x, 60, (i * Math.PI) / 6, 1, i === 6 ? 128 : 0);
    sheet.spans.push({ str: i === 7 ? "DC" : "CC", x0: x - 6, x1: x + 6, y0: 55, y1: 65 });
  }
  for (let i = 0; i < 5000; i++) draw(line(0, 0, 80, 0), 10, 200 + i * 2, 0, 1, 156);
  const crop = [
    [42, 44],
    [70, 76],
  ];
  const search = computeSweep({ ...sheet, engine: "v2", rect: crop });
  assert(search.ok);
  assert.equal(search.matches.length, 5);
  assert(search.matches.every((m) => m.method === "device"));
  assert(search.questions.some((q) => q.hold === "pen"));
  assert.equal(search.filtered_lettering?.count, 1);
}
