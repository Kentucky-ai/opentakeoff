// Sheet membranes on the roll engine (roll engine P7, lib/membranes.js). Hand-built geometry only —
// no client data in the repo. Every expected number is worked by hand in the comment beside it.
import assert from "node:assert/strict";
import {
  chainWallRuns, unwrapWallChain,
  MEMBRANE_PRESETS, membraneProfileFromPreset, membraneConfig, figureMembraneLayout, figureMembranePlans,
  membranePlanPayload, stockRollsFor, guessMembranePreset, membraneRowIdentity, profileRolls, ftIn,
  maxSplicesOf, spliceTreatmentOf, spliceLapFt, splicedStockRolls, membraneSpliceLine,
  spliceRuleOf, minPieceFtOf, splicedSolver, membranePreset,
} from "../frontend/src/lib/membranes.js";
import { computeRollLayout, computeLaneCount, figureRollPlans, stripCutLenFt } from "../frontend/src/lib/rollgoods.js";

let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };
const eq = (a, b, m) => { assert.deepEqual(a, b, m); n++; };
const near = (a, b, m, tol = 0.011) => { assert.ok(Math.abs(a - b) <= tol, `${m}: ${a} vs ${b}`); n++; };
const rect = (w, h, x = 0, y = 0) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }];
// P7/P8's cases were figured under D5-A/D6-B (least SF first, a splice wins on any saving). A profile
// minted from a preset since 2026-09-27 carries splice_rule "full_pieces"; the legacy rule is what a
// stored profile without the field keeps, so these cases pin it explicitly (the full-piece cases are
// below, on kerdiFP / ditraFP).
const kerdi = { ...membraneProfileFromPreset("kerdi_200"), splice_rule: "least_sf" };
const ditra = { ...membraneProfileFromPreset("ditra"), splice_rule: "least_sf" };
// the NEVER-SPLICED packing (max_splices_per_drop 0) — P7's original numbers, still a candidate
const kerdi0 = { ...kerdi, max_splices_per_drop: 0 };
const ditra0 = { ...ditra, max_splices_per_drop: 0 };
// no drop crosses more than one roll boundary, and every splice sits strictly inside its cut
const onePerDrop = (f) => f.layout.strips.every((s) => (s.splices || []).length <= 1
  && (s.splices || []).every((x) => x.atFt > 0 && x.atFt < stripCutLenFt(s)));
const rollsOf = (f) => f.rolls.map((x) => `${x.count}×${x.code}`).join(" ");

// ── presets: sizes from the Schluter price list (catalog descriptions), no price anywhere ────────
{
  const k = MEMBRANE_PRESETS.find((p) => p.key === "kerdi_200");
  eq(k.rolls.map((x) => x.sf), [54, 75, 108, 215, 323, 323, 646], "KERDI 200 nominal SF: 5/7/10/20/30 m at 3'3\", 15/30 m at 6'7\"");
  eq(k.rolls.map((x) => x.width_in), [39, 39, 39, 39, 39, 79, 79], "3'3\" = 39\", 6'7\" = 79\"");
  near(k.rolls[4].length_ft, 98.4167, "98'5\" = 98.4167 ft", 1e-4);
  ok(!JSON.stringify(MEMBRANE_PRESETS).match(/price|cost|\$/i), "presets are dollar-free");
  ok(!JSON.stringify(kerdi).match(/price|cost/i), "a minted profile is dollar-free");
  eq([kerdi.seam_treatment, kerdi.overlap_in, kerdi.band_at_walls], ["overlap", 2, true], "KERDI: 2\" laps, band at walls (D4-A)");
  eq([ditra.seam_treatment, ditra.overlap_in, ditra.band_at_walls], ["butt", 0, false], "DITRA: butt, no overlap, no band");
  // END SPLICES (D6-B): one per drop is the membrane preset default; KERDI laps it, DITRA butts it
  eq([kerdi.max_splices_per_drop, kerdi.splice_treatment, ditra.max_splices_per_drop, ditra.splice_treatment], [1, "lap", 1, "butt"], "preset splice defaults");
  ok(MEMBRANE_PRESETS.every((p) => ["lap", "butt"].includes(p.splice_treatment)), "every preset names its splice");
  eq([maxSplicesOf({ preset: "ditra" }), maxSplicesOf({ preset: "x" }), maxSplicesOf({}), maxSplicesOf({ preset: "x", max_splices_per_drop: 1 }),
    maxSplicesOf({ ...kerdi, max_splices_per_drop: 0 }), maxSplicesOf({ ...kerdi, max_splices_per_drop: 3 })], [1, 0, 0, 1, 0, 1],
    "unset reads 1 on a membrane preset, 0 on a custom sheet; >1 reads 1");
  eq([spliceTreatmentOf({ seam_treatment: "overlap" }), spliceTreatmentOf({ seam_treatment: "butt" }), spliceTreatmentOf({ seam_treatment: "butt_band" }),
    spliceTreatmentOf({ seam_treatment: "butt", splice_treatment: "butt_band" })], ["lap", "butt", "butt_band", "butt_band"], "splice follows the seams unless it says");
  near(spliceLapFt(kerdi), 2 / 12, "a KERDI lap splice adds 2\"", 1e-9);
  eq([spliceLapFt(ditra), spliceLapFt({ ...kerdi, splice_treatment: "butt_band" })], [0, 0], "a butt splice adds nothing");
  near(spliceLapFt({ seam_treatment: "butt", overlap_in: 0, splice_treatment: "lap" }), 2 / 12, "a lap splice on a 0\" profile laps Schluter's 2\"", 1e-9);
  eq(["Schluter KERDI 200 (323 SF roll)", "Schluter DITRA uncoupling membrane (54 SF roll)", "DITRA-HEAT-DUO-PS roll", "Schluter KERDI-BAND 5\"", "KERDI-DS", "Ditra XL"].map(guessMembranePreset),
    ["kerdi_200", "ditra", "ditra_heat_duo_ps", null, "kerdi_ds", "ditra_xl"], "row names read as presets (KERDI-BAND is not a sheet)");
  eq([ftIn(98 + 5 / 12), ftIn(16 + 5 / 12), ftIn(49 + 2.5 / 12), ftIn(23)], [`98'5"`, `16'5"`, `49'2½"`, `23'`], "ft-in labels");
  eq(profileRolls({ rolls: [{ width_in: 39, length_ft: 0 }, { width_in: 39, length_ft: 33 }] }).map((x) => x.sf), [107.25], "a bad size is dropped; a missing SF is width × length");
}

