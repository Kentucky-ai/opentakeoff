// A 2'×2' lay-in ceiling grid is a crossed lattice, not walls (#653, ported
// from OpenTakeoff PR #654).
//
// The failure: at plan scales a 2 ft module pitches above HATCH_MAX_PITCH
// (1/4" on a 36" sheet: ~42 mask px against a 24 px cap), so every grid line
// plotted hard and One-Click inside a reflected ceiling plan trapped in one
// tile. The fix is a second, feet-true cap: a family pitched between the two
// caps softens only when a perpendicular lattice of the same pen runs through
// it. These are the PR's own cases (web/test/geometry.test.ts,
// resolutionInvariance.test.ts) in 1.0's terms, plus real plan scales.
// Run: node scripts/test_ceilinggrid.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import {
  buildMask, floodRegion, traceRegion, ringArea, classifyHatchSegs, minRoomCells, doorChordOpts,
  MASK_MAX_DIM, HATCH_LATTICE_MAX_PITCH_FT,
} from "../frontend/src/lib/oneclick.js";

let n = 0, failed = 0;
const t = (name, fn) => {
  try { fn(); n++; console.log(`  ✓ ${name}`); }
  catch (e) { failed++; console.error(`  ✗ ${name}\n    ${e.message}`); }
};
const approx = (a, b, tolFrac) => Math.abs(a - b) <= Math.abs(b) * tolFrac;
const sum = (a) => a.reduce((x, y) => x + y, 0);
const zeroMeta = (segs) => new Uint8Array(segs.length >> 2);
const rectSegs = (x0, y0, x1, y1) => [x0, y0, x1, y0, x1, y0, x1, y1, x1, y1, x0, y1, x0, y1, x0, y0];

// ── the PR's geometry block: 18 image px per ft, a 576×360 room ──────────────
const IMG_W = 1000, IMG_H = 800;
const FT_PER_PX = 1 / 18;
const border = rectSegs(2, 2, 998, 798);
const walls = rectSegs(100, 100, 676, 460);
const grid = [];
for (let x = 136; x < 676; x += 36) grid.push(x, 100, x, 460);   // 15 verticals
for (let y = 136; y < 460; y += 36) grid.push(100, y, 676, y);   // 9 rows
const all = [...border, ...walls, ...grid];
const ROOM = 576 * 360;

console.log("PR #654 cases (18 px/ft)");
// maxDim 500 → ws 0.5 → 2 ft = 18 mask px (the narrow tier); 1000 → ws 1 →
// 36 mask px, above the 24 px cap (the crossed-lattice tier)
for (const maxDim of [500, 1000]) {
  t(`2 ft ceiling grid fills to the room walls at maxDim ${maxDim}`, () => {
    const m = buildMask(all, IMG_W, IMG_H, maxDim, zeroMeta(all), { ftPerPx: FT_PER_PX });
    const f = floodRegion(m, 406, 298);
    assert.equal(f.status, "ok");
    assert.equal(f.hatchFiltered, true);
    assert.ok(approx(ringArea(traceRegion(f)), ROOM, 0.03), `ring ≈ room (got ${ringArea(traceRegion(f))})`);
  });
}

t("before the fix (no calibration) the same grid at ws 1 returns one module", () => {
  const m = buildMask(all, IMG_W, IMG_H, 1000, zeroMeta(all));
  assert.equal(m.softCount, 0);
  const f = floodRegion(m, 406, 298);
  assert.equal(f.status, "ok");
  assert.ok(ringArea(traceRegion(f)) < 36 * 36 * 1.1, "one module, not the room");
});

t("without segment metadata it still returns one module", () => {
  const m = buildMask(all, IMG_W, IMG_H, 1000, null, { ftPerPx: FT_PER_PX });
  const f = floodRegion(m, 406, 298);
  assert.equal(f.status, "ok");
  assert.ok(!f.hatchFiltered);
  assert.ok(ringArea(traceRegion(f)) < 36 * 36 * 1.1, "one module, not the room");
});

