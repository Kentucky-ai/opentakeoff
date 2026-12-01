// Replay a SAVED canvas document through the tile job (lib/tile/tileJob.js — Kevin Murphy's
// OpenTakeoff tile engine, ported, on this app's conditions + the #367 wall model) and print what a
// hand-check reads: per condition the pieces laid (full / cut / corner), the tiles bought, the laid
// net, the waste from the layout next to the company default waste, the corner option both ways, the Decisions,
// and the timings. Tiles and SF only — no cartons until the vendor quote.
// Nothing is written unless --json / --svg-dir asks.
//
//   node scripts/tile_layout_report.mjs <annotations.json> --dims '{"<sheet>":[w,h]}'
//        [--scope room|job] [--json out.json] [--svg-dir DIR] [--compare '{"<tag>": <sf>}']
//
// --dims     each sheet's page size in canvas px at RENDER_SCALE 2 (pt × 2). A sheet with no size is
//            reported and left out, never guessed.
// --scope    override every condition's offcut-reuse scope (to report room vs job side by side).
// --compare  a reference SF per tag (a hand takeoff) printed beside the layout's numbers.
// Client snapshots stay OUT of the repo — the paths are always arguments.
import fs from "node:fs";
import path from "node:path";
import { figureTileJob, tileRoomsFromShapes, measuredSfByCond, isLayoutOn, laidPieces, COMPANY_WASTE_PCT } from "../frontend/src/lib/tile/tileJob.js";
import { wallModelFromDoc, wallModelPayload } from "../frontend/src/lib/wallModel.js";
import { wallElevationSvg } from "../frontend/src/lib/wallElevationSvg.js";

const argv = process.argv.slice(2);
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const file = argv[0];
if (!file || file.startsWith("--")) {
  console.error("usage: tile_layout_report.mjs <annotations.json> --dims '{…}' [--scope room|job] [--json out.json] [--svg-dir DIR] [--compare '{…}']");
  process.exit(2);
}
const ann = JSON.parse(fs.readFileSync(file, "utf8"));
const dims = opt("--dims") ? JSON.parse(opt("--dims")) : {};
const compare = opt("--compare") ? JSON.parse(opt("--compare")) : {};
const scope = opt("--scope");
const sheetGeo = {};
for (const s of ann.sheets || []) if (dims[s.sheet_id] && s.units_per_px) sheetGeo[s.sheet_id] = { upp: s.units_per_px, w: dims[s.sheet_id][0], h: dims[s.sheet_id][1] };
let conditions = ann.conditions || [];
if (scope) conditions = conditions.map((c) => (isLayoutOn(c) ? { ...c, tile_setup: { ...c.tile_setup, reuse: { ...(c.tile_setup.reuse || {}), scope } } } : c));
const on = conditions.filter(isLayoutOn);
const { rooms, waiting } = tileRoomsFromShapes(ann.shapes, conditions, sheetGeo);
if (waiting.length) console.error(`no --dims (or no scale) for ${waiting.join(", ")} — those floors are left out`);
const model = wallModelFromDoc({ shapes: ann.shapes, conditions, sheetGeo });
const wall = wallModelPayload(model);
const shapeNorms = Object.fromEntries((ann.shapes || []).filter((s) => s.measure_role === "surface_area").map((s) => [s.id, s.verts_norm]));
const t0 = performance.now();
const job = figureTileJob({ conditions: on, rooms, wall, measuredByCond: measuredSfByCond(ann.shapes, conditions), shapeNorms });
const ms = performance.now() - t0;

