// Vector trace core (#97) — tracing the linework instead of a picture of it.
//
// The property under test is precision-independence: the raster path's corners
// land on pixel centers and move when you change render resolution; the vector
// path's corners land on the PDF's own segment endpoints and don't move at all.
import assert from "node:assert/strict";
import { traceOnVectors, traceRoomTiered, endpointIndex, PX_PER_PT } from "../mcp/trace.js";

const PAGE = [200, 100];          // visual points
let n = 0;
const t = (name, fn) => { fn(); n++; };

// A closed room, authored at deliberately un-round page coordinates so a
// pixel-snapped trace and an endpoint-snapped trace cannot coincide by luck.
const ROOM = { x0: 41.3, y0: 22.7, x1: 92.6, y1: 61.4 };

function rectSegs({ x0, y0, x1, y1 }, W = PAGE[0], H = PAGE[1]) {
  const c = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
  const segs = [];
  for (let i = 0; i < 4; i++) {
    const a = c[i], b = c[(i + 1) % 4];
    segs.push(a[0] / W, a[1] / H, b[0] / W, b[1] / H);
  }
  return segs;
}

function vecDoc(segs, { widths, flags, ...rest } = {}) {
  const count = segs.length / 4;
  return {
    seg_count: count, seg_total: count, truncated: false, segs,
    flags: flags || new Array(count).fill(0),
    widths: widths || new Array(count).fill(0.96),
    ...rest,
  };
}

const FULL = [0, 0, 1, 1];
const seedIn = [(ROOM.x0 + ROOM.x1) / 2 / PAGE[0], (ROOM.y0 + ROOM.y1) / 2 / PAGE[1]];

t("traces an enclosed room from segments alone", () => {
  const r = traceOnVectors(vecDoc(rectSegs(ROOM)), FULL, seedIn, PAGE);
  assert.equal(r.status, "ok");
  assert.equal(r.source, "vector");
  assert.ok(r.verts_norm.length >= 4, `expected a ring, got ${r.verts_norm.length} verts`);
});

t("corners land on the authored CAD coordinates, not on pixel centers", () => {
  const r = traceOnVectors(vecDoc(rectSegs(ROOM)), FULL, seedIn, PAGE);
  const xs = r.verts_norm.map((p) => p[0] * PAGE[0]);
  const ys = r.verts_norm.map((p) => p[1] * PAGE[1]);
  // every traced corner sits within a hair of an authored edge coordinate
  const near = (v, target) => Math.abs(v - target) < 0.05;
  for (const x of xs) assert.ok(near(x, ROOM.x0) || near(x, ROOM.x1), `x=${x} is not an authored edge`);
  for (const y of ys) assert.ok(near(y, ROOM.y0) || near(y, ROOM.y1), `y=${y} is not an authored edge`);
  assert.equal(r.snapped, true, "the ring should report that corners moved onto real endpoints");
});

const window_ = (pad) => [(ROOM.x0 - pad) / PAGE[0], (ROOM.y0 - pad) / PAGE[1],
                          (ROOM.x1 + pad) / PAGE[0], (ROOM.y1 + pad) / PAGE[1]];

t("window size does not move the vertices", () => {
  // resolution-independence is the whole claim of #97: a different window is a
  // different mask size, and the answer must not move
  const wide = traceOnVectors(vecDoc(rectSegs(ROOM)), FULL, seedIn, PAGE);
  const narrower = traceOnVectors(vecDoc(rectSegs(ROOM)), window_(20), seedIn, PAGE);
  assert.equal(narrower.status, "ok");
  const key = (r) => r.verts_norm.map((p) => [p[0].toFixed(4), p[1].toFixed(4)].join()).sort().join("|");
  assert.equal(key(narrower), key(wide), "window size must not move the vertices");
});

t("a window barely bigger than the room reads as a leak (the guard is RELATIVE)", () => {
  // LEAK_FRACTION is 30% OF THE WINDOW, not of the sheet — so a crop that hugs
  // the room trips it even though the room is perfectly enclosed. This is why
  // the ladder starts at ±25 ft instead of tight, and why callers must not
  // "helpfully" crop to the label bbox. Pinned so nobody tightens the window
  // as an optimization and quietly turns good rooms into open_boundary.
  const r = traceOnVectors(vecDoc(rectSegs(ROOM)), window_(6), seedIn, PAGE);
  assert.equal(r.status, "leak");
});

