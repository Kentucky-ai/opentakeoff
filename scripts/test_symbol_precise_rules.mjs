// Node tests for the Precise symbol-sweep rules added on 2026-10-22 (Reid Hall E1.0 / USDA ARS trials), on synthetic
// geometry: dash chains and their gap bridges (lib/symbolDash.ts), dashed blocks matching at any dash phase, and the
// canvas pen gate (lib/canvasSweep.ts) that turns the same shape in another pen into a question.
// Run: node scripts/test_symbol_precise_rules.mjs   — exits non-zero on any failure.
import { dashChains } from "../frontend/src/lib/symbolDash.ts";
import { computeCanvasSweep, computeCanvasSweepAcross, canvasSeed, computeSweep, PEN_GATE_TOL, SIZE_TOL } from "../frontend/src/lib/canvasSweep.ts";
import { sweepSymbols } from "../frontend/src/lib/symbolsweep.ts";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// a duplex-like block: a circle (16 chords) with two short parallel lines through it
function duplex(cx, cy, r = 9) {
  const s = [];
  for (let i = 0; i < 16; i++) {
    const a = (2 * Math.PI * i) / 16, b = (2 * Math.PI * (i + 1)) / 16;
    s.push(cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b));
  }
  s.push(cx - 3, cy - 5, cx - 3, cy + 5, cx + 3, cy - 5, cx + 3, cy + 5, cx + r, cy, cx + r + 8, cy);
  return s;
}

// a line drawn dashed: dash, gap, dash… starting at phase px into the pattern
function dashed(x0, y0, x1, y1, dash = 6, gap = 3, phase = 0) {
  const L = Math.hypot(x1 - x0, y1 - y0), ux = (x1 - x0) / L, uy = (y1 - y0) / L, s = [];
  for (let t = -phase; t < L; t += dash + gap) {
    const a = Math.max(0, t), b = Math.min(L, t + dash);
    if (b - a > 0.5) s.push(x0 + ux * a, y0 + uy * a, x0 + ux * b, y0 + uy * b);
  }
  return s;
}

// a dashed 2x4 fixture: a 40x20 box with both diagonals, every stroke dashed at the given phase
function dashedFixture(x, y, phase) {
  return [
    ...dashed(x, y, x + 40, y, 6, 3, phase), ...dashed(x + 40, y, x + 40, y + 20, 6, 3, phase),
    ...dashed(x + 40, y + 20, x, y + 20, 6, 3, phase), ...dashed(x, y + 20, x, y, 6, 3, phase),
    ...dashed(x, y, x + 40, y + 20, 6, 3, phase), ...dashed(x + 40, y, x, y + 20, 6, 3, phase),
  ];
}

console.log("dash chains: collinear short strokes with small gaps, and the bridges between them");
{
  const line = dashed(0, 0, 90, 0);                          // 10 dashes
  const solid = [0, 50, 90, 50];
  const lone = [0, 100, 6, 100, 9, 100, 15, 100];            // two dashes: not a chain
  const d = dashChains([...line, ...solid, ...lone]);
  const n = line.length / 4;
  ok([...d.isDash.slice(0, n)].every((v) => v === 1), "every dash of a ten-dash line is a dash");
  ok(d.isDash[n] === 0, "a solid line is not");
  ok(d.isDash[n + 1] === 0 && d.isDash[n + 2] === 0, "two dashes in a row are not a chain");
  ok(d.bridges.length / 4 === n - 1, "one bridge per gap", `got ${d.bridges.length / 4}`);
  const turned = dashChains([...dashed(0, 0, 30, 0), ...dashed(33, 0, 33, 30)]);
  ok(turned.bridges.every((_, i, b) => i % 4 !== 0 || Math.abs(b[i + 1] - b[i + 3]) < 1e-6 || Math.abs(b[i] - b[i + 2]) < 1e-6),
    "no bridge turns a corner");
}

