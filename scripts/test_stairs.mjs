// STAIR GEOMETRY (lib/stairs.js) — Tread's stairMetrics (N treads over N+1 risers,
// waterfall / Hollywood, landings as their own piece) with a nosing fix, measured off a
// flight drawn on the plan and counted from the plan's own note. Plain geometry; the one real
// string is the KIND of note a stair plan carries ("19T @11" = 17'-5"", "20R @ 6.85""), typed.
import assert from "node:assert/strict";
import { stairMetrics, flightRect, parseStairNote, parseStairWords, sumStairs, blankStair } from "../frontend/src/lib/stairs.js";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const rectFt = (w, h) => flightRect([[0, 0], [w, 0], [w, h], [0, h]]);

// ── Tread's measured stair: RPM "Stairs 3" (9 steps, 9" / 9", 37" wide) ─────────────────────
{
  const st = { kind: "flight", treads: 9, risers: 10, tread_in: 9, riser_in: 9, top_nosing: false, sides: ["wall", "wall"] };
  const m = stairMetrics(st, rectFt(9 * 9 / 12, 37 / 12));
  near(m.nosing_lf, 27.75, "nosing = 9 treads × 37\" = 27.75 LF (Tread billed 14.25, the runner run — the T1 fix)");
  near(m.stair_sf, 14.25 * 37 / 12, "the runner surface is still the 14.25-ft run (9 × 9\" + 10 risers × 9\") × 37\"");
  eq([m.treads, m.risers, m.steps], [9, 10, 10], "9 treads, 10 risers; steps = risers (the per-step labor count)");
  const top = stairMetrics({ ...st, top_nosing: true }, rectFt(9 * 9 / 12, 37 / 12));
  eq(top.nosing_count, 10, "with the top landing edge: one nosing per riser");
  const hw = stairMetrics({ ...st, hollywood: true }, rectFt(9 * 9 / 12, 37 / 12));
  near(hw.stair_sf - m.stair_sf, (9 * 2 / 12) * (37 / 12), "Hollywood: +2\" of carpet on every tread");
}

// ── a commercial flight read off the plan: the note, the rectangle, the check ────────────────
{
  const note = parseStairNote("19T @11\"= 17'-5\"  20R@ 6.85\"");
  eq([note.treads, note.tread_in, note.risers, note.riser_in], [19, 11, 20, 6.85], "19T @ 11\", 20R @ 6.85\"");
  near(note.run_ft, 17 + 5 / 12, "…= 17'-5\"");
  // a rotated dimension's words come off the text layer bottom-up
  eq(parseStairWords(["20R@", "6.85\"", "17'-5\"", "@11\"=", "19T"]).treads, 19, "rotated words, reversed");
  eq(parseStairWords(["19T", "@11\"=", "17'-5\"", "20R@", "6.85\""]).riser_in, 6.85, "…or in order");
  eq(parseStairNote("UP 20R").risers, 20, "UP 20R");
  eq(parseStairNote("18 TREADS @ 11\" 19 RISERS @ 6-3/4\"").riser_in, 6.75, "fractions");
  eq(parseStairNote("CORRIDOR B-108"), null, "no note → null, never a guess");
  const st = { ...blankStair(), treads: note.treads, risers: note.risers, tread_in: note.tread_in, riser_in: note.riser_in };
  const m = stairMetrics(st, rectFt(4 + 7 / 12, 17 + 5 / 12));   // drawn across first: the axis is found
  near(m.width_ft, 4.58, "clear width 4'-7\" (the rectangle's short side)");
  near(m.run_ft, 17.42, "run 17'-5\" matches the note");
  ok(!m.warnings.length, "no warnings when the drawing and the note agree");
  near(m.nosing_lf, 20 * (4 + 7 / 12), "20 nosings (19 treads + the landing edge) × 4'-7\"", 0.02);
  near(m.rise_ft, 20 * 6.85 / 12, "rise 11'-5\"");
  near(m.tread_sf, 19 * 11 / 12 * (4 + 7 / 12), "tread SF");
  near(m.riser_sf, 20 * 6.85 / 12 * (4 + 7 / 12), "riser SF");
  eq(m.stringer_lf, 0, "walls both sides, no skirts: no stringer finish");
  const open = stairMetrics({ ...st, sides: ["open", "wall"] }, rectFt(4 + 7 / 12, 17 + 5 / 12));
  near(open.stringer_lf, Math.hypot(19 * 11 / 12, 20 * 6.85 / 12), "an open side wraps its stringer: the slope length");
  const skirts = stairMetrics({ ...st, skirts: true }, rectFt(4 + 7 / 12, 17 + 5 / 12));
  eq(skirts.stringer_sides, 2, "skirts specified: both wall sides");
  const bad = stairMetrics(st, rectFt(4 + 7 / 12, 15));
  ok(bad.warnings.some((w) => w.code === "run_mismatch"), "a rectangle 2'-5\" short of the noted run is flagged");
  const none = stairMetrics(blankStair(), rectFt(4.5, 17));
  ok(none.warnings.some((w) => w.code === "no_count") && none.nosing_lf === 0, "no count → flagged, zero — never divided out of the drawn length");
  eq(stairMetrics({ ...blankStair(), treads: 18 }, rectFt(4.5, 16.5)).risers, 19, "treads only → risers = treads + 1");
}

// ── landings and the job sum ────────────────────────────────────────────────────────────────
{
  const land = stairMetrics({ kind: "landing" }, rectFt(10 + 7 / 12, 6 + 7 / 12));
  near(land.landing_sf, (10 + 7 / 12) * (6 + 7 / 12), "a landing is its own flat area");
  eq([land.steps, land.nosing_lf], [0, 0], "…no steps, no nosing (the flight arriving at it counts the edge)");
  const f = stairMetrics({ kind: "flight", treads: 19, risers: 20, tread_in: 11, riser_in: 6.85 }, rectFt(4.583, 17.417));
  const g = stairMetrics({ kind: "flight", treads: 18, risers: 19, tread_in: 11, riser_in: 6.73 }, rectFt(4.583, 16.5));
  const tot = sumStairs([{ m: f, copies: 8 }, { m: g, copies: 8 }]);
  eq([tot.treads, tot.risers, tot.steps], [296, 312, 312], "8 stairs × (19 + 18) treads = 296; risers 312");
  near(tot.nosing_lf, 312 * 4.583, "nosing 312 × 4'-7\"", 0.5);
}

// ── the ONE shape-quantity computer carries it: a rectangle with a stair block ─────────────
{
  const dims = { w: 1000, h: 1000 }, upp = 0.05;                // 50' sheet
  const s = { measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.1 + 4.583 / 50, 0.1], [0.1 + 4.583 / 50, 0.1 + 17.417 / 50], [0.1, 0.1 + 17.417 / 50]],
    stair: { kind: "flight", treads: 19, risers: 20, tread_in: 11, riser_in: 6.85 } };
  const c = computeShapeMetrics(s, dims, upp, { flooring_type: "stairs" });
  near(c.area_sf, 4.583 * 17.417, "the plan area is unchanged", 0.05);
  eq(c.stair.treads, 19, "computed.stair rides with it");
  near(c.stair.nosing_lf, 20 * 4.583, "…nosing", 0.02);
  eq(computeShapeMetrics({ ...s, stair: undefined }, dims, upp, {}).stair, undefined, "a plain region has no stair block");
}

console.log(`stairs: ${n} checks passed`);
