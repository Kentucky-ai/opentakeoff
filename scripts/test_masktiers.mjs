// Mask tiers (#98) — wall-weight softening and door-chord synthesis.
//
// Both tiers make the mask MORE permissive, which is the dangerous direction:
// the way they fail is by letting a flood out of a room, and a flood that gets
// out returns a confident wrong number. So most of what is pinned here is when
// they must NOT fire.
import assert from "node:assert/strict";
import {
  classifyWallWeight, synthesizeDoorChords, doorChordOpts, buildMask,
  DOOR_MIN_FT, DOOR_MAX_FT, SEG_CURVE, SEG_FILLONLY, SEG_CLIP,
} from "../frontend/src/lib/oneclick.js";

let n = 0;
const t = (name, fn) => { fn(); n++; };

// helpers — segs are flat image px, meta is flags | (width nibble << 4)
const M = (w, flags = 0) => ((flags & 0x0f) | ((w & 15) << 4));
function build(list) {
  const segs = [], meta = [];
  for (const [x0, y0, x1, y1, w, f] of list) { segs.push(x0, y0, x1, y1); meta.push(M(w, f || 0)); }
  return { segs, meta: Uint8Array.from(meta) };
}
const line = (x0, y0, x1, y1, w, f) => [x0, y0, x1, y1, w, f];
function walls(count, w = 3) {
  const out = [];
  for (let i = 0; i < count; i++) out.push(line(0, i * 4, 200, i * 4, w));
  return out;
}
function hairlines(count, w = 1) {
  const out = [];
  for (let i = 0; i < count; i++) out.push(line(10, i * 3 + 1, 60, i * 3 + 1, w));
  return out;
}

// ── wall-weight ─────────────────────────────────────────────────────────────

t("softens the lighter class when a sheet carries two pen weights", () => {
  const { segs, meta } = build([...walls(12), ...hairlines(60)]);
  const soft = classifyWallWeight(segs, meta, 1);
  const softIdx = [...soft].map((v, i) => (v ? i : -1)).filter((i) => i >= 0);
  assert.ok(softIdx.length >= 50, `expected the hairline class softened, got ${softIdx.length}`);
  assert.ok(softIdx.every((i) => i >= 12), "no heavy wall may be softened");
});

t("works when the walls are a MINORITY by count — the whole point of the tier", () => {
  // the live sheet was 63k walls against 72k hairlines; a rule that needs walls
  // to be the common case inverts and softens the walls instead
  const { segs, meta } = build([...walls(10), ...hairlines(200)]);
  const soft = classifyWallWeight(segs, meta, 1);
  assert.ok([...soft].slice(0, 10).every((v) => !v), "walls must stay hard even when outnumbered 20:1");
  assert.ok([...soft].slice(10).some((v) => v), "hairlines must soften");
});

t("no-op on a clean single-weight sheet", () => {
  const { segs, meta } = build(walls(40));
  assert.ok([...classifyWallWeight(segs, meta, 1)].every((v) => !v));
});

t("no-op when the lighter class is a rounding error, not a class", () => {
  const { segs, meta } = build([...walls(60), ...hairlines(3)]);
  assert.ok([...classifyWallWeight(segs, meta, 1)].every((v) => !v),
    "three stray hairlines are not an equipment field");
});

t("a stray heavy segment does not promote itself to 'the wall weight'", () => {
  // 2 heavy title-block strokes over a sheet of real walls: if the tier took
  // the top width unconditionally, every actual wall would soften
  const { segs, meta } = build([...walls(2, 9), ...walls(40, 3)]);
  const soft = classifyWallWeight(segs, meta, 1);
  assert.ok([...soft].every((v) => !v), "the real walls must not be softened by a 2-segment outlier");
});

t("curves, clip paths and filled poché are never softened", () => {
  const { segs, meta } = build([
    ...walls(12),
    ...hairlines(60),
    line(0, 500, 40, 500, 1, SEG_CURVE),
    line(0, 510, 40, 510, 1, SEG_FILLONLY),
    line(0, 520, 40, 520, 1, SEG_CLIP),
  ]);
  const soft = classifyWallWeight(segs, meta, 1);
  const n0 = 72;
  assert.equal(soft[n0], 0, "a door swing must stay hard");
  assert.equal(soft[n0 + 1], 0, "filled poché bounds opaque ink");
  assert.equal(soft[n0 + 2], 0, "clip paths are handled by the hatch tier, not here");
});