console.log("dashed blocks match at any dash phase");
{
  const segs = [];
  const at = [[100, 100], [300, 100], [500, 100], [100, 300], [300, 300]];
  at.forEach(([x, y], i) => segs.push(...dashedFixture(x, y, (i * 2.3) % 9)));
  const out = computeCanvasSweep({ segs, rect: [[96, 96], [144, 124]], spans: [] });
  ok(out.ok, "the dashed seed is accepted", out.refusal || "");
  const found = out.ok ? out.matches.length : 0, asked = out.ok ? out.questions.length : 0;
  ok(found >= at.length - 2, "the other dashed fixtures match though their dashes fall in the seed's gaps",
    `matches ${found}, questions ${asked}`);
  // a pattern shifted nearly a whole dash leaves bare corners: that one may be asked about, never dropped
  ok(found + asked === at.length - 1, "no dashed fixture is lost", `matches ${found}, questions ${asked}`);
}

console.log("pen gate: the same shape in another pen is a question, not a match");
{
  const segs = [], lum = [];
  const put = (s, l) => { segs.push(...s); for (let i = 0; i < s.length / 4; i++) lum.push(l); };
  const black = [[100, 100], [200, 100], [300, 100], [400, 100]];
  const gray = [[100, 300], [200, 300], [300, 300]];
  black.forEach(([x, y]) => put(duplex(x, y), 0));
  gray.forEach(([x, y]) => put(duplex(x, y), 150));
  ok(150 > PEN_GATE_TOL, "the gray pen differs by more than the tolerance");
  const rect = [[88, 88], [120, 112]];
  const out = computeCanvasSweep({ segs, lum, rect, spans: [] });
  ok(out.ok, "seed accepted", out.refusal || "");
  if (out.ok) {
    const inGray = (p) => p.at[1] > 200;
    ok(out.matches.filter(inGray).length === 0, "no gray instance is counted");
    ok(out.matches.length === black.length - 1, "the black instances are counted", `matches ${out.matches.length}`);
    const held = out.questions.filter(inGray);
    ok(held.length === gray.length, "each gray instance comes back as a question", `questions ${out.questions.length}`);
  }
  const open = computeCanvasSweep({ segs, lum, rect, spans: [], penGate: false });
  ok(open.ok && open.matches.length === black.length + gray.length - 1, "penGate: false counts every pen",
    open.ok ? `matches ${open.matches.length}` : open.refusal);
}

// a sheet builder: segs + per-segment lum + meta
function sheetOf() {
  const segs = [], lum = [], meta = [];
  return { segs, lum, meta, put(s, l = 0, m = 0) { segs.push(...s); for (let i = 0; i < s.length / 4; i++) { lum.push(l); meta.push(m); } } };
}
const box = (x0, y0, x1, y1) => [x0, y0, x1, y0, x1, y0, x1, y1, x1, y1, x0, y1, x0, y1, x0, y0];
const scaled = (s, cx, cy, k) => s.map((v, i) => (i % 2 ? cy + (v - cy) * k : cx + (v - cx) * k));

console.log("invisible white ink is no part of a symbol");
{
  const sh = sheetOf();
  const at = [[100, 100], [200, 100], [300, 100], [400, 100]];
  at.forEach(([x, y], i) => { sh.put(duplex(x, y)); if (i === 0 || i === 2) sh.put(box(x - 6, y - 4, x + 6, y + 4), 255, 4); else sh.put([x - 6, y - 4, x + 6, y - 4, x + 6, y - 4, x + 6, y + 4, x + 6, y + 4, x - 6, y + 4], 255, 4); });
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [120, 112]], spans: [] });
  ok(out.ok && out.matches.length === 3, "every instance matches whatever its white mask's sides", out.ok ? `matches ${out.matches.length}, questions ${out.questions.length}` : out.refusal);
}

console.log("a different size is a question, never a match");
{
  const sh = sheetOf();
  sh.put(duplex(100, 100)); sh.put(duplex(200, 100)); sh.put(scaled(duplex(300, 100), 300, 100, 0.7)); sh.put(scaled(duplex(400, 100), 400, 100, 0.7));
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [120, 112]], spans: [] });
  ok(out.ok && out.matches.length === 1 && out.matches[0].at[0] > 150 && out.matches[0].at[0] < 250, "only the same-size instance matches", out.ok ? `matches ${out.matches.map((m) => m.at[0])}` : out.refusal);
  ok(out.ok && !out.matches.some((m) => m.at[0] > 250), `0.7x instances are not committed (SIZE_TOL ${SIZE_TOL})`);
}

