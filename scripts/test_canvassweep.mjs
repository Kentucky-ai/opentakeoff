// Node tests for the canvas sweep that runs in the worker (lib/canvasSweep.ts,
// lib/symbolsweep.worker.ts) and the stroke-luminance channel it reads
// (extractVectorGeometry's `lum`). Driven on a real PDF through pdf.js and the
// SAME extractVectorGeometry the canvas uses, so the geometry, the text spans
// and the luminance are what a sheet actually hands the worker.
// Run: node scripts/test_canvassweep.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import * as pdfjs from "../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs";
import { extractVectorGeometry, strokeLuminance } from "../frontend/src/lib/oneclick.js";
import { computeCanvasSweep, fillIndex, fillNear, FILL_SHARE, MAX_REVIEW_QUESTIONS } from "../frontend/src/lib/canvasSweep.ts";
import { sweepSymbols, matchSymbol, fingerprintSymbol } from "../frontend/src/lib/symbolsweep.js";
import { fromWorker } from "../frontend/src/lib/sweepReview.js";

import { sweepSheets, matchOptionsFromWire } from "../mcp/symbols.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// the canvas's own text-span construction (TakeoffCanvas ensureTextSpans)
async function sheet(path, scale = 2) {
  const doc = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(new URL(path, import.meta.url))), verbosity: 0 }).promise;
  const pg = await doc.getPage(1);
  const vp = pg.getViewport({ scale });
  const g = extractVectorGeometry(await pg.getOperatorList(), vp.transform, pdfjs.OPS);
  const spans = [];
  for (const it of (await pg.getTextContent()).items) {
    if (!it.str || !it.str.trim()) continue;
    const t = pdfjs.Util.transform(vp.transform, it.transform);
    const w = (it.width || 0) * Math.hypot(t[0], t[1]);
    const h = (it.height || 0) * Math.hypot(t[2], t[3]) || Math.hypot(t[2], t[3]);
    spans.push({ str: it.str, x0: t[4], y0: t[5] - h, x1: t[4] + w, y1: t[5] });
  }
  return { ...g, spans };
}

console.log("stroke luminance: the pdf.js colour shapes, Rec. 709");
{
  ok(strokeLuminance([0, 0, 0]) === 0, "black is 0");
  ok(strokeLuminance([255, 255, 255]) === 255, "white is 255");
  ok(strokeLuminance([[128, 128, 128]]) === 128, "one-array shape");
  ok(strokeLuminance([Uint8ClampedArray.from([0, 255, 0])]) === 182, "typed-array shape, green weighs 0.7152");
  ok(strokeLuminance([1, 1, 1]) === 255, "an unscaled 0–1 triple is read on the 0–1 scale");
  ok(strokeLuminance(["#000"]) === null && strokeLuminance([]) === null, "anything else leaves the state alone");
}

console.log("extractVectorGeometry carries lum 1:1 with segments, through save/restore and colour changes");
{
  const OPS = { save: 1, restore: 2, transform: 3, setLineWidth: 4, setGState: 5, constructPath: 6, moveTo: 7, lineTo: 8,
    closePath: 9, rectangle: 10, stroke: 11, setStrokeRGBColor: 12, paintFormXObjectBegin: 13, paintFormXObjectEnd: 14,
    curveTo: 15, curveTo2: 16, curveTo3: 17, endPath: 18, fill: 19, eoFill: 20, clip: 21, eoClip: 22 };
  const line = (x0, y0, x1, y1) => [OPS.constructPath, [[OPS.moveTo, OPS.lineTo], [x0, y0, x1, y1]]];
  const ops = [
    line(0, 0, 10, 0), [OPS.stroke, null],                            // default stroke colour: black
    [OPS.save, null], [OPS.setStrokeRGBColor, [200, 200, 200]],
    line(0, 10, 10, 10), [OPS.stroke, null],                          // grey
    [OPS.restore, null],
    line(0, 20, 10, 20), [OPS.stroke, null],                          // back to black
  ];
  const g = extractVectorGeometry({ fnArray: ops.map((o) => o[0]), argsArray: ops.map((o) => o[1]) }, [1, 0, 0, 1, 0, 0], OPS);
  ok(g.lum instanceof Uint8Array && g.lum.length === g.segs.length / 4, "one luminance per segment");
  ok(eq([...g.lum], [0, 200, 0]), "black · grey · black (restore pops the colour)", JSON.stringify([...g.lum]));
}

