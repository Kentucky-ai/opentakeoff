// Node tests for the roll-goods layout engine (lib/rollgoods.js) — the original
// residential port shared by the commercial takeoff canvas (and, in Tread, the residential
// editor). Pure geometry over synthetic rings; pins the layout invariants and
// the dollar-free contract on roll_setup.
// Run: node scripts/test_rollgoods.mjs   — exits non-zero on any failure.
import {
  computeRollLayout, layoutRingStrips, rollCutNumbers, rollLayoutOrderLengthFt,
  rollLayoutRollCount, isRollType, defaultRollSetup, rollQtyForUnit,
  ROLL_FLOORING_TYPES, rollReportRows, seamLfForStrips, sumStripLengthsFt,
  patternCutLenFt, patternWarnings, rollConfigFromSetup, stripCutLenFt,
  figureRollPlans, rollPlanPayload, applyPatternRepeat,
  ringBands, centeredMode, moveStripWithCollision, PATTERN_MATCH_SCOPES,
  rollWidthFromText, rollWidthFromItem, rollWidthSource,
} from "../frontend/src/lib/rollgoods.js";
import { buildupRowQty, orderReport } from "../frontend/src/lib/totals.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// rectangular room ring, feet, {x,y} points
const rect = (w, h) => [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }];
const CFG = { rollWidthFt: 12, rollLengthFt: 0, seamAllowanceIn: 2, wallOverageIn: 3, doorwayOverageIn: 1, direction: "auto" };

console.log("roll types");
ok(ROLL_FLOORING_TYPES.join() === "carpet,sheet_vinyl,rubber", "roll goods = carpet, sheet vinyl, rubber");
ok(isRollType("carpet") && !isRollType("carpet_tile") && !isRollType("lvt"), "carpet tile and LVT are NOT roll goods");

console.log("dollar-free contract");
const rs = defaultRollSetup("carpet");
ok(!("roll_price" in rs), "roll_setup carries NO price field", JSON.stringify(rs));
ok(rs.price_unit === "sy" && defaultRollSetup("sheet_vinyl").price_unit === "sf", "carpet sells per SY, vinyl per SF");
ok(rs.roll_width_ft === 12, "12' roll default");

console.log("layout — single-drop room (10×13, one lane)");
{
  const layout = computeRollLayout([{ ring: rect(10, 13) }], CFG);
  ok(layout.strips.length === 1, "one strip for a room narrower than the roll", `got ${layout.strips.length}`);
  const orderFt = rollLayoutOrderLengthFt(layout.strips);
  ok(orderFt >= 13 && orderFt < 15, "order length ≈ room length + overage", `got ${orderFt}`);
}

console.log("layout — seamed room (20×30 under a 12' roll)");
{
  const layout = computeRollLayout([{ ring: rect(20, 30) }], CFG);
  ok(layout.strips.length >= 2, "a 20' span under a 12' roll needs a seam", `got ${layout.strips.length}`);
  ok(layout.strips.every((s) => s.laneMax - s.laneMin <= CFG.rollWidthFt + 1e-6),
    "no cut ever wider than the roll (hard invariant)");
  const ns = computeRollLayout([{ ring: rect(20, 30) }], { ...CFG, direction: "ns" });
  const ew = computeRollLayout([{ ring: rect(20, 30) }], { ...CFG, direction: "ew" });
  const auto = rollLayoutOrderLengthFt(layout.strips);
  ok(auto <= Math.max(rollLayoutOrderLengthFt(ns.strips), rollLayoutOrderLengthFt(ew.strips)) + 1e-6,
    "auto direction never orders more than the worse fixed direction");
}

console.log("multi-roll + numbering");
{
  const layout = computeRollLayout([{ ring: rect(11, 40) }], { ...CFG, rollLengthFt: 25 });
  ok(rollLayoutRollCount(layout.strips) >= 2, "40' of cuts on 25' rolls needs a second roll");
  const nums = rollCutNumbers(layout.strips);   // Map: strip id → 1-based cut number
  ok(nums.size === layout.strips.length && layout.strips.every((s) => nums.get(s.id) >= 1),
    "every cut gets a number");
}

console.log("unit conversion");
ok(rollQtyForUnit(90, 12, "sy") === 120, "90 lf of 12' roll = 120 SY");
ok(rollQtyForUnit(90, 12, "sf") === 1080, "90 lf of 12' roll = 1080 SF");
ok(rollQtyForUnit(90, 12, "lf") === 90, "lf passes through");

console.log("degenerate input");
ok(layoutRingStrips({ ring: null }, "ns", CFG).length === 0, "null ring → no strips");
ok(computeRollLayout([], CFG).strips.length === 0, "no rooms → no strips");


// ── rollReportRows (the report seam, port of OT #136) — one row per PLAN ─────
{
  const conds = [
    { id: "cpt", finish_tag: "CPT-1", flooring_type: "carpet", multiplier: 3, roll_setup: { ...defaultRollSetup("carpet") } },
    { id: "vct", finish_tag: "VCT-1", flooring_type: "vct" },              // not a roll type
    { id: "sv", finish_tag: "SV-1", flooring_type: "sheet_vinyl" },        // roll type, nothing traced
  ];
  const rooms = [{ id: "r1", condId: "cpt", ring: rect(5, 13), areaSf: 65 }, { id: "r2", condId: "vct", ring: rect(5, 13), areaSf: 65 }];
  const plans = figureRollPlans(conds, rooms);
  const rows = rollReportRows(plans);
  ok(plans.length === 1 && rows.length === 1, "only traced roll conditions figure a plan / emit a row");
  const r = rows[0], p = plans[0];
  ok(r.finish_tag === "CPT-1" && r.condition_id === "cpt" && r.units === 3, "the row names its anchor condition and the units nested");
  ok(Math.abs(r.order_lf - p.orderLf) < 1e-9 && Math.abs(r.order_lf - 2 * 13.5) < 1e-9, "×N is NESTED, not multiplied: three 5.5-ft-wide cuts pair up across the 12-ft roll → 27 ft, not 3 × 13.5");
  ok(r.order_unit === "sy" && Math.abs(r.order_qty - p.orderLf * 12 / 9) < 0.01, "order qty in the sell unit");
  ok(Math.abs(r.net_qty - 65 * 3 / 9) < 0.01, "net rides beside it, ×N like the commit");
  ok(!/price|cost|\$/i.test(JSON.stringify(rows)), "quantities only — no dollars, ever");
  ok(rollReportRows(null).length === 0 && rollReportRows([]).length === 0, "empty inputs → empty rows");
  ok(Math.abs(p.orderLf * 12 - Math.ceil(p.orderFt * 12 - 1e-6)) < 1e-9, "order rounds up to the inch");
}