console.log("a filled variant of the same outline is a question");
{
  const sh = sheetOf();
  [[100, 100], [200, 100], [300, 100]].forEach(([x, y]) => sh.put(duplex(x, y)));
  // two instances with a dark filled half-disc (fill-only path, flag 4)
  for (const x of [400, 500]) { sh.put(duplex(x, 100)); const half = []; for (let i = 0; i < 8; i++) { const a = Math.PI / 2 + (Math.PI * i) / 8, b = Math.PI / 2 + (Math.PI * (i + 1)) / 8; half.push(x + 9 * Math.cos(a), 100 + 9 * Math.sin(a), x + 9 * Math.cos(b), 100 + 9 * Math.sin(b)); } half.push(x, 91, x, 109); sh.put(half, 0, 4); }
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [120, 112]], spans: [] });
  ok(out.ok && out.matches.length === 2 && out.matches.every((m) => m.at[0] < 350), "the plain instances match", out.ok ? `matches ${out.matches.map((m) => Math.round(m.at[0]))}` : out.refusal);
  ok(out.ok && out.questions.filter((q) => q.at[0] > 350 && /fill/.test(q.reason)).length === 2, "the filled ones are asked about, by fill");
}

console.log("lettering inside the symbol is part of its identity; numbering is not");
{
  const sh = sheetOf();
  const xs = [100, 200, 300, 400, 500];
  xs.forEach((x) => sh.put(box(x - 10, 90, x + 10, 110).concat([x - 10, 90, x + 10, 110])));
  const span = (x, str) => ({ str, x0: x - 6, y0: 95, x1: x + 6, y1: 105 });
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [112, 112]],
    spans: [span(100, "WAP"), span(200, "WAP"), span(300, "MM"), span(400, "WAP")] });
  ok(out.ok && out.matches.length === 2, "the two other WAP boxes match", out.ok ? `matches ${out.matches.map((m) => Math.round(m.at[0]))}` : out.refusal);
  ok(out.ok && out.filtered_lettering?.count === 1 && out.filtered_lettering?.labels?.MM === 1 && !out.questions.some((q) => q.at[0] > 280 && q.at[0] < 320),
    "the MM box is filtered out and disclosed (never queued to click through)", JSON.stringify({ fl: out.filtered_lettering, q: out.questions }));
  ok(out.ok && out.questions.some((q) => q.at[0] > 480 && q.at[0] < 520 && /without the seed's lettering "WAP"/.test(q.reason)),
    "the blank box without lettering stays a question");
  const tags = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [112, 112]],
    spans: [span(100, "101"), span(200, "102"), span(300, "103A"), span(400, "104"), span(500, "105")] });
  ok(tags.ok && tags.matches.length === 4, "numbered tags all match", tags.ok ? `matches ${tags.matches.length}` : tags.refusal);
}

console.log("a background pattern in another pen is counted, not listed");
{
  const sh = sheetOf();
  for (let i = 0; i < 4; i++) sh.put(duplex(100 + 60 * i, 100));
  for (let i = 0; i < 80; i++) sh.put(duplex(100 + 40 * (i % 20), 300 + 40 * Math.floor(i / 20)), 170);
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[88, 88], [120, 112]], spans: [] });
  ok(out.ok && out.matches.length === 3 && !out.questions.some((q) => q.hold === "pen") && out.off_pen_pattern === 80,
    "80 gray look-alikes: no pen questions, off_pen_pattern 80", out.ok ? `matches ${out.matches.length} q ${out.questions.length} pattern ${out.off_pen_pattern}` : out.refusal);
}