// ── config: seam allowance = overlap ÷ 2, no wall tuck, no pattern, least-area objective ────────
{
  const c = membraneConfig(kerdi, 39, 98.4167);
  eq([c.rollWidthFt, c.seamAllowanceIn, c.wallOverageIn, c.patternRepeatLengthIn, c.directionObjective], [3.25, 1, 0, 0, "area"], "KERDI config");
  eq(membraneConfig(ditra, 39, 45.75).seamAllowanceIn, 0, "butt seams carry no allowance");
  // lane capacity at 39" with 1" per seam edge and no wall: edge lanes 38", interior 37" (scope §3 P8 HAND)
  eq(computeLaneCount(382.08, 39, 1, 0), 11, "31.84 ft = 382.08\": n=10 holds 38·2 + 37·8 = 372 < 382.08; n=11 holds 409");
  eq(computeLaneCount(372, 39, 1, 0), 10, "372\" is exactly ten drops");
}

// ── the scope's HAND case: Liminal's 31'-10" × 10' wall, laid flat (P8 unwraps to exactly this) ──
{
  const items = [{ id: "w", name: "wall", ring: rect(31.84, 10), copies: 1 }];
  const f = figureMembraneLayout(items, kerdi0);
  eq(f.layout.directions.w, "ns", "11 vertical drops, not 4 horizontal courses");
  eq(f.layout.strips.length, 11, "11 drops × 10'");
  near(f.layout.strips.reduce((s, x) => s + stripCutLenFt(x), 0), 110, "110 LF of cut");
  eq(rollsOf(f), "1×KERDI200 1×KERDI200/7M", "98'5\" holds 9 drops, 23' holds the other 2");
  eq(f.orderSf, 398, "323 + 75 = 398 SF (the coverage row buys 2 × 323 = 646)");
  eq(f.widthIn, 39, "the 6'7\" roll (646 SF) loses");
  // SPLICED (the default): 110 LF on one endless roll + a 2" lap per splice. 66' + 23' + 23' = 112'
  // holds 110 + 2 × 2" = 110.33' → 215 + 75 + 75 = 365 SF (98'5" + 16'5" = 377; 5 × 23' = 375)
  const g = figureMembraneLayout(items, kerdi);
  eq(g.spliced, true, "the spliced cut wins");
  eq(rollsOf(g), "1×KERDI200/20M 2×KERDI200/7M", "66' + 2 × 23'");
  eq(g.orderSf, 365, "365 SF, not 398");
  eq(g.splices, 2, "two roll ends fall inside a drop");
  near(g.spliceLf, 6.5, "2 × the 39\" drop");
  ok(onePerDrop(g), "one splice per drop, strictly inside the cut");
  ok(g.layout.strips.every((s) => (s.splices || []).every((x) => Math.abs(x.lapFt - 2 / 12) < 1e-9)), "each splice laps 2\"");
  // the carpet objective (fewest lanes) on the same ring picks the 4 horizontal courses — the hook
  // is scoped to a membrane config and nothing else
  const carpetish = { ...membraneConfig(kerdi, 39, 98.4167) };
  delete carpetish.directionObjective;
  eq(computeRollLayout(items, carpetish).directions.w, "ew", "fewest lanes (4 < 11) would run it horizontally");
}

// ── STOCK ROLLS: the tail of a long pack re-nests on shorter rolls (98'5" + 66' + 23') ───────────
{
  // 36 pans 5' × 3': one 3'-wide lane each (fits the 3'3" roll), cut 5' — 180 LF of drops.
  // Packed on 98'5": 19 drops (95') + 17 drops (85') → 2 × 323 = 646 SF. The 17-drop tail re-nests
  // as 13 drops on a 66' (65') + 4 on a 23' (20') → 323 + 215 + 75 = 613 SF.
  const f = figureMembraneLayout([{ id: "p", name: "pan", ring: rect(5, 3), copies: 36 }], kerdi0);
  eq(f.layout.strips.length, 36, "one drop per pan");
  eq(rollsOf(f), "1×KERDI200 1×KERDI200/20M 1×KERDI200/7M", "98'5\" + 66' + 23'");
  eq(f.orderSf, 613, "613 SF — not 646");
  eq(f.rollCount, 3, "three rolls");
  // a drop never spans two rolls: every cut ends inside its own roll's pack length
  const L = f.packLenFt;
  ok(f.layout.strips.every((s) => (s.cutX - (s.rollIndex || 0) * L) + stripCutLenFt(s) <= L + 1e-6), "no cut crosses a roll end");
  eq([f.spliced, f.splices], [false, 0], "never spliced at max_splices_per_drop 0");
  // SPLICED: 180 LF continuous. 66' + 5 × 23' = 181' holds 180 + 5 × 2" = 180.83' → 215 + 5 × 75 =
  // 590 SF; 98'5" + 66' + 16'5" = 180.84' holds 180.33' but is 592 SF. Least SF first (D5-A): 590
  // on 6 rolls beats 592 on 3 — and 613 unspliced.
  const g = figureMembraneLayout([{ id: "p", name: "pan", ring: rect(5, 3), copies: 36 }], kerdi);
  eq(rollsOf(g), "1×KERDI200/20M 5×KERDI200/7M", "66' + 5 × 23'");
  eq([g.orderSf, g.rollCount, g.splices], [590, 6, 5], "590 SF, 6 rolls, 5 splices");
  ok(onePerDrop(g), "one splice per drop");
  eq(g.picks.reduce((m, p) => m + p.cuts, 0), 36 + 5, "per-roll cuts: every drop once, a spliced drop on both its rolls");
}
{
  // a drop longer than every stock length is never spliced: it takes whole longest rolls, flagged
  // (run forced E/W — under auto the 120' × 3' strip is laid as 37 short cross drops instead)
  const one = { preset: "x", seam_treatment: "overlap", overlap_in: 2, direction: "ew", rolls: [{ code: "R50", width_in: 39, length_ft: 50, sf: 162.5 }] };
  const f = figureMembraneLayout([{ id: "c", name: "corridor", ring: rect(120, 3), copies: 1 }], one);
  ok(f.oversize, "a 120' drop outruns a 50' roll → oversize");
  eq(f.rollCount, 3, "ceil(120 ÷ 50) = 3 rolls");
  eq(f.splices, 0, "a custom profile (no membrane preset) never splices unless it says so");
  // one splice allowed: a 90' drop is 50' + 40'2" (lapped 2") — two rolls, NOT oversize
  const g = figureMembraneLayout([{ id: "c", name: "corridor", ring: rect(90, 3), copies: 1 }], { ...one, max_splices_per_drop: 1 });
  eq([g.oversize, g.spliced, g.rollCount, g.splices], [false, true, 2, 1], "90' drop: one splice, two rolls — beats the oversize plan at the same SF");
  // …but the 120' drop would need TWO splices (50 + 50 + 20): still oversize, never a 2nd splice
  const h = figureMembraneLayout([{ id: "c", name: "corridor", ring: rect(120, 3), copies: 1 }], { ...one, max_splices_per_drop: 1 });
  eq([h.oversize, h.splices], [true, 0], "one splice per drop is the cap");
}
{
  // stockRollsFor on a hand-placed layout: two rolls packed at 45'9", used 40' and 12' → 45'9" + 16'5"
  const stock = profileRolls(ditra);
  const strips = [
    { cutX: 0, rollIndex: 0, runMin: 0, runMax: 40, laneMin: 0, laneMax: 3.25 },
    { cutX: 45.75, rollIndex: 1, runMin: 0, runMax: 12, laneMin: 0, laneMax: 3.25 },
  ];
  const st = stockRollsFor(strips, 45.75, stock);
  eq(st.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "1×DITRA150 1×DITRA5M", "each roll bought as the shortest that holds its cuts");
  eq(st.orderSf, 204, "150 + 54");
}

