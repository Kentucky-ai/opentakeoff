// Roll engine P3 (01-roll-engine.md §3): DROP (progressive) and STAGGER (alternating) matches
// with a drop fraction, on the shipped whole-repeats cut model. Hand-built rooms, no client data.
// Run: node scripts/test_roll_drop.mjs   — exits non-zero on any failure.
import {
  patternLaneOffset, patternDropFraction, patternCutLenFt, patternMatchLabel, fractionLabel,
  computeRollLayout, rollConfigFromSetup, sumStripLengthsFt, figureRollPlans, rollReportRows, PATTERN_MATCHES,
} from "../frontend/src/lib/rollgoods.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const near = (a, b, e = 1e-6) => Math.abs(a - b) <= e;
const rect = (w, h) => [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }];
const R_IN = 140.6, R = R_IN / 12;   // a carpet's length repeat, 11.7167 ft
const CFG = { rollWidthFt: 12, rollLengthFt: 0, seamAllowanceIn: 2, wallOverageIn: 3, doorwayOverageIn: 1, direction: "ns",
  patternRepeatLengthIn: R_IN, patternRepeatWidthIn: 72, patternMatchScope: "all" };
const offsets = (match, f, n) => Array.from({ length: n }, (_, i) => Math.round(patternLaneOffset(match, f, i) * 1e6) / 1e6);

console.log("lane offsets (fractions of the length repeat)");
{
  ok(JSON.stringify(offsets("drop", 0.25, 6)) === "[0,0.25,0.5,0.75,0,0.25]", "quarter drop is progressive: 0, ¼, ½, ¾, 0, ¼", JSON.stringify(offsets("drop", 0.25, 6)));
  ok(JSON.stringify(offsets("drop", 1 / 3, 5)) === "[0,0.333333,0.666667,0,0.333333]", "third drop: 0, ⅓, ⅔, 0 …", JSON.stringify(offsets("drop", 1 / 3, 5)));
  ok(JSON.stringify(offsets("stagger", 0.25, 5)) === "[0,0.25,0,0.25,0]", "quarter stagger alternates: 0, ¼, 0, ¼ — the third drop back in line with the first");
  ok(JSON.stringify(offsets("half_drop", null, 4)) === "[0,0.5,0,0.5]", "half-drop: 0, ½, 0, ½ (unchanged)");
  ok(JSON.stringify(offsets("drop", 0.5, 4)) === "[0,0.5,0,0.5]" && JSON.stringify(offsets("stagger", 0.5, 4)) === "[0,0.5,0,0.5]", "drop ½ ≡ stagger ½ ≡ half-drop");
  ok(JSON.stringify(offsets("straight", 0.25, 3)) === "[0,0,0]", "straight ignores the fraction");
  ok(patternDropFraction(undefined) === 0.5 && patternDropFraction(0) === 0.5 && patternDropFraction(1) === 0.5 && patternDropFraction("0.25") === 0.25,
    "the fraction reads ½ when absent or out of (0, 1)");
  ok(PATTERN_MATCHES.join() === "straight,half_drop,drop,stagger", "matches: straight, half_drop, drop, stagger");
}

console.log("spec → config");
{
  const base = { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 3, doorway_overage_in: 1, direction: "auto", price_unit: "sy", pattern_repeat_length_in: R_IN };
  ok(rollConfigFromSetup({ ...base, pattern_match: "drop", pattern_drop_fraction: 0.25 }).patternMatch === "drop", "drop reads through");
  ok(rollConfigFromSetup({ ...base, pattern_match: "stagger" }).patternDropFraction === 0.5, "stagger without a fraction = ½");
  ok(rollConfigFromSetup({ ...base, pattern_match: "quarter_drop" }).patternMatch === "straight", "an unknown match reads straight (as before)");
  ok(rollConfigFromSetup({ ...base, pattern_match: "half_drop" }).patternMatch === "half_drop", "half_drop unchanged");
}