console.log("the agent's cross-sheet Precise counts what the Symbol tool counts");
{
  const a = sheetOf(), b = sheetOf();
  [[100, 100], [200, 100], [300, 100]].forEach(([x, y]) => a.put(duplex(x, y)));
  [[100, 200], [300, 200]].forEach(([x, y]) => b.put(duplex(x, y)));
  b.put(duplex(500, 200), 150);
  const rect = [[88, 88], [120, 112]];
  const seed = canvasSeed({ segs: a.segs, lum: a.lum, meta: a.meta, rect, spans: [] });
  const same = computeCanvasSweepAcross({ fp: seed.fp, rect, target: { segs: a.segs, lum: a.lum, meta: a.meta }, source: true });
  const single = computeCanvasSweep({ segs: a.segs, lum: a.lum, meta: a.meta, rect, spans: [] });
  ok(same.ok && single.ok && same.matches.length === single.matches.length, "on the seed's sheet: the same matches as the Symbol tool");
  const other = computeCanvasSweepAcross({ fp: seed.fp, rect, target: { segs: b.segs, lum: b.lum, meta: b.meta } });
  ok(other.ok && other.matches.length === 2 && other.questions.some((q) => q.hold === "pen"), "another sheet: both black instances, the gray one a pen question",
    other.ok ? `matches ${other.matches.length} q ${other.questions.length}` : other.refusal);
}

const rotAbout = (s, cx, cy, deg) => { const t = deg * Math.PI / 180, c = Math.cos(t), si = Math.sin(t); const o = []; for (let i = 0; i < s.length; i += 2) { const x = s[i] - cx, y = s[i + 1] - cy; o.push(cx + c * x - si * y, cy + si * x + c * y); } return o; };

console.log("a symbol at exactly 45 degrees is found (the rotation vote spans neighbouring buckets)");
{
  const sh = sheetOf();
  const rectSym = (cx, cy) => box(cx - 18, cy - 36, cx + 18, cy + 36);
  sh.put(rectSym(100, 100)); sh.put(rotAbout(rectSym(300, 100), 300, 100, 45)); sh.put(rotAbout(rectSym(500, 100), 500, 100, 135));
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[80, 62], [120, 138]], spans: [] });
  ok(out.ok && out.matches.length === 2, "both 45 and 135 degree instances match", out.ok ? `matches ${out.matches.map((m) => m.rotation)}` : out.refusal);
}

console.log("a line drawn through the seed is not part of it; one drawn through an instance is not extra ink");
{
  const sh = sheetOf();
  // a branch pipe runs through the seed and through the others, drawn as stubs joined end to end
  for (const x of [100, 200, 300, 400]) {
    sh.put(duplex(x, 100));
    sh.put([x - 40, 100, x - 9, 100, x + 17, 100, x + 50, 100]);
  }
  sh.put(duplex(500, 100));                   // and one with no pipe at all
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[86, 86], [122, 114]], spans: [] });
  ok(out.ok && out.matches.length === 4, "every instance, piped or not, matches", out.ok ? `matches ${out.matches.length}, q ${out.questions.length}` : out.refusal);
}

console.log("a near-miss lacking a whole part of the seed is not a question");
{
  const sh = sheetOf();
  const fixture = (cx, cy, lamp) => [...box(cx - 18, cy - 18, cx + 18, cy + 18), ...(lamp ? duplex(cx, cy, 5).slice(0, 64) : [])];
  sh.put(fixture(100, 100, true)); sh.put(fixture(200, 100, true));
  for (let i = 0; i < 6; i++) sh.put(fixture(300 + 36 * i, 100, false));   // empty grid tiles
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[80, 80], [120, 120]], spans: [] });
  ok(out.ok && out.matches.length === 1 && !out.questions.some((q) => q.at[0] > 280), "the empty tiles are neither matched nor asked",
    out.ok ? `matches ${out.matches.length}, q ${out.questions.map((q) => Math.round(q.at[0]))}` : out.refusal);
}

console.log("a neighbour's edge drawn along the seed in another pen is not the seed");
{
  const sh = sheetOf();
  const fixture = (cx, cy) => [...box(cx - 18, cy - 18, cx + 18, cy + 18), ...duplex(cx, cy, 5).slice(0, 64)];
  for (const x of [100, 200, 300]) sh.put(fixture(x, 100));
  sh.put([82.5, 118.3, 117.5, 118.3], 93);      // the blue top edge of the box below, along the seed's bottom side only
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[80, 80], [120, 120]], spans: [] });
  ok(out.ok && out.matches.length === 2, "the other instances match without that edge", out.ok ? `matches ${out.matches.length}` : out.refusal);
}