// ── DITRA: butt seams, no band unless banded ──────────────────────────────────────────────────
{
  // 12' × 10' room: N/S lanes across 12' = 3.25 × 3 + 2.25 → 4 drops × 10' = 40 LF; E/W lanes across
  // 10' → 4 drops × 12' = 48 LF. Least area runs N/S: 40 LF → one 45'9" roll (150 SF).
  const conds = [{ id: "c", finish_tag: "CT-1", flooring_type: "porcelain", multiplier: 1,
    buildup: [{ key: "d", role: "membrane", item: "DITRA", unit: "roll", roll_profile: ditra }] }];
  const rooms = [{ id: "r", condId: "c", name: "room", ring: rect(12, 10), areaSf: 120 }];
  const [p] = figureMembranePlans(conds, rooms);
  eq(p.directions.r, "ns", "runs the 10' way");
  eq(p.cuts, 4, "4 drops");
  eq(p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "1×DITRA150", "40 LF → one 45'9\" roll");
  eq(p.orderSf, 150, "150 SF");
  near(p.wastePct, 0.25, "150 ÷ 120 − 1 = 25%");
  eq([p.lapSeamLf, p.buttSeamLf], [0, 30], "3 butt seams × 10'");
  eq(p.bandLf, 0, "DITRA: no band — butt, not banded, no band at walls");
  eq([p.splices, p.spliceLf], [0, 0], "40 LF on 16'5\" rolls is 3 × 54 = 162 > 150: no splice buys less, so none is made");
  const banded = { ...ditra, seam_treatment: "butt_band" };
  const [q] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: banded }] }], rooms);
  eq(q.bandLf, 30, "butt + band: every butt seam banded");
  const walls = { ...banded, band_at_walls: true };
  const [w] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: walls }] }], rooms);
  eq(w.bandLf, 74, "30 LF of seams + 44 LF of perimeter");
}

// ── KERDI floor: laps are not banded; the floor/wall plane change is (D4-A) ─────────────────────
{
  // 8' × 9' floor: N/S lanes across 8' = 96" → 3 drops (38 + 37 + 21+1) × 9' = 27 LF; E/W across 9'
  // = 108" → 3 drops × 8' = 24 LF (less area). Two units: 6 drops × 8' = 48 LF. One 66' roll would
  // be 215 SF; packed on 33' (4 drops = 32') the 2-drop tail (16') re-nests on a 16'5" →
  // 108 + 54 = 162 SF. Laps: 2 seams × 8' per unit.
  const conds = [{ id: "k", finish_tag: "CT-2", flooring_type: "ceramic", multiplier: 2,
    buildup: [{ key: "m", role: "membrane", item: "Schluter KERDI 200", unit: "roll", roll_profile: kerdi }] }];
  const [p] = figureMembranePlans(conds, [{ id: "f", condId: "k", name: "floor", ring: rect(8, 9), areaSf: 72 }]);
  eq(p.directions.f, "ew", "runs the 8' way");
  eq(p.roomCopies, 2, "×2 nested, not multiplied");
  eq(p.cuts, 6, "3 drops × 2 units");
  near(p.cutLf, 48, "6 × 8'");
  eq(p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "1×KERDI200/10M 1×KERDI200/5M", "48 LF → 33' + 16'5\" (162 SF), not one 66' (215 SF)");
  eq(p.orderSf, 162, "108 + 54");
  near(p.netSf, 144, "72 × 2");
  eq([p.lapSeamLf, p.buttSeamLf], [32, 0], "2 lap seams × 8' × 2 units");
  eq(p.bandLf, 68, "perimeter 34' × 2 units; laps not banded");
  eq(p.bandLfByCond, { k: 68 }, "band LF per carrier condition");
  eq(p.splices, 0, "spliced 33' + 16'5\" ties at 162 SF on 2 rolls — the tie keeps the unspliced plan");
}

// ── grouping: family × row identity × profile; walls, pending rows and plain rows stay out ───────
{
  const row = { key: "m1", role: "membrane", item: "Schluter  KERDI 200", unit: "roll", roll_profile: kerdi };
  const conds = [
    { id: "a", finish_tag: "CT-2 — 1BR", family_id: "fam", multiplier: 3, buildup: [row] },
    { id: "b", finish_tag: "CT-2 — 2BR", family_id: "fam", multiplier: 2, buildup: [{ ...row, key: "m2", item: "schluter kerdi 200" }] },
    { id: "w", finish_tag: "WT-1", family_id: null, labor_class: "wall", multiplier: 1, buildup: [{ ...row, key: "m3" }] },
    { id: "p", finish_tag: "CT-3", multiplier: 1, buildup: [{ ...row, key: "m4", origin: { reviewed: false, op: "add" } }] },
    { id: "x", finish_tag: "CT-4", multiplier: 1, buildup: [{ key: "m5", role: "membrane", item: "Schluter KERDI 200 (coverage)", unit: "roll", coverage: 323 }] },
  ];
  const rooms = ["a", "b", "w", "p", "x"].map((c) => ({ id: `r-${c}`, condId: c, name: c, ring: rect(5, 3), areaSf: 15 }));
  const plans = figureMembranePlans(conds, rooms);
  eq(plans.length, 2, "the family's two twins nest as one plan; the wall-class face is its own (P8); pending-add and coverage rows stay out");
  const [p, wf] = plans;
  eq(wf.condIds, ["w"], "a wall-class region is a wall face on an elevation, laid as-is");
  eq(wf.perimeterLf, 0, "a wall face has no floor perimeter to band");
  eq(p.condIds, ["a", "b"], "both twins nest together");
  eq(p.roomCopies, 5, "3 + 2 units on the rolls");
  eq(p.rowKeyByCond, { a: "m1", b: "m2" }, "each twin's own row key");
  eq(membraneRowIdentity(row), membraneRowIdentity({ role: "membrane", item: "schluter kerdi 200" }), "identity = backend _row_identity");
  const pay = membranePlanPayload(p);
  eq(Object.keys(pay).sort(), ["band_lf", "band_lf_by_cond", "cond_ids", "cut_lf", "cuts", "item", "key", "lap_seam_lf", "net_sf", "order_lf", "order_sf",
    "perimeter_lf", "profiles", "role", "room_copies", "rolls", "rooms", "seam_treatment", "width_in", "butt_seam_lf",
    "max_splices_per_drop", "splice_treatment", "splices", "splice_lf", "splice_rule"].sort(), "payload fields (splice_rule: the profile states one)");
  ok(!JSON.stringify(pay).match(/price|cost|\$/i), "payload is dollar-free");
  eq(pay.profiles, { a: kerdi, b: kerdi }, "the profile each carrier was figured on (the commit's stale check)");
  // deterministic: the same input figures byte-identical
  eq(JSON.stringify(membranePlanPayload(figureMembranePlans(conds, rooms)[0])), JSON.stringify(pay), "deterministic");
}