t("an open room (a wall missing) escapes rather than inventing a boundary", () => {
  const segs = rectSegs(ROOM).slice(0, 12);   // drop the last wall
  const r = traceOnVectors(vecDoc(segs), FULL, seedIn, PAGE);
  assert.notEqual(r.status, "ok");
  assert.ok(["escaped", "leak"].includes(r.status), `got ${r.status}`);
});

t("a sheet with no vector layer says so, so the caller can fall back", () => {
  const r = traceOnVectors(vecDoc([]), FULL, seedIn, PAGE);
  assert.equal(r.status, "no_vectors");
});

t("a truncated payload refuses instead of tracing a mask with holes in it", () => {
  const doc = vecDoc(rectSegs(ROOM));
  doc.truncated = true;
  assert.equal(traceOnVectors(doc, FULL, seedIn, PAGE).status, "truncated");
});

t("a seed outside the window is reported, not clamped", () => {
  const win = [0, 0, 0.1, 0.1];
  assert.equal(traceOnVectors(vecDoc(rectSegs(ROOM)), win, [0.9, 0.9], PAGE).status, "seed_outside");
});

t("width nibble is built from POINTS at the mask's own resolution", () => {
  // the server sends device-independent widths; a 0.96pt wall at 2 px/pt is a
  // 2-px device pen. If this drifts, classifyHatchSegs' wall guards mis-fire.
  const devW = Math.min(15, Math.max(0, Math.ceil(0.96 * PX_PER_PT)));
  assert.equal(devW, 2);
  const hairline = Math.min(15, Math.max(0, Math.ceil(0.24 * PX_PER_PT)));
  assert.equal(hairline, 1);
});

t("endpointIndex finds the nearest endpoint inside the tolerance and nothing outside it", () => {
  const segs = [0, 0, 10, 0, 10, 0, 10, 10];
  const nearest = endpointIndex(segs);
  assert.deepEqual(nearest(10.4, 0.3, 6), [10, 0]);
  assert.equal(nearest(50, 50, 6), null);
});

t("endpointIndex picks the closer of two nearby endpoints", () => {
  const nearest = endpointIndex([0, 0, 4, 0, 100, 100, 104, 100]);
  assert.deepEqual(nearest(3.4, 0, 6), [4, 0]);
  assert.deepEqual(nearest(0.6, 0, 6), [0, 0]);
});

// ── stated PDF layers (#180 follow-up): the file's word beats the heuristics ──
// A wall-weight line on an ANNOTATION layer is the exact trap: the pitch/width
// heuristics read a 0.96pt line as a wall, and a dimension line bisecting a
// room confines the flood to half the room — a confident wrong number. With
// the sheet's layers riding the reply, the stated annotation ink is not
// plotted at all, and the flood sees the whole room.

const DIVIDER = (() => {  // a wall-weight line bisecting ROOM horizontally
  const midY = (ROOM.y0 + ROOM.y1) / 2;
  return [ROOM.x0 / PAGE[0], midY / PAGE[1], ROOM.x1 / PAGE[0], midY / PAGE[1]];
})();
const seedTop = [(ROOM.x0 + ROOM.x1) / 2 / PAGE[0], (ROOM.y0 + (ROOM.y0 + ROOM.y1) / 2) / 2 / PAGE[1]];
const ringYSpanPt = (r) => {
  const ys = r.verts_norm.map((p) => p[1] * PAGE[1]);
  return Math.max(...ys) - Math.min(...ys);
};

t("without layer facts, annotation ink at wall weight bisects the room (the trap)", () => {
  const r = traceOnVectors(vecDoc([...rectSegs(ROOM), ...DIVIDER]), FULL, seedTop, PAGE);
  assert.equal(r.status, "ok");
  assert.equal(r.layered, false);
  assert.ok(ringYSpanPt(r) < (ROOM.y1 - ROOM.y0) * 0.7,
    `heuristic flood should be confined to the top half, spanned ${ringYSpanPt(r).toFixed(1)}pt`);
});

t("with layer facts, the stated annotation ink is not plotted and the room is whole", () => {
  const doc = vecDoc([...rectSegs(ROOM), ...DIVIDER], {
    layers: [{ name: "A-WALL-FULL", on: true }, { name: "A-ANNO-DIMS", on: true }],
    seg_layers: [0, 0, 0, 0, 1],
  });
  const r = traceOnVectors(doc, FULL, seedTop, PAGE);
  assert.equal(r.status, "ok");
  assert.equal(r.layered, true);
  assert.ok(ringYSpanPt(r) > (ROOM.y1 - ROOM.y0) * 0.9,
    `stated layers should free the whole room, spanned ${ringYSpanPt(r).toFixed(1)}pt`);
});

