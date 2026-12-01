// Node tests for the roll-plan REPLAY harness (scripts/roll_replay.mjs + the
// scripts/roll_plan_report.mjs CLI) — the ruler every roll-engine phase is measured with.
// A small hand-built canvas document (no client data): one sheet at 1/4" = 1'-0", a ×N family
// of patterned broadloom with room dims that mirror real unit bedrooms (a 12'-0" bedroom, a
// 12'-3.3" bedroom) plus a plain sheet-vinyl room. The "stored" plan is what the canvas would
// have sent on save (rollPlanPayload), round-tripped through JSON like annotations.json.
// Run: node scripts/test_roll_replay.mjs   — exits non-zero on any failure.
import fs from "fs";
import os from "os";
import path from "path";
import { spawnSync } from "child_process";
import { fileURLToPath } from "url";
import { figureRollPlans, rollPlanPayload, isRollType, defaultRollSetup, seamLfForStrips } from "../frontend/src/lib/rollgoods.js";
import { roomsFromAnnotations, patchConditions, parseSetValue, comparePlans, auditPlan, summarizePlan, conditionRows } from "./roll_replay.mjs";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// ── the document ─────────────────────────────────────────────────────────────
const PAGE = [6048, 4320], UPP = 1 / 18;                 // a 42"×30" sheet at 1/4" = 1'-0"
const toNorm = (pts, ox, oy) => pts.map(([x, y]) => [(x + ox) / (PAGE[0] * UPP), (y + oy) / (PAGE[1] * UPP)]);
const rectPts = (w, h) => [[0, 0], [w, 0], [w, h], [0, h]];
// a STORED spec as the canvas wrote it before any newer optional field — keys spelled out, so a
// default minted later (defaultRollSetup) never changes what this document figures
const { roll_width_ft, roll_length_ft, seam_allowance_in, doorway_overage_in, direction, price_unit } = defaultRollSetup("carpet");
const rs5 = { roll_width_ft, roll_length_ft, seam_allowance_in, doorway_overage_in, direction, price_unit, wall_overage_in: 1.5, pattern_repeat_length_in: 144, pattern_repeat_width_in: 144, pattern_match_scope: "seamed" };
const conditions = [
  { id: "c-root", finish_tag: "CPT-X", flooring_type: "carpet", family_id: "fam", roll_setup: rs5 },
  { id: "c-suite", finish_tag: "CPT-X — SUITE", flooring_type: "carpet", family_id: "fam", variant_of: "c-root", multiplier: 6, roll_setup: rs5 },
  { id: "c-2br", finish_tag: "CPT-X — 2BR", flooring_type: "carpet", family_id: "fam", variant_of: "c-root", multiplier: 4, roll_setup: rs5 },
  { id: "c-sv", finish_tag: "SV-X", flooring_type: "sheet_vinyl", roll_setup: { ...defaultRollSetup("sheet_vinyl"), roll_width_ft: 6.5833 } },
  { id: "c-lvt", finish_tag: "LVT-X", flooring_type: "lvt" },
];
const room = (id, cond, w, h, ox, oy, label) => ({ id, condition_id: cond, sheet_id: "S1", label, measure_role: "floor_area",
  verts_norm: toNorm(rectPts(w, h), ox, oy), computed: { area_sf: Math.round(w * h * 100) / 100 } });
const ann = {
  sheets: [{ sheet_id: "S1", units_per_px: UPP }, { sheet_id: "S2", units_per_px: null }],
  conditions,
  shapes: [
    room("suite-bed", "c-suite", 12.0, 12.44, 10, 10, "SUITE bedroom"),        // exactly one roll width
    room("suite-liv", "c-suite", 11.5, 15.0, 30, 10, "SUITE living"),
    room("br-bed", "c-2br", 12.275, 19.22, 10, 40, "2BR bedroom 1"),         // a real seam, 6.8" fill
    room("br-bed2", "c-2br", 10.8, 11.6, 30, 40, "2BR bedroom 2"),
    room("sv-bath", "c-sv", 8.0, 9.5, 60, 10, "bath"),
    room("lvt-kit", "c-lvt", 10, 10, 60, 40, "kitchen"),                     // not roll goods
    { ...room("cut", "c-suite", 2, 2, 12, 12, "column"), measure_role: "deduct" },
    { ...room("unscaled", "c-suite", 10, 10, 1, 1, "unscaled"), sheet_id: "S2" },
  ],
};
const stored = figureRollPlans(conditions, roomsFromAnnotations(ann, { conditions, page: PAGE, isRollType }).rooms).map(rollPlanPayload);
const doc = JSON.parse(JSON.stringify({ ...ann, roll_plans: stored }));   // what annotations.json holds