// ── END SPLICES on the Liminal dog-wash floor (8'-7½" × 8'-11½", the P7 proof room) ───────────────
{
  // DITRA, E/W: 3 drops × 8.62' = 25.86 LF. Unspliced, a 16'5" roll holds one drop (two need 17.24'),
  // so 3 × 54 = 162 — the 45'9" roll (150) wins. Spliced (butt, no lap): two 16'5" rolls = 32.83' hold
  // 25.86' — the 2nd drop is butted 7.8' from its start → 2 × 54 = 108 SF, the coverage row's figure.
  const conds = [{ id: "d", finish_tag: "NON-SLIP", flooring_type: "porcelain", multiplier: 1,
    buildup: [{ key: "m", role: "membrane", item: "DITRA", unit: "roll", roll_profile: ditra }] }];
  const rooms = [{ id: "r", condId: "d", name: "dog wash", ring: rect(8.62, 8.96), areaSf: 77.24 }];
  const [p] = figureMembranePlans(conds, rooms);
  eq(p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "2×DITRA5M", "2 × 16'5\"");
  eq([p.orderSf, p.splices, p.spliceTreatment], [108, 1, "butt"], "108 SF, one butt splice");
  near(p.spliceLf, 3.25, "one 39\" drop");
  eq(p.bandLf, 0, "a DITRA butt splice is not banded");
  eq(membraneSpliceLine(p), "1 end splice · 3.25 LF butted, no band", "the splice line");
  const spl = p.layout.strips.find((s) => s.splices?.length);
  near(spl.splices[0].atFt, 16.42 - 8.62, "at 16'5\" − 8.62' = 7.8' from the cut's start", 0.011);
  const [q] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: ditra0 }] }], rooms);
  eq([q.orderSf, q.splices, q.maxSplices], [150, 0, 0], "max_splices_per_drop 0: the 45'9\" roll, as P7 figured it");
  eq(membraneSpliceLine(q), "no end splices (never spliced)", "the never-spliced line");
  // butt + band: the splice LF rides the band (seams stay unbanded — they butt)
  const bb = { ...ditra, splice_treatment: "butt_band" };
  const [r] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: bb }] }], rooms);
  near(r.bandLf, 3.25, "butt + band splice: 3.25 LF of band");
  eq(r.bandLfByCond, { d: 3.25 }, "on its carrier");
  eq(r.spliceLfByCond, { d: 3.25 }, "splice LF per carrier");
  const pay = membranePlanPayload(p);
  eq([pay.splices, pay.splice_lf, pay.splice_treatment, pay.max_splices_per_drop], [1, 3.25, "butt", 1], "payload carries the splices");
  eq(JSON.stringify(membranePlanPayload(figureMembranePlans(conds, rooms)[0])), JSON.stringify(pay), "spliced figure is deterministic");
}
{
  // splicedStockRolls on a hand-placed endless layout: drops [0,10] [10,30] (20') [30,35]; one 16'5"
  // stock size, lap 0. 35' needs 3 rolls either way. Boundary 16.42 splices the 20' drop (it can't
  // come off one roll); the 2nd roll could run to 32.83 and splice [30,35] too, but ending it at the
  // clean 30' costs the same 3 rolls with one splice fewer — the tie-break takes it.
  const stock = [{ code: "S", width_in: 39, length_ft: 16.42, sf: 54 }];
  const strips = [[0, 10], [10, 30], [30, 35]].map(([a, b], i) => ({ id: `s${i}`, cutX: a, runMin: 0, runMax: b - a, laneMin: 0, laneMax: 3.25 }));
  const st = splicedStockRolls(strips, stock, { lapFt: 0 });
  eq([st.rollCount, st.splices, st.boundaries], [3, 1, [16.42, 30]], "3 rolls, 1 splice: the 2nd roll ends clean at 30'");
  eq(strips.map((s) => s.rollIndex), [0, 0, 2], "each cut's roll is where it starts");
  eq(strips.map((s) => (s.splices || []).length), [0, 1, 0], "only the 20' drop is spliced");
  near(strips[1].splices[0].atFt, 6.42, "16.42 − 10 from its start");
  // a 40' drop on 16'5" rolls needs two splices → no spliced plan
  eq(splicedStockRolls([{ id: "x", cutX: 0, runMin: 0, runMax: 40, laneMin: 0, laneMax: 3.25 }], stock, { lapFt: 0 }), null, "never two splices on one drop");
}

// ── a membrane profile never touches a roll-goods plan ─────────────────────────────────────────
{
  const rs = { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 3, doorway_overage_in: 1, direction: "auto", price_unit: "sy" };
  const cpt = { id: "c", finish_tag: "CPT-1", flooring_type: "carpet", roll_setup: rs, multiplier: 1, buildup: [] };
  const rooms = [{ id: "r1", condId: "c", ring: rect(14, 20), areaSf: 280 }, { id: "r2", condId: "t", ring: rect(5, 3), areaSf: 15 }];
  const tile = { id: "t", finish_tag: "CT-1", flooring_type: "ceramic", multiplier: 1, buildup: [{ key: "k", role: "membrane", item: "KERDI", roll_profile: kerdi }] };
  const a = JSON.stringify(figureRollPlans([cpt], rooms).map((p) => [p.orderQty, p.layout.strips]));
  const b = JSON.stringify(figureRollPlans([cpt, tile], rooms).map((p) => [p.orderQty, p.layout.strips]));
  eq(a, b, "the carpet plan is byte-identical with a membrane row on the job");
  eq(figureMembranePlans([cpt], rooms), [], "a carpet condition figures no membrane plan");
}