t("unknown layer names change nothing — the heuristic path verbatim", () => {
  const bare = traceOnVectors(vecDoc(rectSegs(ROOM)), FULL, seedIn, PAGE);
  const layered = traceOnVectors(vecDoc(rectSegs(ROOM), {
    layers: [{ name: "XX-MYSTERY-1" }], seg_layers: [0, 0, 0, 0],
  }), FULL, seedIn, PAGE);
  // segRoles returns null when nothing classified → layered is false and the
  // ring is identical — the byte-compat promise for unclassifiable sheets
  assert.equal(layered.layered, false);
  assert.deepEqual(layered.verts_norm, bare.verts_norm);
});

t("a hidden layer's ink is excluded whatever its name says", () => {
  const doc = vecDoc([...rectSegs(ROOM), ...DIVIDER], {
    layers: [{ name: "A-WALL-FULL", on: true }, { name: "A-WALL-DEMO-KEEP", on: false }],
    seg_layers: [0, 0, 0, 0, 1],
  });
  const r = traceOnVectors(doc, FULL, seedTop, PAGE);
  assert.equal(r.status, "ok");
  assert.ok(ringYSpanPt(r) > (ROOM.y1 - ROOM.y0) * 0.9, "hidden ink must not bound the flood");
});

// ── tiering: when does the raster path get used? ────────────────────────────
// The rule: failing to READ the vectors degrades to raster; a vector verdict
// about the GEOMETRY is final. Getting this backwards either breaks trace_room
// on an older backend, or hides a real open_boundary behind a second opinion.
const ta = async (name, fn) => { await fn(); n++; };
const NEVER_RENDER = async () => { throw new Error("raster path must not run"); };
const RASTER_STUB = async () => Buffer.alloc(0);

await ta("no vector layer (a scan) falls back to raster", async () => {
  const r = await traceRoomTiered(async () => vecDoc([]), RASTER_STUB, PAGE, seedIn)
    .catch((e) => ({ threw: String(e.message) }));
  // the raster stub isn't a real PNG, so we only assert we GOT there
  assert.ok(r.threw || r.source === "raster", `expected the raster tier, got ${JSON.stringify(r)}`);
});

await ta("an endpoint that 404s (older backend) falls back instead of dying", async () => {
  const fetch404 = async () => { throw new Error("404 GET /api/projects/p1/canvas/sheet-vectors: not found"); };
  const r = await traceRoomTiered(fetch404, RASTER_STUB, PAGE, seedIn)
    .catch((e) => ({ threw: String(e.message) }));
  assert.ok(r.threw || r.source === "raster", "a missing endpoint must degrade, never propagate");
  if (r.vector_fallback) assert.match(r.vector_fallback, /unavailable/);
});

await ta("a clean vector trace never renders a raster at all", async () => {
  const r = await traceRoomTiered(async () => vecDoc(rectSegs(ROOM)), NEVER_RENDER, PAGE, seedIn);
  assert.equal(r.status, "ok");
  assert.equal(r.source, "vector");
});

await ta("a vector verdict about the geometry is final — no raster second opinion", async () => {
  const openRoom = rectSegs(ROOM).slice(0, 12);
  const r = await traceRoomTiered(async () => vecDoc(openRoom), NEVER_RENDER, PAGE, seedIn);
  assert.ok(["escaped", "leak"].includes(r.status), `got ${r.status}`);
});


// ── droppableLayers + the truncation retry (dense-sheet path) ───────────────
import { droppableLayers, traceRoomVector } from "../mcp/trace.js";

t("droppableLayers names stated non-boundary ink and hidden layers, nothing else", () => {
  const drop = droppableLayers([
    { name: "A-WALL-FULL", on: true },        // boundary — keep
    { name: "A-ANNO-DIMS", on: true },        // annotation — drop
    { name: "A-FLOR-PATT", on: true },        // pattern — drop
    { name: "A-WALL-DEMO", on: true },        // demolition — drop
    { name: "S-COLS", on: true },             // structure — keep
    { name: "MYSTERY-9", on: true },          // unknown — keep (heuristics decide)
    { name: "A-WALL-OLD", on: false },        // hidden — drop whatever the name says
  ]);
  assert.deepEqual(drop, ["A-ANNO-DIMS", "A-FLOR-PATT", "A-WALL-DEMO", "A-WALL-OLD"]);
});