// ── seam LF: what a weld rod / seam tape is bought by ────────────────────────
// Not a factor off the area — a property of the figured CUT LAYOUT. A 14-ft room off a 12-ft
// roll seams once down its length; the same area as two 7-ft rooms seams not at all.
{
  const rs = { ...defaultRollSetup("sheet_vinyl") };          // 12-ft roll, 2" seam, 3" wall
  const cfg = { rollWidthFt: rs.roll_width_ft, rollLengthFt: 0, seamAllowanceIn: rs.seam_allowance_in,
                wallOverageIn: rs.wall_overage_in, doorwayOverageIn: rs.doorway_overage_in, direction: "ns" };
  const rect = (w, h) => [{ x: 0, y: 0 }, { x: w, y: 0 }, { x: w, y: h }, { x: 0, y: h }];

  // one lane → no seam
  const narrow = computeRollLayout([{ id: "s1", ring: rect(10, 20) }], cfg);
  ok(narrow.strips.length === 1, "a 10-ft room fits one 12-ft lane");
  ok(seamLfForStrips(narrow.strips) === 0, "one lane seams nowhere");

  // two lanes down a 30-ft run → ONE seam the length of the room (not the overage-expanded cut)
  const wide = computeRollLayout([{ id: "s2", ring: rect(20, 30) }], cfg);
  ok(wide.strips.length === 2, "a 20-ft room needs two lanes");
  const seam = seamLfForStrips(wide.strips);
  ok(Math.abs(seam - 30) < 0.01, `one seam runs the room's 30 ft (got ${seam})`);
  ok(seam < sumStripLengthsFt(wide.strips), "and it is NOT the cut length — the tuck is excluded");

  // three lanes → two seams
  const wider = computeRollLayout([{ id: "s3", ring: rect(32, 30) }], cfg);
  ok(wider.strips.length === 3, "a 32-ft room needs three lanes");
  ok(Math.abs(seamLfForStrips(wider.strips) - 60) < 0.01, "n lanes → n-1 seams");

  // the same area as separate rooms welds nothing: two rooms meet at a threshold, not a weld
  const split = computeRollLayout([{ id: "a", ring: rect(10, 30) }, { id: "b", ring: rect(10, 30) }], cfg);
  ok(seamLfForStrips(split.strips) === 0, "cross-ROOM adjacency is a threshold, never a seam");

  ok(seamLfForStrips([]) === 0 && seamLfForStrips(null) === 0, "empty/absent layout → 0");
}

// ── pattern repeat (patterned broadloom, 2026-09-24) ─────────────────────────
// Spec sheet: "Pattern Rpt: 72"W x 140.6"L" on a 12' roll. Every drop is cut to a
// WHOLE number of length repeats so adjacent drops match; half-drop offsets
// alternate drops by R/2 BEFORE rounding; a width repeat that does not divide the
// roll width is flagged, never silently ignored. 0 / absent = plain goods.
const approx = (a, b, eps = 1e-6) => Math.abs(a - b) < eps;
const R_IN = 140.6, R_FT = 140.6 / 12;                          // 11.716667 ft

console.log("pattern repeat — (a) no repeat = byte-identical to the plain engine");
{
  // GOLDEN: origin/main's engine (pre-pattern, 3f6ad40) over this exact scenario set,
  // fingerprinted [id, lane, laneCount, runMin, runMax, laneMin, laneMax, cutX, cutY,
  // rollIndex, overRoll] to 1e-6. Any drift in the plain path fails here.
  const GOLDEN = {"single 10x13":{"direction":"ns","totalLinearFt":13.5,"orderFt":13.5,"seamLf":0,"strips":[["a:0",0,1,-0.25,13.25,-0.25,10.25,0,0,0,false]]},"seamed 20x30 auto":{"direction":"ns","totalLinearFt":61,"orderFt":61,"seamLf":30,"strips":[["b:0",0,2,-0.25,30.25,-0.25,11.75,0,0,0,false],["b:1",1,2,-0.25,30.25,11.416667,20.25,30.5,0,0,false]]},"seamed 20x30 ns":{"direction":"ns","totalLinearFt":61,"orderFt":61,"seamLf":30,"strips":[["b:0",0,2,-0.25,30.25,-0.25,11.75,0,0,0,false],["b:1",1,2,-0.25,30.25,11.416667,20.25,30.5,0,0,false]]},"seamed 20x30 ew":{"direction":"ew","totalLinearFt":61.5,"orderFt":61.5,"seamLf":40,"strips":[["b:0",0,3,-0.25,20.25,-0.25,11.75,0,0,0,false],["b:1",1,3,-0.25,20.25,11.416667,23.416667,20.5,0,0,false],["b:2",2,3,-0.25,20.25,23.083333,30.25,41,0,0,false]]},"L-shape 15ft roll":{"direction":"ns","totalLinearFt":48,"orderFt":48,"seamLf":14,"strips":[["l:0",0,2,-0.25,33.25,-0.25,14.75,0,0,0,false],["l:1",1,2,-0.25,14.25,14.416667,26.25,33.5,0,0,false]]},"door at edge":{"direction":"ew","totalLinearFt":29.166667,"orderFt":29.166667,"seamLf":14,"strips":[["d:0",0,2,-0.333333,14.25,-0.333333,11.666667,0,0,0,false],["d:1",1,2,-0.333333,14.25,11.416667,22.25,14.583333,0,0,false]]},"two rooms 25ft rolls":{"direction":"ns","totalLinearFt":50,"orderFt":65.5,"seamLf":0,"strips":[["r1:0",0,1,-0.25,40.25,-0.25,11.25,25,0.25,1,true],["r2:0",0,1,-0.25,9.25,19.75,27.25,0,0,0,false]]},"overrides seq+run":{"direction":"ns","totalLinearFt":63.5,"orderFt":63.5,"seamLf":36,"strips":[["o:0",0,3,-0.25,18.25,-0.25,11.75,26.5,0,0,false],["o:1",1,3,-1,19,11.416667,23.416667,0,0,0,false],["o:2",2,3,-0.25,18.25,23.083333,30.25,45,0,0,false],["p:0",0,1,-0.25,6.25,39.75,45.25,20,0,0,false]]}};
  const rectAt = (w, h, x = 0, y = 0) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }];
  const Lring = [{ x: 0, y: 0 }, { x: 26, y: 0 }, { x: 26, y: 14 }, { x: 11, y: 14 }, { x: 11, y: 33 }, { x: 0, y: 33 }];
  const scen = [
    ["single 10x13", [{ id: "a", ring: rectAt(10, 13) }], CFG, {}],
    ["seamed 20x30 auto", [{ id: "b", ring: rectAt(20, 30) }], CFG, {}],
    ["seamed 20x30 ns", [{ id: "b", ring: rectAt(20, 30) }], { ...CFG, direction: "ns" }, {}],
    ["seamed 20x30 ew", [{ id: "b", ring: rectAt(20, 30) }], { ...CFG, direction: "ew" }, {}],
    ["L-shape 15ft roll", [{ id: "l", ring: Lring }], { ...CFG, rollWidthFt: 15 }, {}],
    ["door at edge", [{ id: "d", ring: rectAt(14, 22), hasDoorAtEdge: (i) => i === 0 || i === 3 }], CFG, {}],
    ["two rooms 25ft rolls", [{ id: "r1", ring: rectAt(11, 40) }, { id: "r2", ring: rectAt(7, 9, 20, 0) }], { ...CFG, rollLengthFt: 25 }, {}],
    ["overrides seq+run", [{ id: "o", ring: rectAt(30, 18) }, { id: "p", ring: rectAt(5, 6, 40, 0) }], { ...CFG, direction: "ns" },
      { "o:1": { laneCount: 3, seq: 0, runMin: -1, runMax: 19 }, "p:0": { laneCount: 1, seq: 1 } }],
  ];
  const r6 = (v) => (v == null ? null : Math.round(v * 1e6) / 1e6);
  const print = (lay) => ({
    direction: lay.direction, totalLinearFt: r6(lay.totalLinearFt),
    orderFt: r6(rollLayoutOrderLengthFt(lay.strips)), seamLf: seamLfForStrips(lay.strips),
    strips: lay.strips.map((s) => [s.id, s.laneIndex, s.laneCount, r6(s.runMin), r6(s.runMax), r6(s.laneMin), r6(s.laneMax), r6(s.cutX), r6(s.cutY), s.rollIndex, !!s.overRoll]),
  });
  // three spellings of "no repeat": the old config (no pattern keys), explicit 0,
  // and a pre-pattern stored spec read through rollConfigFromSetup
  for (const [name, items, cfg, ov] of scen) {
    const legacy = JSON.stringify(print(computeRollLayout(items, cfg, ov)));
    const zero = JSON.stringify(print(computeRollLayout(items, { ...cfg, patternRepeatLengthIn: 0, patternRepeatWidthIn: 0, patternMatch: "half_drop" }, ov)));
    const oldSpec = { roll_width_ft: cfg.rollWidthFt, roll_length_ft: cfg.rollLengthFt, seam_allowance_in: cfg.seamAllowanceIn,
      wall_overage_in: cfg.wallOverageIn, doorway_overage_in: cfg.doorwayOverageIn, direction: cfg.direction, price_unit: "sy" };
    const viaSpec = JSON.stringify(print(computeRollLayout(items, rollConfigFromSetup(oldSpec), ov)));
    const want = JSON.stringify(GOLDEN[name]);
    ok(legacy === want && zero === want && viaSpec === want, `${name}: identical to the pre-pattern engine`,
      `\n    want ${want}\n    got  ${legacy}\n    zero ${zero}`);
  }
  const plain = computeRollLayout([{ id: "b", ring: rect(20, 30) }], CFG);
  ok(!plain.pattern && Array.isArray(plain.warnings) && plain.warnings.length === 0, "no repeat → no pattern block, no warnings");
  ok(plain.strips.every((s) => !("patternExtraFt" in s)), "no repeat → strips carry no pattern fields");
  const d = defaultRollSetup("carpet");
  ok(d.pattern_repeat_length_in === 0 && d.pattern_repeat_width_in === 0 && d.pattern_match === "straight",
    "defaultRollSetup mints a plain spec (0 / 0 / straight)");
  const rows = rollReportRows(figureRollPlans([{ id: "c", finish_tag: "CPT-1", flooring_type: "carpet", roll_setup: d }],
    [{ id: "s", condId: "c", ring: rect(20, 30), areaSf: 600 }]));
  ok(!Object.keys(rows[0]).some((k) => k.startsWith("pattern")), "plain spec → report row unchanged (no pattern keys)");
}