const n = (v, d = 1) => (Math.round((Number(v) || 0) * 10 ** d) / 10 ** d).toLocaleString("en-US");
const pc = (v) => `${n((Number(v) || 0) * 100, 1)}%`;
console.log(`${path.basename(path.dirname(path.dirname(file)))} — ${on.length} tile conditions laid, ${job.regions.length} rooms / wall strips, ${Math.round(ms)} ms (job ${job.perf.ms} ms)${scope ? ` · reuse scope ${scope}` : ""}\n`);
const cById = new Map(conditions.map((c) => [c.id, c]));
let totNet = 0, totOrder = 0, totCompany = 0;
for (const agg of Object.values(job.byCond)) {
  const c = cById.get(agg.condId), p = agg.primary, ts = c.tile_setup, sku = ts.skus?.[0];
  console.log(`${agg.tag} ×${c.multiplier || 1} — ${sku ? `${sku.w_in}×${sku.h_in}"` : "no size"} ${ts.pattern}${ts.orientation ? ` (${ts.orientation})` : ""} @ ${ts.joint?.width_in}" joint [size ${ts.sources?.size?.status}, joint ${ts.sources?.joint?.status}, pattern ${ts.sources?.pattern?.status}] reuse ${ts.reuse?.scope}`);
  for (const e of agg.errors) console.log(`   ⛔ ${e.message}`);
  for (const ch of agg.chips) console.log(`   ⚑ ${ch.text}`);
  if (!p) { console.log(""); continue; }
  const company = p.netSf * (1 + COMPANY_WASTE_PCT);
  totNet += p.netSf; totOrder += p.orderSf; totCompany += company;
  console.log(`   laid: ${n(p.full, 0)} full · ${n(p.cut, 0)} cut · ${n(p.corner, 0)} corner   (no reuse ${n(p.safe, 0)} tiles)`);
  console.log(`   bought: ${n(p.whole, 0)} tiles = ${n(p.orderSf)} SF   laid net ${n(p.netSf)} SF   → order ${pc(p.wastePct)} over the net, cut waste ${pc(p.cutWastePct)}   (company 8%: ${n(company)} SF, ${p.orderSf >= company ? "+" : "−"}${n(Math.abs(p.orderSf - company))} SF)`);
  if (agg.corners?.folded) console.log(`   corners both ways: wrap ${n(agg.corners.wrap.pieces, 0)} tiles ${pc(agg.corners.wrap.wastePct)} · each wall on its own ${n(agg.corners.reset.pieces, 0)} tiles ${pc(agg.corners.reset.wastePct)}  (carried: ${agg.corners.mode}${agg.corners.overrides ? `, ${agg.corners.overrides} run override(s)` : ""})`);
  if (compare[agg.tag] != null) console.log(`   hand takeoff: ${n(compare[agg.tag])} SF → layout net ${pc(p.netSf / compare[agg.tag] - 1)} vs it`);
  for (const r of job.regions.filter((x) => x.condId === agg.condId)) {
    if (r.error) { console.log(`   ⛔ ${r.id}: ${r.error.message}`); continue; }
    const where = r.kind === "floor" ? `floor ${r.id}` : `${r.strip.wallName} ${r.strip.kind === "return" ? r.strip.label : `faces ${r.strip.faceIds.length}`} ${n(r.strip.L, 2)}'×${n(r.strip.H, 2)}'`;
    console.log(`     · ${where}: ${r.counts.full}/${r.counts.cut}/${r.counts.corner} → ${r.whole} tiles ×${r.copies}${r.kind === "wall" ? ` (${r.mode}, ${r.foldCuts} cut at a corner, origin U ${n(r.origins?.[0]?.[0] ?? 0, 3)}')` : ` (origin ${r.pinned ? "pinned" : "balanced"}${r.search ? `, ${r.search.solves} solves ${r.search.ms} ms` : ""})`} ${r.ms} ms`);
  }
  console.log("");
}
console.log("PRODUCTS (one buy per product across the job — tiles and SF; cartons wait on the vendor quote)");
for (const p of Object.values(job.products)) console.log(`   ${p.name.slice(0, 70)} ${p.w_in}×${p.h_in}: ${n(p.whole, 0)} tiles, ${n(p.orderSf)} SF`);
console.log(`\nDECISIONS (${job.decisions.length})`);
for (const d of job.decisions) console.log(`   • ${d.body.title}\n     ${d.body.options.map((o) => `${o.key}) ${o.label}`).join("  ")}  — cites ${d.body.citations.map((x) => x.ref || x.sheet_id).join("; ")}`);
console.log(`\nTOTAL laid net ${n(totNet)} SF · layout order ${n(totOrder)} SF (${pc(totOrder / totNet - 1)}) · company 8% ${n(totCompany)} SF`);
if (opt("--json")) fs.writeFileSync(opt("--json"), JSON.stringify({ perf: { ms: Math.round(ms), ...job.perf }, byCond: job.byCond, products: job.products, decisions: job.decisions, plans: job.plans, pieces: laidPieces(job, rooms) }, null, 1));
if (opt("--svg-dir")) {
  fs.mkdirSync(opt("--svg-dir"), { recursive: true });
  for (const w of model.walls) {
    const tiles = job.regions.filter((r) => r.kind === "wall" && !r.error && r.strip.wallId === w.id && r.strip.kind === "field").map((r) => ({ U0: r.strip.U0, pieces: r.pieces }));
    if (!tiles.length) continue;
    fs.writeFileSync(path.join(opt("--svg-dir"), `${w.name}.svg`), wallElevationSvg(w, { maxWidthPx: 900, tiles, tagOf: (id) => cById.get(id)?.finish_tag || id, condColor: (id) => cById.get(id)?.color || "#8a8f98" }));
  }
}