// ── WALLS (P8): Surface runs unwrapped, chained, corners read off the floor region ─────────────
{
  // a 9' × 8' room, the wall traced from the door jamb around three corners to the far wall:
  // (9,3.2) → (9,0) → (0,0) → (0,8) → (9,8): 3.2 + 9 + 8 + 9 = 29.2 LF, 3 turns, the room inside.
  const floor = rect(9, 8);
  const run = { id: "r1", condId: "wt", sheet: "S1", name: "wall", heightFt: 10, areaSf: 292,
    pts: [{ x: 9, y: 3.2 }, { x: 9, y: 0 }, { x: 0, y: 0 }, { x: 0, y: 8 }, { x: 9, y: 8 }] };
  const [ch] = chainWallRuns([run]);
  const un = unwrapWallChain(ch, [floor]);
  near(un.lengthFt, 29.2, "unwrapped length");
  eq([un.inside, un.outside, un.unknown, un.faceFrom], [3, 0, 0, "floor"], "3 inside corners, the face read off the floor region");
  eq(unwrapWallChain(ch, []).faceFrom, "turns", "no floor region: a run turning 270° one way wraps a room on its turning side");
  // KERDI: across 29.2' = 350.4": n=9 holds 38·2 + 37·7 = 335 < 350.4 → 10 vertical drops × 10' = 100 LF.
  // NEVER SPLICED (max_splices_per_drop 0): on 98'5" rolls, 9 drops + a 1-drop tail on a 16'5" →
  // 323 + 54 = 377 SF. On 66' rolls: 6 drops (60') + a 4-drop tail (40') that re-nests as 23' + 23'
  // (2 drops each) → 215 + 75 + 75 = 365 SF. Least SF wins.
  const cond0 = { id: "wt", finish_tag: "WT-1", labor_class: "wall", multiplier: 1,
    buildup: [{ key: "k", role: "membrane", item: "Schluter KERDI 200", roll_profile: kerdi0 }] };
  const [p0] = figureMembranePlans([cond0], [], [run], { S1: [floor] });
  eq(p0.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "1×KERDI200/20M 2×KERDI200/7M", "never spliced: 66' + 2 × 23'");
  eq(p0.orderSf, 365, "215 + 75 + 75 (98'5\" + 16'5\" would be 377)");
  // SPLICED (the preset default, D6-B): 100 LF on one endless roll. 33' + 3 × 23' = 102' holds
  // 100 + 3 × 2" laps = 100.5' → 108 + 3 × 75 = 333 SF (66' + 23' + 16'5" = 344; 5 × 23' = 375)
  const cond = { ...cond0, buildup: [{ ...cond0.buildup[0], roll_profile: kerdi }] };
  const [p] = figureMembranePlans([cond], [], [run], { S1: [floor] });
  eq(p.cuts, 10, "10 vertical drops");
  eq(p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), "1×KERDI200/10M 3×KERDI200/7M", "33' + 3 × 23'");
  eq([p.orderSf, p.splices], [333, 3], "333 SF with three lapped end splices");
  ok(p.layout.strips.every((s) => (s.splices || []).length <= 1), "one splice per drop on a wall too");
  near(p.netSf, 292, "net = the run's own SF");
  eq([p.insideCorners, p.outsideCorners, p.unknownCorners], [3, 0, 0], "corner counts");
  near(p.bandLf, 59.2, "band: 3 inside corners × 10' + the 29.2' foot");
  const pay = membranePlanPayload(p);
  eq([pay.wall_lf, pay.inside_corners, pay.outside_corners], [29.2, 3, 0], "wall fields ride the payload");
  // ×2 units: corners and band double, drops nest on the same rolls
  const [p2] = figureMembranePlans([{ ...cond, multiplier: 2 }], [], [run], { S1: [floor] });
  eq([p2.cuts, p2.insideCorners], [20, 6], "×2 nested: 20 drops, 6 inside corners");
  near(p2.bandLf, 118.4, "band ×2");
  // a FLOOR membrane on the same sheet that bands its perimeter OWNS the plane change: the wall
  // bands only its inside corners, never the foot again
  const pan = { id: "fl", finish_tag: "CT-1", multiplier: 1, buildup: [{ key: "f", role: "membrane", item: "Schluter KERDI 200", roll_profile: kerdi }] };
  const both = figureMembranePlans([pan, cond], [{ id: "f1", condId: "fl", ring: floor, areaSf: 72, sheet: "S1" }], [run], { S1: [floor] });
  const wall = both.find((x) => x.condIds[0] === "wt"), fl = both.find((x) => x.condIds[0] === "fl");
  near(fl.bandLf, 34, "the floor bands its 34' perimeter");
  near(wall.bandLf, 30, "the wall bands its 3 inside corners × 10' only");
  eq(wall.floorLineLf, 0, "foot not banded twice");
}
{
  // a shower's left, back and right walls traced as three 2-point runs → one U chain,
  // 2 inside corners (the pan region says which side the tile is)
  const pan = rect(5, 3);
  const runs = [
    { id: "L", condId: "wt", sheet: "S", heightFt: 8, areaSf: 24, pts: [{ x: 0, y: 3 }, { x: 0, y: 0 }] },
    { id: "B", condId: "wt", sheet: "S", heightFt: 8, areaSf: 40, pts: [{ x: 0, y: 0 }, { x: 5, y: 0 }] },
    { id: "R", condId: "wt", sheet: "S", heightFt: 8, areaSf: 24, pts: [{ x: 5, y: 3 }, { x: 5, y: 0.1 }] },   // traced the other way, a tenth short
  ];
  const chains = chainWallRuns(runs);
  eq(chains.length, 1, "three runs sharing ends are one wall");
  eq(chains[0].runs.map((r) => r.id), ["L", "B", "R"], "in order around the shower");
  const un = unwrapWallChain(chains[0], [pan]);
  eq([un.inside, un.outside], [2, 0], "2 inside corners");
  near(un.lengthFt, 3 + 5 + 3, "11 LF of wall (ends joined within 3\")", 0.2);
  // no floor region and only 180° of turn: still a U → turns decide; a single L run cannot be told
  eq(unwrapWallChain(chains[0], []).faceFrom, "turns", "a U turns 180° one way");
  const [l] = chainWallRuns([{ id: "x", condId: "c", sheet: "S", heightFt: 8, pts: [{ x: 0, y: 4 }, { x: 0, y: 0 }, { x: 6, y: 0 }] }]);
  const ul = unwrapWallChain(l, []);
  eq([ul.inside, ul.outside, ul.unknown, ul.faceFrom], [0, 0, 1, "unknown"], "an L with no floor region: corner kind not guessed");
  const cond = { id: "c", finish_tag: "WT-2", multiplier: 1, buildup: [{ key: "k", role: "membrane", item: "KERDI", roll_profile: kerdi }] };
  const [p] = figureMembranePlans([cond], [], [{ id: "x", condId: "c", sheet: "S", heightFt: 8, areaSf: 80, pts: [{ x: 0, y: 4 }, { x: 0, y: 0 }, { x: 6, y: 0 }] }], {});
  eq(p.warnings.map((w) => w.code), ["corner_side_unknown"], "flagged on the plan");
  // an OUTSIDE corner: the wall wraps a column into the room — turning away from the face
  const room = rect(10, 10);
  const col = [{ x: 0, y: 4 }, { x: 2, y: 4 }, { x: 2, y: 6 }, { x: 0, y: 6 }];   // a pier on the left wall, into the room
  const [cc] = chainWallRuns([{ id: "c1", condId: "c", sheet: "S", heightFt: 8, pts: [{ x: 0, y: 0 }, ...col, { x: 0, y: 10 }] }]);
  const uc = unwrapWallChain(cc, [room]);
  eq([uc.inside, uc.outside], [2, 2], "a pier: 2 outside corners at its face, 2 inside where it meets the wall");
}

