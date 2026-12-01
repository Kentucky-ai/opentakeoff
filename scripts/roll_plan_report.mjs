// Figure a project's roll-goods plans OFFLINE, through the same lib/rollgoods.js
// figureRollPlans the canvas runs, from a saved annotations document — the review /
// what-if tool for a roll spec, and the REPLAY HARNESS every roll-engine change is measured
// with. Quantities only. The snapshot is always an argument: client data never lives here.
//
//   node scripts/roll_plan_report.mjs <annotations.json> (--page 6048x4320 | --dims '{"<sheet>":[w,h]}')
//        [--tag CPT-5] [--set k=v …] [--set-tag CPT-5] [--engine <rollgoods.js>]
//        [--table] [--compare] [--audit] [--by-cond] [--fill-under 12]
//
// --dims   each sheet's page size in canvas px at RENDER_SCALE 2 (pt × 2 — a 42"×30" sheet is
//          6048×4320); the canvas reads it off the PDF, this script is told.
// --page   one size for every sheet --dims leaves out.
// --tag    only plans whose base tag matches.
// --set    override a roll_setup field on every roll condition (numbers and true/false parse),
//          so a spec change is priced before it is made; --set-tag limits --set to conditions
//          whose finish tag starts with it (repeatable).
// --engine replay through another checkout's lib/rollgoods.js (main vs a branch, same snapshot).
// --table  the golden table (markdown): net / plain / order in the sell unit, seam LF, lanes.
// --compare diff every figured plan against the `roll_plans` the canvas STORED on its last save;
//          exits 1 on any mismatch — "the replay reproduces the stored cut plan" is this check.
// --audit  seamed rooms with each lane's coverage width, fill/sliver lanes under --fill-under
//          inches (default 12), and seamed patterned lanes whose seam is off a pattern column.
// --by-cond per condition of each plan: ×N, net SY, lanes, seamed rooms, seam LF (1 unit / ×N).
// Without a mode flag it prints one JSON line per plan (the original output).
import fs from "fs";
import path from "path";
import { pathToFileURL } from "url";
import { roomsFromAnnotations, parseSetValue, patchConditions, comparePlans, auditPlan, summarizePlan, conditionRows } from "./roll_replay.mjs";

const args = process.argv.slice(2);
const file = args[0];
const opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const many = (k) => args.flatMap((a, i) => (a === k ? [args[i + 1]] : []));
const flag = (k) => args.includes(k);
if (!file || file.startsWith("--")) {
  console.error("usage: roll_plan_report.mjs <annotations.json> (--page WxH | --dims '{…}') [--tag T] [--set k=v] [--set-tag T] [--engine path] [--table] [--compare] [--audit] [--by-cond]");
  process.exit(2);
}
const enginePath = opt("--engine") ? pathToFileURL(path.resolve(opt("--engine"))).href : new URL("../frontend/src/lib/rollgoods.js", import.meta.url).href;
const RG = await import(enginePath);
const { figureRollPlans, isRollType, seamLfForStrips, rollPlanPayload } = RG;

const ann = JSON.parse(fs.readFileSync(file, "utf8"));
const dims = JSON.parse(opt("--dims") || "{}");
const page = opt("--page") ? opt("--page").split("x").map(Number) : null;
const tag = opt("--tag");
const patch = Object.fromEntries(many("--set").map((s) => { const i = s.indexOf("="); return [s.slice(0, i), parseSetValue(s.slice(i + 1))]; }));
const setTags = many("--set-tag");
const conditions = patchConditions(ann.conditions || [], patch, { isRollType, tags: setTags.length ? setTags : null });
const { rooms, unsized } = roomsFromAnnotations(ann, { conditions, dims, page, isRollType });
if (unsized.length) console.error(`no --dims/--page for ${unsized.join(", ")} — those rooms are left out`);

const t0 = Date.now();
const all = figureRollPlans(conditions, rooms);
const ms = Date.now() - t0;
const plans = all.filter((p) => !tag || p.finishTag === tag);
const r1 = (v) => Math.round(v * 10) / 10;
let exit = 0;