const plan = await sheet("./fixtures/symbol-plan.pdf");
const SEED = [[196, 980], [272, 1028]];

console.log("worker computation on a real sheet");
{
  const out = computeCanvasSweep({ segs: plan.segs, rect: SEED, lum: plan.lum, spans: plan.spans });
  ok(out.ok, "the seed sweeps", out.refusal || "");
  ok(out.matches.length === 5, `the fixture's five copies, rotated and mirrored alike (got ${out.matches.length})`);
  ok(out.matches.some((m) => m.mirrored) && out.matches.some((m) => m.rotation === 270), "mirror and rotation both found");
  ok(out.questions.length === 1 && out.questions[0].score < 0.92 && /diagonal/.test(out.questions[0].reason),
    "the broken copy is ONE question that names what is missing", JSON.stringify(out.questions.map((q) => q.reason)));
  ok(out.complete === true && out.dropped === 0 && out.considered > 0, "every proposal scored: a total, not a floor");
  ok(out.seed.segments === 6 && out.seed.length_px > 60, "seed facts the thin-seed note reads");
  ok(eq(structuredClone(out), out), "the answer crosses the worker boundary unchanged");
  // the canvas path and the plain sweep agree on WHERE the copies are
  const plain = sweepSymbols(plan.segs, SEED);
  const at = (rows) => rows.map((m) => `${Math.round(m.at[0])},${Math.round(m.at[1])}`).sort();
  ok(eq(at(out.matches), at(plain.matches)), "same places as sweepSymbols (the MCP's engine)");
  const fp = fingerprintSymbol(plan.segs, SEED);
  ok(eq(at(matchSymbol(fp, plan.segs, { excludeCenter: fp.center }).matches), at(plain.matches)), "…and as fingerprint + matchSymbol");
}

console.log("refusals come back as answers, never throws");
{
  const empty = computeCanvasSweep({ segs: plan.segs, rect: [[5, 5], [6, 6]], spans: plan.spans });
  ok(empty.ok === false && empty.refusal.length > 0, "an empty marquee is refused, with a reason");
  ok(eq(structuredClone(empty), empty), "a refusal clones too");
}

console.log("fromWorker: this app's review shape");
{
  const out = computeCanvasSweep({ segs: plan.segs, rect: SEED, lum: plan.lum, spans: plan.spans });
  const r = fromWorker(out);
  ok(r.matches.length === 5 && r.withheld.length === 1, "matches stay matches, questions become withheld");
  ok(r.labels.length === 1 + r.matches.length + r.withheld.length, "labels aligned [seed, ...matches, ...withheld]");
  ok(r.candidates.dropped === 0 && r.seed.length_px === out.seed.length_px, "candidates and seed length carried");
  ok(!("state" in r.withheld[0]), "no worker-side review state leaks into the canvas's own");
}

console.log("this app's default: a richer variant is a question, not a count");
{
  // seed: a square; elsewhere the same square, and a square with an X through it
  const sq = (x, y) => [x, y, x + 20, y, x + 20, y, x + 20, y + 20, x + 20, y + 20, x, y + 20, x, y + 20, x, y,
    x, y, x + 10, y + 10];                                   // + one tick so the seed is distinctive
  const segs = [...sq(0, 0), ...sq(100, 0), ...sq(200, 0), 200, 0, 220, 20, 220, 0, 200, 20];
  const rect = [[-2, -2], [22, 22]];
  const guarded = computeCanvasSweep({ segs, rect, spans: [] });
  const open = computeCanvasSweep({ segs, rect, spans: [], variantGuard: false });
  ok(guarded.ok && open.ok, "both sweep", guarded.refusal || open.refusal || "");
  ok(guarded.matches.length === 1 && guarded.questions.some((q) => /extra linework/.test(q.reason)),
    "guard on (default): the X'd square is held with the variant reason", JSON.stringify(guarded.questions));
  ok(open.matches.length === 2, "guard off: OpenTakeoff's contained-seed behaviour counts it", String(open.matches.length));
}