console.log("pattern repeat — (b) 30-ft room, 12' goods, 140.6\" repeat → 3 repeats = 35.15 ft a drop");
{
  const cfg = { ...CFG, direction: "ns", patternRepeatLengthIn: R_IN, patternRepeatWidthIn: 72, patternMatch: "straight" };
  ok(approx(patternCutLenFt(30.5, R_IN), 3 * R_FT) && approx(3 * R_FT, 35.15), "30.5-ft run (30 ft + 3\" tucks) → 3 × 11.7167 = 35.15 ft");
  ok(approx(patternCutLenFt(2 * R_FT, R_IN), 2 * R_FT), "a run of exactly 2 repeats stays 2 (no phantom third)");
  ok(patternCutLenFt(30.5, 0) === 30.5, "repeat 0 → the run unchanged");

  // one drop: 10×30 room
  const one = computeRollLayout([{ id: "n", ring: rect(10, 30) }], cfg);
  ok(one.strips.length === 1 && approx(stripCutLenFt(one.strips[0]), 35.15), "one-drop room cuts 35.15 ft");
  ok(approx(one.strips[0].runMax - one.strips[0].runMin, 30.5), "the FLOOR footprint is untouched (runMin/runMax = 30.5 ft)");
  ok(one.strips[0].patternRepeats === 3 && approx(one.strips[0].patternExtraFt, 35.15 - 30.5), "3 repeats; 4.65 ft is pattern waste");
  ok(approx(one.pattern.orderFt, 35.15) && approx(one.pattern.plainOrderFt, 30.5) && approx(one.pattern.extraFt, 4.65),
    "order 35.15 ft vs 30.5 ft plain → +4.65 ft");
  ok(approx(rollQtyForUnit(one.pattern.extraFt, 12, "sy"), 6.2), "+4.65 ft of 12' goods = +6.2 SY attributable to the match");

  // two drops: 20×30 room — the seam LF is the room's, not the pattern's
  const two = computeRollLayout([{ id: "w", ring: rect(20, 30) }], cfg);
  ok(two.strips.length === 2 && two.strips.every((s) => approx(stripCutLenFt(s), 35.15)), "both drops round up to 35.15 ft");
  ok(approx(rollLayoutOrderLengthFt(two.strips), 70.3), `order 70.3 ft (got ${rollLayoutOrderLengthFt(two.strips)})`);
  ok(approx(two.pattern.plainOrderFt, 61) && approx(two.pattern.extraFt, 9.3), "plain 61 ft → pattern +9.3 ft");
  ok(approx(rollQtyForUnit(70.3, 12, "sy"), 93.7333, 1e-3) && approx(rollQtyForUnit(9.3, 12, "sy"), 12.4),
    "93.73 SY ordered, 12.4 SY of it is pattern match");
  ok(Math.abs(seamLfForStrips(two.strips) - 30) < 0.01, "seam LF unchanged — 30 ft down the room, pattern never lengthens a seam");
  ok(two.strips.every((s) => approx((s.cutX / R_FT) - Math.round(s.cutX / R_FT), 0)), "every cut starts on a repeat boundary of the roll");

  // a hand-edited cut (overrides) rounds too
  const edited = computeRollLayout([{ id: "w", ring: rect(20, 30) }], cfg, { "w:0": { laneCount: 2, runMin: -0.25, runMax: 36 } });
  const e0 = edited.strips.find((s) => s.id === "w:0");
  ok(approx(stripCutLenFt(e0), 4 * R_FT), "a hand-lengthened 36.25-ft cut rounds to 4 repeats (46.87 ft)");

  // report row carries the repeat and the extra the match adds to the plan's order
  const rs = { ...defaultRollSetup("carpet"), direction: "ns", pattern_repeat_length_in: R_IN, pattern_repeat_width_in: 72 };
  const row = rollReportRows(figureRollPlans([{ id: "c", finish_tag: "CPT-1", flooring_type: "carpet", roll_setup: rs }],
    [{ id: "w", condId: "c", ring: rect(20, 30), areaSf: 600 }]))[0];
  ok(row.pattern_repeat_length_in === R_IN && row.pattern_match === "straight" && row.pattern_match_scope === "all", "report row names the repeat + match + scope");
  ok(approx(row.pattern_extra_lf, Math.round((Math.ceil(70.3 * 12 - 1e-6) / 12 - 61) * 100) / 100), "report pattern_extra_lf = order − plain");
  ok(!/price|cost|\$/i.test(JSON.stringify(row)), "still quantities only — no dollars");
}

console.log("pattern repeat — remnant slots respect the repeat");
{
  // a 7-ft room leaves 4.5 ft of roll width beside it; two small rooms nest into that remnant
  const cfg = { ...CFG, direction: "ns", patternRepeatLengthIn: R_IN, patternMatch: "straight" };
  const lay = computeRollLayout([{ id: "big", ring: rect(7, 30) }, { id: "s1", ring: rect(4, 10, 20, 0) }, { id: "s2", ring: rect(4, 8, 30, 0) }], cfg);
  const beside = lay.strips.filter((s) => s.cutY > 0.01);
  ok(beside.length >= 2, `the small drops nest in the remnant width beside the big one (got ${beside.length})`);
  ok(lay.strips.every((s) => approx(stripCutLenFt(s) / R_FT, Math.round(stripCutLenFt(s) / R_FT))), "every remnant cut is whole repeats");
  ok(lay.strips.every((s) => approx(s.cutX / R_FT, Math.round(s.cutX / R_FT))), "and starts on a repeat boundary — pattern-true wherever it was nested");
  ok(approx(rollLayoutOrderLengthFt(lay.strips), 3 * R_FT), "remnant drops ride inside the big drop's length (order = 35.15 ft)");
}

