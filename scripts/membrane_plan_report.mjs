// Replay a SAVED canvas document through lib/membranes.js figureMembranePlans — the same figure the
// canvas's membranePlan memo sends — and print the numbers a hand-eval reads. Nothing is written.
//
//   node scripts/membrane_plan_report.mjs <annotations.json> (--page WxH | --dims '{"<sheet>":[w,h]}')
//        [--tag T[,T2]] [--what-if <preset>] [--coverage-sf N] [--json]
//
// --page / --dims  each sheet's page size in canvas px at RENDER_SCALE 2 (pt × 2 — a 42"×30" sheet
//                  is 6048x4320). A sheet with no size is reported and left out, never guessed.
// --tag            only conditions whose finish tag starts with one of these.
// --what-if P      a WHAT-IF, in memory only: give every matched floor condition that has no
//                  membrane row a row with the preset P's profile (kerdi_200, ditra, …). The
//                  document on disk is never touched.
// --job-wide       a WHAT-IF: nest every matched condition's rooms as ONE plan (as if they were one
//                  family), to see what cross-scope offcut sharing would save.
// --no-splice      a WHAT-IF: figure every matched membrane profile with max_splices_per_drop 0.
// --rule R         a WHAT-IF: figure every matched profile under splice rule R — full_pieces (splice
//                  only to take a roll off the order; every profile minted since 2026-09-27) or
//                  least_sf (D5-A/D6-B, what a stored profile without the field keeps).
// --wall-height FROM=TO  a WHAT-IF: every matched Surface run drawn at FROM ft is taken at TO ft
//                  (e.g. 10.75=10 — the Liminal pass-6 ceiling).
// --coverage-sf N  the coverage row it replaces (default: the row's own coverage, else 323 — the
//                  30 m roll every sourcebook KERDI/DITRA row defaults to): ceil(net ÷ N) × N.
// Client snapshots stay OUT of the repo — the path is always an argument.
import fs from "node:fs";
import { computeLaneCount } from "../frontend/src/lib/rollgoods.js";
import { figureMembranePlans, membraneConfig, membraneProfileFromPreset, membranePreset, membranePlanPayload, membraneSpliceLine, ftIn } from "../frontend/src/lib/membranes.js";

const argv = process.argv.slice(2);
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const file = argv.find((a, i) => !a.startsWith("--") && !(i > 0 && argv[i - 1].startsWith("--") && argv[i - 1] !== "--json"));
if (!file) {
  console.error("usage: membrane_plan_report.mjs <annotations.json> (--page WxH | --dims '{…}') [--tag T] [--what-if preset] [--coverage-sf N] [--json]");
  process.exit(2);
}
const ann = JSON.parse(fs.readFileSync(file, "utf8"));
const page = opt("--page") ? opt("--page").split("x").map(Number) : null;
const dims = opt("--dims") ? JSON.parse(opt("--dims")) : {};
const tags = opt("--tag") ? opt("--tag").split(",").map((t) => t.trim().toUpperCase()) : null;
const whatIf = opt("--what-if");
const covArg = Number(opt("--coverage-sf")) || 0;
const hit = (c) => !tags || tags.some((t) => String(c.finish_tag || "").toUpperCase().startsWith(t));

