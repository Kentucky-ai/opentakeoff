// Replay a SAVED canvas document through lib/wallModel.js — the same model the canvas's Wall
// elevations panel and the MCP get_wall_model tool build — and print the numbers a hand-check
// reads: walls, faces, corners, edges by kind, profile LF, sticks and corner pieces, decisions.
// Nothing is written unless --html / --svg-dir asks for the printable sheet.
//
//   node scripts/wall_model_report.mjs <annotations.json> --dims '{"<sheet>":[w,h]}'
//        [--sources <wall-profile-sources.json>] [--html out.html] [--svg-dir DIR] [--json] [--project NAME]
//
// --dims     each sheet's page size in canvas px at RENDER_SCALE 2 (pt × 2). A sheet with no
//            size is reported and left out, never guessed.
// --sources  the GET /canvas/wall-profile-sources reply (backend/wall_profile_sources.gather) —
//            the document mentions profiles are read from. Omitted = no documents (all decisions).
// Client snapshots stay OUT of the repo — the paths are always arguments.
import fs from "node:fs";
import path from "node:path";
import { wallModelFromDoc, wallRunsFromShapes, wallModelPayload } from "../frontend/src/lib/wallModel.js";
import { wallElevationSvg, wallElevationSheetHtml } from "../frontend/src/lib/wallElevationSvg.js";
import { EDGE_KINDS } from "../frontend/src/lib/wallProfiles.js";

const argv = process.argv.slice(2);
const opt = (k) => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : null; };
const file = argv[0];
if (!file || file.startsWith("--")) {
  console.error("usage: wall_model_report.mjs <annotations.json> --dims '{…}' [--sources s.json] [--html out.html] [--svg-dir DIR] [--json]");
  process.exit(2);
}
const ann = JSON.parse(fs.readFileSync(file, "utf8"));
const dims = opt("--dims") ? JSON.parse(opt("--dims")) : {};
const sources = opt("--sources") ? JSON.parse(fs.readFileSync(opt("--sources"), "utf8")) : { mentions: [] };
const sheetGeo = {};
for (const s of ann.sheets || []) if (dims[s.sheet_id] && s.units_per_px) sheetGeo[s.sheet_id] = { upp: s.units_per_px, w: dims[s.sheet_id][0], h: dims[s.sheet_id][1] };
const missing = [...new Set((ann.shapes || []).filter((s) => s.measure_role === "surface_area" && !sheetGeo[s.sheet_id]).map((s) => s.sheet_id))];
if (missing.length) console.error(`no --dims (or no scale) for ${missing.join(", ")} — those runs are left out`);
const conditions = ann.conditions || [];
const runs = wallRunsFromShapes(ann.shapes, conditions, sheetGeo);
const cById = new Map(conditions.map((c) => [c.id, c]));
const model = wallModelFromDoc({ shapes: ann.shapes, conditions, sheetGeo, mentions: sources.mentions || [] });
if (argv.includes("--json")) { console.log(JSON.stringify(wallModelPayload(model), null, 1)); process.exit(0); }