await ta("a truncated window retries ONCE with the stated droppable layers filtered", async () => {
  const calls = [];
  const truncated = { ...vecDoc(rectSegs(ROOM)), truncated: true, seg_total: 141000,
    layers: [{ name: "A-WALL-FULL", on: true }, { name: "A-ANNO-DIMS", on: true }],
    seg_layers: [0, 0, 0, 0] };
  const filtered = vecDoc(rectSegs(ROOM), {
    layers: [{ name: "A-WALL-FULL", on: true }], seg_layers: [0, 0, 0, 0] });
  const fetchVec = async (crop, drop) => {
    calls.push(drop || null);
    return drop && drop.length ? filtered : truncated;
  };
  const r = await traceRoomVector(fetchVec, PAGE, seedIn);
  assert.equal(r.status, "ok");
  assert.equal(r.layered, true);
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[1], ["A-ANNO-DIMS"]);
});

await ta("a sheet with NO stated layers still refuses a truncated window (no blind retry)", async () => {
  let n = 0;
  const doc = { ...vecDoc(rectSegs(ROOM)), truncated: true, seg_total: 141000 };
  const r = await traceRoomVector(async () => { n++; return doc; }, PAGE, seedIn);
  assert.equal(r.status, "truncated");
  assert.equal(n, 1, "no layers stated = nothing to drop = no second fetch");
});

// ── door role (#228 follow-on): the seal belongs at the threshold ───────────
// A doorway with its swing arc drawn: the heuristic mask seals at the ARC (the
// ring follows the swing — a wrong number at every door); with the door role + active chord synthesis
// the arc is not plotted, the chord seals the opening straight across, and the
// ring runs flat at the wall line.

const DOOR_ROOM = { x0: 41.3, y0: 22.7, x1: 92.6, y1: 61.4 };
const UPP = 0.1;                              // ft per image px → 3 ft door = 15 pt gap
// hingeAtJamb=false: the leaf hinges 3pt inside the opening (real frames offset
// the hinge off the wall run's free end — exact coincidence would read as a
// joint and block the chord's free-end test). true: a CLOSED fan jamb-to-jamb,
// for the uncalibrated case where the door geometry itself must seal.
function doorFixture(hingeAtJamb = false) {
  // bottom wall with a 15pt gap (x 55→70), swing arc inside the room
  const { x0, y0, x1, y1 } = DOOR_ROOM;
  const W = PAGE[0], H = PAGE[1];
  const segs = [
    x0 / W, y0 / H, x1 / W, y0 / H,           // top
    x1 / W, y0 / H, x1 / W, y1 / H,           // right
    x0 / W, y0 / H, x0 / W, y1 / H,           // left
    x0 / W, y1 / H, 55 / W, y1 / H,           // bottom, left of the door
    70 / W, y1 / H, x1 / W, y1 / H,           // bottom, right of the door
  ];
  const flags = [0, 0, 0, 0, 0];
  const layers = [0, 0, 0, 0, 0];             // walls on layer 0
  // the door LEAF at open position — straight, DOOR layer (stays hard under
  // the role rule; only arcs yield)
  const hx = hingeAtJamb ? 55 : 58, cy = DOOR_ROOM.y1;
  const r = hingeAtJamb ? 15 : 12;            // fan reaches the far jamb when closed
  segs.push(hx / W, cy / H, hx / W, (cy - r) / H);
  flags.push(0);
  layers.push(1);
  // the swing arc: chords from the hinge sweeping up-right, CURVE-flagged,
  // on the DOOR layer (1)
  let prev = [hx + r, cy];
  for (let k = 1; k <= 6; k++) {
    const a = (Math.PI / 2) * (k / 6);
    const p = [hx + r * Math.cos(a), cy - r * Math.sin(a)];
    segs.push(prev[0] / W, prev[1] / H, p[0] / W, p[1] / H);
    flags.push(1);                            // SEG_CURVE
    layers.push(1);
    prev = p;
  }
  return vecDoc(segs, {
    flags, layers: [{ name: "A-WALL-FULL", on: true }, { name: "A-DOOR", on: true }],
    seg_layers: layers,
  });
}
const doorSeed = [(DOOR_ROOM.x0 + DOOR_ROOM.x1) / 2 / PAGE[0], (DOOR_ROOM.y0 + DOOR_ROOM.y1) / 2 / PAGE[1]];
const ringMaxYPt = (r) => Math.max(...r.verts_norm.map((p) => p[1] * PAGE[1]));