console.log("a filled-not-stroked path carries its FILL luminance, not the stroke's (browser = server reading)");
{
  const OPS = { save: 1, restore: 2, transform: 3, setLineWidth: 4, setGState: 5, constructPath: 6, moveTo: 7, lineTo: 8,
    closePath: 9, rectangle: 10, stroke: 11, setStrokeRGBColor: 12, paintFormXObjectBegin: 13, paintFormXObjectEnd: 14,
    curveTo: 15, curveTo2: 16, curveTo3: 17, endPath: 18, fill: 19, eoFill: 20, clip: 21, eoClip: 22, setFillRGBColor: 23 };
  const rect = (x, y) => [OPS.constructPath, [[OPS.rectangle], [x, y, 10, 4]]];
  const ops = [
    // black stroke state (the default) with a WHITE fill: a knockout under a symbol or a text mask
    [OPS.setFillRGBColor, [255, 255, 255]], rect(0, 0), [OPS.fill, null],
    // the same stroke state with a black fill: a GFCI's shaded half
    [OPS.setFillRGBColor, [0, 0, 0]], rect(0, 10), [OPS.fill, null],
    // a fill colour set inside save/restore does not outlive it
    [OPS.save, null], [OPS.setFillRGBColor, [255, 255, 255]], rect(0, 20), [OPS.fill, null], [OPS.restore, null],
    rect(0, 30), [OPS.fill, null],
    // a stroked path still reads the STROKE colour
    [OPS.setStrokeRGBColor, [90, 90, 90]], [OPS.setFillRGBColor, [255, 255, 255]], rect(0, 40), [OPS.stroke, null],
  ];
  const g = extractVectorGeometry({ fnArray: ops.map((o) => o[0]), argsArray: ops.map((o) => o[1]) }, [1, 0, 0, 1, 0, 0], OPS);
  const perPath = [0, 4, 8, 12, 16].map((i) => g.lum[i]);
  ok(eq(perPath, [255, 0, 255, 0, 90]), "white fill · black fill · white fill in save · black after restore · stroked grey",
    JSON.stringify(perPath));
  ok(eq([0, 4, 8, 12].map((i) => g.meta[i] & 4), [4, 4, 4, 4]) && (g.meta[16] & 4) === 0, "fill-only paths still carry SEG_FILLONLY; the stroked one does not");
}

console.log("one fill is ONE perimeter, and a shaded half is enough to call a symbol filled");
{
  // the fill's outline painted twice (a fill and its stroked copy, or one path emitted twice) counts once
  const bar = [100, 100, 116, 100, 116, 100, 116, 105.4, 116, 105.4, 100, 105.4, 100, 105.4, 100, 100];   // 16 × 5.4 px
  const once = fillIndex(bar, new Array(4).fill(4), new Array(4).fill(0));
  const twice = fillIndex([...bar, ...bar], new Array(8).fill(4), new Array(8).fill(0));
  const at = [108, 102.7];
  ok(Math.abs(fillNear(once, at, 14) - 42.8) < 0.01, "the bar's perimeter", String(fillNear(once, at, 14)));
  ok(fillNear(twice, at, 14) === fillNear(once, at, 14), "painted twice, counted once");
  const white = fillIndex(bar, new Array(4).fill(4), new Array(4).fill(255));
  ok(fillNear(white, at, 14) === 0, "a white fill prints like no fill");
  // the measured GFCI on a real E-sheet: 43.1 px of shaded half in a 224.8 px symbol. The share has to sit below that
  ok(43.1 >= FILL_SHARE * 224.8, "a GFCI's half-disc is 'filled' at the symbol's real proportions", String(FILL_SHARE));
}