t("a hairline far longer than its peers stays hard", () => {
  const { segs, meta } = build([...walls(12), ...hairlines(60), line(0, 900, 2000, 900, 1)]);
  const soft = classifyWallWeight(segs, meta, 1);
  assert.equal(soft[soft.length - 1], 0, "a long hairline is a demising line doing a wall's job");
});


// ── wall BAND + crowding ───────────────────────

t("the wall class is a BAND: mid-weight partitions under a heavier envelope stay hard", () => {
  // CMW: 0.48pt whole-floor hatch (dominant light), 0.96pt partitions, 1.44pt
  // envelope. The old rule softened the partitions; the band keeps them hard.
  const list = [];
  for (let i = 0; i < 300; i++) list.push(line(10, i, 60, i, 1));       // hatch class (dominant light)
  for (let i = 0; i < 30; i++) list.push(line(0, i * 6, 200, i * 6, 2)); // partitions
  for (let i = 0; i < 12; i++) list.push(line(0, i * 16, 220, i * 16, 3)); // envelope
  const { segs, meta } = build(list);
  const soft = classifyWallWeight(segs, meta, 1);
  const arr = [...soft];
  assert.ok(arr.slice(0, 300).some((v) => v), "the hatch class must soften");
  assert.ok(arr.slice(300).every((v) => !v), "no partition or envelope segment may soften");
});

t("a long light course crowded on BOTH sides softens; span-protect no longer fences the field", () => {
  // a whole-floor pattern draws courses as long as the room — span-protect
  // alone kept every course hard and fenced the flood inside one tile cell
  const list = [];
  for (let i = 0; i < 10; i++) list.push(line(0, 400 + i * 8, 200, 400 + i * 8, 3)); // heavy walls (a real class)
  for (let i = 1; i < 40; i++) list.push(line(0, i * 5, 200, i * 5, 1)); // long courses, 5px pitch
  for (let i = 0; i < 60; i++) list.push(line(10, 201 + i, 20, 201 + i, 1)); // short filler (median len)
  const { segs, meta } = build(list);
  const soft = classifyWallWeight(segs, meta, 1);
  const interior = [...soft].slice(10, 10 + 39).slice(1, -1);
  assert.ok(interior.every((v) => v), "interior courses (both-sided) must soften");
});

t("a wall face with parallels on ONE side only stays hard — the cavity autopsy", () => {
  // a sound wall: face line with stud/batt parallels on the cavity side only;
  // softening the face sent the flood into the wall cavity
  const list = [];
  for (let i = 0; i < 30; i++) list.push(line(10, 100 + i * 2, 190, 100 + i * 2, 1)); // cavity fill BELOW the face
  list.push(line(0, 98, 200, 98, 1));                                   // the face itself — clear above
  for (let i = 0; i < 40; i++) list.push(line(5, 300 + i * 4, 15, 300 + i * 4, 1)); // short filler
  const { segs, meta } = build([...list, ...walls(10, 3)]);
  const soft = classifyWallWeight(segs, meta, 1);
  assert.ok(!soft[30], "the one-sided face must stay hard");
});

// ── door chords ─────────────────────────────────────────────────────────────

const swing = (x, y, r) => line(x, y, x + r * 0.7, y - r * 0.7, 3, SEG_CURVE);

t("seals a gap between two collinear free ends with a swing nearby", () => {
  const { segs, meta } = build([
    line(0, 100, 80, 100, 3),        // wall, stops at the jamb
    line(116, 100, 200, 100, 3),     // resumes past the opening
    swing(80, 100, 30),
  ]);
  const out = synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60 });
  assert.equal(out.segs.length, 4, "exactly one chord");
  const [ax, ay, bx, by] = out.segs;
  assert.deepEqual([ax, ay, bx, by].map(Math.round), [80, 100, 116, 100]);
});

t("does NOT seal a gap that is wider than a door", () => {
  const { segs, meta } = build([
    line(0, 100, 80, 100, 3), line(300, 100, 400, 100, 3), swing(80, 100, 30),
  ]);
  assert.equal(synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60 }).segs.length, 0,
    "a 220 px opening is an opening; sealing it invents floor area");
});