// ── FULL PIECES ("only when it saves a whole roll… we wouldn't typically install
// tiny pieces, we want to install as full as possible") ─────────────────────────────────────────────
const kerdiFP = membraneProfileFromPreset("kerdi_200");
const ditraFP = membraneProfileFromPreset("ditra");
{
  eq([kerdiFP.splice_rule, ditraFP.splice_rule], ["full_pieces", "full_pieces"], "a profile minted from a preset today lays full pieces");
  ok(MEMBRANE_PRESETS.every((p) => membraneProfileFromPreset(p.key).splice_rule === "full_pieces"), "every preset mints full_pieces");
  eq([spliceRuleOf({}), spliceRuleOf({ splice_rule: "least_sf" }), spliceRuleOf({ splice_rule: "full_pieces" }), spliceRuleOf({ splice_rule: "x" })],
    ["least_sf", "least_sf", "full_pieces", "least_sf"], "a stored profile that does not say keeps least SF (forward only)");
  // minimum piece: the roll's width (39" = 3.25'), unless the profile says
  eq([minPieceFtOf(kerdiFP, 39), minPieceFtOf({ ...kerdiFP, min_piece_in: 24 }, 39), minPieceFtOf({ min_piece_in: 0 }, 39)], [3.25, 2, 0], "min piece = roll width");
  // a legacy profile (no splice_rule) figures EXACTLY as the explicit least_sf one — byte-identical
  const { splice_rule: _drop, ...legacy } = kerdi;
  const items = [{ id: "p", name: "pan", ring: rect(5, 3), copies: 36 }];
  const figOf = (prof) => {
    const pay = membranePlanPayload(figureMembranePlans([{ id: "c", finish_tag: "T", multiplier: 36, buildup: [{ key: "m", role: "membrane", item: "K", roll_profile: prof }] }],
      [{ id: "p", condId: "c", name: "pan", ring: rect(5, 3), areaSf: 15 }])[0]);
    const { key, profiles, splice_rule, ...rest } = pay;
    return rest;
  };
  eq(figOf(legacy), figOf(kerdi), "legacy profile = least_sf, number for number (every payload field but the profile echo)");
  eq(figOf(legacy).order_sf, 590, "…the D6-B 590 SF");
  ok(!("splice_rule" in membranePlanPayload(figureMembranePlans([{ id: "c", finish_tag: "T", multiplier: 1, buildup: [{ key: "m", role: "membrane", item: "K", roll_profile: legacy }] }],
    [{ id: "p", condId: "c", name: "pan", ring: rect(5, 3), areaSf: 15 }])[0])), "a legacy profile's payload carries no new key");
  // The rule ("only when it saves a whole roll… install as full as possible"):
  //   (a) among ZERO-splice plans (any mix of stock lengths): FEWEST ROLLS, then least SF;
  //   (b) a spliced plan only when it uses FEWER rolls than (a) — then fewest splices, least SF,
  //       fewest short pieces.
  // 36 pans (5' drops, 180 LF): 2 × 98'5" hold every drop whole — 646 SF on 2 rolls. The least-SF
  // whole-piece mix (98'5" + 66' + 23' = 613 on 3) is a roll more; the least-SF splice (590) is 6
  // rolls. One roll can't hold 180 LF, so no splice can save a roll: 2 × 98'5" stand.
  const f = figureMembraneLayout(items, kerdiFP);
  eq([rollsOf(f), f.orderSf, f.rollCount, f.splices], ["2×KERDI200", 646, 2, 0], "36 pans: 2 × 98'5\" whole, fewest rolls");
  eq([f.fullPiece.rollCount, f.fullPiece.orderSf], [2, 646], "weighed against itself — nothing beat it");
  // Full pieces mix roll SIZES the one-length packing never tried (a pan-heavy shape): 44 pans
  // 5' × 3' = 44 drops of 5'. Packed on one length: 3 × 66' (13 drops each) + 33' (6) = 753 SF on 4
  // rolls. Cut only between whole drops: 98'5" (19 drops, 95') + 2 × 66' (13 each) holds 45 ≥ 44 —
  // 323 + 2 × 215 = 753 SF on 3 rolls, no splice. 2 rolls hold at most 2 × 19 = 38 drops.
  const p44 = figureMembraneLayout([{ id: "p", name: "pan", ring: rect(5, 3), copies: 44 }], kerdiFP);
  eq([rollsOf(p44), p44.orderSf, p44.rollCount, p44.splices], ["1×KERDI200 2×KERDI200/20M", 753, 3, 0], "44 pans: 98'5\" + 2 × 66', 3 rolls, whole drops");
  ok(p44.layout.strips.every((s) => !(s.splices || []).length), "no strip carries a splice");
  const p44old = figureMembraneLayout([{ id: "p", name: "pan", ring: rect(5, 3), copies: 44 }], kerdi0);
  eq([p44old.orderSf, p44old.rollCount], [753, 4], "the never-spliced packing P7 figured: 753 SF on 4 rolls");
  // the HAND wall (31'-10" × 10', 110 LF of drops): 2 rolls at the fewest; the least-SF 2-roll
  // whole plan is 98'5" + 23' = 398. The least-SF splice (66' + 2 × 23' = 365) takes 3 rolls.
  const g = figureMembraneLayout([{ id: "w", name: "wall", ring: rect(31.84, 10), copies: 1 }], kerdiFP);
  eq([rollsOf(g), g.orderSf, g.splices], ["1×KERDI200 1×KERDI200/7M", 398, 0], "HAND wall: full pieces, 2 rolls");
  // A king-wall shape (144 drops of 8'): 98'5" holds 12 drops whole, so 12 × 98'5" = 3,876 SF
  // on 12 rolls, 0 splices. The first cut of this rule took the least-SF whole plan (18 × 66' =
  // 3,870) as the baseline and spliced down to 13 rolls — 6 SF saved bought 6 splices and a roll.
  // Fewest rolls first: 11 rolls hold 1,082' < 1,152', so no splice can save a roll.
  const king = figureMembraneLayout([{ id: "k", name: "king", ring: rect(8, 3.2), copies: 144 }], kerdiFP);
  eq([rollsOf(king), king.orderSf, king.rollCount, king.splices], ["12×KERDI200", 3876, 12, 0], "KING shape: 12 × 98'5\", no splice");
  const kingLs = figureMembraneLayout([{ id: "k", name: "king", ring: rect(8, 3.2), copies: 144 }], kerdi);
  eq([rollsOf(kingLs), kingLs.orderSf, kingLs.rollCount, kingLs.splices], ["17×KERDI200/20M 1×KERDI200/10M", 3763, 18, 17], "…least SF (a legacy row) still splices 17 times");
}
{
  // The Liminal dog-wash floor (DITRA, 3 drops × 8.62' = 25.86 LF). Full pieces: ONE 45'9" roll
  // (150 SF) holds all three drops whole. The splice (2 × 16'5" = 108 SF) needs TWO rolls — it adds
  // a roll, so full pieces keep the 45'9" roll and the 42 SF of waste.
  const conds = [{ id: "d", finish_tag: "NON-SLIP", flooring_type: "porcelain", multiplier: 1,
    buildup: [{ key: "m", role: "membrane", item: "DITRA", unit: "roll", roll_profile: ditraFP }] }];
  const rooms = [{ id: "r", condId: "d", name: "dog wash", ring: rect(8.62, 8.96), areaSf: 77.24 }];
  const [p] = figureMembranePlans(conds, rooms);
  eq([p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), p.orderSf, p.splices, p.spliceRule], ["1×DITRA150", 150, 0, "full_pieces"], "1 × 45'9\", no splice");
  eq(membraneSpliceLine(p), "no end splices — full pieces (a splice would not take a roll off the order)", "the readout says why");
  eq(membranePlanPayload(p).full_piece, { order_sf: 150, roll_count: 1 }, "payload names the full-piece plan");
  eq(membranePlanPayload(p).splice_rule, "full_pieces", "payload names the rule");
  // Fewest rolls FIRST has a price: without the 45'9" size (16'5" and 98'5" stocked) the whole-piece
  // plan is ONE 98'5" roll (323 SF) — fewer rolls than 3 × 16'5" (162) and than the 2-roll splice
  // (108). Pinned so the trade is visible (flagged in the design note).
  const noMid = { ...ditraFP, rolls: ditraFP.rolls.filter((x) => x.code !== "DITRA150") };
  const [q1] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: noMid }] }], rooms);
  eq([q1.rolls.map((x) => `${x.count}×${x.code}`).join(" "), q1.orderSf, q1.splices], ["1×DITRA30M", 323, 0], "no 45'9\": one 98'5\" roll, whole drops");
  // Only 16'5" stocked: full pieces are 3 × 16'5" (one drop each, 162 SF) — the splice does it in
  // 2 × 16'5" = 108 SF: one roll fewer, so it is taken. Where it lands: the roll end at 16.42' would
  // leave a 0.82' tail of drop 2 on the next roll (a scrap); ending roll 1 at 17.24 − 3.25 = 13.99'
  // instead splices drop 2 at 5.37' from its start and leaves a 3'3" tail — same 2 rolls, same SF,
  // one splice, no short piece. That is the one.
  const only5 = { ...ditraFP, rolls: ditraFP.rolls.filter((x) => x.code === "DITRA5M") };
  const [q] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: only5 }] }], rooms);
  eq([q.rolls.map((x) => `${x.count}×${x.code}`).join(" "), q.orderSf, q.splices, q.shortPieces], ["2×DITRA5M", 108, 1, 0], "saves a roll → spliced, no short piece");
  eq(q.fullPiece, { orderSf: 162, rollCount: 3, rolls: [{ code: "DITRA5M", label: `3'3" × 16'5"`, sf: 54, count: 3 }], oversize: false }, "weighed against 3 × 16'5\"");
  const sp = q.layout.strips.find((s) => s.splices?.length);
  near(sp.splices[0].atFt, 17.24 - 3.25 - 8.62, "spliced 5.37' in: the tail is exactly one roll width", 0.02);
  ok(membraneSpliceLine(q).includes("saves 1 roll over full pieces (3 rolls, 162 SF)"), "the readout says what the splice saved");
  // the SAME profile on least SF splices at the roll end — the 0.82' scrap piece
  const [r] = figureMembranePlans([{ ...conds[0], buildup: [{ ...conds[0].buildup[0], roll_profile: { ...only5, splice_rule: "least_sf" } }] }], rooms);
  near(r.layout.strips.find((s) => s.splices?.length).splices[0].atFt, 16.42 - 8.62, "least SF: at the roll's end (7.8')", 0.02);
}
{
  // Equal roll counts keep the full pieces even when a splice buys less: stock 12' (12 SF) and 20'
  // (18 SF), three 7' drops (21'). Full pieces: the 20' takes two drops, a 12' the third = 30 SF on
  // 2 rolls. Spliced: 12' + 12' = 24' holds 21' = 24 SF, also 2 rolls — a size mix, not a roll off
  // the order. least_sf takes it; full_pieces does not. (Run forced E/W: each 7' × 3' room is one 7' drop.)
  const prof = (rule) => ({ preset: "", seam_treatment: "butt", overlap_in: 0, band_at_walls: false, edge_in: 0, direction: "ew",
    max_splices_per_drop: 1, splice_treatment: "butt", splice_rule: rule,
    rolls: [{ code: "A", width_in: 39, length_ft: 12, sf: 12 }, { code: "B", width_in: 39, length_ft: 20, sf: 18 }] });
  const items = [{ id: "x", name: "x", ring: rect(7, 3), copies: 3 }];
  const fp = figureMembraneLayout(items, prof("full_pieces"));
  eq([fp.orderSf, fp.rollCount, fp.splices], [30, 2, 0], "full pieces: 30 SF, 2 rolls, no splice");
  const ls = figureMembraneLayout(items, prof("least_sf"));
  eq([ls.orderSf, ls.rollCount, ls.splices], [24, 2, 1], "least SF: the splice wins on 6 SF");
}
{
  // (b)'s order inside the roll budget: FEWEST SPLICES before least SF. Stock 10' (10 SF) and 12'
  // (11 SF); four 7' drops [0,7] [7,14] [14,21] [21,28]. Zero splices: one drop per roll, 4 × 10' =
  // 40 SF. In 3 rolls: 3 × 10' = 30 SF splices drops 2 and 3; 10' + 12' + 10' = 31 SF ends roll 2
  // clean at 21' and splices drop 2 only. rank "splices" takes the 1-splice plan; rank "sf" the 2.
  const stock = [{ code: "A", width_in: 39, length_ft: 10, sf: 10 }, { code: "C", width_in: 39, length_ft: 12, sf: 11 }];
  const mk = () => [[0, 7], [7, 14], [14, 21], [21, 28]].map(([a, b], i) => ({ id: `s${i}`, cutX: a, runMin: 0, runMax: b - a, laneMin: 0, laneMax: 3.25 }));
  const z = splicedSolver(mk(), stock, { noSplice: true, rank: "rolls" }).plan();
  eq([z.orderSf, z.rollCount, z.splices], [40, 4, 0], "zero splices: 4 rolls");
  const bySf = splicedSolver(mk(), stock, { rank: "sf" }).plan(3);
  eq([bySf.orderSf, bySf.splices, bySf.boundaries], [30, 2, [10, 20]], "least SF in 3 rolls: 2 splices");
  const bySpl = splicedSolver(mk(), stock, { rank: "splices" }).plan(3);
  eq([bySpl.orderSf, bySpl.splices, bySpl.boundaries], [31, 1, [10, 21]], "fewest splices in 3 rolls: 1 splice, 1 SF more");
  let threw = false; try { splicedSolver(mk(), stock, { rank: "cheapest" }); } catch { threw = true; }
  ok(threw, "an unknown rank is refused, never read as a default");
}
{
  // Short pieces: on a tie in SF, rolls and splices the plan with FEWER pieces under the minimum wins
  // (hand-placed endless layout, one 16'5" stock size, butt): drops [0,8.62] [8.62,17.24]
  // [17.24,25.86]. At the roll end (16.42) drop 2 is cut 7.8 / 0.82 (one short piece); at 13.99 it is
  // 5.37 / 3.25 (none). Both are 2 rolls, 108 SF, 1 splice.
  const stock = [{ code: "S", width_in: 39, length_ft: 16 + 5 / 12, sf: 54 }];
  const mk = () => [[0, 8.62], [8.62, 17.24], [17.24, 25.86]].map(([a, b], i) => ({ id: `s${i}`, cutX: a, runMin: 0, runMax: b - a, laneMin: 0, laneMax: 3.25 }));
  const plain = splicedStockRolls(mk(), stock, { lapFt: 0 });
  eq([plain.rollCount, plain.splices], [2, 1], "no minimum: 2 rolls, 1 splice");
  near(plain.boundaries[0], 16.41, "…at the roll end", 0.011);
  const s2 = mk();
  const fp = splicedStockRolls(s2, stock, { lapFt: 0, minPieceFt: 3.25, longPieces: true });
  eq([fp.rollCount, fp.splices, fp.shortPieces], [2, 1, 0], "minimum 3.25': still 2 rolls, 1 splice, no short piece");
  near(fp.boundaries[0], 13.99, "…ending roll 1 at 13.99'", 0.011);
  // a budget below what the footage needs has no plan
  eq(splicedSolver(mk(), stock, { lapFt: 0 }).plan(1), null, "25.86' can't go on one 16'5\" roll");
}