console.log("seed cropping: a lighter line drawn across the symbol is left out of the fingerprint, and the canvas is told");
{
  // seed: a square with one tick, and a gray stroked line (another pen) across it; two more copies without the line
  const sq = (x, y) => [x, y, x + 20, y, x + 20, y, x + 20, y + 20, x + 20, y + 20, x, y + 20, x, y + 20, x, y, x, y, x + 10, y + 10];
  const gray = [3, 10, 17, 10];
  const segs = [...sq(0, 0), ...gray, ...sq(100, 0), ...sq(200, 0)];
  const n = segs.length / 4;
  const lum = new Uint8Array(n); lum[5] = 150;                 // the gray line is segment 5; the rest are black
  const meta = new Uint8Array(n).fill(16);                    // all stroked, 1 px pen
  const rect = [[-2, -2], [22, 22]];
  const out = computeCanvasSweep({ segs, meta, lum, rect, spans: [] });
  ok(out.ok, "sweeps", out.refusal || "");
  ok(out.matches.length === 2 && out.questions.length === 0, "both clean copies are sure matches (the gray line was not part of the symbol)",
    `${out.matches.length} matches, ${out.questions.length} questions`);
  ok(out.seed.cropped && out.seed.cropped.segments === 1 && out.seed.cropped.share >= 0.1, "the seed says it was cropped", JSON.stringify(out.seed));
  const clean = computeCanvasSweep({ segs: [...sq(0, 0), ...sq(100, 0)], meta: new Uint8Array(10).fill(16), lum: new Uint8Array(10), rect, spans: [] });
  ok(clean.ok && !clean.seed.cropped, "a clean seed is not reported as cropped");
}

console.log("keyed notes: a circle holding a 2 is not a circle holding a 1 (conflicting interior numbers are filtered, never queued to click through)");
{
  const ring = (cx, cy, r = 10, k = 16) => Array.from({ length: k }, (_, i) => {
    const a = (2 * Math.PI * i) / k, b = (2 * Math.PI * (i + 1)) / k;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b)];
  }).flat();
  const tag = (cx, cy, str) => ({ str, x0: cx - 3, y0: cy - 4, x1: cx + 3, y1: cy + 4 });
  const at = [[50, 50, "2"], [150, 50, "2"], [250, 50, "1"], [350, 50, "2"], [450, 50, "1"], [550, 50, "3"], [650, 50, "4"], [750, 50, "5"]];
  // a keyed-note circle also carries a tail, so the seed is distinctive
  const segs = at.flatMap(([x, y]) => [...ring(x, y), x + 10, y, x + 24, y]);
  const spans = at.map(([x, y, s]) => tag(x, y, s));
  const rect = [[36, 36], [78, 64]];
  const out = computeCanvasSweep({ segs, rect, spans });
  ok(out.ok, "sweeps", out.refusal || "");
  const near = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]) < 12;
  ok(out.matches.length === 2 && out.matches.every((m) => at.some(([x, y, s]) => s === "2" && near(m.at, [x, y]))), "only the other 2s are sure matches",
    JSON.stringify(out.matches.map((m) => m.at)));
  ok(out.questions.length === 0, "the 1/3/4/5 bubbles are NOT dumped into questions to click through",
    JSON.stringify(out.questions.map((q) => q.reason)));
  ok(out.filtered_lettering && out.filtered_lettering.count === 5 && out.filtered_lettering.seed === "2" && out.filtered_lettering.labels["1"] === 2 && out.filtered_lettering.labels["5"] === 1,
    "filtered_lettering discloses the 5 skipped bubbles with other numbers", JSON.stringify(out.filtered_lettering));
  const bare = computeCanvasSweep({ segs, rect, spans: [] });
  ok(bare.ok && bare.matches.length === 7, "no text layer: behaviour is unchanged (all seven other circles)", String(bare.matches?.length));
}

