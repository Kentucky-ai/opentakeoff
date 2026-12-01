// Room-detection eval (#98) — scores the flood against known-good rooms.
//
// The rule this exists to enforce: the wall-weight threshold and the door-chord
// parameters get tuned against a NUMBER, never against a feeling. Any change to
// oneclick.js's mask tiers should be justified by a line of this output moving
// in the right direction with nothing else moving in the wrong one.
//
// The corpus here is SYNTHETIC and that is a deliberate, stated limit: rooms are
// generated with exact polygons, so ground truth is exact and the two live
// failure modes (equipment hairlines trapping the flood, door swings not
// sealing) are reproduced in isolation. It measures whether the MECHANISM
// works. It does NOT tell you the right threshold for a real drafting office —
// that needs a click-to-label corpus on real sheets, and the scorer below reads
// one the moment it exists (see CORPUS FORMAT).
//
// Scoring follows the methodology in docs/ROOM_DETECTION_EVAL_RESEARCH.md:
//   - IoU against the ground-truth polygon
//   - three-way miss taxonomy: detectionMiss (flood failed) vs
//     misplacedLabelMiss (seed wasn't in the room) vs labellessMiss (no seed)
//   - UNDER-SEGMENTATION IS NEVER A FIND: a region that swallows two rooms
//     scores as a miss for both, not a hit for one. This is the scoring bug
//     that makes a leaky flood look good.
//
// CORPUS FORMAT (for a real click-to-label set):
//   { plan, width, height, rooms: [{ number, seed: [x,y], poly: [[x,y],…] }] }
//   coordinates in image px of the plan raster; poly is the true floor boundary.
//
// Run: node scripts/eval_rooms.mjs [--json] [--corpus path.json]
import { buildMask, floodRegion, traceRegion, ringArea } from "../frontend/src/lib/oneclick.js";

const IOU_HIT = 0.90;          // below this the region is not the room
// A traced ring is a raster staircase, so two rooms sharing a wall can register
// a sliver of shared area from rounding alone. This floor is what separates
// that from real shared floor: a square foot at the corpus's ~24 px/ft is ~576
// px², and the smallest door sector worth arguing about is several of those.
const OVERLAP_FLOOR_PX = 16;
const args = process.argv.slice(2);
const asJson = args.includes("--json");

// ── synthetic corpus ────────────────────────────────────────────────────────
// One page, four rooms, each isolating one condition. Walls are 3 px at pen
// weight 3; equipment is pen weight 1, the bimodality the live sheet showed.
const W = 900, H = 600;
const HEAVY = 3, LIGHT = 1;

function seg(list, meta, x0, y0, x1, y1, w, flags = 0) {
  list.push(x0, y0, x1, y1);
  meta.push((flags & 0x0f) | ((w & 15) << 4));
}
function box(list, meta, x0, y0, x1, y1, w, flags = 0) {
  seg(list, meta, x0, y0, x1, y0, w, flags);
  seg(list, meta, x1, y0, x1, y1, w, flags);
  seg(list, meta, x1, y1, x0, y1, w, flags);
  seg(list, meta, x0, y1, x0, y0, w, flags);
}
// a wall with a doorway gap in the middle of its bottom edge, plus the swing arc
function boxWithDoor(list, meta, x0, y0, x1, y1, w, gap) {
  const mid = (x0 + x1) / 2;
  seg(list, meta, x0, y0, x1, y0, w);
  seg(list, meta, x1, y0, x1, y1, w);
  seg(list, meta, x1, y1, mid + gap / 2, y1, w);      // right jamb
  seg(list, meta, mid - gap / 2, y1, x0, y1, w);      // left jamb
  seg(list, meta, x0, y1, x0, y0, w);
  // the swing: a quarter arc off the left jamb, flattened, never spanning the gap
  const r = gap * 0.9, cx = mid - gap / 2, cy = y1;
  let prev = [cx + r, cy];
  for (let k = 1; k <= 8; k++) {
    const t = (k / 8) * (Math.PI / 2);
    const p = [cx + r * Math.cos(t), cy - r * Math.sin(t)];
    seg(list, meta, prev[0], prev[1], p[0], p[1], w, 1 /* SEG_CURVE */);
    prev = p;
  }
}
function equipment(list, meta, x0, y0, x1, y1, cols, rows) {
  // A hairline field of CLOSED outlines — treadmills, casework, fixtures. Closed
  // is the whole point: an open hairline field is porous and the flood walks
  // around it. What trapped the live trace was landing INSIDE a piece of
  // equipment, with a complete hairline boundary all the way round.
  const cw = (x1 - x0) / cols, ch = (y1 - y0) / rows;
  for (let cxi = 0; cxi < cols; cxi++) {
    for (let cyi = 0; cyi < rows; cyi++) {
      const ax = x0 + cxi * cw + cw * 0.15, ay = y0 + cyi * ch + ch * 0.15;
      box(list, meta, ax, ay, ax + cw * 0.7, ay + ch * 0.7, LIGHT);
    }
  }
}
const rectPoly = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];

