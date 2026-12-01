// Roll engine P1 (01-roll-engine.md §3): ONE PIECE TO THE ROLL WIDTH + fill / off-column flags.
// Hand-built rooms whose dims mirror real apartment bedrooms (12'-0" × 12'-5.3",
// 12'-3.3", 11'-9.3") — no client data.
// Run: node scripts/test_roll_onepiece.mjs   — exits non-zero on any failure.
import {
  layoutRingStrips, computeRollLayout, rollLayoutOrderLengthFt, rollConfigFromSetup, defaultRollSetup,
  figureRollPlans, rollReportRows, rollPlanFlags, roundUpToInch, seamLfForStrips, FILL_LANE_UNDER_IN,
} from "../frontend/src/lib/rollgoods.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const rect = (w, h, x = 0, y = 0) => [{ x, y }, { x: x + w, y }, { x: x + w, y: y + h }, { x, y: y + h }];
const near = (a, b, e = 1e-6) => Math.abs(a - b) <= e;
const inch = (ft) => Math.round(ft * 12 * 100) / 100;
// A carpet spec (plain here: no repeat, so the numbers are hand-checkable)
const STORED = { roll_width_ft: 12, roll_length_ft: 0, seam_allowance_in: 2, wall_overage_in: 1.5, doorway_overage_in: 1, direction: "auto", price_unit: "sy" };
const OFF = rollConfigFromSetup(STORED);
const ON = rollConfigFromSetup({ ...STORED, one_piece_to_roll_width: true });

console.log("the knob: absent = false (stored specs unchanged), a new spec mints true (D1-A)");
{
  ok(OFF.onePieceToRollWidth === false, "a stored spec without the field reads false");
  ok(rollConfigFromSetup({ ...STORED, one_piece_to_roll_width: "true" }).onePieceToRollWidth === false, "only a real true turns it on");
  ok(defaultRollSetup("carpet").one_piece_to_roll_width === true && defaultRollSetup("sheet_vinyl").one_piece_to_roll_width === true,
    "defaultRollSetup mints one_piece_to_roll_width true");
  ok(FILL_LANE_UNDER_IN === 12, "fill lanes are lanes under 12\"");
}

console.log("a room exactly one roll width wide (12.000 × 12.44 at 1.5\" trim)");
{
  const room = { id: "bed", name: "SUITE bedroom", ring: rect(12, 12.44) };
  const off = layoutRingStrips(room, "ns", OFF);
  ok(off.length === 2 && inch(off[0].coverMax - off[0].coverMin) === 140.5 && inch(off[1].coverMax - off[1].coverMin) === 3.5,
    "flag off: seams a 3.5\" sliver lane — lanes [140.5, 3.5]\" (the shipped rule)", JSON.stringify(off.map((s) => inch(s.coverMax - s.coverMin))));
  ok(!off[0].fill && off[1].fill === true, "the 3.5\" lane is tagged fill");
  const on = layoutRingStrips(room, "ns", ON);
  ok(on.length === 1 && on[0].onePiece === true && on[0].sideTrimIn === 0, "flag on: ONE lane, side trim 0 (the roll is used edge to edge)", JSON.stringify(on[0]));
  ok(near(on[0].laneMax - on[0].laneMin, 12), "the piece is exactly the roll width");
  ok(near(on[0].runMax - on[0].runMin, 12.44 + 2 * 0.125), "run ends keep their 1.5\" trim (12.44 + 2 × 1.5\" = 12.69 ft)");
  ok(!on[0].fill, "one piece: nothing to flag");
  // auto direction: 1 lane N/S (12.0 wide) beats 2 lanes E/W (12.44 wide)
  const lay = computeRollLayout([{ id: "bed", ring: rect(12, 12.44) }], ON);
  ok(lay.strips.length === 1 && lay.directions.bed === "ns", "auto runs it the way that fits one width");
  ok(near(roundUpToInch(rollLayoutOrderLengthFt(lay.strips)), 12.75), "order 12.75 LF (12.69 → inch) = 17.0 SY", String(rollLayoutOrderLengthFt(lay.strips)));
  const layOff = computeRollLayout([{ id: "bed", ring: rect(12, 12.44) }], OFF);
  ok(layOff.strips.length === 2 && seamLfForStrips(layOff.strips) >= 12 && seamLfForStrips(lay.strips) === 0,
    "flag off it seams either way (2 lanes N/S and E/W, 12+ LF of seam); on, seam LF 0", `${seamLfForStrips(layOff.strips)} → ${seamLfForStrips(lay.strips)}`);
}