t("a 2 ft parallel rhythm with nothing crossing it stays hard", () => {
  const bays = [...border, ...walls];
  for (let x = 136; x < 676; x += 36) bays.push(x, 100, x, 460);
  const m = buildMask(bays, IMG_W, IMG_H, 1000, zeroMeta(bays), { ftPerPx: FT_PER_PX });
  assert.equal(m.softCount, 0);
  const f = floodRegion(m, 118, 298);
  assert.equal(f.status, "ok");
  assert.ok(!f.hatchFiltered);
  assert.ok(ringArea(traceRegion(f)) < 2 * 36 * 360, "one bay, not the room");
});

t("a crossing family drawn with a different pen does not soften it", () => {
  const meta = zeroMeta(all);
  const firstRow = (border.length + walls.length + 15 * 4) >> 2;
  for (let i = firstRow; i < meta.length; i++) meta[i] = 2 << 4;
  for (const ws of [1, 1.25]) {                                  // 36 and 45 mask px pitch, both lattice-tier
    const cap = HATCH_LATTICE_MAX_PITCH_FT * 18 * ws;
    assert.equal(sum(classifyHatchSegs(all, meta, ws, cap)), 0, `ws ${ws}: no same-pen crossing, no lattice`);
    assert.ok(sum(classifyHatchSegs(all, zeroMeta(all), ws, cap)) >= 20, `ws ${ws}: the same grid in one pen is a lattice`);
  }
});

for (const [ft, label] of [[4, "4 ft"], [3, "3 ft"]]) {
  t(`a crossed ${label} bay grid stays hard (above the lattice cap)`, () => {
    const bays = [...border, ...walls];
    const p = ft * 18;
    for (let x = 100 + p; x < 676; x += p) bays.push(x, 100, x, 460);
    for (let y = 100 + p; y < 460; y += p) bays.push(100, y, 676, y);
    const m = buildMask(bays, IMG_W, IMG_H, 1000, zeroMeta(bays), { ftPerPx: FT_PER_PX });
    assert.equal(m.softCount, 0);
  });
}

t("crossed-lattice tier is feet-true: same answers at 18 and 27 mask px per ft", () => {
  const PXFT = 18;
  const verticals = (pitch) => { const s = []; for (let k = 0; k < 12; k++) s.push(150 + k * pitch, 60, 150 + k * pitch, 580); return s; };
  const rows = (pitch) => { const s = []; for (let k = 0; k < 10; k++) s.push(130, 80 + k * pitch, 720, 80 + k * pitch); return s; };
  for (const ws of [1, 1.5]) {                                    // classifier in mask px: 2 ft = 36 / 54 px
    const cap = HATCH_LATTICE_MAX_PITCH_FT * PXFT * ws;
    const alone = verticals(2 * PXFT);
    assert.equal(sum(classifyHatchSegs(alone, zeroMeta(alone), ws, cap)), 0, `ws ${ws}: an uncrossed 2 ft rhythm is walls`);
    const g = [...verticals(2 * PXFT), ...rows(2 * PXFT)];
    assert.ok(sum(classifyHatchSegs(g, zeroMeta(g), ws, cap)) >= 16, `ws ${ws}: a crossed 2 ft grid is a lattice`);
    const bays = [...verticals(3 * PXFT).slice(0, 8 * 4), ...rows(3 * PXFT).slice(0, 6 * 4)];
    assert.equal(sum(classifyHatchSegs(bays, zeroMeta(bays), ws, cap)), 0, `ws ${ws}: a crossed 3 ft grid is above the lattice cap`);
  }
});

console.log("contract");
t("no lattice cap (omitted, 0, negative, NaN) is the single-cap classifier, bit for bit", () => {
  for (const segs of [all, [...border, ...walls, ...grid.slice(0, 60)]]) {
    for (const ws of [0.5, 1]) {
      const base = classifyHatchSegs(segs, zeroMeta(segs), ws);
      for (const cap of [0, -40, NaN]) assert.deepEqual(classifyHatchSegs(segs, zeroMeta(segs), ws, cap), base);
    }
  }
});

t("the lattice tier only ever adds soft strokes to the narrow pass", () => {
  for (const ws of [0.5, 1]) {
    const base = classifyHatchSegs(all, zeroMeta(all), ws);
    const lat = classifyHatchSegs(all, zeroMeta(all), ws, HATCH_LATTICE_MAX_PITCH_FT * 18 * ws);
    for (let i = 0; i < base.length; i++) if (base[i]) assert.equal(lat[i], 1, `stroke ${i} lost its soft bit`);
  }
});