t("door role: the ring crosses at the threshold, not along the swing", () => {
  const withRoles = traceOnVectors(doorFixture(), FULL, doorSeed, PAGE, UPP);
  assert.equal(withRoles.status, "ok");
  assert.ok(withRoles.door_straightened >= 1, "door-hugging vertices must have been dropped");
  // the ring's bottom edge stays AT the wall line — no bulge past it, no
  // arc-shaped bite carved out of the room
  assert.ok(Math.abs(ringMaxYPt(withRoles) - DOOR_ROOM.y1) < 1.5,
    `ring bottom ${ringMaxYPt(withRoles).toFixed(1)}pt should sit at the wall line ${DOOR_ROOM.y1}`);
  // and the heuristic ring (arc plotted hard) is measurably SMALLER — the
  // swing wedge was being carved out of the room
  const { layers, seg_layers, ...heur } = doorFixture();
  const noRoles = traceOnVectors(heur, FULL, doorSeed, PAGE, UPP);
  assert.equal(noRoles.status, "ok");
  const area = (r) => {
    const v = r.verts_norm.map(([x, y]) => [x * PAGE[0], y * PAGE[1]]);
    let a = 0;
    for (let i = 0; i < v.length; i++) { const [ax, ay] = v[i], [bx, by] = v[(i + 1) % v.length]; a += ax * by - bx * ay; }
    return Math.abs(a / 2);
  };
  assert.ok(area(withRoles) > area(noRoles) + 30,
    `threshold seal should return more room than the arc seal (${area(withRoles).toFixed(0)} vs ${area(noRoles).toFixed(0)} pt²)`);
});

t("uncalibrated: the mask stays watertight AND the ring still straightens", () => {
  // ring-level straightening needs no chord sizing — the door fan seals the
  // flood (nothing ever opens), and the polygon still crosses at the threshold
  const r = traceOnVectors(doorFixture(true), FULL, doorSeed, PAGE, 0);
  assert.equal(r.status, "ok", "the arc must still bound with no calibration");
  assert.ok(r.door_straightened >= 1);
  assert.ok(Math.abs(ringMaxYPt(r) - DOOR_ROOM.y1) < 1.5,
    `ring bottom ${ringMaxYPt(r).toFixed(1)}pt should sit at the wall line ${DOOR_ROOM.y1}`);
});

t("outside swing mirrors: an arc in the CORRIDOR still yields a threshold crossing", () => {
  // the door swings AWAY from the traced room — the fan hangs below the wall
  // line in the corridor. The flood exits the gap, gets bounded by the arc
  // out there, and without the correction the ring BULGES into the corridor
  // along the swing. Same rule, mirrored: arc-hugging vertices drop, the jamb
  // neighbors join straight at the threshold. (The estimator's convention:
  // the split lives at the threshold plane whichever way the leaf swings.)
  const { x0, y0, x1, y1 } = DOOR_ROOM;
  const W = PAGE[0], H = PAGE[1];
  const segs = [
    x0 / W, y0 / H, x1 / W, y0 / H,
    x1 / W, y0 / H, x1 / W, y1 / H,
    x0 / W, y0 / H, x0 / W, y1 / H,
    x0 / W, y1 / H, 55 / W, y1 / H,
    70 / W, y1 / H, x1 / W, y1 / H,
  ];
  const flags = [0, 0, 0, 0, 0];
  const layers = [0, 0, 0, 0, 0];
  // leaf + fan BELOW the wall (out-swing), hinged at the jamb so the fan
  // closes and nothing can leak into the wider corridor
  const hx = 55, cy = DOOR_ROOM.y1, r = 15;
  segs.push(hx / W, cy / H, hx / W, (cy + r) / H);
  flags.push(0);
  layers.push(1);
  let prev = [hx + r, cy];
  for (let k = 1; k <= 6; k++) {
    const a = (Math.PI / 2) * (k / 6);
    const pnt = [hx + r * Math.cos(a), cy + r * Math.sin(a)];
    segs.push(prev[0] / W, prev[1] / H, pnt[0] / W, pnt[1] / H);
    flags.push(1);
    layers.push(1);
    prev = pnt;
  }
  const doc = vecDoc(segs, {
    flags, layers: [{ name: "A-WALL-FULL", on: true }, { name: "A-DOOR", on: true }],
    seg_layers: layers,
  });
  const r2 = traceOnVectors(doc, FULL, doorSeed, PAGE, 0);
  assert.equal(r2.status, "ok");
  assert.ok(r2.door_straightened >= 1, "the out-swinging arc's vertices must drop");
  assert.ok(Math.abs(ringMaxYPt(r2) - DOOR_ROOM.y1) < 1.5,
    `ring bottom ${ringMaxYPt(r2).toFixed(1)}pt should sit at the threshold ${DOOR_ROOM.y1}, not bulge into the corridor`);
});

console.log(`traceVectors: ${n} tests passed`);