console.log("pattern repeat — (c) half-drop");
{
  const cfg = { ...CFG, direction: "ns", patternRepeatLengthIn: R_IN, patternMatch: "half_drop" };
  // 20×30: lane 0 = straight 3R; lane 1 needs R/2 of offset: 30.5 + 5.858 = 36.358 → 4R = 46.867 ft
  const lay = computeRollLayout([{ id: "h", ring: rect(20, 30) }], cfg);
  const [l0, l1] = lay.strips.slice().sort((a, b) => a.laneIndex - b.laneIndex);
  ok(approx(stripCutLenFt(l0), 3 * R_FT) && !l0.patternOffset, "drop 1 (lane 0): 3 repeats, no offset");
  ok(approx(patternCutLenFt(30.5, R_IN, true), 4 * R_FT) && approx(stripCutLenFt(l1), 46.8667, 1e-3) && l1.patternOffset,
    "drop 2 (lane 1): 30.5 + ½·11.717 = 36.36 ft → 4 repeats = 46.87 ft");
  ok(approx(lay.pattern.orderFt, 7 * R_FT) && approx(lay.pattern.extraFt, 7 * R_FT - 61), "order 82.02 ft = 7 repeats; +21.02 ft over plain");
  // where the straight drop already has ≥ R/2 of slack the offset is free: 27.5-ft run → 3R either way
  const slack = computeRollLayout([{ id: "k", ring: rect(20, 27) }], cfg);
  ok(slack.strips.every((s) => approx(stripCutLenFt(s), 3 * R_FT)), "27.5-ft run: 2.35 R + ½ R still fits 3 repeats — half-drop costs nothing");
  // 3 lanes: lanes 0 and 2 straight, lane 1 offset
  const three = computeRollLayout([{ id: "t", ring: rect(32, 30) }], cfg);
  const offs = three.strips.slice().sort((a, b) => a.laneIndex - b.laneIndex).map((s) => !!s.patternOffset);
  ok(JSON.stringify(offs) === "[false,true,false]", "alternate drops offset: lanes 1, 3, 5… of each room");
  // a single-drop room never offsets — there is no neighbour to match
  const single = computeRollLayout([{ id: "s", ring: rect(10, 30) }], cfg);
  ok(approx(stripCutLenFt(single.strips[0]), 3 * R_FT), "one drop, no neighbour → straight length");
  ok(lay.strips.every((s) => approx(s.cutX / R_FT, Math.round(s.cutX / R_FT))), "offset drops still start on a repeat boundary");
}

console.log("pattern repeat — (d) width repeat that does not divide the roll is FLAGGED");
{
  const base = { ...CFG, direction: "ns", patternRepeatLengthIn: R_IN };
  ok(patternWarnings({ ...base, patternRepeatWidthIn: 72 }).length === 0, "72\" into a 144\" roll = 2 across → no warning");
  ok(patternWarnings({ ...base, patternRepeatWidthIn: 144 }).length === 0, "12'×12' installation repeat on 12' goods → no warning");
  const w = patternWarnings({ ...base, patternRepeatWidthIn: 50 });
  ok(w.length === 1 && w[0].code === "width_repeat_mismatch" && /144″/.test(w[0].message) && /50″/.test(w[0].message),
    "50\" into 144\" (2.88 across) → width_repeat_mismatch naming both", JSON.stringify(w));
  ok(patternWarnings({ ...base, rollWidthFt: 15, patternRepeatWidthIn: 72 }).length === 1, "72\" on 15' goods (2.5 across) → flagged");
  ok(patternWarnings({ ...base, patternRepeatWidthIn: 180 }).length === 1, "a width repeat wider than the roll → flagged");
  const lay = computeRollLayout([{ id: "m", ring: rect(20, 30) }], { ...base, patternRepeatWidthIn: 50 });
  ok(lay.warnings.length === 1 && lay.warnings[0].code === "width_repeat_mismatch", "the warning rides the figured layout");
  ok(approx(rollLayoutOrderLengthFt(lay.strips), 70.3), "and is a flag, not a quantity change");
  const cfgFromSpec = rollConfigFromSetup({ ...defaultRollSetup("carpet"), pattern_repeat_length_in: R_IN, pattern_repeat_width_in: 50, pattern_match: "half_drop" });
  ok(cfgFromSpec.patternRepeatLengthIn === R_IN && cfgFromSpec.patternRepeatWidthIn === 50 && cfgFromSpec.patternMatch === "half_drop",
    "rollConfigFromSetup carries the stored repeat + match into the engine");
}

// ── per-room run direction ─────────────────────────────
// Under auto each room picks N/S or E/W: fewest lanes (seams) first, then least roll area,
// then a local search that keeps any flip lowering the NESTED order. ns/ew stay forced.
console.log("per-room direction — each room runs its own way");
{
  // a tall room and a wide room: one global direction gives one of them two lanes
  const items = [{ id: "P", ring: rect(10, 20) }, { id: "Q", ring: rect(20, 10, 30, 0) }];
  const auto = computeRollLayout(items, CFG);
  ok(auto.directions.P === "ns" && auto.directions.Q === "ew" && auto.direction === "mixed",
    "tall room runs N/S, wide room runs E/W, layout reports mixed", JSON.stringify(auto.directions));
  ok(auto.strips.length === 2 && seamLfForStrips(auto.strips) === 0, "one lane each — no seam anywhere");
  const ns = computeRollLayout(items, { ...CFG, direction: "ns" }), ew = computeRollLayout(items, { ...CFG, direction: "ew" });
  ok(ns.strips.length === 3 && ew.strips.length === 3, "a forced single direction seams one of the two rooms");
  ok(rollLayoutOrderLengthFt(auto.strips) < Math.min(rollLayoutOrderLengthFt(ns.strips), rollLayoutOrderLengthFt(ew.strips)),
    "per-room order beats both forced directions");
  ok(ns.direction === "ns" && Object.values(ns.directions).every((d) => d === "ns"), "\"ns\" still forces every room");
}

console.log("per-room direction — never more seams than the other way");
{
  // A (13×5) seams running N/S (2 lanes) but its narrow second lane would nest in B's
  // remnant, so N/S orders LESS (26 ft vs 34). The rule still runs it E/W: one lane.
  const items = [{ id: "A", ring: rect(13, 5) }, { id: "B", ring: rect(9, 20, 30, 0) }];
  const auto = computeRollLayout(items, CFG);
  const forcedNs = computeRollLayout(items, { ...CFG, direction: "ns" });
  ok(approx(rollLayoutOrderLengthFt(forcedNs.strips), 26), "forced N/S: 26 ft (A's 2nd lane rides B's remnant)");
  ok(auto.directions.A === "ew" && auto.strips.filter((s) => s.srcId === "A").length === 1,
    "auto keeps A to one lane (E/W) even though N/S is shorter", JSON.stringify(auto.directions));
  ok(approx(rollLayoutOrderLengthFt(auto.strips), 34), `auto orders 34 ft — fewest seams beats footage (got ${rollLayoutOrderLengthFt(auto.strips)})`);
  ok(auto.search.freeRooms === 0, "neither room ties on lanes, so neither is free for the search");
}

console.log("per-room direction — local search on the nested order");
{
  const sz = [[4, 5], [6, 6], [9, 10], [6, 7], [9, 10]];                // every room one lane either way: all free
  const items = sz.map(([w, h], i) => ({ id: `r${i}`, ring: rect(w, h, i * 20, 0) }));
  const auto = computeRollLayout(items, CFG);
  const ft = rollLayoutOrderLengthFt(auto.strips);
  ok(auto.search.freeRooms === 5 && auto.search.flips > 0, `the search flipped rooms off the per-room pick (flips ${auto.search.flips})`);
  let localMin = true;
  for (const it of items) {
    const trial = items.map((x) => ({ ...x, pinDirection: x.id === it.id ? (auto.directions[x.id] === "ns" ? "ew" : "ns") : auto.directions[x.id] }));
    if (rollLayoutOrderLengthFt(computeRollLayout(trial, CFG).strips) < ft - 1e-6) localMin = false;
  }
  ok(localMin, "no single flip lowers the order — a local minimum");
  ok(ft <= rollLayoutOrderLengthFt(computeRollLayout(items, { ...CFG, direction: "ns" }).strips) + 1e-9
    && ft <= rollLayoutOrderLengthFt(computeRollLayout(items, { ...CFG, direction: "ew" }).strips) + 1e-9,
    `never more than either forced direction (auto ${ft})`);
  const pinned = computeRollLayout(items.map((x, i) => (i === 0 ? { ...x, pinDirection: "ew" } : x)), CFG);
  ok(pinned.directions.r0 === "ew", "a pinned room (hand-edited cut) keeps its axis");
}