console.log("trim reduces only as far as the roll needs (\"we can reduce\")");
{
  // 11'-9.3" = 141.3": wider than 141" (one lane at 1.5" trim), so it used to seam
  const w = 141.3 / 12;
  const off = layoutRingStrips({ id: "b", ring: rect(w, 14) }, "ns", OFF);
  ok(off.length === 2, "flag off: an 11'-9.3\" room seams a 0.3\" lane");
  const on = layoutRingStrips({ id: "b", ring: rect(w, 14) }, "ns", ON);
  ok(on.length === 1 && near(on[0].sideTrimIn, 1.35, 0.01) && on[0].onePiece, "flag on: one lane, side trim 1.35\" each side ((144 − 141.3) / 2)", JSON.stringify(on[0].sideTrimIn));
  ok(near(on[0].laneMax - on[0].laneMin, 12), "and still exactly one roll width wide");
  // 11'-6": fit already — full trim both ways, and not marked as changed
  const fit = layoutRingStrips({ id: "c", ring: rect(11.5, 14) }, "ns", ON);
  const fitOff = layoutRingStrips({ id: "c", ring: rect(11.5, 14) }, "ns", OFF);
  ok(fit.length === 1 && !fit[0].onePiece && JSON.stringify(fit) === JSON.stringify(fitOff), "a room that already fit is byte-identical with the flag on");
}

console.log("a room wider than the roll still seams");
{
  const on = layoutRingStrips({ id: "w", ring: rect(12.1, 14) }, "ns", ON);
  ok(on.length === 2 && !on[0].onePiece, "12.1 ft wide: two lanes with the flag on");
  const al = layoutRingStrips({ id: "al", name: "2BR bedroom 1", ring: rect(12.275, 19.22) }, "ns", ON);
  ok(al.length === 2 && inch(al[1].coverMax - al[1].coverMin) === 6.8 && al[1].fill === true,
    "12'-3.3\": lanes [140.5, 6.8]\", the 6.8\" lane is a fill", JSON.stringify(al.map((s) => inch(s.coverMax - s.coverMin))));
  const wide = layoutRingStrips({ id: "x", ring: rect(20, 30) }, "ns", ON);
  ok(wide.length === 2 && wide.every((s) => !s.fill), "20 ft wide: lanes [140.5, 99.5]\" — no fill");
}

console.log("flag absent is byte-identical to the shipped engine");
{
  const items = [
    { id: "a", ring: rect(12, 12.44) }, { id: "b", ring: rect(141.3 / 12, 14) }, { id: "c", ring: rect(12.275, 19.22) },
    { id: "d", ring: [{ x: 0, y: 0 }, { x: 15, y: 0 }, { x: 15, y: 9 }, { x: 11, y: 9 }, { x: 11, y: 18 }, { x: 0, y: 18 }] },
  ];
  const strip = (s) => [s.id, s.laneAxis, s.runMin, s.runMax, s.laneMin, s.laneMax, s.cutX, s.cutY];
  const a = computeRollLayout(items, OFF), b = computeRollLayout(items, { ...OFF, onePieceToRollWidth: undefined });
  ok(JSON.stringify(a.strips.map(strip)) === JSON.stringify(b.strips.map(strip)), "stored spec (field absent) = explicit false, strip for strip");
  const c = computeRollLayout(items, ON);
  ok(rollLayoutOrderLengthFt(c.strips) < rollLayoutOrderLengthFt(a.strips) - 1, "and on, the same rooms order less",
    `${rollLayoutOrderLengthFt(a.strips)} → ${rollLayoutOrderLengthFt(c.strips)}`);
}