function syntheticCorpus() {
  const segs = [], meta = [];
  const rooms = [];
  // 1. plain room — the control. Must keep working, tiers or no tiers.
  box(segs, meta, 40, 40, 240, 240, HEAVY);
  rooms.push({ number: "101", seed: [140, 140], poly: rectPoly(43, 43, 237, 237) });
  // 2. dense equipment inside a walled room — the trap. The seed sits INSIDE a
  // piece of equipment, which is exactly where a room-number label lands on a
  // plan whose equipment is drawn over the whole floor.
  box(segs, meta, 300, 40, 560, 240, HEAVY);
  equipment(segs, meta, 310, 50, 550, 230, 5, 4);
  rooms.push({ number: "102", seed: [345, 78], poly: rectPoly(303, 43, 557, 237) });
  // 3. room with an unsealed doorway — the leak
  boxWithDoor(segs, meta, 40, 320, 240, 520, HEAVY, 36);
  rooms.push({ number: "103", seed: [140, 420], poly: rectPoly(43, 323, 237, 517) });
  // 4. both at once
  boxWithDoor(segs, meta, 300, 320, 560, 520, HEAVY, 36);
  equipment(segs, meta, 310, 330, 550, 510, 5, 4);
  rooms.push({ number: "104", seed: [345, 358], poly: rectPoly(303, 323, 557, 517) });
  // the corridor everything would leak into
  seg(segs, meta, 20, 560, 880, 560, HEAVY);
  return { plan: "synthetic/div9-binder-v1", width: W, height: H, segs, meta, rooms };
}

// ── scoring ─────────────────────────────────────────────────────────────────
function polyIoU(a, b) {
  // rectangles in this corpus; a general clipper is overkill and would need its
  // own tests. Real corpora go through bboxIoU on the traced ring's extent,
  // which is the same number for axis-aligned rooms and conservative otherwise.
  const bb = (p) => [Math.min(...p.map((q) => q[0])), Math.min(...p.map((q) => q[1])),
                     Math.max(...p.map((q) => q[0])), Math.max(...p.map((q) => q[1]))];
  const [ax0, ay0, ax1, ay1] = bb(a), [bx0, by0, bx1, by1] = bb(b);
  const ix = Math.max(0, Math.min(ax1, bx1) - Math.max(ax0, bx0));
  const iy = Math.max(0, Math.min(ay1, by1) - Math.max(ay0, by0));
  const inter = ix * iy;
  const union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter;
  return union > 0 ? inter / union : 0;
}
const centroid = (p) => [p.reduce((s, q) => s + q[0], 0) / p.length, p.reduce((s, q) => s + q[1], 0) / p.length];

/** Shared area of two traced rings, in px². Grid-sampled over the bbox
 *  intersection so it works on the concave rings a real corpus produces, where
 *  polyIoU's bbox shortcut would over-report. Deterministic for a given pair. */