console.log("×N copies — nested, not multiplied");
{
  const one = computeRollLayout([{ id: "u", ring: rect(5, 10) }], { ...CFG, direction: "ns" });
  const two = computeRollLayout([{ id: "u", ring: rect(5, 10), copies: 2 }], { ...CFG, direction: "ns" });
  ok(two.strips.length === 2 && new Set(two.strips.map((s) => s.id)).size === 2, "two copies = two cuts, distinct ids");
  ok(two.strips.find((s) => s.copy === 1).srcId === "u~1", "a copy is its own room on the roll (srcId u~1)");
  ok(approx(rollLayoutOrderLengthFt(two.strips), rollLayoutOrderLengthFt(one.strips)),
    "two 5.5-ft-wide cuts share one 12-ft width — the order is ONE length, not ×2");
  const edited = computeRollLayout([{ id: "u", ring: rect(5, 10), copies: 3 }], { ...CFG, direction: "ns" },
    { "u:0": { laneCount: 1, runMin: -1, runMax: 11 } });
  ok(edited.strips.every((s) => approx(s.runMax - s.runMin, 12)), "a hand-edited cut applies to every copy of its unit");
}

console.log("pattern match scope — \"seamed\" vs \"all\"");
{
  // one room of one lane (10×30) + one of two lanes (20×30), 140.6" straight repeat
  const items = [{ id: "one", ring: rect(10, 30) }, { id: "two", ring: rect(20, 30, 40, 0) }];
  const base = { ...CFG, direction: "ns", patternRepeatLengthIn: R_IN, patternMatch: "straight" };
  const all = computeRollLayout(items, base);
  const seamed = computeRollLayout(items, { ...base, patternMatchScope: "seamed" });
  ok(all.strips.every((s) => approx(stripCutLenFt(s), 3 * R_FT)), "all: every drop rounds to 3 repeats (35.15 ft)");
  const s1 = seamed.strips.filter((s) => s.srcId === "one"), s2 = seamed.strips.filter((s) => s.srcId === "two");
  ok(s1.length === 1 && approx(stripCutLenFt(s1[0]), 30.5) && !("patternExtraFt" in s1[0]),
    "seamed: the one-lane room is cut to its 30.5-ft run — no neighbouring drop to match");
  ok(s2.length === 2 && s2.every((s) => approx(stripCutLenFt(s), 3 * R_FT)), "seamed: the two drops that seam still match (35.15 ft)");
  ok(approx(seamed.pattern.extraFt, 2 * (3 * R_FT - 30.5)) && seamed.pattern.scope === "seamed",
    "the pattern extra is only the seamed room's (2 × 4.65 ft)");
  // applyPatternRepeat counts drops per srcId, each ×N copy on its own
  const cp = computeRollLayout([{ id: "c", ring: rect(10, 30), copies: 2 }], { ...base, patternMatchScope: "seamed" });
  ok(cp.strips.every((s) => approx(stripCutLenFt(s), 30.5)), "two COPIES of a one-lane room are not a seam — neither rounds");
  ok(defaultRollSetup("carpet").pattern_match_scope === "all", "defaultRollSetup mints scope \"all\"");
  ok(rollConfigFromSetup({ ...defaultRollSetup("carpet"), pattern_match_scope: undefined }).patternMatchScope === "all"
    && rollConfigFromSetup({ ...defaultRollSetup("carpet"), pattern_match_scope: "seamed" }).patternMatchScope === "seamed",
    "a stored spec without the field reads as \"all\" — old specs figure identically");
  const legacy = applyPatternRepeat(layoutRingStrips({ id: "x", ring: rect(10, 30) }, "ns", CFG), base);
  ok(approx(stripCutLenFt(legacy[0]), 3 * R_FT), "no scope in the config = \"all\" (the original rule)");
}

console.log("figureRollPlans — the family is one plan, ×N nested, net alongside");
{
  const rs = { ...defaultRollSetup("carpet"), direction: "auto" };
  const conds = [
    { id: "root", finish_tag: "CPT-5", flooring_type: "carpet", family_id: "fam1", roll_setup: rs },
    { id: "t1", finish_tag: "CPT-5 — 1BR", flooring_type: "carpet", family_id: "fam1", variant_of: "root", multiplier: 4, roll_setup: rs },
    { id: "t2", finish_tag: "CPT-5 — 2BR", flooring_type: "carpet", family_id: "fam1", variant_of: "root", multiplier: 2, roll_setup: rs },
    { id: "solo", finish_tag: "CPT-9", flooring_type: "carpet", roll_setup: rs },
  ];
  const rooms = [
    { id: "a", condId: "t1", name: "bed", ring: rect(11, 12), areaSf: 132 },
    { id: "b", condId: "t2", name: "living", ring: rect(14, 30, 30, 0), areaSf: 420 },
    { id: "c", condId: "solo", name: "hall", ring: rect(5, 40, 60, 0), areaSf: 200 },
  ];
  const plans = figureRollPlans(conds, rooms);
  ok(plans.length === 2, "one plan per family (the twins share one), one for the solo condition");
  const fam = plans.find((p) => p.familyId === "fam1");
  ok(fam.condIds.join() === "t1,t2" && fam.finishTag === "CPT-5" && fam.units === 6 && fam.rooms === 2 && fam.roomCopies === 6,
    "the family plan names its traced conditions, the base tag, 4 + 2 units and 6 rooms on the roll", JSON.stringify([fam.condIds, fam.finishTag, fam.units]));
  ok(fam.layout.strips.filter((s) => !s.copy).length === 1 + 2 && fam.cuts === 4 * 1 + 2 * 2, "every copy of every room is a cut on the roll");
  ok(approx(fam.netSf, 132 * 4 + 420 * 2) && approx(fam.netQty, fam.netSf / 9), "net = Σ area × N (what the commit sums)");
  ok(approx(fam.orderQty, rollQtyForUnit(fam.orderLf, 12, "sy")) && fam.orderQty > fam.netQty, "order qty = rollQtyForUnit(order, width, unit), above net");
  ok(approx(fam.seamLfByCond.t2, 30) && !fam.seamLfByCond.t1, "seam LF is per ONE unit per condition (the commit applies ×N)", JSON.stringify(fam.seamLfByCond));
  const pay = rollPlanPayload(fam);
  ok(pay.cond_ids.join() === "t1,t2" && approx(pay.order_sf, fam.orderLf * 12, 1e-3) && approx(pay.order_qty, fam.orderQty, 0.01)
    && approx(pay.net_sf, fam.netSf, 0.01) && pay.setups.t1 === rs, "the commit payload carries the same order, net and the specs it was figured on");
  ok(!Object.keys(pay).some((k) => /cost|dollar|amount|extended|unit_price|^price$/i.test(k)) && !/\$/.test(JSON.stringify(pay)),
    "payload is quantities only (price_unit is the sell UNIT, never a price)");
  const alone = figureRollPlans(conds.map((c) => ({ ...c, family_id: undefined })), rooms);
  ok(alone.length === 3, "without a family each condition is its own plan");
}