console.log("HAND — 3 drops of a 30-ft room (run 30.5 ft with 3\" tucks), R = 140.6\", every drop matched");
{
  // straight 3 × 3R; ¼ drop: lane 1 at +¼R still fits 3R (30.5 + 2.93 = 33.43 < 35.15), lane 2 at
  // +½R needs 4R (30.5 + 5.86 = 36.36); ¼ stagger: lanes 0, ¼, 0 → 3R each
  const lay = (match, f) => computeRollLayout([{ id: "r", ring: rect(30, 30) }], { ...CFG, patternMatch: match, patternDropFraction: f });
  const tot = (l) => sumStripLengthsFt(l.strips);
  const s = lay("straight"), q = lay("drop", 0.25), st = lay("stagger", 0.25), h = lay("half_drop"), t = lay("drop", 1 / 3);
  ok(s.strips.length === 3 && s.strips.every((x) => near(x.runMax - x.runMin, 30.5)), "3 lanes, run 30.5 ft");
  ok(near(tot(s), 9 * R, 1e-6), `straight: 9R = ${(9 * R).toFixed(2)} ft of cuts (105.45)`, String(tot(s)));
  ok(near(tot(q), 10 * R, 1e-6), `quarter drop: 3R + 3R + 4R = ${(10 * R).toFixed(2)} ft (117.17)`, String(tot(q)));
  ok(near(tot(st), 9 * R, 1e-6), "quarter stagger: 3R + 3R + 3R = 105.45 ft — the ¼ offset rides the straight drop's slack", String(tot(st)));
  ok(near(tot(h), 10 * R, 1e-6), "half-drop: 3R + 4R + 3R = 117.17 ft (unchanged)", String(tot(h)));
  ok(near(tot(t), 10 * R, 1e-6), "third drop: 3R + 3R + 4R = 117.17 ft", String(tot(t)));
  ok(q.strips[1].patternOffset === true && near(q.strips[1].patternOffsetFrac, 0.25) && near(q.strips[2].patternOffsetFrac, 0.5),
    "each offset lane carries its fraction");
  ok(!("patternOffsetFrac" in h.strips[1]) && h.strips[1].patternOffset === true, "half-drop strips carry exactly the fields they always did");
  ok(q.pattern.match === "drop" && q.pattern.dropFraction === 0.25 && st.pattern.match === "stagger" && !("dropFraction" in h.pattern),
    "the pattern block names the match and the fraction");
}

console.log("where a quarter stagger beats half-drop (32-ft run: straight slack 0.27R)");
{
  ok(near(patternCutLenFt(32, R_IN, 0.25), 3 * R) && near(patternCutLenFt(32, R_IN, true), 4 * R) && near(patternCutLenFt(32, R_IN, 0.5), 4 * R),
    "patternCutLenFt: +¼R fits 3R, +½R needs 4R (true ≡ 0.5)");
  const lay = (match, f) => sumStripLengthsFt(computeRollLayout([{ id: "r", ring: rect(30, 31.5) }], { ...CFG, patternMatch: match, patternDropFraction: f }).strips);
  ok(near(lay("stagger", 0.25), 9 * R) && near(lay("half_drop"), 10 * R), "3 lanes: ¼ stagger 9R vs half-drop 10R", `${lay("stagger", 0.25)} vs ${lay("half_drop")}`);
}

console.log("half-drop, drop ½ and stagger ½ are byte-identical layouts");
{
  const items = [{ id: "a", ring: rect(30, 30) }, { id: "b", ring: rect(20, 17) }, { id: "c", ring: rect(40, 12.5) }];
  const fp = (match, f) => JSON.stringify(computeRollLayout(items, { ...CFG, direction: "auto", patternMatch: match, patternDropFraction: f }).strips
    .map((s) => [s.id, s.runMin, s.runMax, s.laneMin, s.laneMax, s.cutX, s.cutY, s.patternExtraFt || 0, !!s.patternOffset]));
  ok(fp("half_drop") === fp("drop", 0.5) && fp("half_drop") === fp("stagger", 0.5), "strip for strip");
  ok(fp("drop", 0.25) !== fp("half_drop"), "and a quarter drop is not");
}

console.log("labels, plan, report row");
{
  ok(patternMatchLabel("drop", 0.25) === "¼ drop (progressive)" && patternMatchLabel("stagger", 1 / 3) === "⅓ stagger (alternating)"
    && patternMatchLabel("half_drop") === "half-drop" && patternMatchLabel("straight") === "straight", "readable match labels");
  ok(fractionLabel(0.2) === "0.2" && fractionLabel(0.75) === "¾", "odd fractions print as decimals");
  const rs = { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 3, doorway_overage_in: 1, direction: "ns", price_unit: "sy",
    pattern_repeat_length_in: R_IN, pattern_repeat_width_in: 72, pattern_match: "drop", pattern_drop_fraction: 0.25 };
  const [p] = figureRollPlans([{ id: "c", finish_tag: "CPT-Q", flooring_type: "carpet", roll_setup: rs }], [{ id: "r", condId: "c", ring: rect(30, 30), areaSf: 900 }]);
  const [row] = rollReportRows([p]);
  ok(row.pattern_match === "drop" && row.pattern_drop_fraction === 0.25, "the report row names drop and ¼");
  const [p2] = figureRollPlans([{ id: "c", finish_tag: "CPT-Q", flooring_type: "carpet", roll_setup: { ...rs, pattern_match: "half_drop" } }], [{ id: "r", condId: "c", ring: rect(30, 30), areaSf: 900 }]);
  ok(!("pattern_drop_fraction" in rollReportRows([p2])[0]), "a half-drop row is unchanged (no fraction column)");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall green");