t("does NOT stitch two free ends that face each other across a room", () => {
  // this is the alcove case: both ends are free and within door range, but
  // their walls are perpendicular to the gap, so the chord is not continuing
  // any wall line
  const { segs, meta } = build([
    line(80, 60, 80, 100, 3),        // wall running down, free end at (80,100)
    line(116, 60, 116, 100, 3),      // parallel wall, free end at (116,100)
    swing(80, 100, 30),
  ]);
  assert.equal(synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60 }).segs.length, 0,
    "collinearity is what separates a doorway from a 3-ft alcove");
});

t("does NOT seal without a swing arc unless explicitly asked", () => {
  const { segs, meta } = build([line(0, 100, 80, 100, 3), line(116, 100, 200, 100, 3)]);
  assert.equal(synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60 }).segs.length, 0);
  const aggressive = synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60, requireSwing: false });
  assert.equal(aggressive.segs.length, 4, "the aggressive tier closes door-width gaps regardless");
});

t("a chained joint is not a free end", () => {
  // three collinear pieces of one wall: the interior joints must not read as
  // jambs, or a dashed wall would sprout chords along its whole length
  const { segs, meta } = build([
    line(0, 100, 80, 100, 3), line(80, 100, 160, 100, 3), line(160, 100, 240, 100, 3),
    swing(80, 100, 30),
  ]);
  assert.equal(synthesizeDoorChords(segs, meta, 1, { minGapPx: 1, maxGapPx: 60 }).segs.length, 0);
});

t("synthesized chords are HARD ink at the jambs' pen weight", () => {
  const { segs, meta } = build([
    line(0, 100, 80, 100, 3), line(116, 100, 200, 100, 3), swing(80, 100, 30),
  ]);
  const out = synthesizeDoorChords(segs, meta, 1, { minGapPx: 18, maxGapPx: 60 });
  assert.equal(out.meta[0] & 0x0f, 0, "a chord is plain hard linework — no curve/clip/fill bits");
  assert.equal(out.meta[0] >> 4, 3, "it inherits the wall's pen weight");
});

// ── calibration gate ────────────────────────────────────────────────────────

t("no calibration means no synthesis — leaving the door open is the honest failure", () => {
  assert.equal(doorChordOpts(0), null);
  assert.equal(doorChordOpts(undefined), null);
  assert.equal(doorChordOpts(-1), null);
});

t("the door range converts feet to image px through the sheet calibration", () => {
  const upp = 1 / 18;                       // 1 image px = 1/18 ft
  const o = doorChordOpts(upp);
  assert.equal(o.minGapPx, DOOR_MIN_FT * 18);
  assert.equal(o.maxGapPx, DOOR_MAX_FT * 18);
});

// ── buildMask integration ───────────────────────────────────────────────────

t("buildMask reports how many chords it synthesized", () => {
  const { segs, meta } = build([
    line(0, 100, 80, 100, 3), line(116, 100, 200, 100, 3), swing(80, 100, 30),
  ]);
  const plain = buildMask(segs, 300, 200, 3000, meta);
  assert.equal(plain.chordCount, 0, "no door opts, no chords");
  const withDoors = buildMask(segs, 300, 200, 3000, meta, { doorChords: { minGapPx: 18, maxGapPx: 60 } });
  assert.equal(withDoors.chordCount, 1);
});

t("buildMask without meta is unchanged — the legacy path stays bit-identical", () => {
  const { segs } = build([...walls(12), ...hairlines(60)]);
  const a = buildMask(segs, 300, 200, 3000, null);
  const b = buildMask(segs, 300, 200, 3000, null, { doorChords: { minGapPx: 18, maxGapPx: 60 } });
  assert.equal(a.softCount, 0);
  assert.deepEqual(Array.from(a.mask), Array.from(b.mask));
});

t("wallWeight:false opts out", () => {
  const { segs, meta } = build([...walls(12), ...hairlines(60)]);
  const on = buildMask(segs, 300, 200, 3000, meta);
  const off = buildMask(segs, 300, 200, 3000, meta, { wallWeight: false });
  assert.ok(on.softCount > off.softCount);
});

console.log(`maskTiers: ${n} tests passed`);