let conditions = (ann.conditions || []).filter(hit);
if (whatIf) {
  if (!membranePreset(whatIf)) { console.error(`no preset ${whatIf}`); process.exit(2); }
  const floorConds = new Set((ann.shapes || []).filter((s) => ["floor_area", "surface_area"].includes(s.measure_role || "floor_area")).map((s) => s.condition_id));
  conditions = conditions.map((c) => (floorConds.has(c.id) && !(c.buildup || []).some((b) => b && b.roll_profile)
    ? { ...c, buildup: [...(c.buildup || []), { key: `whatif-${whatIf}`, role: "membrane", item: `${membranePreset(whatIf).label} (what-if)`, unit: "roll", basis: "area_sf", sundry: true, roll_profile: membraneProfileFromPreset(whatIf) }] }
    : c));
}
if (argv.includes("--job-wide")) conditions = conditions.map((c) => ({ ...c, family_id: "job-wide-what-if" }));
// every membrane row of `conds` with its profile's end splices forced to `k`
const withSplices = (conds, k) => conds.map((c) => ({ ...c, buildup: (c.buildup || []).map((b) => (b && b.roll_profile ? { ...b, roll_profile: { ...b.roll_profile, max_splices_per_drop: k } } : b)) }));
if (argv.includes("--no-splice")) conditions = withSplices(conditions, 0);
if (opt("--rule")) conditions = conditions.map((c) => ({ ...c, buildup: (c.buildup || []).map((b) => (b && b.roll_profile ? { ...b, roll_profile: { ...b.roll_profile, splice_rule: opt("--rule") } } : b)) }));
const upp = Object.fromEntries((ann.sheets || []).map((s) => [s.sheet_id, s.units_per_px]));
const byId = new Map(conditions.map((c) => [c.id, c]));
const rooms = [], walls = [], unsized = new Set(), floorRingsBySheet = {};
const allById = new Map((ann.conditions || []).map((c) => [c.id, c]));
const wallCls = (c) => c && (c.labor_class === "wall" || c.labor_class === "thin_brick");
const [wallFrom, wallTo] = (opt("--wall-height") || "").split("=").map(Number);
for (const s of ann.shapes || []) {
  const role = s.measure_role || "floor_area";
  if ((role !== "floor_area" && role !== "surface_area") || !upp[s.sheet_id]) continue;
  const d = dims[s.sheet_id] || page;
  if (!d) { if (byId.has(s.condition_id)) unsized.add(s.sheet_id); continue; }
  const pts = (s.verts_norm || []).map(([x, y]) => ({ x: x * d[0] * upp[s.sheet_id], y: y * d[1] * upp[s.sheet_id] }));
  // every floor region on the sheet (any condition): where the room is, for inside vs outside corners
  if (role === "floor_area" && pts.length >= 3 && !wallCls(allById.get(s.condition_id))) (floorRingsBySheet[s.sheet_id] ||= []).push(pts);
  if (!byId.has(s.condition_id)) continue;
  if (role === "surface_area") {
    const c = byId.get(s.condition_id);
    let h = s.height_override === true ? Number(s.height_ft) || 0 : Number(s.height_ft) || Number(c.height_ft) || 0;
    let area = s.computed?.area_sf || 0;
    if (wallTo > 0 && Math.abs(h - wallFrom) < 1e-6) { area = area * wallTo / h; h = wallTo; }
    if (pts.length >= 2 && h > 0) walls.push({ id: s.id, condId: s.condition_id, name: s.label || "", pts, heightFt: h, areaSf: area, sheet: s.sheet_id });
    continue;
  }
  if (pts.length >= 3) rooms.push({ id: s.id, condId: s.condition_id, name: s.label || "", ring: pts, areaSf: s.computed?.area_sf || 0, sheet: s.sheet_id });
}
if (unsized.size) console.error(`no --dims/--page for ${[...unsized].join(", ")} — those rooms are left out`);
const unconfirmed = (ann.sheets || []).filter((s) => s.scale_origin && s.scale_origin.confirmed === false).map((s) => s.sheet_id);

const plans = figureMembranePlans(conditions, rooms, walls, floorRingsBySheet);
// the same rows never spliced (max_splices_per_drop 0) — the reference beside a spliced order
const unspliced = new Map(figureMembranePlans(withSplices(conditions, 0), rooms, walls, floorRingsBySheet).map((q) => [q.condIds.join(","), q]));
if (argv.includes("--json")) { console.log(JSON.stringify(plans.map(membranePlanPayload), null, 1)); process.exit(0); }

