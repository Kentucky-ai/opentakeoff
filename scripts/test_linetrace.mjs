// Node tests for lib/linetrace/lineTrace.js — the Trace tool's front end over
// the walker: which ink is a drawn line, the click-to-run trace, the receipt
// and its confidence, and the refusals.
// Run: node scripts/test_linetrace.mjs   — exits non-zero on any failure.
import { buildLineIndex, lineCandidates, traceLine, traceSummary, stopWords, committedTraceOrigin, REFUSAL_NO_LINE, REFUSAL_NO_LINEWORK } from "../frontend/src/lib/linetrace/lineTrace.js";
import { SEG_CLIP, SEG_FILLONLY } from "../frontend/src/lib/oneclick.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

/** A sheet from polylines: [{ pts, pen?, flags? }] → { segs, meta }. pen is
 * the device pen nibble extractVectorGeometry packs into meta's high bits. */
function sheet(lines) {
  const segs = [], meta = [];
  for (const { pts, pen = 2, flags = 0 } of lines) {
    for (let k = 0; k + 1 < pts.length; k++) {
      segs.push(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1]);
      meta.push((pen << 4) | flags);
    }
  }
  return { segs, meta: Uint8Array.from(meta) };
}

console.log("which ink is a drawn line");
{
  const hatch = [];
  for (let k = 0; k < 12; k++) hatch.push({ pts: [[500 + k * 6, 500], [560 + k * 6, 560]], pen: 1 });
  const { segs, meta } = sheet([
    { pts: [[0, 0], [100, 0]] },
    { pts: [[0, 10], [100, 10]], flags: SEG_CLIP },
    { pts: [[0, 20], [100, 20]], flags: SEG_FILLONLY },
    ...hatch,
  ]);
  const c = lineCandidates(segs, meta);
  ok(c[0] === 1, "a stroked line is a candidate");
  ok(c[1] === 0 && c[2] === 0, "clip paths and fill-only poché are not");
  // the One-Click hatch rule: interior rows are hatch; the two extremal rows
  // stay (a tile or hatch edge coincides with a wall)
  ok([...c.slice(4, 3 + hatch.length - 1)].every((v) => v === 0), "interior hatch rows are not", JSON.stringify([...c.slice(3)]));
  const roles = Uint8Array.from([3, 0, 0, ...hatch.map(() => 0)]);
  ok(lineCandidates(segs, meta, roles)[0] === 0, "an annotation-layer line is not, when the PDF says so");
}

console.log("a run through corners, straight through a crossing, along the main at a tee");
{
  // an L-shaped wall-base line (100 + 80 px), a crossing line through its
  // first leg, and a short branch teeing off the second leg; a heavier pen
  // continues past the far end
  const { segs, meta } = sheet([
    { pts: [[0, 0], [50, 0]] }, { pts: [[50, 0], [100, 0]] }, { pts: [[100, 0], [100, 40]] }, { pts: [[100, 40], [100, 80]] },
    { pts: [[50, -30], [50, 0]] }, { pts: [[50, 0], [50, 30]] },   // a line crossing at the first leg's joint, same pen
    { pts: [[100, 40], [140, 40]] },                      // tee branch, same pen
    { pts: [[100, 80], [100, 200]], pen: 9 },              // a heavier pen past the end
  ]);
  const idx = buildLineIndex(segs, meta);
  const r = traceLine(idx, [10, 1], { ppf: 4, zoom: 1, scaleConfirmed: true });
  ok(!r.refusal, "the click lands on the line", r.refusal || "");
  ok(Math.abs(r.length_px - 180) < 1e-6, `walks the whole L: 180 px (got ${r.length_px})`);
  ok(r.vertices.some((v) => v.kind === "elbow" && Math.round(v.turnDeg) === 90), "the corner is an elbow, 90°");
  ok(r.vertices.some((v) => v.kind === "crossing"), "the crossing is walked straight through");
  ok(r.vertices.some((v) => v.kind === "tee"), "the tee is recorded and the main followed");
  ok([r.stops.forward.reason, r.stops.backward.reason].includes("family_change"), "it stops where the pen changes", JSON.stringify(r.stops));
  ok(r.origin.method === "traced" && r.origin.reviewed === false, "a trace is pencil until the estimator accepts it");
  ok(r.origin.confidence === 1 && r.origin.confidence_factors.length === 0, "a clean run with a set scale carries full confidence");
  ok(r.origin.trace.segs.length === r.segs.length && r.origin.trace.seed.seg === r.seed.seg, "the receipt names the segments walked and the seed");
  const s = traceSummary(r, 0.25);
  ok(/^45 LF/.test(s) && /1 corner/.test(s) && /1 tee/.test(s) && /a different pen/.test(s), "the chip says length, fittings and why it stopped", s);
}