console.log("a text symbol (a $ switch whose S is a font character) is swept by its text");
{
  const sh = sheetOf();
  const S = (x, y, str, h = 10) => ({ str, x0: x - 3, y0: y - h / 2, x1: x + 3, y1: y + h / 2 });
  sh.put([0, 0, 1, 0]);
  const spans = [S(100, 100, "S"), S(200, 100, "S"), S(300, 100, "S3"), S(400, 100, "S"), { str: "3", x0: 404, y0: 102, x1: 408, y1: 109 }, S(500, 100, "S", 20)];
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[94, 92], [106, 108]], spans });
  ok(out.ok && out.matches.length === 1 && Math.round(out.matches[0].at[0]) === 200,
    "only the same key at the same height: not S3, not S with a subscript 3, not a taller S", out.ok ? `matches ${out.matches.map((m) => Math.round(m.at[0]))}` : out.refusal);
}

// a ring flattened into sub-pixel pieces, the way a thermostat's and a junction box's circles arrive from some exports
function microRing(cx, cy, r, n = 240) {
  const s = [];
  for (let i = 0; i < n; i++) {
    const a = (2 * Math.PI * i) / n, b = (2 * Math.PI * (i + 1)) / n;
    s.push(cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b));
  }
  return s;
}
// a letter T's outline in sub-pixel pieces (a glyph drawn as a path), and its text span
function microT(cx, cy) {
  const pts = [[-4, -6], [4, -6], [4, -4.5], [0.7, -4.5], [0.7, 6], [-0.7, 6], [-0.7, -4.5], [-4, -4.5], [-4, -6]], s = [];
  for (let i = 0; i + 1 < pts.length; i++) {
    const [ax, ay] = pts[i], [bx, by] = pts[i + 1], n = Math.ceil(Math.hypot(bx - ax, by - ay) / 0.3);
    for (let k = 0; k < n; k++) s.push(cx + ax + (bx - ax) * k / n, cy + ay + (by - ay) * k / n, cx + ax + (bx - ax) * (k + 1) / n, cy + ay + (by - ay) * (k + 1) / n);
  }
  return s;
}

console.log("a ring drawn in sub-pixel pieces is one ring, and the letter inside it is text, not linework");
{
  const sh = sheetOf();
  const spans = [];
  for (const x of [100, 200, 300, 400]) {
    sh.put(microRing(x, 100, 13)); sh.put(microT(x, 100), 0, 4);
    spans.push({ str: "T", x0: x - 5, y0: 93, x1: x + 5, y1: 107 });
  }
  const seed = canvasSeed({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[85, 85], [115, 115]], spans });
  ok(seed.ok && seed.seed.length_px > 70 && seed.seed.length_px < 90, "the seed keeps its whole ring (~82 px) and no glyph",
    seed.ok ? `length ${seed.seed.length_px}` : seed.refusal);
  const out = computeCanvasSweep({ segs: sh.segs, lum: sh.lum, meta: sh.meta, rect: [[85, 85], [115, 115]], spans });
  ok(out.ok && out.matches.length === 3, "the three other lettered rings match", out.ok ? `matches ${out.matches.length}, q ${out.questions.length}` : out.refusal);
}

console.log("over the candidate ceiling, the placements kept are those with ink, not the first in reading order");
{
  const sh = sheetOf();
  // a field of short strokes the seed's one stroke length matches everywhere, above the real instances
  for (let y = 0; y < 60; y += 6) for (let x = 0; x < 600; x += 6) sh.put([x, y, x + 2.9, y + 0.5]);
  const ring = (cx, cy) => { const s = []; for (let i = 0; i < 16; i++) { const a = 2 * Math.PI * i / 16, b = 2 * Math.PI * (i + 1) / 16; s.push(cx + 7.4 * Math.cos(a), cy + 7.4 * Math.sin(a), cx + 7.4 * Math.cos(b), cy + 7.4 * Math.sin(b)); } return s; };
  for (const x of [100, 200, 300, 400]) sh.put(ring(x, 300));
  const res = sweepSymbols(sh.segs, [[90, 290], [110, 310]], { maxCandidates: 400 });
  ok(res.matches.length === 3 && res.candidates.dropped > 0, "every ring below the field is still found",
    `matches ${res.matches.length}, dropped ${res.candidates.dropped}`);
}