function sharedArea(a, b) {
  const bb = (p) => [Math.min(...p.map((q) => q[0])), Math.min(...p.map((q) => q[1])),
                     Math.max(...p.map((q) => q[0])), Math.max(...p.map((q) => q[1]))];
  const [ax0, ay0, ax1, ay1] = bb(a), [bx0, by0, bx1, by1] = bb(b);
  const x0 = Math.max(ax0, bx0), y0 = Math.max(ay0, by0);
  const x1 = Math.min(ax1, bx1), y1 = Math.min(ay1, by1);
  if (x1 <= x0 || y1 <= y0) return 0;
  const step = Math.max(0.25, Math.sqrt(((x1 - x0) * (y1 - y0)) / 1_000_000));
  let n = 0;
  for (let x = x0 + step / 2; x < x1; x += step)
    for (let y = y0 + step / 2; y < y1; y += step)
      if (contains(a, [x, y]) && contains(b, [x, y])) n++;
  return n * step * step;
}
function contains(poly, pt) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > pt[1]) !== (yj > pt[1]) && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

function runOne(corpus, opts) {
  const maskObj = buildMask(corpus.segs, corpus.width, corpus.height, 3000,
                            Uint8Array.from(corpus.meta), opts);
  const results = [];
  for (const room of corpus.rooms) {
    if (!room.seed) { results.push({ room: room.number, verdict: "labellessMiss" }); continue; }
    if (!contains(room.poly, room.seed)) { results.push({ room: room.number, verdict: "misplacedLabelMiss" }); continue; }
    const f = floodRegion(maskObj, room.seed[0], room.seed[1]);
    if (f.status !== "ok") { results.push({ room: room.number, verdict: "detectionMiss", status: f.status }); continue; }
    const ring = traceRegion(f);
    if (ring.length < 3) { results.push({ room: room.number, verdict: "detectionMiss", status: "tiny" }); continue; }
    results.push({ room: room.number, ring, iou: polyIoU(ring, room.poly) });
  }
  // UNDER-SEGMENTATION: a region that also contains another room's seed merged
  // two spaces. It is a miss for BOTH, never a find for one.
  for (const r of results) {
    if (!r.ring) continue;
    const swallowed = corpus.rooms.filter((o) => o.number !== r.room && o.seed && contains(r.ring, o.seed));
    if (swallowed.length) { r.verdict = "underSegmented"; r.merged = swallowed.map((o) => o.number); }
    else r.verdict = r.iou >= IOU_HIT ? "hit" : "detectionMiss";
  }
  // SHARED FLOOR — the invariant under-segmentation cannot express. The check
  // above asks whether one region swallowed another's SEED, which catches a
  // flood that leaked through a wall and ate the room next door. It is blind to
  // the case where two regions each keep their own seed and still overlap along
  // a shared edge: neither contains the other's seed, both look like hits, and
  // the shared strip is in the bid twice. That is exactly how OpenTakeoff's
  // door sector went unnoticed — its bench compared pinned probes and reported
  // 0.000% while two rooms split 16 SF between them (OT #274).
  //
  // The engine should never produce one: it synthesizes a door CHORD at the
  // threshold rather than annexing a swing sector, so the finish boundary stops
  // at the same line from both sides (see ROLE_CODE.door in lib/layers.js).
  // This measures that rather than assuming it.
  const overlaps = [];
  const ringed = results.filter((r) => r.ring);
  for (let i = 0; i < ringed.length; i++)
    for (let j = i + 1; j < ringed.length; j++) {
      const px = sharedArea(ringed[i].ring, ringed[j].ring);
      if (px > OVERLAP_FLOOR_PX) overlaps.push({ a: ringed[i].room, b: ringed[j].room, px: +px.toFixed(1) });
    }

  const tally = { hit: 0, detectionMiss: 0, misplacedLabelMiss: 0, labellessMiss: 0, underSegmented: 0 };
  for (const r of results) tally[r.verdict]++;
  const hits = results.filter((r) => r.verdict === "hit");
  return {
    tally,
    meanIoU: hits.length ? +(hits.reduce((s, r) => s + r.iou, 0) / hits.length).toFixed(4) : 0,
    floorIoU: hits.length ? +Math.min(...hits.map((r) => r.iou)).toFixed(4) : 0,
    chords: maskObj.chordCount, soft: maskObj.softCount,
    overlaps,
    results,
  };
}