// ── FLOOR PROTECTION on the same engine (sizes from accepted estimate rows) ────────────────────
{
  const hd = membranePreset("protexx_hd"), cp = membranePreset("protexx_cp");
  eq([hd.rolls[0].code, hd.rolls[0].width_in, hd.rolls[0].length_ft, hd.rolls[0].sf], ["TRAPSP-4238", 38, 100, 316.7], "ProTexx HD 38\" × 100' (PROT-1)");
  eq([cp.rolls[0].code, cp.rolls[0].width_in, cp.rolls[0].length_ft, cp.rolls[0].sf], ["TRAPCP-24200", 24, 200, 400], "ProTexx CP 24\" × 200' (PROT-2)");
  eq([hd.seam_treatment, hd.band_at_walls, cp.seam_treatment, cp.band_at_walls], ["butt", false, "butt", false], "butted and taped, never banded");
  eq([guessMembranePreset(`Traxx ProTexx HD 42mm surface protection 38" x 100' roll (TRAPSP-4238)`),
    guessMembranePreset(`Traxx ProTexx CP Carpet Mask 24" x 200' carpet film (TRAPCP-24200)`),
    guessMembranePreset("Traxx ProTexx MD Surface Protection"), guessMembranePreset("Floor protection (cardboard)")],
  ["protexx_hd", "protexx_cp", null, null], "HD and CP read as the stocked rolls; MD (the thinner rolls) and cardboard do not");
  // a 20' × 30' corridor under ProTexx HD: across 20' = 240" → 7 lanes of 38" × 30' = 210 LF; across
  // 30' = 360" → 10 lanes × 20' = 200 LF (less roll) → 10 drops of 20'; a 100' roll holds 5 → 2 rolls
  const conds = [{ id: "h", finish_tag: "LVT-1", flooring_type: "lvt", multiplier: 1,
    buildup: [{ key: "p", role: "protection", item: "Traxx ProTexx HD", unit: "roll", roll_profile: membraneProfileFromPreset("protexx_hd") }] }];
  const [p] = figureMembranePlans(conds, [{ id: "c", condId: "h", name: "corridor", ring: rect(20, 30), areaSf: 600 }]);
  eq([p.cuts, p.rolls.map((x) => `${x.count}×${x.code}`).join(" "), p.orderSf, p.splices, p.bandLf], [10, "2×TRAPSP-4238", 633.4, 0, 0], "10 drops × 20' on 2 rolls = 633.4 SF, no band");
  near(p.buttSeamLf, 9 * 20, "9 butt seams × 20' (taped)");
}

console.log(`test_membranes: ${n} ✓`);