const n = (v, d = 1) => (Math.round(v * 10 ** d) / 10 ** d).toLocaleString("en-US");
for (const p of plans) {
  const cov = covArg || (() => { const c = byId.get(p.conditionId); const row = (c.buildup || []).find((b) => b.key === p.rowKeyByCond[c.id]); return Number(row?.coverage) || 323; })();
  const covRolls = Math.ceil(p.netSf / cov - 1e-9);
  console.log(`\n== ${p.rowItem} on ${p.finishTag}${p.condIds.length > 1 ? ` (+${p.condIds.length - 1} conditions)` : ""}`);
  console.log(`   profile: ${p.profile.preset || "custom"} · ${p.seamTreatment}${p.seamTreatment === "overlap" ? ` ${p.profile.overlap_in}"` : ""} seams · band at walls ${p.profile.band_at_walls ? "yes" : "no"} · end splices ≤ ${p.maxSplices}/drop (${p.spliceTreatment}) · rule ${p.spliceRule}`);
  console.log(`   rooms ${p.rooms} · on the rolls ${p.roomCopies} (×N nested) · cuts ${p.cuts} · cut ${n(p.cutLf, 2)} LF of ${ftIn(p.widthIn / 12)} roll`);
  console.log(`   ORDER: ${p.rolls.map((x) => `${x.count} × ${x.code} ${x.label} (${n(x.sf, 0)} SF)`).join(" + ")} = ${n(p.orderSf, 0)} SF`);
  console.log(`   net ${n(p.netSf, 2)} SF → waste ${p.wastePct == null ? "—" : `${n(p.wastePct * 100, 1)}%`} · coverage row today: ceil(${n(p.netSf, 2)} ÷ ${cov}) = ${covRolls} × ${cov} = ${n(covRolls * cov, 0)} SF`);
  console.log(`   seams: lap ${n(p.lapSeamLf, 2)} LF · butt ${n(p.buttSeamLf, 2)} LF · floor/wall perimeter ${n(p.perimeterLf, 2)} LF → band ${n(p.bandLf, 2)} LF (+10% = ${n(p.bandLf * 1.1, 2)} → ${Math.ceil(p.bandLf * 1.1 / (98 + 5 / 12) - 1e-9)} × 98'5" KERDI-BAND)`);
  if (p.wallLf > 0) {
    console.log(`   walls: ${n(p.wallLf, 2)} LF unwrapped · corners ${p.insideCorners} inside / ${p.outsideCorners} outside${p.unknownCorners ? ` / ${p.unknownCorners} unknown` : ""} · foot banded ${n(p.floorLineLf, 2)} LF`);
    for (const w of p.walls) console.log(`     wall ${w.runIds.join("+")}: ${n(w.lengthFt, 2)}' × ${n(w.heightFt, 2)}' ×${w.copies} · ${w.inside} in / ${w.outside} out${w.unknown ? ` / ${w.unknown} ?` : ""} (face from ${w.faceFrom}) → ran ${p.directions[w.id]}`);
    for (const wn of p.warnings || []) console.log(`   ⚑ ${wn.message}`);
  }
  // END SPLICES (D6-B) — their own line: count, LF, and where each lands (drop, feet from its start)
  const at = p.layout.strips.filter((s) => s.splices?.length).map((s) => `${s.srcId}#${s.laneIndex ?? 0} @${n(s.splices[0].atFt, 2)}'`);
  console.log(`   splices: ${membraneSpliceLine(p)}${at.length ? ` — ${at.slice(0, 8).join(", ")}${at.length > 8 ? ` … +${at.length - 8}` : ""}` : ""}`);
  if (p.fullPiece) console.log(`   full pieces: ${p.fullPiece.rolls.map((x) => `${x.count} × ${x.label}`).join(" + ")} = ${n(p.fullPiece.orderSf, 0)} SF on ${p.fullPiece.rollCount} roll${p.fullPiece.rollCount === 1 ? "" : "s"}${p.splices ? ` → spliced to ${p.rollCount} (${p.shortPieces} short piece${p.shortPieces === 1 ? "" : "s"})` : " → kept (no splice takes a roll off the order)"}`);
  console.log(`   candidates: ${p.candidates.map((c) => `${c.widthIn}"/${c.spliced ? `spliced(${c.splices})` : `${n(c.packLenFt, 2)}'`} → ${n(c.orderSf, 0)} SF [${c.rolls.join(" ")}]`).join(" | ")}`);
  {
    const q = unspliced.get(p.condIds.join(","));
    if (q && p.maxSplices > 0) console.log(`   never spliced (max_splices_per_drop 0, reference): ${q.rolls.map((x) => `${x.count} × ${x.label}`).join(" + ")} = ${n(q.orderSf, 0)} SF${q.orderSf > p.orderSf + 1e-6 ? ` → the splices save ${n(q.orderSf - p.orderSf, 0)} SF` : " (splicing saves nothing here)"}`);
  }
  // the per-room hand check: bounding size, lanes each way at this width (overlap ÷ 2 per seam edge)
  const cfg = membraneConfig(p.profile, p.widthIn, p.packLenFt);
  for (const it of rooms.filter((r) => p.condIds.includes(r.condId))) {
    const xs = it.ring.map((q) => q.x), ys = it.ring.map((q) => q.y);
    const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys);
    const lanesNs = computeLaneCount(w * 12, p.widthIn, cfg.seamAllowanceIn, cfg.wallOverageIn);
    const lanesEw = computeLaneCount(h * 12, p.widthIn, cfg.seamAllowanceIn, cfg.wallOverageIn);
    const c = byId.get(it.condId);
    const dir = p.directions[it.id];
    console.log(`     ${c.finish_tag} ×${Math.round(Number(c.multiplier) || 1)} ${it.name || it.id}: ${n(w, 2)}' × ${n(h, 2)}' (${n(it.areaSf, 2)} SF) — N/S ${lanesNs} × ${n(h, 2)}' = ${n(lanesNs * h, 2)} LF · E/W ${lanesEw} × ${n(w, 2)}' = ${n(lanesEw * w, 2)} LF → ran ${dir}`);
  }
}
if (unconfirmed.length && plans.length) console.log(`\nNOTE: ${unconfirmed.length} sheet scale(s) set by an agent and not yet confirmed by a human — the geometry above is only as good as those scales.`);
if (!plans.length) console.log("no membrane rows with a roll profile on the matched conditions (try --what-if kerdi_200)");