if (flag("--table")) {
  const f = (v, d = 1) => (v == null ? "—" : Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
  console.log(`engine: ${enginePath.replace(/^file:\/\//, "")}${Object.keys(patch).length ? ` · set ${JSON.stringify(patch)}${setTags.length ? ` on ${setTags.join(",")}` : ""}` : ""} · ${rooms.length} rooms · ${ms} ms`);
  console.log("| Plan | Unit | Net | Plain order | Order | Over net | Order LF | Cuts | Lanes (1 unit) | Seamed rooms | Seam LF (1 unit) | Seam LF (all units) | Rolls |");
  console.log("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|");
  for (const p of plans) {
    const s = summarizePlan(p, { seamLfForStrips });
    console.log(`| ${s.tag} | ${s.unit.toUpperCase()} | ${f(s.net)} | ${f(s.plain)} | **${f(s.order)}** | ${f(s.over_net_pct)}% | ${f(s.order_lf, 2)} | ${s.cuts} | ${s.lanes_one_unit} | ${s.seamed_rooms} | ${f(s.seam_lf_one_unit, 2)} | ${f(s.seam_lf_all_units, 2)} | ${s.rolls} |`);
  }
}

if (flag("--compare")) {
  const rows = comparePlans(plans, (ann.roll_plans || []).filter((st) => plans.some((p) => p.key === st.key) || !tag), rollPlanPayload);
  let bad = 0;
  for (const r of rows) {
    if (r.missing) { bad++; console.log(`✗ ${r.key}: stored plan not produced by the replay`); continue; }
    if (!r.stored) { bad++; console.log(`✗ ${r.tag} (${r.key}): no stored plan to compare`); continue; }
    const diffs = r.fields.filter((x) => !x.ok);
    if (diffs.length) bad++;
    const head = r.fields.find((x) => x.field === "order_qty");
    console.log(`${diffs.length ? "✗" : "✓"} ${r.tag.padEnd(7)} order ${head ? `${head.figured} = stored ${head.stored}` : "?"}${diffs.length ? ` · DIFF ${diffs.map((x) => `${x.field} ${x.stored}→${x.figured}`).join(", ")}` : ` · ${r.fields.length} fields match`}`);
  }
  console.log(bad ? `${bad} of ${rows.length} plans differ from the stored roll_plans` : `all ${rows.length} plans reproduce the stored roll_plans`);
  if (bad) exit = 1;
}

if (flag("--by-cond")) {
  for (const p of plans) {
    console.log(`${p.finishTag} (${p.priceUnit.toUpperCase()}, ${p.condIds.length} conditions)`);
    for (const c of conditionRows(p, rooms, conditions)) {
      console.log(`  ${c.tag.padEnd(34)} ×${String(c.mult).padEnd(3)} rooms ${String(c.rooms).padStart(2)} · net ${String(c.net_sy).padStart(7)} SY · lanes/unit ${String(c.lanes_one_unit).padStart(2)} · seamed ${c.seamed_rooms} · seam LF ${c.seam_lf_one_unit} /unit, ${c.seam_lf_all_units} ×N`);
    }
  }
}

if (flag("--audit")) {
  const fillUnderIn = Number(opt("--fill-under") || 12);
  for (const p of plans) {
    const a = auditPlan(p, { fillUnderIn, seamLfForStrips });
    console.log(`${a.tag}: ${a.seamedRooms.length} seamed rooms/bands (unit 1) · ${a.fills.length} fill lanes < ${fillUnderIn}" · ${a.widthRepeatIn ? `${a.offColumn.length} of ${a.matchedLanes} seamed lanes off a ${r1(a.widthRepeatIn)}" pattern column (${a.offColumnSf} SF of cut)` : "no width repeat"}`);
    for (const s of a.seamedRooms) console.log(`    seamed  ${s.label.slice(0, 44).padEnd(44)} lanes cover [${s.coverIn.join(", ")}]" · run ${s.runFt} ft`);
    for (const x of a.fills) console.log(`    FILL    ${x.label.slice(0, 44).padEnd(44)} lane ${x.lane + 1}/${x.of} covers ${x.coverIn}"`);
    for (const x of a.offColumn.slice(0, 12)) console.log(`    OFF-COL ${x.label.slice(0, 44).padEnd(44)} lane ${x.lane + 1}/${x.of} at ${x.cutY} ft across, ${x.widthIn}" wide, run ${x.runFt} ft`);
    if (a.offColumn.length > 12) console.log(`    … ${a.offColumn.length - 12} more off-column lanes`);
  }
}

if (!flag("--table") && !flag("--compare") && !flag("--by-cond") && !flag("--audit")) {
  for (const p of plans) {
    const u = p.priceUnit.toUpperCase();
    console.log(JSON.stringify({
      tag: p.finishTag, conditions: p.condIds.length, units: p.units, rooms: p.rooms, room_copies: p.roomCopies,
      [`net_${u}`]: r1(p.netQty), [`order_${u}`]: r1(p.orderQty), order_lf: Math.round(p.orderLf * 100) / 100, over_net_pct: r1((p.orderQty / p.netQty - 1) * 100),
      cuts: p.cuts, seamed_rooms: p.seamedRooms, runs: p.runs, seam_lf_all_units: seamLfForStrips(p.layout.strips),
      pattern_extra_lf: p.layout.pattern ? r1(p.orderLf - p.plainLf) : 0, search: p.layout.search,
    }));
  }
}
process.exit(exit);