console.log("stacked detail bubbles (e.g. 1 / A-502): rejects 2/A-502, 3/A-502 and 1/A-501 cleanly");
{
  const ring = (cx, cy, r = 18, k = 20) => Array.from({ length: k }, (_, i) => {
    const a = (2 * Math.PI * i) / k, b = (2 * Math.PI * (i + 1)) / k;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b)];
  }).flat();
  const bubble = (cx, cy) => [...ring(cx, cy), cx - 18, cy, cx + 18, cy];
  const entries = [
    [100, 100, "1", "A-502"], [220, 100, "1", "A-502"],
    [340, 100, "2", "A-502"], [460, 100, "3", "A-502"], [580, 100, "1", "A-501"],
  ];
  const segs = entries.flatMap(([x, y]) => bubble(x, y));
  // deliberately emit bottom line before top line on one bubble to verify visual line sorting
  const spans = entries.flatMap(([x, y, top, bot], idx) => {
    const tSpan = { str: top, x0: x - 4, y0: y - 12, x1: x + 4, y1: y - 3 };
    const bSpan = { str: bot, x0: x - 12, y0: y + 3, x1: x + 12, y1: y + 12 };
    return idx === 1 ? [bSpan, tSpan] : [tSpan, bSpan];
  });
  const out = computeCanvasSweep({ segs, rect: [[78, 78], [122, 122]], spans });
  ok(out.ok && out.seed.word === "1/A502", "reads stacked bubble identity 1/A502", JSON.stringify(out.seed));
  ok(out.ok && out.matches.length === 1 && Math.abs(out.matches[0].at[0] - 220) < 4, "matches only the other 1/A-502", JSON.stringify(out.matches));
  ok(out.ok && out.questions.length === 0 && out.filtered_lettering?.count === 3, "filters 2/A-502, 3/A-502, 1/A-501 with 0 questions",
    JSON.stringify({ q: out.questions?.length, fl: out.filtered_lettering }));
}

console.log("stroked vector (SHX) digits inside bubbles: (1) matches only (1) with zero PDF text layer");
{
  const ring = (cx, cy, r = 12, k = 20) => Array.from({ length: k }, (_, i) => {
    const a = (2 * Math.PI * i) / k, b = (2 * Math.PI * (i + 1)) / k;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b)];
  }).flat();
  const digits = {
    "1": (cx, cy) => [cx, cy - 6, cx, cy + 6, cx - 2, cy - 4, cx, cy - 6, cx - 2.5, cy + 6, cx + 2.5, cy + 6],
    "2": (cx, cy) => [cx - 3.5, cy - 4, cx, cy - 6, cx, cy - 6, cx + 3.5, cy - 4, cx + 3.5, cy - 4, cx - 3.5, cy + 6, cx - 3.5, cy + 6, cx + 3.5, cy + 6],
    "3": (cx, cy) => [cx - 3.5, cy - 6, cx + 3.5, cy - 6, cx + 3.5, cy - 6, cx + 3.5, cy, cx + 3.5, cy, cx - 2, cy, cx + 3.5, cy, cx + 3.5, cy + 6, cx + 3.5, cy + 6, cx - 3.5, cy + 6],
    "4": (cx, cy) => [cx, cy - 6, cx, cy + 6, cx, cy - 6, cx - 4, cy + 1, cx - 4, cy + 1, cx + 4, cy + 1],
    "5": (cx, cy) => [cx + 3.5, cy - 6, cx - 3.5, cy - 6, cx - 3.5, cy - 6, cx - 3.5, cy, cx - 3.5, cy, cx + 3.5, cy, cx + 3.5, cy, cx + 3.5, cy + 6, cx + 3.5, cy + 6, cx - 3.5, cy + 6],
  };
  const places = [
    [100, 100, "1"], [200, 100, "1"], [300, 100, "1"],
    [400, 100, "2"], [500, 100, "3"], [600, 100, "4"], [700, 100, "5"],
  ];
  const segs = places.flatMap(([x, y, d]) => [...ring(x, y), ...digits[d](x, y)]);
  const out = computeCanvasSweep({ segs, rect: [[84, 84], [116, 116]], spans: [] });
  ok(out.ok && out.matches.length === 2 && out.matches.every((m) => m.at[0] < 350), "only the two other stroked (1)s match",
    JSON.stringify(out.matches?.map((m) => Math.round(m.at[0]))));
  ok(out.ok && out.questions.length === 0 && out.filtered_interior === 4, "stroked (2)/(3)/(4)/(5) are rejected cleanly with 0 questions",
    JSON.stringify({ q: out.questions?.length, fi: out.filtered_interior }));
}