// ── report ──────────────────────────────────────────────────────────────────
const corpus = syntheticCorpus();
// door width 2'–4.5' at the corpus's own scale; the real caller derives this
// from the sheet calibration and skips synthesis entirely without one
const DOOR = { minGapPx: 18, maxGapPx: 60 };
const CONFIGS = [
  ["baseline (both tiers off)", { wallWeight: false }],
  ["wall-weight only", {}],
  ["door-chords only", { wallWeight: false, doorChords: DOOR }],
  ["both tiers", { doorChords: DOOR }],
];
const runs = CONFIGS.map(([name, opts]) => [name, runOne(corpus, opts)]);

if (asJson) {
  console.log(JSON.stringify(Object.fromEntries(runs), null, 2));
} else {
  console.log(`corpus: ${corpus.plan} — ${corpus.rooms.length} rooms, ${corpus.segs.length >> 2} segments\n`);
  const pad = (s, n) => String(s).padEnd(n);
  console.log(pad("config", 28) + pad("hit", 5) + pad("miss", 6) + pad("merged", 8) + pad("shared", 8) + pad("meanIoU", 9) + pad("floorIoU", 10) + "chords");
  for (const [name, r] of runs) {
    console.log(pad(name, 28) + pad(`${r.tally.hit}/${corpus.rooms.length}`, 5) + pad(r.tally.detectionMiss, 6)
      + pad(r.tally.underSegmented, 8) + pad(r.overlaps.length, 8) + pad(r.meanIoU, 9) + pad(r.floorIoU, 10) + r.chords);
  }
  for (const [name, r] of runs) {
    for (const o of r.overlaps) console.log(`  SHARED FLOOR (${name}): ${o.a} x ${o.b} = ${o.px} px^2`);
  }
  console.log("\nper-room, both tiers:");
  for (const r of runs[runs.length - 1][1].results) {
    const detail = r.verdict === "hit" ? `IoU ${r.iou.toFixed(4)}`
      : r.verdict === "underSegmented" ? `merged with ${r.merged.join(", ")}`
      : (r.status || "");
    console.log(`  ${pad(r.room, 6)}${pad(r.verdict, 20)}${detail}`);
  }
}

// The eval doubles as a regression gate: the control room must never break, and
// both tiers on must be no worse than baseline on every room.
const base = runs[0][1], both = runs[runs.length - 1][1];
const control = both.results.find((r) => r.room === "101");
let bad = "";
if (control.verdict !== "hit") bad = `control room 101 regressed: ${control.verdict}`;
if (!bad && both.tally.hit < base.tally.hit) bad = `both-tiers found fewer rooms (${both.tally.hit}) than baseline (${base.tally.hit})`;
if (!bad && both.tally.underSegmented > base.tally.underSegmented) bad = "both-tiers merged rooms baseline kept apart";
// NO TWO REGIONS MAY SHARE FLOOR. Not "no worse than baseline" — zero. Shared
// floor is a quantity in the bid twice, and unlike a miss it is invisible:
// both rooms look right on their own. The door-chord synthesis is what
// keeps this at zero (the chord seals at the threshold, so neither side annexes
// the swing), and OT #274 is what happens when an engine annexes it instead.
if (!bad && both.overlaps.length) {
  bad = "regions share floor: " + both.overlaps.map((o) => `${o.a} x ${o.b} = ${o.px} px^2`).join("; ");
}
if (bad) { console.error(`\nEVAL FAIL: ${bad}`); process.exit(1); }
if (!asJson) console.log("\neval ok — control intact, tiers monotone vs baseline, no shared floor");