console.log("the Symbol tool's count on all sheets uses the same seed and rules as the agent's sweep");
{
  const seedSheet = sheetOf(), other = sheetOf();
  for (const x of [100, 200]) seedSheet.put(microRing(x, 100, 13));
  for (const x of [100, 200, 300]) other.put(microRing(x, 100, 13));
  other.put(microRing(400, 100, 13), 150);                    // the same ring in a gray pen: another scope
  const rect = [[85, 85], [115, 115]];
  const seeded = canvasSeed({ segs: seedSheet.segs, lum: seedSheet.lum, meta: seedSheet.meta, rect, spans: [] });
  const out = computeSweep({ kind: "across", canvas: true, fp: seeded.fp, rect, seedFill: seeded.seedFill, seedWord: seeded.seedWord,
    key: "B", sourceKey: "A", segs: other.segs, meta: other.meta, lum: other.lum, spans: [] });
  const row = out.ok && out.r.sheets[0];
  ok(row && row.key === "B" && row.matches.length === 3 && row.withheld.some((q) => Math.round(q.at[0]) === 400),
    "three rings match on the other sheet and the gray one is asked", row ? `matches ${row.matches.length}, held ${row.withheld.map((q) => Math.round(q.at[0]))}` : JSON.stringify(out).slice(0, 200));
}

console.log("a richer variant whose extra strokes cross out of the seed's box is asked about, never counted (electrical trade check 2026-11-21)");
{
  // E-104, in image px (2 px per pt): a duplex is a circle (r 8.4) and two bars reaching 12.8 px out on one side; a quad
  // is the same plus two crossing bars that reach 11.4 px each way, past the duplex's 8.6 px box: on the real sheet all 13
  // quads read as SURE duplexes
  const circle = (cx, cy, r = 8.4) => {
    const s = [];
    for (let i = 0; i < 12; i++) {
      const a = (2 * Math.PI * i) / 12, b = (2 * Math.PI * (i + 1)) / 12;
      s.push(cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b));
    }
    return s;
  };
  const dup = (cx, cy) => [...circle(cx, cy), cx - 8, cy - 2.6, cx + 12.8, cy - 2.6, cx - 8, cy + 2.6, cx + 12.8, cy + 2.6];
  const quad = (cx, cy) => [...dup(cx, cy), cx - 2.6, cy - 11.2, cx - 2.6, cy + 11.4, cx + 2.6, cy - 11.2, cx + 2.6, cy + 11.4];
  const dups = [[100, 100], [220, 100], [340, 100], [460, 100], [580, 100], [700, 100]];
  const quads = [[100, 260], [220, 260], [340, 260], [460, 260], [580, 260]];
  const segs = [...dups.flatMap(([x, y]) => dup(x, y)), ...quads.flatMap(([x, y]) => quad(x, y))];
  const out = computeCanvasSweep({ segs, rect: [[88, 88], [116, 112]], spans: [] });
  ok(out.ok, "the duplex seed is accepted", out.refusal || "");
  if (out.ok) {
    const isQuad = (p) => p.at[1] > 180;
    const sureQuads = out.matches.filter(isQuad).length, sureDups = out.matches.filter((p) => !isQuad(p)).length;
    ok(sureQuads === 0, "no quad is a sure duplex", `sure quads ${sureQuads}`);
    ok(sureDups >= dups.length - 1, "every other duplex is still sure", `sure duplexes ${sureDups}`);
    ok(out.questions.filter(isQuad).length === quads.length, "each quad is asked about", `asked ${out.questions.filter(isQuad).length}`);
  }
}

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all precise rule tests passed");