console.log("a human-committed trace is ink, and its receipt carries no session-only indices");
{
  const { segs, meta } = sheet([{ pts: [[0, 0], [100, 0], [100, 80]] }]);
  const r = traceLine(buildLineIndex(segs, meta), [10, 0], { ppf: 4, zoom: 1, scaleConfirmed: true });
  const o = committedTraceOrigin(r);
  ok(o.reviewed === true && o.method === "traced", "Enter on the canvas is the review: reviewed true");
  ok(r.origin.reviewed === false && Array.isArray(r.origin.trace.segs), "the engine's own origin is untouched (pencil for agents)");
  ok(o.trace.seg_count === r.segs.length && o.trace.segs === undefined, "segment indices become a count");
  ok(o.trace.seed.seg === r.seed.seg && o.trace.pen === r.pen && o.trace.stops.forward, "seed, pen and stops stay in the receipt");
}

console.log("print-style dash gaps are crossed once the scale says how big a gap is");
{
  const dashes = [];
  for (let x = 0; x < 200; x += 18) dashes.push({ pts: [[x, 0], [x + 9, 0]] });
  const { segs, meta } = sheet(dashes);
  const idx = buildLineIndex(segs, meta);
  const blind = traceLine(idx, [3, 0], { ppf: 0 });
  ok(blind.segs.length === 1, "no scale: the dash is its own line (a gap is never guessed)");
  const seen = traceLine(idx, [3, 0], { ppf: 36, scaleConfirmed: false });
  ok(seen.segs.length === dashes.length, `with 36 px/ft the whole dashed line (${seen.segs.length}/${dashes.length})`);
  ok(seen.origin.confidence_factors.some((f) => /^bridged_dash_gap\(\d+\)$/.test(f)) && seen.origin.confidence_factors.includes("scale_unconfirmed"),
    "…and says it jumped gaps on a guessed scale", JSON.stringify(seen.origin.confidence_factors));
  ok(seen.origin.confidence === 0.7, "confidence is the weakest factor, not a product", String(seen.origin.confidence));
}

console.log("a branch it will not guess at");
{
  // a Y: the seed arm arrives at a node with two similar ways on
  const { segs, meta } = sheet([{ pts: [[0, 0], [100, 0]] }, { pts: [[100, 0], [170, 45]] }, { pts: [[100, 0], [170, -45]] }]);
  const r = traceLine(buildLineIndex(segs, meta), [50, 0], { ppf: 4 });
  const amb = [r.stops.forward, r.stops.backward].find((x) => x.reason === "ambiguous");
  ok(!!amb && amb.candidates && amb.candidates.length === 2, "stops ambiguous, offering both ways on", JSON.stringify(r.stops));
  ok(r.origin.confidence_factors.includes("ambiguous_stop") && r.origin.confidence === 0.5, "and carries that in its confidence");
  ok(/branch/.test(stopWords("ambiguous")), "in plain words: a branch");
}

console.log("a closed run");
{
  const { segs, meta } = sheet([{ pts: [[0, 0], [100, 0], [100, 100], [0, 100], [0, 0]] }]);
  const r = traceLine(buildLineIndex(segs, meta), [50, 0], { ppf: 4 });
  ok(r.length_px === 400 && r.stops.forward.reason === "loop", "a closed outline walks once around and says it closed");
  ok(r.vertices.filter((v) => v.kind === "elbow").length === 4, "four corners, the closing corner counted once", JSON.stringify(r.vertices));
}

console.log("refusals");
{
  const { segs, meta } = sheet([{ pts: [[0, 0], [100, 0]] }]);
  const idx = buildLineIndex(segs, meta);
  ok(traceLine(idx, [50, 60], { zoom: 1 }).refusal === REFUSAL_NO_LINE, "open paper: no line under the cursor");
  ok(traceLine(buildLineIndex([], new Uint8Array(0)), [0, 0]).refusal === REFUSAL_NO_LINEWORK, "a scan: nothing to trace");
  ok(!traceLine(buildLineIndex(segs, null), [50, 1]).refusal, "geometry without pen data traces as one pen");
}

console.log(failed ? `\n${failed} FAILED` : "\nall linetrace tests passed");
process.exit(failed ? 1 : 0);