console.log("noisy sheets cap review questions at MAX_REVIEW_QUESTIONS and disclose suppressed low-confidence hits");
{
  // seed: a square with a tick; 55 partial variants (missing the tick -> ~84% near-misses)
  const full = (x, y) => [x, y, x + 20, y, x + 20, y, x + 20, y + 20, x + 20, y + 20, x, y + 20, x, y + 20, x, y, x, y, x + 10, y + 10];
  const partial = (x, y) => [x, y, x + 20, y, x + 20, y, x + 20, y + 20, x + 20, y + 20, x, y + 20, x, y + 20, x, y];
  const segs = [...full(0, 0), ...full(60, 0)];
  for (let i = 0; i < 55; i++) segs.push(...partial((i % 11) * 50, 80 + Math.floor(i / 11) * 50));
  const out = computeCanvasSweep({ segs, rect: [[-2, -2], [22, 22]], spans: [] });
  ok(out.ok && out.matches.length === 1, "the one real match stays sure");
  ok(out.ok && out.questions.length === MAX_REVIEW_QUESTIONS && out.suppressed_low_confidence === 15,
    `caps at ${MAX_REVIEW_QUESTIONS} questions and discloses 15 suppressed`,
    JSON.stringify({ q: out.questions?.length, sup: out.suppressed_low_confidence }));
}

console.log("agent source-sheet Precise shares the canvas review pipeline");
{
  const plain = sweepSymbols(plan.segs, SEED);
  const fp = fingerprintSymbol(plan.segs, SEED);
  const tag = (at, str) => ({str,x0:at[0]-30,y0:at[1]+26,x1:at[0]+30,y1:at[1]+50});
  const spans = [tag(fp.center,"FC-1"),tag(plain.matches[0].at,"RG-1")];
  const source = {...plan,spans,page_pt:[1000,1000]};
  const manual = computeCanvasSweep({segs:source.segs,meta:source.meta,rect:SEED,spans});
  const agent = sweepSheets(new Map([["p",source]]),"p",{rect:[SEED[0][0]/2000,SEED[0][1]/2000,SEED[1][0]/2000,SEED[1][1]/2000]},["p"],
    {match:matchOptionsFromWire({engine:"v2",affine:true}),legendMode:"off"});
  const points = rows => rows.map(m=>m.at.map(n=>+(n/2000).toFixed(6)).join(",")).sort();
  ok(manual.ok,"manual seed with nearby tags is valid",manual.refusal||"");
  const at = (rows) => rows.map((m) => `${Math.round(m.at[0])},${Math.round(m.at[1])}`).sort();
  ok(eq(at(manual.matches),at(plain.matches)),"a conflicting nearby tag never changes the geometric result");
  ok(manual.seed.label===null && manual.matches.every(m=>m.label===null) && manual.questions.every(q=>q.label===null),
    "geometry only: no drawn tag is attached to the seed, a match or a question");
  ok(agent.sheets[0].matches.every(m=>!("symbol_label" in m)),"the agent transport carries no tag guess either");
  ok(eq(agent.sheets[0].matches.map(m=>m.at_norm.join(",")).sort(),points(manual.matches)),
    "agent matches equal manual review matches");
  ok(agent.totals.withheld===manual.questions.length,"agent preserves the manual review questions");
  const labeled = computeCanvasSweep({segs:source.segs,meta:source.meta,rect:SEED,spans,labels:true});
  ok(labeled.ok && labeled.matches.length < plain.matches.length,"labels:true (research opt-in) still runs the label layer");
}