console.log("rooms — the canvas's room model");
{
  const { rooms, unsized } = roomsFromAnnotations(doc, { conditions: doc.conditions, page: PAGE, isRollType });
  ok(rooms.length === 5, "5 roll rooms: floor_area of a roll type on a scaled sheet (no LVT, no deduct, no unscaled sheet)", `got ${rooms.length}`);
  const bed = rooms.find((r) => r.id === "suite-bed");
  const xs = bed.ring.map((p) => p.x);
  ok(Math.abs(Math.max(...xs) - Math.min(...xs) - 12) < 1e-9, "ring comes back in FEET off units_per_px × page size (12.000 ft)");
  ok(unsized.length === 0, "every scaled sheet sized by --page");
  const d = roomsFromAnnotations(doc, { conditions: doc.conditions, dims: {}, isRollType });
  ok(d.rooms.length === 0 && d.unsized.join() === "S1", "no page size → the sheet is reported, never guessed");
  const d2 = roomsFromAnnotations(doc, { conditions: doc.conditions, dims: { S1: PAGE }, isRollType });
  ok(d2.rooms.length === 5, "--dims per sheet works the same as --page");
}

console.log("compare — the replay reproduces the stored plan");
{
  const { rooms } = roomsFromAnnotations(doc, { conditions: doc.conditions, page: PAGE, isRollType });
  const plans = figureRollPlans(doc.conditions, rooms);
  const rows = comparePlans(plans, doc.roll_plans, rollPlanPayload);
  ok(rows.length === 2 && rows.every((r) => r.ok), "both plans (carpet family, sheet vinyl) match every compared field", JSON.stringify(rows.filter((r) => !r.ok)));
  ok(rows[0].fields.some((f) => f.field === "order_qty") && rows[0].fields.length >= 8, "order_qty, order_lf, plain_lf, net, cuts, seamed rooms, rolls … are compared");
  const bad = JSON.parse(JSON.stringify(doc.roll_plans)); bad[0].order_qty += 0.02;
  const r2 = comparePlans(plans, bad, rollPlanPayload);
  ok(!r2[0].ok && r2[0].fields.find((f) => f.field === "order_qty" && !f.ok), "a 0.02 drift in a stored order_qty is caught");
  const lost = comparePlans(plans.slice(1), doc.roll_plans, rollPlanPayload);
  ok(lost.some((r) => r.missing && !r.ok), "a stored plan the replay no longer produces is a mismatch");
  const nostore = comparePlans(plans, [], rollPlanPayload);
  ok(nostore.every((r) => !r.ok && !r.stored), "a figured plan with nothing stored is not a pass");
}

console.log("audit — slivers and off-column seams");
{
  const { rooms } = roomsFromAnnotations(doc, { conditions: doc.conditions, page: PAGE, isRollType });
  const [cpt] = figureRollPlans(doc.conditions, rooms);
  const a = auditPlan(cpt, { fillUnderIn: 12, seamLfForStrips });
  const byLabel = Object.fromEntries(a.seamedRooms.map((s) => [s.label, s.coverIn]));
  ok(JSON.stringify(byLabel["SUITE bedroom"]) === "[140.5,3.5]", "a 12'-0\" room at 1.5\" trim seams a 3.5\" sliver (the shipped rule)", JSON.stringify(byLabel));
  ok(JSON.stringify(byLabel["2BR bedroom 1"]) === "[140.5,6.8]", "a 12'-3.3\" room seams a 6.8\" fill", JSON.stringify(byLabel));
  ok(a.fills.length === 2 && a.fills.every((f) => f.coverIn < 12), "both flagged as fill lanes < 12\"");
  ok(auditPlan(cpt, { fillUnderIn: 4, seamLfForStrips }).fills.length === 1, "the threshold is a knob (< 4\" keeps only the 3.5\" sliver)");
  ok(a.widthRepeatIn === 144 && a.matchedLanes === 2 * (6 + 4), "144\" width repeat: every copy's seamed lane is checked (2 lanes × (6 + 4) units)", `${a.matchedLanes}`);
  ok(a.offColumn.length <= a.matchedLanes && a.offColumn.every((x) => x.cutY > 0), "off-column lanes are ones whose seam is not on a column line");
  const [, sv] = figureRollPlans(doc.conditions, rooms);
  const b = auditPlan(sv, { seamLfForStrips });
  ok(b.widthRepeatIn === 0 && b.offColumn.length === 0, "plain goods: no width repeat, no column check");
}