const n = (v, d = 2) => (Math.round(v * 10 ** d) / 10 ** d).toLocaleString("en-US");
const tagOf = (id) => cById.get(id)?.finish_tag || id;
console.log(`${file}\n${runs.length} Surface runs → ${model.walls.length} walls`);
for (const w of model.walls) {
  console.log(`\n${w.name} ${w.id} on ${w.sheet_id} — ${w.closed ? "closed" : "open"}, ${n(w.lengthFt)} LF, corners by ${w.faceFrom}${w.gap ? `, door gap ${w.gap.widthFt}'` : ""}${w.closed ? "" : `, ends ${w.ends.start}/${w.ends.end}`}`);
  for (const f of w.faces) console.log(`   F${f.index + 1} ${tagOf(f.run.condId).padEnd(14)} ${n(f.len).padStart(7)}' × ${n(f.h)}'  top ${f.top}${f.topFrom === "unknown" ? "?" : ""}  gross ${n(f.grossSf)}  open ${n(f.openingsSf)}  tiled ${n(f.tiledSf)} SF ×${f.copies}${f.header ? "  [header]" : ""}${(f.openings || []).map((o) => `  ${o.kind} ${n(o.u1 - o.u0)}×${n(o.head - o.sill)}${o.inferred ? " (inferred)" : ""}`).join("")}`);
  console.log(`   joints: ${w.joints.map((j) => `${j.kind}@${n(j.u)}`).join(", ") || "—"}`);
  const byKind = {};
  for (const e of w.edges) byKind[e.kind] = (byKind[e.kind] || 0) + e.lengthFt;
  console.log(`   edges: ${Object.entries(byKind).map(([k, v]) => `${k} ${n(v)}`).join(" · ")}`);
  console.log(`   measured (run area_sf) ${n(w.measuredSf)} SF · model gross ${n(w.faces.reduce((m, f) => m + f.grossSf, 0))} · tiled ${n(w.faces.reduce((m, f) => m + f.tiledSf, 0))}${w.bandLf ? ` · band ${n(w.bandLf)} LF` : ""}`);
  for (const x of w.warnings) console.log(`   ⚑ ${x.message}`);
}
console.log(`\nPROFILES (stick ${n(model.stickFt, 4)} ft)`);
for (const p of model.profiles) {
  console.log(`   ${p.label.padEnd(26)} ${n(p.lf).padStart(8)} LF  ${String(p.pieces).padStart(4)} pcs  sticks ${p.sticks ?? "—"} (ceil ${p.naiveSticks ?? "—"}, drop ${p.dropLf ?? "—"} LF)  ${Object.entries(p.pieceCounts).map(([k, v]) => `${v}× ${k}`).join("; ")}${p.fieldJoints ? `  ${p.fieldJoints} field joints` : ""}  [${p.sources.join("/")}${p.carried ? ", carried" : ""}]  ${p.conditions.join(", ")}`);
  console.log(`      by edge: ${Object.entries(p.lfByKind).map(([k, v]) => `${EDGE_KINDS[k]?.label || k} ${n(v)}`).join(" · ")}`);
}
console.log(`\nDECISIONS (${model.decisions.length})`);
for (const d of model.decisions) console.log(`   • ${d.body.title}\n     ${d.body.context}\n     options: ${d.body.options.map((o) => `${o.key}) ${o.label}${o.citations.length ? ` [${o.citations.length} cite]` : ""}`).join("  ")}`);
console.log(`\nTOTALS ${JSON.stringify(model.totals)}`);
const res = {};
for (const [cid, kinds] of Object.entries(model.resolutions)) res[tagOf(cid)] = Object.fromEntries(Object.entries(kinds).map(([k, r]) => [k, `${r.family || "?"} (${r.source}${r.scope ? `/${r.scope}` : ""}${r.citations?.length ? `, ${r.citations.map((c) => c.ref || c.source).slice(0, 2).join("; ")}` : ""})`]));
console.log(`\nRESOLUTIONS ${JSON.stringify(res, null, 1)}`);
const html = opt("--html");
if (html) {
  fs.writeFileSync(html, wallElevationSheetHtml(model, { project: opt("--project") || path.basename(path.dirname(path.dirname(file))), tagOf, condColor: (id) => cById.get(id)?.color || "#8a8f98" }));
  console.log(`\nwrote ${html}`);
}
const svgDir = opt("--svg-dir");
if (svgDir) {
  fs.mkdirSync(svgDir, { recursive: true });
  for (const w of model.walls) fs.writeFileSync(path.join(svgDir, `${w.name}.svg`), wallElevationSvg(w, { tagOf, condColor: (id) => cById.get(id)?.color || "#8a8f98" }));
  console.log(`wrote ${model.walls.length} SVGs to ${svgDir}`);
}