console.log("attic stock — SY rows with a coverage convert ONCE");
{
  // 2% attic stock of 19,272.35 SF of carpet, sold per SY: coverage 450 = 9 SF/SY ÷ 2%
  const attic = { role: "attic_stock", unit: "sy", basis: "area_sf", coverage: 450, waste_pct: 0 };
  ok(buildupRowQty(attic, { sf: 19272.35 }).qty === 43, `2% of 2,141.37 SY installed = 42.8 → 43 SY (got ${buildupRowQty(attic, { sf: 19272.35 }).qty})`);
  const vp = { role: "attic_stock", unit: "sf", basis: "area_sf", coverage: 50, waste_pct: 0 };
  ok(buildupRowQty(vp, { sf: 53450 }).qty === 1069, "an SF attic row is unchanged (2% of 53,450 SF = 1,069 SF)");
  ok(approx(buildupRowQty({ role: "labor", unit: "sy", basis: "area_sf" }, { sf: 900 }).qty, 100), "a no-coverage SY row still converts ÷ 9");
  const conds = [{ id: "c", finish_tag: "VP-4", multiplier: 1, buildup: [
    { role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0.08 },
    { item: "Attic stock 2%", role: "attic_stock", unit: "sf", basis: "area_sf", coverage: 50, waste_pct: 0 },
    { item: "Adhesive", role: "adhesive", unit: "gal", basis: "area_sf", coverage: 100, waste_pct: 0 }] }];
  const shapes = [{ id: "s", condition_id: "c", measure_role: "floor_area", sheet_id: "a.pdf", computed: { area_sf: 1000 } }];
  const rep = orderReport(conds, shapes, { supporting_waste: "finish" });
  const a = rep.material.find((m) => m.role === "attic_stock"), g = rep.material.find((m) => m.role === "adhesive");
  ok(approx(a.basis_qty, 1000) && approx(a.qty, 20), `the order report figures attic on the INSTALLED 1,000 SF, not the 8% waste order (got ${a.basis_qty} → ${a.qty})`);
  ok(approx(g.basis_qty, 1080), "while a material row still orders off the wasted area");
}

// ── band decomposition (frames, L/U/T bands) ─────────────────────────────────
// An axis-aligned ring at most half its bounding box is cut into straight bands, each laid
// along its long side — a border around a lounge is four runs, not lanes across the lounge.
const P = (a) => a.map(([x, y]) => ({ x, y }));
const RA = (w, h, x = 0, y = 0) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }];
const shoelace = (ring) => Math.abs(ring.reduce((n, p, i) => { const q = ring[(i + 1) % ring.length]; return n + p.x * q.y - q.x * p.y; }, 0)) / 2;
const bandArea = (bs) => bs.reduce((n, b) => n + (b.x1 - b.x0) * (b.y1 - b.y0), 0);
// a closed 20×10 frame 1 ft wide, traced as one ring with a keyhole slit at x 0–1, y 5
const FRAME = P([[0, 0], [20, 0], [20, 10], [0, 10], [0, 5], [1, 5], [1, 9], [19, 9], [19, 1], [1, 1], [1, 5], [0, 5]]);
const LBAND = P([[0, 0], [30, 0], [30, 1], [1, 1], [1, 20], [0, 20]]);          // 1-ft L: 30 + 19 ft legs
const UBAND = P([[0, 0], [24, 0], [24, 22], [23, 22], [23, 1], [1, 1], [1, 22], [0, 22]]);

console.log("band decomposition — frame → 4, L → 2, U → 3, area conserved");
{
  const f = ringBands(FRAME);
  ok(f && f.length === 4, `a closed frame is 4 bands (got ${f && f.length})`);
  ok(approx(bandArea(f), 56) && approx(bandArea(f), 20 * 10 - 18 * 8), "Σ band area = the frame's 56 SF (20×10 − 18×8)");
  ok(f.filter((b) => approx(b.x1 - b.x0, 20)).length === 2, "the two long sides stay whole (20 ft runs); the short sides fit between them");
  const l = ringBands(LBAND);
  ok(l && l.length === 2 && approx(bandArea(l), shoelace(LBAND)), `an L is 2 bands, Σ area = the ring's ${shoelace(LBAND)} SF`);
  const u = ringBands(UBAND);
  ok(u && u.length === 3 && approx(bandArea(u), shoelace(UBAND)), `a U is 3 bands, Σ area = the ring's ${shoelace(UBAND)} SF`);
  // deterministic: the same shape traced from another vertex, or the other way round
  const rot = LBAND.slice(3).concat(LBAND.slice(0, 3)), rev = LBAND.slice().reverse();
  ok(JSON.stringify(ringBands(rot)) === JSON.stringify(l) && JSON.stringify(ringBands(rev)) === JSON.stringify(l), "same ring, any start vertex or winding → the same bands");
  // trace jitter under 1½" snaps; a real diagonal does not band
  const jit = P([[0, 0], [30, 0.04], [30, 1], [1.05, 1], [1, 20], [0, 20]]);
  ok(ringBands(jit) && ringBands(jit).length === 2, "sub-1½\" trace jitter still bands");
  ok(ringBands(P([[0, 0], [30, 0], [30, 1], [2, 1], [1, 2], [1, 20], [0, 20]])) === null, "a real diagonal (chamfered inside corner) keeps the room layout");
  // a border drawn as an outer ring + its field cut out (a deduct / cutout hole) is the same frame
  const OUTER = P([[0, 0], [20, 0], [20, 10], [0, 10]]), FIELD = P([[1, 1], [19, 1], [19, 9], [1, 9]]);
  const fh = ringBands(OUTER, [FIELD]);
  ok(fh && fh.length === 4 && approx(bandArea(fh), 56), `ring + field hole = the same 4 bands, 56 SF (got ${fh && fh.length}, ${fh && bandArea(fh)})`);
  ok(ringBands(OUTER) === null, "the same ring without its hole is still a room");
  ok(ringBands(rect(20, 30), [P([[9, 9], [10, 9], [10, 10], [9, 10]])]) === null, "a room with a column cut out stays a room");
  ok(ringBands(OUTER, [P([[1, 1], [19, 1], [19, 9], [2, 9], [1, 8]])]) === null, "a hole with a real diagonal keeps the room layout");
  // compact rooms keep today's behaviour
  ok(ringBands(rect(20, 30)) === null, "a rectangle is a room");
  ok(ringBands(P([[0, 0], [26, 0], [26, 14], [11, 14], [11, 33], [0, 33]])) === null, "a 0.67-fill L room is a room (only ≤ ½ of its box bands)");
  // a corridor that jogs from 6 to 5 ft is two butted pieces, never a 5-ft run plus a 1-ft sliver
  const jog = ringBands(P([[0, 0], [46, 0], [46, 5], [26, 5], [26, 6], [6, 6], [6, 40], [0, 40]]));
  ok(jog && jog.length === 3 && jog.every((b) => Math.min(b.x1 - b.x0, b.y1 - b.y0) >= 5 - 1e-9), "a jogging corridor splits at the jog — no sliver pieces", JSON.stringify(jog));
}