console.log("summary + per condition");
{
  const { rooms } = roomsFromAnnotations(doc, { conditions: doc.conditions, page: PAGE, isRollType });
  const [cpt] = figureRollPlans(doc.conditions, rooms);
  const s = summarizePlan(cpt, { seamLfForStrips });
  ok(s.order === Math.round(cpt.orderQty * 10) / 10 && s.plain <= s.order + 1e-9 && s.net > 0, "order / plain / net in the sell unit");
  const rowsC = conditionRows(cpt, rooms, doc.conditions);
  const suite = rowsC.find((r) => r.tag === "CPT-X — SUITE");
  ok(suite.mult === 6 && suite.rooms === 2 && suite.seamed_rooms === 1 && Math.abs(suite.seam_lf_all_units - suite.seam_lf_one_unit * 6) < 0.011, "per condition: ×6, 2 rooms, 1 seamed, seam LF ×N = one unit × 6", JSON.stringify(suite));
  ok(Math.abs(s.seam_lf_all_units - rowsC.reduce((n, r) => n + r.seam_lf_all_units, 0)) < 0.02, "seam LF over every copy = Σ per condition ×N");
}

console.log("--set patches only roll conditions (and only the tagged ones)");
{
  ok(parseSetValue("1.5") === 1.5 && parseSetValue("true") === true && parseSetValue("false") === false && parseSetValue("seamed") === "seamed", "numbers and booleans parse");
  const p = patchConditions(doc.conditions, { wall_overage_in: 0 }, { isRollType, tags: ["CPT-X — SUITE"] });
  ok(p.find((c) => c.id === "c-suite").roll_setup.wall_overage_in === 0 && p.find((c) => c.id === "c-2br").roll_setup.wall_overage_in === 1.5, "--set-tag limits the patch");
  ok(p.find((c) => c.id === "c-lvt") === doc.conditions.find((c) => c.id === "c-lvt"), "a non-roll condition is untouched");
  ok(doc.conditions.find((c) => c.id === "c-suite").roll_setup.wall_overage_in === 1.5, "the document is never mutated");
}

console.log("CLI — exit code is the reproduction check");
{
  const here = path.dirname(fileURLToPath(import.meta.url));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "roll-replay-"));
  const good = path.join(tmp, "good.json"), bad = path.join(tmp, "bad.json");
  fs.writeFileSync(good, JSON.stringify(doc));
  const drift = JSON.parse(JSON.stringify(doc)); drift.roll_plans[0].cuts += 1;
  fs.writeFileSync(bad, JSON.stringify(drift));
  const run = (f, ...a) => spawnSync(process.execPath, [path.join(here, "roll_plan_report.mjs"), f, "--page", "6048x4320", ...a], { encoding: "utf8" });
  const g = run(good, "--compare");
  ok(g.status === 0 && /all 2 plans reproduce/.test(g.stdout), "--compare exits 0 when every plan reproduces", g.stdout + g.stderr);
  const b = run(bad, "--compare");
  ok(b.status === 1 && /cuts/.test(b.stdout), "--compare exits 1 and names the field that drifted", b.stdout);
  const t = run(good, "--table", "--audit", "--by-cond");
  ok(t.status === 0 && /\| CPT-X \| SY \|/.test(t.stdout) && /FILL/.test(t.stdout) && /CPT-X — SUITE/.test(t.stdout), "--table / --audit / --by-cond print", t.stdout + t.stderr);
  const e = run(good, "--table", "--engine", path.join(here, "../frontend/src/lib/rollgoods.js"));
  ok(e.status === 0 && /rollgoods\.js/.test(e.stdout), "--engine replays through a named rollgoods.js");
  const s = run(good, "--table", "--set", "wall_overage_in=0", "--set-tag", "CPT-X — SUITE");
  ok(s.status === 0 && /set \{"wall_overage_in":0\} on CPT-X — SUITE/.test(s.stdout), "--set / --set-tag are echoed in the table header", s.stdout);
  const plain = run(good);
  ok(plain.status === 0 && plain.stdout.trim().split("\n").every((l) => JSON.parse(l).tag), "no mode flag: the original one-JSON-line-per-plan output");
  fs.rmSync(tmp, { recursive: true, force: true });
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall green");