t("bad calibrations arm nothing (0, negative, NaN, Infinity, a string)", () => {
  const plain = buildMask(all, IMG_W, IMG_H, 1000, zeroMeta(all));
  for (const ftPerPx of [0, -1 / 18, NaN, Infinity, "abc", null, undefined]) {
    const m = buildMask(all, IMG_W, IMG_H, 1000, zeroMeta(all), { ftPerPx });
    assert.equal(m.softCount, plain.softCount, `ftPerPx ${ftPerPx}`);
    assert.deepEqual(m.mask, plain.mask);
  }
});

t("an empty sheet and a sheet with no meta still build", () => {
  const m = buildMask([], IMG_W, IMG_H, 1000, new Uint8Array(0), { ftPerPx: FT_PER_PX });
  assert.equal(m.softCount, 0);
  assert.equal(sum(classifyHatchSegs([], new Uint8Array(0), 1, 40)), 0);
  assert.equal(sum(classifyHatchSegs(all, null, 1, 40)), 0);
});

// ── a reflected ceiling plan at real plan scales ─────────────────────────────
// Three rooms (30, 25, 25 ft × 50 ft) with 6" double-line walls, each with its
// own 2 ft grid, out of phase with its neighbour (each room's grid is laid out
// from its own wall: border strips of 1, 1.3 and 1.6 ft, each under one module), on a 36"×24" or 17"×11" sheet rendered at the canvas's
// zooms. One-Click is driven exactly as the canvas drives it.
function rcp({ pageW, pageH, rs, ptPerFt, wallPen, gridPen, gridFt = 2, crossed = true, phase = 0.3 }) {
  const segs = [], meta = [];
  const pxft = ptPerFt * rs;
  const add = (x0, y0, x1, y1, w) => { segs.push(x0, y0, x1, y1); meta.push((w & 15) << 4); };
  const o = 5 * pxft + 100;
  const R = (fx, fy) => [o + fx * pxft, o + fy * pxft];
  const line = (a, b, c, d, w) => { const p = R(a, b), q = R(c, d); add(p[0], p[1], q[0], q[1], w); };
  const th = 0.5;
  line(0, 0, 80, 0, wallPen); line(0, th, 80, th, wallPen); line(0, 50, 80, 50, wallPen); line(0, 50 - th, 80, 50 - th, wallPen);
  for (const x of [0, 30, 55]) { line(x, 0, x, 50, wallPen); line(x + th, 0, x + th, 50, wallPen); }
  line(80, 0, 80, 50, wallPen); line(80 - th, 0, 80 - th, 50, wallPen);
  const rooms = [[th, 30], [30 + th, 55], [55 + th, 80 - th]];
  rooms.forEach(([a, b], ri) => {
    const off = ri * phase;
    for (let x = a + 1 + off; x < b - 0.2; x += gridFt) line(x, th, x, 50 - th, gridPen);
    if (crossed) for (let y = th + 1 + off; y < 50 - th - 0.2; y += gridFt) line(a, y, b, y, gridPen);
  });
  return { segs, meta: Uint8Array.from(meta), imgW: pageW * rs, imgH: pageH * rs, upp: 1 / pxft, R, pxft };
}
function click(s, fx, fy, calibrated = true) {
  const doors = doorChordOpts(s.upp);
  const mo = buildMask(s.segs, s.imgW, s.imgH, MASK_MAX_DIM, s.meta,
    { ...(doors ? { doorChords: doors } : {}), ...(calibrated ? { ftPerPx: s.upp } : {}) });
  const [x, y] = s.R(fx, fy);
  const f = floodRegion(mo, x, y, 0.5, calibrated ? minRoomCells(s.upp, mo.ws) : 0);
  if (f.status !== "ok") return { status: f.status, mo };
  const ring = traceRegion(f);
  const xs = ring.map((p) => (p[0] - s.R(0, 0)[0]) / s.pxft), ys = ring.map((p) => (p[1] - s.R(0, 0)[1]) / s.pxft);
  return { status: "ok", mo, sf: ringArea(ring) * s.upp * s.upp, x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
}
const ROOMS = [                                   // seed, wall faces, area face to face
  { seed: [15.3, 25.3], x0: 0.5, x1: 30, sf: 29.5 * 49 },
  { seed: [42, 20], x0: 30.5, x1: 55, sf: 24.5 * 49 },
  { seed: [67, 33], x0: 55.5, x1: 79.5, sf: 24 * 49 },
];
const SHEETS = [
  { pageW: 2592, pageH: 1728, ptPerFt: 18, name: '36"×24" at 1/4"' },
  { pageW: 2592, pageH: 1728, ptPerFt: 9, name: '36"×24" at 1/8"' },
  { pageW: 1224, pageH: 792, ptPerFt: 9, name: '17"×11" at 1/8"' },
];

console.log("reflected ceiling plan, real scales");
for (const sh of SHEETS) for (const rs of [1.5, 2, 4]) {
  for (const pens of [[1, 1], [4, 4], [4, 1]]) for (const phase of [0, 0.3]) {
    t(`${sh.name}, zoom ${rs}, pens ${pens}, ${phase ? "rooms out of phase" : "grids aligned"}: each room fills wall to wall`, () => {
      const s = rcp({ ...sh, rs, wallPen: pens[0], gridPen: pens[1], phase });
      for (const room of ROOMS) {
        const r = click(s, ...room.seed);
        assert.equal(r.status, "ok", `room at ${room.seed}`);
        assert.ok(approx(r.sf, room.sf, 0.03), `room at ${room.seed}: ${r.sf.toFixed(0)} SF vs ${room.sf}`);
        // never through a demising wall: x stays inside its far faces. (At 1/8" on a 36" sheet the 2 ft module
        // is under the 24 px narrow cap, whose classifier may soften a wall's inner face that sits on the
        // grid's rhythm, so the fill can reach into the 6" wall cavity — that tier predates this change.)
        assert.ok(r.x0 > room.x0 - 0.5 && r.x1 < room.x1 + 0.5, `x ${r.x0.toFixed(2)}..${r.x1.toFixed(2)}`);
        assert.ok(r.y0 > 0.2 && r.y1 < 50.1, `y ${r.y0.toFixed(2)}..${r.y1.toFixed(2)}`);
      }
    });
  }
}

t('36"×24" at 1/4": the bug as it was — uncalibrated, the same-pen grid traps the click', () => {
  const s = rcp({ ...SHEETS[0], rs: 2, wallPen: 1, gridPen: 1 });
  const r = click(s, 15.3, 25.3, false);
  assert.ok(r.status !== "ok" || r.sf < 10, `got ${r.status} ${r.sf}`);
});

for (const sh of [SHEETS[0], SHEETS[2]]) {
  t(`${sh.name}: a 2 ft rhythm of parallel lines alone (no crossing rows) stays one bay`, () => {
    const s = rcp({ ...sh, rs: 2, wallPen: 1, gridPen: 1, crossed: false });
    const r = click(s, 15.3, 25.3);
    assert.equal(r.status, "ok");
    assert.ok(r.sf < 2.2 * 49, `${r.sf.toFixed(0)} SF`);
  });
  t(`${sh.name}: a crossed 3 ft grid stays hard`, () => {
    const s = rcp({ ...sh, rs: 2, wallPen: 1, gridPen: 1, gridFt: 3 });
    const r = click(s, 15.3, 25.3);
    assert.equal(r.mo.softCount, 0);
  });
}

t("a wall line a grid row merely ENDS on is never crossed, so it stays hard", () => {
  // grid laid out from the wall: the demising wall at 30 ft sits exactly one
  // module past the last vertical — on the rhythm — but the rows stop at it
  const s = rcp({ ...SHEETS[0], rs: 2, wallPen: 1, gridPen: 1, phase: 0 });
  const ws = Math.min(1, MASK_MAX_DIM / Math.max(s.imgW, s.imgH));
  const soft = classifyHatchSegs(s.segs, s.meta, ws, HATCH_LATTICE_MAX_PITCH_FT * ws / s.upp);
  for (let i = 0; i < 12; i++) assert.equal(soft[i], 0, `wall segment ${i} softened`);
  assert.ok(sum(soft) > 100, "the grids themselves are a lattice");
});

console.log(failed ? `\n${failed} FAILED` : `\nceilingGrid: ${n} tests passed`);
process.exit(failed ? 1 : 0);