console.log("off-column seams (patterned, 144\" width repeat)");
{
  const pat = { ...ON, patternRepeatLengthIn: 144, patternRepeatWidthIn: 144, patternMatchScope: "seamed" };
  // the 2BR bedroom's 10.3" piece nests beside a 10.5-ft room at cutY 10.75: off the column
  const lay = computeRollLayout([{ id: "al", name: "2BR bedroom 1", ring: rect(12.275, 19.22) }, { id: "k", name: "den", ring: rect(10.5, 30) }], { ...pat, direction: "ns" });
  const al2 = lay.strips.find((s) => s.srcId === "al" && s.laneIndex === 1);
  ok(al2 && al2.cutY > 0.01 && al2.offColumn === true && lay.offColumnLanes === 1, "a seamed lane nested at cutY ≠ k·Wr is tagged offColumn", JSON.stringify({ cutY: al2 && al2.cutY }));
  ok(!lay.strips.find((s) => s.srcId === "al" && s.laneIndex === 0).offColumn, "the wide lane's seam edge sits on the roll edge (column 1) — fine");
  ok(!lay.strips.find((s) => s.srcId === "k").offColumn, "a one-lane room is never checked");
  const plain = computeRollLayout([{ id: "al", ring: rect(12.275, 19.22) }, { id: "k", ring: rect(10.5, 30) }], { ...ON, direction: "ns" });
  ok(plain.offColumnLanes === 0 && plain.strips.every((s) => !s.offColumn), "plain goods: no column check");
  const odd = computeRollLayout([{ id: "al", ring: rect(12.275, 19.22) }, { id: "k", ring: rect(10.5, 30) }], { ...pat, patternRepeatWidthIn: 100, direction: "ns" });
  ok(odd.offColumnLanes === 0, "a width repeat that does not divide the roll is the mismatch warning's job, not this flag");
  ok(near(rollLayoutOrderLengthFt(lay.strips), rollLayoutOrderLengthFt(computeRollLayout([{ id: "al", ring: rect(12.275, 19.22) }, { id: "k", ring: rect(10.5, 30) }], { ...pat, direction: "ns" }).strips)),
    "flags never move a quantity");
}

console.log("the plan: one-piece rooms, fills, flags, report row");
{
  const rs = { ...STORED, pattern_repeat_length_in: 144, pattern_repeat_width_in: 144, pattern_match_scope: "seamed" };
  const conds = [
    { id: "suite", finish_tag: "CPT-X — SUITE", flooring_type: "carpet", family_id: "f", multiplier: 6, roll_setup: { ...rs, one_piece_to_roll_width: true } },
    { id: "al2", finish_tag: "CPT-X — 2BR", flooring_type: "carpet", family_id: "f", multiplier: 4, roll_setup: { ...rs, one_piece_to_roll_width: true } },
  ];
  const rooms = [
    { id: "bed", condId: "suite", name: "SUITE bedroom", ring: rect(12, 12.44), areaSf: 149.28 },
    { id: "al", condId: "al2", name: "2BR bedroom 1", ring: rect(12.275, 19.22), areaSf: 235.93 },
  ];
  const [p] = figureRollPlans(conds, rooms);
  ok(p.onePieceRooms === 1 && p.fillLanes === 1 && p.seamedRooms === 1, "1 room laid one piece, 1 fill lane, 1 seamed room (one unit)", JSON.stringify([p.onePieceRooms, p.fillLanes, p.seamedRooms]));
  const fill = p.flags.find((f) => f.code === "fill_lanes");
  ok(fill && /2BR bedroom 1 6\.8″/.test(fill.message) && fill.count === 1, "the fill flag names the room and its width", fill && fill.message);
  ok(near(p.seamLfByCond.al2, 19.22) && !p.seamLfByCond.suite, "seam LF: the 2BR keeps 19.22, the suite has none");
  const [row] = rollReportRows([p]);
  ok(row.fill_lanes === 1 && row.one_piece_rooms === 1, "the report row carries the counts");
  const [q] = figureRollPlans(conds.map((c) => ({ ...c, roll_setup: rs })), rooms);
  ok(q.onePieceRooms === 0 && q.fillLanes === 2 && q.seamedRooms === 2 && q.orderQty > p.orderQty,
    "the same family on stored specs: 2 seamed rooms, 2 fills, more SY", `${q.orderQty.toFixed(2)} vs ${p.orderQty.toFixed(2)}`);
  const [r0] = rollReportRows([q]);
  ok(!("one_piece_rooms" in r0), "absent counts stay off the row (additive)");
  ok(rollPlanFlags([]).length === 0, "nothing to flag → no flags");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall green");