console.log("band decomposition — the frame lays as runs along each band");
{
  const lay = computeRollLayout([{ id: "fr", ring: FRAME }], CFG);
  ok(lay.directions.fr === "bands" && lay.direction === "bands", "a banded shape reports its run as bands");
  ok(lay.strips.length === 4 && lay.strips.every((s) => s.band != null && s.layoutAxis === "bands"), "one strip per band");
  ok(lay.strips.every((s) => approx(s.coverMax - s.coverMin, 1)), "every strip's lane is the band's 1-ft width, not the frame's extent");
  const runs = lay.strips.map((s) => s.runMax - s.runMin - s.minOverageFt - s.maxOverageFt).sort((a, b) => a - b);
  ok(approx(runs[0], 8) && approx(runs[3], 20), "runs = the bands' lengths (8, 8, 20, 20 ft)", JSON.stringify(runs));
  ok(new Set(lay.strips.map((s) => s.id)).size === 4 && lay.strips.every((s) => s.laneCount === 4), "ids and lane numbers run over the whole shape (hand edits key as before)");
  ok(approx(seamLfForStrips(lay.strips), 4), `seam LF = the four 1-ft butt joints (got ${seamLfForStrips(lay.strips)})`);
  // the old layout laned the frame across its 10-ft extent: every lane ran the frame's length
  const netSf = 56, cutSf = lay.strips.reduce((n, s) => n + (s.laneMax - s.laneMin) * stripCutLenFt(s), 0);
  ok(cutSf < 2 * netSf, `the cuts are the bands plus allowances (${cutSf.toFixed(1)} SF of cut for 56 SF), not a 12 × 20 slab`);
  const plan = figureRollPlans([{ id: "c", finish_tag: "CPT-B", flooring_type: "carpet", roll_setup: defaultRollSetup("carpet") }],
    [{ id: "fr", condId: "c", ring: FRAME, areaSf: 56 }])[0];
  ok(plan.runs.bands === 1 && plan.runs.ns === 0 && plan.runs.ew === 0, "the plan counts the banded room separately", JSON.stringify(plan.runs));
}

// ── centered runs (pattern_match_scope "centered") ───────────────────────────
// 12-ft goods, 72" width repeat → two repeat columns. A field run takes one column,
// centered, no side wall overage; accent bands pack freely; rooms keep their lanes.
const CEN = { ...CFG, patternRepeatLengthIn: 124.4, patternRepeatWidthIn: 72, patternMatch: "straight", patternMatchScope: "centered" };
const RC = 124.4 / 12;

console.log("centered — classification");
{
  ok(PATTERN_MATCH_SCOPES.join() === "all,seamed,centered", "scopes: all | seamed | centered");
  ok(centeredMode(CEN, 6.04) === "field" && centeredMode(CEN, 72.9 / 12) === "field", "a 6.04-ft run (≤ 72\" + 1\") is a field run");
  ok(centeredMode(CEN, 73.2 / 12) === null, "73.2\" is wider than a column + 1\" → a room");
  ok(centeredMode(CEN, 3) === "accent" && centeredMode(CEN, 0.64) === "accent" && centeredMode(CEN, 3.01) === "field", "≤ 36\" (Wr/2) is an accent band");
  ok(centeredMode({ ...CEN, patternMatchScope: "seamed" }, 6) === null && centeredMode({ ...CEN, patternMatchScope: "all" }, 6) === null, "only the centered scope centers");
  ok(centeredMode({ ...CEN, patternRepeatWidthIn: 50 }, 4) === null, "a width repeat that does not divide the roll has no columns → room lanes");
  const w = patternWarnings({ ...CEN, patternRepeatWidthIn: 0 });
  ok(w.some((x) => x.code === "centered_no_width_repeat"), "centered without a width repeat is flagged");
  ok(rollConfigFromSetup({ ...defaultRollSetup("carpet"), pattern_match_scope: "centered" }).patternMatchScope === "centered", "rollConfigFromSetup carries centered");
}

console.log("centered — field runs: two 6-ft corridors share one 12-ft width");
{
  const items = [{ id: "c1", ring: RA(6, 40) }, { id: "c2", ring: RA(6.04, 30, 20, 0) }];
  const lay = computeRollLayout(items, CEN);
  ok(lay.strips.length === 2 && lay.strips.every((s) => s.centered === "field"), "each corridor is one field run");
  ok(lay.strips.every((s) => approx(s.laneMax - s.laneMin, 6)), "the cut is one 72\" column — no 3\" side overage (6.04 ft would be 6.54 ft laned)");
  const c2 = lay.strips.find((s) => s.srcId === "c2");
  ok(approx((c2.laneMin + c2.laneMax) / 2, 20 + 6.04 / 2), "the column is centered on the corridor");
  ok(lay.strips.every((s) => approx(s.cutX, 0)) && JSON.stringify(lay.strips.map((s) => s.cutY).sort()) === "[0,6]", "side by side, on the two columns (y 0 and 6)");
  ok(approx(rollLayoutOrderLengthFt(lay.strips), 40.5), `order = the longer run + end overage (40.5 ft), not 40.5 + 30.5 (got ${rollLayoutOrderLengthFt(lay.strips)})`);
  ok(lay.strips.every((s) => !("patternExtraFt" in s)), "a lone run is cut to length — nothing it butts to match");
  ok(lay.directions.c1 === "ns" && lay.directions.c2 === "ns", "runs go down the corridor");
  const all = computeRollLayout(items, { ...CEN, patternMatchScope: "all" });
  ok(all.strips.every((s) => !s.centered) && all.strips.every((s) => approx(s.laneMax - s.laneMin, s.coverMax - s.coverMin + 0.5)), "\"all\" lanes the same corridors with wall overage, as before");
  // accent bands never squeeze a field run off its column
  const mix = computeRollLayout([...items, { id: "b", ring: RA(0.7, 50, 40, 0) }], CEN);
  ok(mix.strips.filter((s) => s.centered === "field").every((s) => approx(s.cutY / 6, Math.round(s.cutY / 6))), "field runs stay on column lines with accents on the roll");
  const f = { ...lay.strips[0] }, others = [];
  moveStripWithCollision(f, others, 12, 0, 4.2);
  ok(approx(f.cutY, 6), "dragged on the roll diagram, a field run snaps column to column");
}

console.log("centered — a field run rounds only where runs butt end to end");
{
  // an L corridor whose long leg jogs from 6 ft to 5 ft wide: the 6-ft and 5-ft pieces are
  // one line of pattern (butted end to end); the other leg meets them at a corner
  const ring = P([[0, 0], [46, 0], [46, 5], [26, 5], [26, 6], [6, 6], [6, 40], [0, 40]]);
  const lay = computeRollLayout([{ id: "j", ring }], CEN);
  const butt = lay.strips.filter((s) => s.buttsEnd), lone = lay.strips.filter((s) => !s.buttsEnd);
  ok(lay.strips.length === 3 && lay.strips.every((s) => s.centered === "field"), "three field runs");
  ok(butt.length === 2 && butt.every((s) => approx(stripCutLenFt(s), 2 * RC)), "the butted pair rounds to whole repeats (20.5 ft → 2 × 10.37 ft)", JSON.stringify(lay.strips.map((s) => [stripCutLenFt(s), !!s.buttsEnd])));
  ok(lone.length === 1 && approx(stripCutLenFt(lone[0]), 40.5), "the lone leg is cut to its 40 ft + end overages");
}

console.log("centered — accent bands pack many to a width");
{
  const bands = Array.from({ length: 10 }, (_, i) => ({ id: `a${i}`, ring: RA(0.75, 20, i * 3, 0) }));
  const lay = computeRollLayout(bands, CEN);
  ok(lay.strips.every((s) => s.centered === "accent" && approx(s.laneMax - s.laneMin, 0.75 + 4 / 12)), "each band = its width + the 2\" cut allowance each side, no 3\" wall tuck");
  ok(approx(rollLayoutOrderLengthFt(lay.strips), 20.5), `ten 0.75-ft bands ride one 12-ft width → 20.5 ft (got ${rollLayoutOrderLengthFt(lay.strips)})`);
  const fr = computeRollLayout([{ id: "fr", ring: FRAME }], { ...CEN, patternRepeatWidthIn: 72 });
  ok(fr.strips.length === 4 && fr.strips.every((s) => s.centered === "accent"), "a 1-ft border frame is four accent bands");
  ok(approx(rollLayoutOrderLengthFt(fr.strips), 20.5), "…and all four come out of one width: order = the long side (20.5 ft)");
  ok(fr.strips.every((s) => !("patternExtraFt" in s)), "one-lane bands are cut to length (the \"seamed\" rule)");
  const allScope = computeRollLayout([{ id: "fr", ring: FRAME }], { ...CFG, patternRepeatLengthIn: 96, patternMatchScope: "all" });
  ok(allScope.strips.every((s) => approx(stripCutLenFt(s) / 8, Math.round(stripCutLenFt(s) / 8))), "under \"all\" every band still rounds to whole repeats");
  const plan = figureRollPlans([{ id: "c", finish_tag: "CPT-A", flooring_type: "carpet",
    roll_setup: { ...defaultRollSetup("carpet"), pattern_repeat_length_in: 96, pattern_repeat_width_in: 72, pattern_match_scope: "centered" } }],
  [{ id: "fr", condId: "c", ring: FRAME, areaSf: 56 }]);
  ok(rollReportRows(plan)[0].pattern_match_scope === "centered", "the report row names the centered scope");
}