console.log("size variants (server/browser parity with backend/tests/test_seed_sweep_curbs.py): a marquee on one curb finds the other two, one drawn 1.15x");
{
  // THE SAME GEOMETRY as the server test's curbs (canvas px = 2 x page pt): centres (600,800) (1400,800) (2200,800), the third at 1.15x
  const circle = (cx, cy, r, n = 28) => { const o = []; for (let i = 0; i < n; i++) { const a = 2 * Math.PI * i / n, b = 2 * Math.PI * (i + 1) / n; o.push(cx + r * Math.cos(a), cy + r * Math.sin(a), cx + r * Math.cos(b), cy + r * Math.sin(b)); } return o; };
  const bx = (x0, y0, x1, y1) => [x0, y0, x1, y0, x1, y0, x1, y1, x1, y1, x0, y1, x0, y1, x0, y0];
  const curb = (cx, cy, k) => { const s = 60 * k * 2 / 2 * 2 / 2; const S = 120 * k;
    const green = [...bx(cx - S / 2, cy - S / 2, cx + S / 2, cy + S / 2), ...bx(cx - S / 3, cy - S * 0.55, cx + S / 3, cy - S / 2), ...circle(cx, cy, 0.30 * S), ...circle(cx, cy, 0.37 * S), ...circle(cx, cy, 0.20 * S)];
    const black = bx(cx - 1.17 * S / 2, cy - 1.17 * S / 2, cx + 1.17 * S / 2, cy + 1.17 * S / 2);
    return { green, black }; };
  // one pen: the browser's cropping rule reads the darkest pen as the symbol (the server test has the two-pen curb)
  const segs = [], lum = [], meta = [];
  for (const [cx, k] of [[600, 1], [1400, 1], [2200, 1.15]]) { const c = curb(cx, 800, k);
    for (const [arr, l] of [[c.green, 0], [c.black, 0]]) { segs.push(...arr); for (let i = 0; i < arr.length / 4; i++) { lum.push(l); meta.push(16); } } }
  const rect = [[600 - 90, 800 - 110], [600 + 90, 800 + 90]];
  const at = (m) => Math.round(m.at[0]);
  const auto = computeCanvasSweep({ segs, meta: new Uint8Array(meta), lum: new Uint8Array(lum), rect, spans: [] });
  ok(auto.ok, "sweeps", auto.refusal || "");
  ok(eq(auto.matches.map(at).sort((a, b) => a - b), [1400, 2200]), "auto sizes: both other curbs, the 1.15x one included (server: matches at 1400 and 2200)", JSON.stringify(auto.matches.map(at)));
  ok(auto.matches.find((m) => at(m) === 2200)?.scale === 1.15 || Math.abs(auto.matches.find((m) => at(m) === 2200)?.scale - 1.15) <= 0.05, "the big one carries its ratio");
  const off = computeCanvasSweep({ segs, meta: new Uint8Array(meta), lum: new Uint8Array(lum), rect, spans: [], sizes: "off" });
  ok(off.ok && eq(off.matches.map(at), [1400]), "sizes off: the 1:1 sweep alone finds only the same-size curb", JSON.stringify(off.matches?.map(at)));
  // a plain ring is never swept at other sizes
  const ring = [...circle(600, 400, 80), ...circle(1400, 400, 92)];
  const rg = computeCanvasSweep({ segs: ring, rect: [[600 - 90, 400 - 90], [600 + 90, 400 + 90]], spans: [] });
  ok(!rg.ok || !rg.matches.some((m) => at(m) === 1400), "a plain ring is not swept at another size (server: plain_circle)");
}

console.log(failed ? `\n${failed} FAILED` : "\nall canvassweep tests passed");
process.exit(failed ? 1 : 0);