console.log("centered / bands — compact rooms are byte-identical (a CPT-5-like family)");
{
  // GOLDEN: e450feb's engine (before this change) over a ×N family with a 144" square repeat
  // matched where drops seam — compact rooms, an L at 0.87 and 0.67 fill, a U at 0.83, a
  // chamfer — fingerprinted per strip to 1e-6 and hashed (FNV-1a over the JSON).
  // a STORED spec: written before one_piece_to_roll_width existed (defaultRollSetup mints it
  // for new specs since P1 — see scripts/test_roll_onepiece.mjs), so it figures as it always did
  const { one_piece_to_roll_width: _minted, ...storedDefaults } = defaultRollSetup("carpet");
  const rs5 = { ...storedDefaults, wall_overage_in: 1.5, pattern_repeat_length_in: 144, pattern_repeat_width_in: 144, pattern_match_scope: "seamed" };
  const conds = [
    { id: "root", finish_tag: "CPT-R", flooring_type: "carpet", family_id: "f", roll_setup: rs5 },
    { id: "u1", finish_tag: "CPT-R — 1BR", flooring_type: "carpet", family_id: "f", variant_of: "root", multiplier: 24, roll_setup: rs5 },
    { id: "u2", finish_tag: "CPT-R — 2BR", flooring_type: "carpet", family_id: "f", variant_of: "root", multiplier: 6, roll_setup: rs5 },
  ];
  const rooms = [
    { id: "bed", condId: "u1", ring: rect(11.2, 13.4), areaSf: 150.08 },
    { id: "liv", condId: "u1", ring: P([[0, 0], [15, 0], [15, 9], [11, 9], [11, 18], [0, 18]]), areaSf: 234 },
    { id: "big", condId: "u2", ring: P([[0, 0], [26, 0], [26, 14], [11, 14], [11, 33], [0, 33]]), areaSf: 573 },
    { id: "u", condId: "u2", ring: P([[0, 0], [20, 0], [20, 16], [13, 16], [13, 7], [7, 7], [7, 16], [0, 16]]), areaSf: 266 },
    { id: "hall", condId: "u2", ring: rect(4.1, 21.3), areaSf: 87.33 },
    { id: "chamfer", condId: "u1", ring: P([[0, 0], [12, 0], [12, 10], [3, 10], [0, 7]]), areaSf: 115.5 },
    { id: "wide", condId: "u2", ring: rect(19.5, 28.25), areaSf: 550.88 },
  ];
  const r6 = (v) => (v == null ? null : Math.round(v * 1e6) / 1e6);
  const fp = JSON.stringify(figureRollPlans(conds, rooms).map((p) => ({
    orderLf: r6(p.orderLf), plainLf: r6(p.plainLf), cuts: p.cuts, seamedRooms: p.seamedRooms, runs: p.runs, seamLfByCond: p.seamLfByCond,
    strips: p.layout.strips.map((s) => [s.id, s.laneAxis, r6(s.runMin), r6(s.runMax), r6(s.laneMin), r6(s.laneMax), r6(s.cutX), r6(s.cutY), r6(s.patternExtraFt || 0)]),
  })));
  let h = 0x811c9dc5;
  for (let i = 0; i < fp.length; i++) { h ^= fp.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  const head = JSON.parse(fp)[0];
  ok(head.orderLf === 2414.25 && head.cuts === 144 && JSON.stringify(head.runs) === '{"ns":5,"ew":2}' && JSON.stringify(head.seamLfByCond) === '{"u1":9,"u2":76.25}',
    "order 2,414.25 LF · 144 cuts · runs 5 N/S 2 E/W · seams u1 9 / u2 76.25 — as before", JSON.stringify([head.orderLf, head.cuts, head.runs, head.seamLfByCond]));
  ok(fp.length === 8646 && h.toString(16) === "90fc3aa", `every strip identical to the pre-change engine (fnv ${h.toString(16)}, ${fp.length} chars)`);
  ok(rooms.every((r) => ringBands(r.ring) === null), "none of these rooms bands");
}

// ── decision h (flooring trade check 2026-11-21): sheet vinyl takes its roll width from the item ─────────────────
// "Sheet vinyl, 6' roll" was figured on the 12' default; 12' is only for an item that states no width.
console.log("roll width from the item");
{
  ok(rollWidthFromText("Sheet vinyl, 6' roll") === 6, "6' roll → 6 ft");
  ok(Math.abs(rollWidthFromText("Homogeneous sheet, 6'-7\" wide") - (6 + 7 / 12)) < 1e-3, "6'-7\" wide → 6.583 ft");
  ok(Math.abs(rollWidthFromText("2 m sheet vinyl") - 6.5617) < 1e-3, "2 m sheet → 6.56 ft");
  ok(Math.abs(rollWidthFromText("Roll Dimensions: 6'7\" x 65'5\"") - (6 + 7 / 12)) < 1e-3, "roll dimensions: width x length → the width");
  ok(rollWidthFromText("Sheet vinyl, heat welded") === null && rollWidthFromText("") === null, "no stated width → null");
  const sv = (item, extra = {}) => ({ id: "sv", finish_tag: "SV-1", flooring_type: "sheet_vinyl", ...extra,
    buildup: [{ key: "f", item, role: "finish", unit: "sf", basis: "area_sf" }] });
  const room = [{ id: "r1", condId: "sv", ring: rect(10, 20), areaSf: 200 }];
  const six = figureRollPlans([sv("Sheet vinyl, 6' roll")], room)[0];
  ok(six.rollWidthFt === 6 && six.rollWidthSource === "item", "the cut plan is figured on the item's 6' roll and says so", JSON.stringify([six.rollWidthFt, six.rollWidthSource]));
  ok(rollPlanPayload(six).roll_width_source === "item" && rollReportRows([six])[0].roll_width_source === "item", "the payload and report rows carry the width's source");
  const none = figureRollPlans([sv("Sheet vinyl")], room)[0];
  ok(none.rollWidthFt === 12 && none.rollWidthSource === "default", "an item with no width: the 12' default, stated as the default");
  const typed = figureRollPlans([sv("Sheet vinyl, 6' roll", { roll_setup: { ...defaultRollSetup("sheet_vinyl"), roll_width_ft: 6.5 } })], room)[0];
  ok(typed.rollWidthFt === 6.5 && typed.rollWidthSource === "setup", "the estimator's own roll setup still wins");
  ok(rollWidthFromItem(sv("x", {})) === null && rollWidthSource({ flooring_type: "sheet_vinyl" }) === "default", "no finish row → default");
  ok(rollWidthFromItem({ flooring_type: "sheet_vinyl", buildup: [{ role: "finish", item: "SV", roll_width_ft: 6.56 }] }) === 6.56, "a row's own roll_width_ft field");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall green");
