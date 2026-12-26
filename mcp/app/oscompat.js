// The open-source OpenTakeoff MCP server's tools (Kentucky-ai/opentakeoff, mcp/), served on this app.
//
// The owner's rule (2026-11-24): every MCP tool a person can call on the open-source server works here for a FREE
// account the same way — same name, the same inputs accepted, an equivalent answer. os_tools.json pins that server's
// tool list and input schemas (scripts/os_tools_snapshot.mjs); this module serves every one of them.
//
// The open-source server works on one in-memory session: load_plan opens PDFs, sheets are "plan.pdf" / "plan.pdf#2"
// (or a printed sheet number), points are image px at render scale 2.0 (2 px per PDF point, origin top-left), and
// conditions are finish tags minted on first use. This app works on projects: sheet_id (the same keys), sheet-
// normalized verts_norm, condition ids, and every shape an agent draws lands as pencil for the person's review. So each
// call here translates — the session is the project the last call named (load_plan makes one), px become page
// fractions from the sheet's page size, tags become condition ids — and runs the app tool that does the same job. A
// call that already speaks the app's own arguments (sheet_id, verts_norm, condition_id, …) goes to the app tool as is.
//
// What the open-source session keeps in memory and the app has no record of (the open proposal batch of
// propose_takeoff, condition-edit proposal ids, the undo journal of this agent's own steps) is kept here, per server.
import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { PDFDocument, degrees } from "pdf-lib";
import { AssistantBridge, LISTEN_DEFAULT_S } from "./assistant_bridge.js";

const PX_PER_PT = 2;
const LOAD_CONCURRENCY = 6;   // load_plan's per-sheet reads at once

/** items.map(fn) with at most `limit` running at once, results in order. */
export async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  const worker = async () => { for (let i = next++; i < items.length; i = next++) out[i] = await fn(items[i], i); };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}
const OS = JSON.parse(readFileSync(new URL("./os_tools.json", import.meta.url), "utf8"));
export const OS_SOURCE = OS.source;
export const OS_TOOLS = OS.tools;
export const OS_NAMES = OS_TOOLS.map((t) => t.name);

// One-Click's flood fill (one_click, detect_rooms) is withdrawn from the agent surface, as the open-source server
// withdraws it (mcp/src/gate.ts, "temporarily gated"): never listed, and a call is refused with the tools that work.
// OPENTAKEOFF_ONE_CLICK=1 puts both back for the bench and lab use (the same switch). The person's canvas One-Click is
// not an MCP tool and is untouched.
export const GATED_TOOLS = ["one_click", "detect_rooms"];
export const GATE_MESSAGE = "one_click and detect_rooms are not available to agents: the flood engine is gated while it is re-validated " +
  "(the open-source OpenTakeoff server gates it the same way; they do not exist here). Measure a room with trace_room (the wall-network " +
  "trace from a seed), floor_takeoff (the room schedule's floors) or measure_polygon (the wall faces you read from get_sheet_vectors), " +
  "and look at the result with view_sheet. The canvas One-Click tool stays with the person.";
export const gateUp = (env = process.env) => String(env.OPENTAKEOFF_ONE_CLICK || "").trim() !== "1";
export const isGated = (name, env = process.env) => GATED_TOOLS.includes(name) && gateUp(env);
const OS_BY_NAME = new Map(OS_TOOLS.map((t) => [t.name, t]));

// review 2026-12-03: the read-only lists (list_shapes, list_annotations, list_rfis, scope_duplicates) sat under "revise",
// so a session could not look at what was drawn without opening the edit stage; they are setup, with the other reads.
const STAGE = {
  setup: "load_plan sheet_info set_scale sheet_graph resolve_tag find_schedule read_sheet_text find_text sheet_context get_sheet_vectors view_sheet assistant_open assistant_listen assistant_say open_suite rotate_page reorder_pages extract_pages merge_documents stitch_sheets align_stitch list_stitches list_shapes list_annotations list_rfis scope_duplicates",
  measure: "propose_takeoff one_click detect_rooms measure_polygon cut_out measure_line measure_surface place_count count_marks symbol_sweep sweep_schedule_row derive_base derive_transitions ceiling_takeoff roof_takeoff siding_takeoff soffit_takeoff glazing_takeoff plumbing_rollup electrical_rollup",
  revise: "delete_shape edit_shape edit_materials edit_condition revise_proposal withdraw_proposal propose_condition_edit withdraw_condition_edit scope_merge duplicate_condition split_condition undo_last annotate edit_annotation link_annotation mark_verdict delete_verdict create_rfi resolve_rfi delete_rfi set_pricing set_estimate_settings compare_sheets",
  handoff: "takeoff_summary export_takeoff export_report import_takeoff apply_rules export_marked_pdf export_dxf estimate_summary export_estimate export_proposal",
};
export const osStage = (name) => Object.entries(STAGE).find(([, v]) => v.split(" ").includes(name))?.[0] ?? "setup";

const PROJECT_ID = { type: "string", minLength: 1,
  description: "The project to work on (list_projects names them). Optional for the open-source arguments: the project the last call named (load_plan makes one) is used." };

// the open-source argument name -> the app tool's name for the same thing
const ALIASES = { sheet: "sheet_id" };
// the open-source cases below that read either spelling (a.sheet ?? a.sheet_id)
const READS_BOTH = new Set(["set_scale", "read_sheet_text", "find_text", "get_sheet_vectors", "list_annotations"]);
// what a merged schema cannot say in `required` (no top-level anyOf in a tool schema): said in the description
const MERGED_NOTES = {
  set_scale: "Give the sheet and exactly ONE of label, upp, calibrate or use_detected. confirm:true confirms it as yours " +
    "(there is no separate confirm tool), only for a scale printed on the sheet: a scale it does not print lands " +
    "unconfirmed (not_confirmed says why); a confirmation the sheet's printed scale contradicts is refused naming the " +
    "printed scale, unless you measured a printed dimension that proves a reduced print and pass override:true. Say " +
    "where the scale came from as `said` puts it.",
  compare_sheets: "sheet_a / sheet_b also take a printed sheet number; a number that is on several pages (a bid sheet and " +
    "the addendum page that re-issues it) is refused with the candidate pages: pass page keys then.",
};

// where this server's behaviour differs from the open-source wording (the open-source load_plan "replaces the whole
// session"; here a plan is a project on the bid board, and loading the same file again reopens it: QA)
const OS_DESCRIPTIONS = {
  load_plan: "Open a plan PDF from disk as a project. The file is checked first (it must exist and be a PDF): nothing is " +
    "created for a bad path. Without project_id: the project that already holds this file (same name, same file) is " +
    "REOPENED with its scales, conditions and shapes, and the answer says project: \"reopened\"; otherwise a new " +
    "project is made (project: \"created\"). new_project: true always makes a new one. project_id adds the document to " +
    "that project; merge: true ADDS it to the project the session is on (#152) — a bid set is plans + schedule + " +
    "addenda, not one PDF — keeping every scale, condition, and shape; sheet keys carry file names so documents never " +
    "collide. Re-merging a file the project already has is refused. Returns project_id, project, file, files, " +
    "page_count, and one entry per sheet. Coordinates are image px at render scale 2.0: PDF pt × 2, origin top-left, " +
    "y down (the browser canvas's native space). Sheet payloads carry dims in both px and pt.",
};
const OS_EXTRA_PROPS = {
  load_plan: { new_project: { type: "boolean", description: "true = always make a new project, even when one already holds this file" } },
  get_sheet_vectors: { points: { type: "boolean", description: "false = leave out the flat points (the runs say the same, far smaller); limit pages them" } },
  // read by the census and named in its own refusals, so listed (review 2026-12-03: a field the schema did not list)
  count_marks: { sheet: { type: "string", description: "only this sheet (a sheet key or number), counted as a plan whatever its title reads as" } },
};

/**
 * The tools/list entry for an open-source tool name. `app` is the app's own tool of that name, when it has one: its
 * arguments are accepted too (properties merged; only what both servers require stays required).
 */
export function osToolDef(name, app, toMcpTool) {
  const os = OS_BY_NAME.get(name);
  const osSchema = structuredClone(os.inputSchema || { type: "object", properties: {} });
  delete osSchema.$schema;
  if (!app) {
    return {
      name, description: OS_DESCRIPTIONS[name] || os.description,
      inputSchema: { ...osSchema, type: "object", properties: { ...(osSchema.properties || {}), ...(OS_EXTRA_PROPS[name] || {}), project_id: PROJECT_ID } },
      annotations: { title: name.replaceAll("_", " ") },
      _meta: { "opentakeoff/stage": osStage(name), "opentakeoff/os": true },
    };
  }
  const def = toMcpTool(app);
  const props = { ...(osSchema.properties || {}), ...(OS_EXTRA_PROPS[name] || {}), ...(def.inputSchema.properties || {}) };
  const osReq = new Set(osSchema.required || []);
  const appReq = new Set(def.inputSchema.required || []);
  // What both servers require stays required. A field each requires under its own name (the open-source `sheet`, the
  // app's `sheet_id`) is required too, under the open-source name, where this server reads either spelling: dropping it
  // advertised set_scale with nothing required at all (QA).
  const required = [...appReq].filter((k) => k !== "project_id" && osReq.has(k));
  for (const [osKey, appKey] of Object.entries(ALIASES)) {
    if (osReq.has(osKey) && appReq.has(appKey) && !required.includes(osKey) && READS_BOTH.has(name)) {
      required.push(osKey);
      props[osKey] = { ...(props[osKey] || {}), type: "string",
        description: `${props[osKey]?.description ? `${props[osKey].description}. ` : ""}A sheet key ("plan.pdf#2") or sheet number ("A-101"); ${appKey} is accepted in its place.` };
      if (props[appKey]) props[appKey] = { ...props[appKey], description: `${props[appKey].description || ""} (same as ${osKey}; give one)`.trim() };
    }
  }
  if (MERGED_NOTES[name]) def.description = `${def.description} ${MERGED_NOTES[name]}`;
  props.project_id = PROJECT_ID;
  const extra = Object.keys(osSchema.properties || {}).filter((k) => !(k in (def.inputSchema.properties || {})));
  return {
    ...def,
    description: `${def.description}${extra.length ? ` Also takes the open-source OpenTakeoff server's arguments (${extra.join(", ")}): sheet keys or numbers, image px at render scale 2, finish tags.` : ""}`,
    inputSchema: { ...def.inputSchema, properties: props, required: required.length ? required : undefined },
    _meta: { ...def._meta, "opentakeoff/os": true },
  };
}

/**
 * True when a call to an open-source name is answered the open-source way: it uses an argument only the open-source
 * server has, or none that only the app's tool has. A call with an app-only argument (sheet_id, verts_norm, keep_id, …)
 * and no open-source-only one is the app tool's own.
 */
export function isOsCall(name, args, app) {
  if (!OS_BY_NAME.has(name)) return false;
  if (!app) return true;
  const keys = Object.keys(args || {}).filter((k) => k !== "project_id");
  const appProps = app.input_schema?.properties || {};
  const osProps = OS_BY_NAME.get(name).inputSchema?.properties || {};
  if (keys.some((k) => k in osProps && !(k in appProps))) return true;
  return !keys.some((k) => k in appProps && !(k in osProps));
}

// ── geometry ─────────────────────────────────────────────────────────────────────────────────────────────────────
const shoelace = (v) => Math.abs(v.reduce((s, p, i) => { const q = v[(i + 1) % v.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;
const runLen = (v, closed) => v.reduce((s, p, i) => (i === 0 && !closed ? s : s + Math.hypot(p[0] - v[(i - 1 + v.length) % v.length][0], p[1] - v[(i - 1 + v.length) % v.length][1])), 0);
const pt = (p) => (Array.isArray(p) ? [Number(p[0]), Number(p[1])] : [Number(p?.x), Number(p?.y)]);
const r1 = (n) => Math.round(n * 10) / 10;
const r2 = (n) => Math.round(n * 100) / 100;
const M_PER_FT = 0.3048;
const ftOf = (ft, m) => (typeof ft === "number" ? ft : typeof m === "number" ? m / M_PER_FT : undefined);
const firstText = (r) => (r?.content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n");

// the paid reader, offered where the free one stops (never required: the census above runs on the free reader)
const INDEXER_HINT = "With the Plan Indexer (add it from the Kentucky AI marketplace) every sheet's role and every schedule is read for you.";

/** Why ``p`` is not a readable PDF ("" when it is): checked before load_plan makes anything. */
async function notAPdf(p) {
  let fh;
  try {
    const { open, stat } = await import("node:fs/promises");
    const st = await stat(p);
    if (!st.isFile()) return `load_plan: ${p} is not a file. Pass the path of a plan PDF on this computer.`;
    if (st.size < 8) return `load_plan: ${p} is empty, not a PDF.`;
    fh = await open(p, "r");
    const head = Buffer.alloc(1024);
    const { bytesRead } = await fh.read(head, 0, 1024, 0);
    if (!head.subarray(0, bytesRead).includes("%PDF-")) return `load_plan: ${path.basename(p)} is not a PDF (no %PDF header). Nothing was created.`;
    return "";
  } catch (e) {
    return e?.code === "ENOENT" ? `load_plan: no file at ${p}. Nothing was created; pass the path of a plan PDF on this computer.`
      : `load_plan: ${p} could not be read (${e?.code || e?.message}). Nothing was created.`;
  } finally {
    await fh?.close();
  }
}

/** The per-server state the open-source session keeps in memory. */
export class OsState {
  constructor(env = process.env) {
    this.files = new Map();        // file name → local path (load_plan, merge_documents)
    this.sheets = new Map();       // `${pid}|${sheet}` → { W, H, upp, label }
    this.proposals = new Map();    // proposal id → { label, rationale, shape_ids: Set, withdrawn_at, created_at }
    this.current = null;           // the open propose_takeoff batch
    this.cedits = new Map();       // condition-edit proposal id → { condition_id, tag, keys, approval }
    this.journal = [];             // this agent's own steps: { tool, pid, shape_ids?, markup?, undo }
    this.aliases = new Map();      // a shape id edit_shape had to replace → its new id (follow-up calls still resolve)
    this.bridge = null;
    this.env = env;
  }
}

/**
 * Run one open-source tool. ctx: { pid(args) → project id or throws, setProject(pid), call(name, pid, args) → the
 * app's answer { is_error, error, json, image, state } (never throws on a tool error), raw(name, pid, args) → json
 * (throws), upload(pid, paths) → MCP result, save(path, bytes, overwrite) → { path, bytes }, ok, fail, image(result),
 * clientInfo() → { name, version }, staged, openStage(stage), state: OsState, passthrough(name, args) → MCP result }.
 */
export async function runOs(name, args, ctx) {
  const a = { ...(args || {}) };
  const st = ctx.state;
  // an id edit_shape had to replace still names the shape (review 2026-12-03: cut_out on the old id failed)
  const alias = (id) => { let x = id; for (let i = 0; i < 20 && typeof x === "string" && st.aliases?.has(x); i++) x = st.aliases.get(x); return x; };
  for (const k of ["shape_id", "parent_shape_id"]) if (typeof a[k] === "string") a[k] = alias(a[k]);
  if (Array.isArray(a.shape_ids)) a.shape_ids = a.shape_ids.map(alias);
  const sheetMeta = async (pid, sheet) => {
    const key = `${pid}|${sheet}`;
    if (!st.sheets.has(key)) {
      const v = await ctx.raw("get_sheet_vectors", pid, { sheet_id: sheet, crop: { x0: 0, y0: 0, x1: 0.001, y1: 0.001 }, max_runs: 20 });
      const [W, H] = v.page_pt || [0, 0];
      if (!W || !H) throw new Error(`could not read the page size of ${sheet}`);
      st.sheets.set(key, { W: W * PX_PER_PT, H: H * PX_PER_PT, upp: v.units_per_px ?? null });
    }
    return st.sheets.get(key);
  };
  const forget = (pid, sheet) => st.sheets.delete(`${pid}|${sheet}`);
  // a sheet as the open-source server names it: "file.pdf" (page 1), "file.pdf#2", or the printed sheet number
  const sheetId = async (pid, s) => {
    const want = String(s ?? "").trim();
    if (!want) throw new Error("sheet is required (a sheet key like \"plan.pdf\" / \"plan.pdf#2\", or a sheet number like \"A-101\")");
    const key = want.replace(/#1$/, "");
    const summary = await ctx.raw("get_annotations", pid, { summary: true });
    const keys = new Set([...(summary.sheets || []).map((x) => x.sheet_id), ...(summary.source_pages || []).map((x) => x.sheet_id)]);
    if (keys.has(key)) return key;
    if (keys.has(want)) return want;
    let hits = [];
    try {
      const named = await ctx.raw("name_sheets", pid, {});
      hits = (named.sheets || []).filter((x) => String(x.number || x.sheet_no || "").toUpperCase() === want.toUpperCase());
    } catch { /* no sheet numbers read: the key list below says what exists */ }
    if (hits.length === 1) return hits[0].sheet_id || hits[0].sheet;
    if (hits.length > 1) {
      // a number on several pages (the bid page and the addendum page that re-issues it): never the first one silently,
      // which reversed compare_sheets (audit 2026-12-09, B39). The candidates, with what supersedes what when it is known.
      let lin = {};
      try { lin = (await ctx.raw("list_sheet_revisions", pid, {}))?.lineage || {}; } catch { /* no addenda: plain list */ }
      const ids = [...new Set(hits.map((x) => x.sheet_id || x.sheet))];
      if (ids.length === 1) return ids[0];
      const say = ids.map((id) => {
        const n = lin[id] || {};
        return n.superseded_by ? `${id} (superseded by ${n.superseded_by})` : n.revises ? `${id} (re-issues ${n.revises})` : id;
      });
      const err = new Error(`Sheet number "${want}" is on ${ids.length} pages: ${say.join(", ")}. Pass the page key (e.g. "${ids[ids.length - 1]}") instead of the number.`);
      err.candidates = ids;
      throw err;
    }
    if (String(want).startsWith("stitch")) return want;
    throw new Error(`No sheet "${want}". Sheets: ${[...keys].join(", ") || "none — load_plan first"}.`);
  };
  const toNorm = async (pid, sheet, pts) => {
    const list = pts.map(pt);
    if (list.length >= 2 && list.every(([x, y]) => Math.abs(x) <= 1 && Math.abs(y) <= 1)) {
      throw new Error("these look like normalized coordinates (every value is 0..1); pass image px (2 per PDF point), or use propose_takeoff with verts_norm");
    }
    const { W, H } = await sheetMeta(pid, sheet);
    const out = list.map(([x, y]) => [x / W, y / H]);
    if (out.some(([x, y]) => !(x >= 0 && x <= 1 && y >= 0 && y <= 1))) throw new Error(`a point is off the sheet (${sheet} is ${W} × ${H} px at render scale 2)`);
    return out;
  };
  const toPx = async (pid, sheet, norm) => {
    const { W, H } = await sheetMeta(pid, sheet);
    return norm.map(([x, y]) => [r1(x * W), r1(y * H)]);
  };
  const regionNorm = async (pid, sheet, r) => {
    if (!r) return null;
    const box = Array.isArray(r) ? (Array.isArray(r[0]) ? { x0: r[0][0], y0: r[0][1], x1: r[1][0], y1: r[1][1] } : { x0: r[0], y0: r[1], x1: r[2], y1: r[3] }) : r;
    const v = [box.x0, box.y0, box.x1, box.y1].map(Number);
    const frac = v.every((n) => Number.isFinite(n) && n >= 0 && n <= 1);
    const { W, H } = frac ? { W: 1, H: 1 } : await sheetMeta(pid, sheet);
    const c = (n, d) => Math.max(0, Math.min(1, n / d));
    const out = { x0: c(Math.min(v[0], v[2]), W), y0: c(Math.min(v[1], v[3]), H), x1: c(Math.max(v[0], v[2]), W), y1: c(Math.max(v[1], v[3]), H) };
    if (out.x1 - out.x0 < 1e-5 || out.y1 - out.y0 < 1e-5) throw new Error("the region is empty (give x0 < x1 and y0 < y1, image px)");
    return out;
  };
  const summary = (pid) => ctx.raw("get_annotations", pid, { summary: true });
  const condByTag = async (pid, tag) => {
    const s = await summary(pid);
    const t = String(tag ?? "").trim();
    return (s.conditions || []).find((c) => c.id === t || String(c.finish_tag || c.tag || "").toUpperCase() === t.toUpperCase()) || null;
  };
  const conditionId = async (pid, tag, kind) => {
    // a missing tag used to make a condition named "undefined" (MCP audit 2026-12-02)
    if (tag == null || !String(tag).trim()) throw new Error("a condition tag is needed (the tag the takeoff is booked under)");
    const hit = await condByTag(pid, tag);
    if (hit) return hit.id;
    const made = await ctx.raw("add_condition", pid, { tag: String(tag).trim(), measure_kind: kind });
    const id = made?.condition_id || made?.id || made?.condition?.id;
    if (!id) throw new Error(`could not make condition ${tag}`);
    return id;
  };
  const needCondition = async (pid, tag) => {
    const c = await condByTag(pid, tag);
    if (!c) {
      const s = await summary(pid);
      const known = (s.conditions || []).map((x) => x.finish_tag).filter(Boolean);
      throw new Error(`No condition ${JSON.stringify(tag)}.${known.length ? ` Known tags: ${known.join(", ")}.` : " Nothing has minted a condition yet."}`);
    }
    return c;
  };
  const allShapes = async (pid, filter = {}) => {
    const out = [];
    for (let offset = 0; offset < 20000; offset += 100) {
      const page = await ctx.raw("get_annotations", pid, { compact_shapes: true, limit: 100, offset, ...filter });
      out.push(...(page.shapes || []));
      if ((page.shapes || []).length < 100) break;
    }
    return out;
  };
  const shapeById = async (pid, id) => (await ctx.raw("get_annotations", pid, { compact_shapes: true, shape_ids: [id], limit: 1 })).shapes?.[0] || null;
  /** Record what this agent just proposed: the open batch and the undo journal. */
  const recorded = (pid, tool, ids) => {
    const list = (ids || []).filter(Boolean);
    if (!list.length) return list;
    if (st.current && st.proposals.has(st.current)) for (const id of list) st.proposals.get(st.current).shape_ids.add(id);
    st.journal.push({ tool, pid, shape_ids: list, undo: async () => ctx.raw("withdraw_proposal", pid, { shape_ids: list, reason: "undo_last" }) });
    return list;
  };
  /** Undo of a withdrawal: the withdrawn pencil shapes proposed again (new ids), into the batch they were in. */
  const undoWithdraw = (pid, tool, shapes, batch = null) => {
    const again = shapes.map((x) => ({ sheet_id: x.sheet_id, condition_id: x.condition_id, measure_role: x.measure_role, verts_norm: x.verts_norm,
      ...(x.label ? { label: x.label } : {}), ...(x.height_ft ? { height_ft: x.height_ft } : {}) }));
    st.journal.push({ tool, pid, undo: async () => {
      const r = await ctx.raw("propose_takeoff", pid, { shapes: again });
      if (batch && st.proposals.has(batch)) { const p = st.proposals.get(batch); for (const id of r.shape_ids || []) p.shape_ids.add(id); delete p.withdrawn_at; }
    } });
  };
  const proposeShapes = async (pid, tool, shapes) => {
    const r = await ctx.call("propose_takeoff", pid, { shapes });
    if (r.is_error) throw new Error(r.error || JSON.stringify(r.json));
    return { ids: recorded(pid, tool, r.json?.shape_ids || []), json: r.json };
  };
  const needUpp = (sheet, m) => {
    if (typeof m.upp !== "number") throw new Error(`No scale set for ${sheet} — quantities unavailable. Call set_scale first (use_detected: true takes the printed scale).`);
    return m.upp;
  };
  const save = async (res, p) => {
    p = p || a.save_to;     // the app's own name for it (review 2026-12-03: export_proposal {save_to} saved nothing)
    if (!p) return res;
    if (res.is_error) return res;
    const data = res.json || {};
    if (!data.download_path || data.nothing_to_export) return res;     // an empty export is not saved as a deliverable
    const bytes = await ctx.client.download(data.download_path);
    const saved = await ctx.save(p, bytes, a.overwrite === true);
    return { ...res, json: { ...data, path: saved.path, saved_to: saved.path, bytes: saved.bytes } };
  };
  /** Per-condition quantities from each shape's computed value (SF areas, LF runs, EA counts), accepted and pencil kept
   *  apart: the open-source takeoff_summary and the report export_report falls back to. */
  const conditionRows = async (pid) => {
    const s = await summary(pid);
    const shapes = await allShapes(pid);
    const conds = new Map((s.conditions || []).map((c) => [c.id, c]));
      const rows = new Map();
      for (const x of shapes) {
        const c = conds.get(x.condition_id) || {};
        const row = rows.get(x.condition_id) || { condition_id: x.condition_id, finish_tag: c.finish_tag || x.condition_id, tag: c.finish_tag || x.condition_id,
          unit: null, accepted: 0, pencil: 0, shapes: 0, pencil_shapes: 0 };
        const role = x.measure_role || "floor_area";
        // a pencil shape carries no stored quantity (compact shapes have no computed): figure it from its geometry and the
        // sheet's scale, the math measure_polygon / measure_line answered with (E2E 2026-12-03: every pencil total read 0)
        let q = x.computed || {};
        if (role !== "count" && q.area_sf == null && q.length_lf == null && q.perimeter_lf == null && Array.isArray(x.verts_norm) && x.verts_norm.length > 1) {
          let m = null;
          try { m = await sheetMeta(pid, x.sheet_id); } catch { /* a sheet with no page (a stitch): no figure */ }
          if (m && typeof m.upp === "number") {
            const v = x.verts_norm.map(([nx, ny]) => [nx * m.W, ny * m.H]);
            const open = role === "linear" || role === "wall" || role === "surface_area";
            q = open ? { length_lf: runLen(v, false) * m.upp } : { area_sf: shoelace(v) * m.upp * m.upp, perimeter_lf: runLen(v, true) * m.upp };
          }
        }
        // a deduct carrying cuts_shape_id was reconciled into its parent (#140): the parent's
        // computed.area_sf already nets the hole, so counting the deduct again would double-subtract.
        // Same rule as frontend/src/lib/totals.js shapeFloorDelta, including a stale parent id.
        const floorSign = role === "deduct" ? (x.cuts_shape_id ? 0 : -1) : 1;
        const [unit, v] = role === "count" ? ["EA", Number(q.count ?? 1)] : role === "linear" ? ["LF", Number(q.length_lf ?? q.perimeter_lf ?? 0)]
          : role === "surface_area" ? ["SF", Number(q.wall_sf ?? q.area_sf ?? 0)] : ["SF", floorSign * Number(q.area_sf ?? 0)];
        row.unit = row.unit && row.unit !== unit ? "mixed" : unit;
        const pencil = x.origin?.reviewed === false;
        row[pencil ? "pencil" : "accepted"] += Number.isFinite(v) ? v : 0;
        row.shapes += 1;
        if (pencil) row.pencil_shapes += 1;
        rows.set(x.condition_id, row);
      }
      for (const c of s.conditions || []) if (!rows.has(c.id)) rows.set(c.id, { condition_id: c.id, finish_tag: c.finish_tag, tag: c.finish_tag, unit: null, accepted: 0, pencil: 0, shapes: 0, pencil_shapes: 0 });
    // a condition an earlier client bug named "undefined" (a missing tag sent as text) stays the person's data, flagged
    const badTag = (t) => ["", "undefined", "null", "none"].includes(String(t ?? "").trim().toLowerCase());
    const flag = (r) => (badTag(conds.get(r.condition_id)?.finish_tag ?? r.finish_tag)
      ? { invalid_tag: "made by an earlier client bug (a missing tag saved as text): nothing is deleted for you. Move its shapes to the right condition (edit_shape condition), then the person deletes it in the Conditions panel" } : {});
    return { s, shapes, rows: [...rows.values()].map((r) => ({ ...r, accepted: r2(r.accepted), pencil: r2(r.pencil), total: r2(r.accepted + r.pencil), ...flag(r) })) };
  };
  const answer = (res, extra = {}) => {
    if (res.is_error) return ctx.fail(res.error || JSON.stringify(res.json));
    if (res.state === "awaiting_approval") return ctx.ok({ ...res, ...extra });
    if (res.image?.data) return ctx.image({ ...res, json: { ...(res.json || {}), ...extra } });
    return ctx.ok({ ...(res.json && typeof res.json === "object" && !Array.isArray(res.json) ? res.json : { result: res.json }), ...extra });
  };
  const pass = () => ctx.passthrough(name, a);
  // an estimate write is checked against the estimate revision this session last read (the app's guard): read it first
  const estimateRead = async (pid) => { await ctx.call("estimate_summary", pid, { line_limit: 1 }); };
  /** The active project, named for ``file``, whose documents already hold it; null when there is none. */
  const projectHolding = async (file) => {
    const stem = file.replace(/\.pdf$/i, "").trim().toLowerCase();
    let listed;
    try { listed = await ctx.raw("list_projects", null, {}); } catch { return null; }
    const rows = Array.isArray(listed) ? listed : listed?.projects || listed?.items || [];
    for (const p of rows) {
      const id = p?.id || p?.project_id;
      if (!id || String(p?.name || "").trim().toLowerCase() !== stem) continue;
      try {
        const s = await ctx.raw("get_annotations", id, { summary: true });
        if ((s.source_pages || []).some((x) => x.file === file)) return { id, name: p.name };
      } catch { /* a project that cannot be read is not reused */ }
    }
    return null;
  };

  switch (name) {
    // ── setup ───────────────────────────────────────────────────────────────────────────────────────────────────
    case "load_plan": {
      const file = path.basename(String(a.path || ""));
      if (!file) return ctx.fail("load_plan needs path (a plan PDF on this computer).");
      // the file is checked BEFORE any project is made (QA: a missing or non-PDF path left an empty project behind)
      const bad = await notAPdf(String(a.path));
      if (bad) return ctx.fail(bad);
      let pid;
      let note;
      let reused = false;
      if (a.merge && (a.project_id || ctx.current())) {
        pid = ctx.pid(a);
        const s = await summary(pid);
        if ((s.source_pages || []).some((p) => p.file === file)) {
          return ctx.fail(`${file} is already loaded — merge adds NEW documents. To reload it, call load_plan without merge (a new project).`);
        }
        note = `Merged ${file} into the working set (project ${pid}) — every prior scale, condition, and shape kept.`;
      } else if (a.project_id) {
        pid = a.project_id;
        note = `Added ${file} to project ${pid}.`;
      } else {
        // the project already holding this file is reopened, not duplicated (QA: every load_plan made another project)
        const same = a.new_project === true ? null : await projectHolding(file);
        if (same) {
          pid = same.id;
          reused = true;
          note = `Reopened project ${pid} ("${same.name}"), which already holds ${file}: its scales, conditions and shapes are kept. ` +
            "Pass new_project: true for a separate new project, or project_id to add the file to another one.";
        } else {
          // every trade's tools, as the open-source session has them ("Everything" reaches every suite the company has on)
          const made = await ctx.raw("create_project", null, { name: file.replace(/\.pdf$/i, ""), allow_duplicate: true, trades: ["Everything"] });
          pid = made?.project?.id || made?.project_id || made?.id;
          if (!pid) return ctx.fail(`could not make a project for ${file}`);
          note = `Created a NEW project ${pid} for ${file}; later calls work on it. Pass project_id to work on another project.`;
        }
        st.proposals.clear(); st.current = null; st.cedits.clear(); st.journal = [];
      }
      ctx.setProject(pid);
      if (!reused) {
        const up = await ctx.upload(pid, [a.path]);
        if (up.isError) return up;
      }
      st.files.set(file, path.resolve(String(a.path)));
      // One read of the set answers the list: the summary's pages and name_sheets (sheet numbers, and, from the free
      // reader, each page's size and printed scale) are asked, then only a sheet whose row lacks its size or scale
      // is asked per sheet, six at a time. The sheet-meta cache (scale-dependent) is not filled here: later calls ask.
      // (the sheet read first: the summary starts the app's background read of the same pages)
      const named = await ctx.raw("name_sheets", pid, {}).catch(() => ({ sheets: [] }));
      const s = await summary(pid);
      const pages = s.source_pages || [];
      const rows = new Map();
      for (const x of named.sheets || []) rows.set(x.sheet_id || x.sheet, x);
      const sheets = await mapLimit(pages, LOAD_CONCURRENCY, async (p) => {
        const row = rows.get(p.sheet_id) || {};
        const number = row.number || row.sheet_no;
        let wPt = row.width_pt, hPt = row.height_pt;
        if (!(wPt > 0 && hPt > 0)) {
          const m = await sheetMeta(pid, p.sheet_id).catch(() => null);
          if (m) { wPt = m.W / PX_PER_PT; hPt = m.H / PX_PER_PT; }
        }
        let detected = typeof row.detected_scale === "string" ? row.detected_scale : null;
        if (row.detected_scale === undefined) {
          try { detected = (await ctx.raw("read_printed_scale", pid, { sheet_id: p.sheet_id }))?.suggestion?.label || null; } catch { detected = null; }
        }
        return { sheet: p.sheet_id, page: p.page, ...(wPt > 0 && hPt > 0 ? { width_pt: wPt, height_pt: hPt, width_px: wPt * PX_PER_PT, height_px: hPt * PX_PER_PT } : {}),
          ...(number ? { sheet_number: number } : {}), ...(detected ? { detected_scale: detected } : {}) };
      });
      return ctx.ok({ project_id: pid, project: reused ? "reopened" : (a.merge || a.project_id ? "existing" : "created"), file,
        files: [...new Set(pages.map((p) => p.file))], page_count: pages.length, sheets, note });
    }
    case "sheet_info": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      forget(pid, sheet);
      const m = await sheetMeta(pid, sheet);
      let detected = null;
      try { detected = (await ctx.raw("read_printed_scale", pid, { sheet_id: sheet }))?.suggestion || null; } catch { detected = null; }
      const s = await summary(pid);
      const page = (s.source_pages || []).find((p) => p.sheet_id === sheet);
      const v = await ctx.raw("get_sheet_vectors", pid, { sheet_id: sheet, crop: { x0: 0, y0: 0, x1: 1, y1: 1 }, max_runs: 20, min_len_ft: 0 }).catch(() => null);
      let number = null;
      try { number = ((await ctx.raw("name_sheets", pid, {})).sheets || []).find((x) => (x.sheet_id || x.sheet) === sheet)?.number || null; } catch { number = null; }
      return ctx.ok({ sheet, page: page?.page ?? null, width_pt: m.W / PX_PER_PT, height_pt: m.H / PX_PER_PT, width_px: m.W, height_px: m.H,
        ...(number ? { sheet_number: number } : {}), ...(detected ? { detected_scale: detected.label } : {}),
        seg_count: v?.counts ? (v.counts.h || 0) + (v.counts.v || 0) + (v.counts.d || 0) + (v.counts.curve || 0) : null,
        has_vector_linework: v ? !!v.runs : null, scale_set: typeof m.upp === "number", upp: m.upp,
        shape_count: s.shape_counts?.by_sheet?.[sheet] ?? 0 });
    }
    case "set_scale": {
      if (a.sheet_id && a.label && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet ?? a.sheet_id);
      let label = a.label;
      let source = "label";
      if (!label && a.use_detected) {
        label = (await ctx.raw("read_printed_scale", pid, { sheet_id: sheet }))?.suggestion?.label;
        if (!label) return ctx.fail(`No printed scale was read on ${sheet}. Pass label (e.g. 1/4" = 1'-0"), upp, or calibrate.`);
        source = "detected";
      }
      let upp = a.upp;
      if (!label && a.calibrate) {
        const c = a.calibrate;
        const d = Math.hypot(pt(c.p2)[0] - pt(c.p1)[0], pt(c.p2)[1] - pt(c.p1)[1]);
        if (!(d > 0) || !(c.feet > 0)) return ctx.fail("calibrate needs two different points p1, p2 (image px) and the feet between them.");
        upp = c.feet / d;
        source = "calibrated";
      }
      if (!label && typeof upp === "number") {
        if (!(upp > 0)) return ctx.fail("upp must be a positive number of feet per image px");
        label = standardLabel(upp);
        if (!label) return ctx.fail(`upp ${upp} ft/px is no standard drawing scale (1 paper inch = ${r2(upp * 144)} ft). This app keeps standard scales: pass the printed label, e.g. 1/4" = 1'-0".`);
        if (source === "label") source = "upp";
      }
      if (!label) return ctx.fail("set_scale needs one of: label, upp, calibrate, use_detected.");
      const r = await ctx.call("set_scale", pid, { sheet_id: sheet, label, ...(a.confirm === true ? { confirm: true } : {}),
        ...(a.override === true ? { override: true } : {}), ...(a.seen_printed === true ? { seen_printed: true } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      forget(pid, sheet);
      return ctx.ok({ sheet, upp: r.json?.units_per_px ?? null, label: r.json?.label ?? label, source, confirmed: !!r.json?.confirmed,
        ...(r.json?.confirmed_by ? { confirmed_by: r.json.confirmed_by } : {}), ...(r.json?.kept ? { kept: true } : {}),
        ...(r.json?.warning ? { warning: r.json.warning, printed_scales: r.json.printed_scales } : {}),
        ...(r.json?.overrode_printed_scale ? { overrode_printed_scale: r.json.overrode_printed_scale } : {}),
        ...(r.json?.said ? { said: r.json.said } : {}), ...(r.json?.not_confirmed ? { not_confirmed: r.json.not_confirmed } : {}),
        note: r.json?.detail || "Scale set; the person confirms it on the canvas." });
    }
    case "sheet_graph": {
      const pid = ctx.pid(a);
      const g = await ctx.raw("get_sheet_graph", pid, { part: "summary" });
      const sm = g.summary || {};
      return ctx.ok({ ...g, available: sm.available ?? g.state === "ready",
        counts: { rooms: sm.rooms ?? 0, unmatched_tags: sm.unmatched_tags ?? 0, schedules: sm.tables ?? (g.tables || []).length, callouts: sm.callouts ?? 0 } });
    }
    case "find_schedule": {
      const pid = ctx.pid(a);
      const r = await ctx.call("find_schedule", pid, { ...(a.kind ? { kind: a.kind } : {}), ...(a.title ? { title: a.title } : {}), ...(a.sheet_id ? { sheet_id: a.sheet_id } : {}), ...(a.limit ? { limit: a.limit } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      return ctx.ok({ ...r.json, matches: (r.json?.schedules || []).map((t) => ({ sheet: t.sheet, kind: t.kind, title: t.title, rows: t.rows, headers: t.headers, region: t.bbox || t.region })) });
    }
    case "resolve_tag":
      return answer(await ctx.call("resolve_tag", ctx.pid(a), { tag: a.tag }));
    case "read_sheet_text": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet ?? a.sheet_id);
      const crop = a.crop || await regionNorm(pid, sheet, a.region);
      const r = await ctx.call("read_sheet_text", pid, { sheet_id: sheet, ...(crop ? { crop } : {}), ...(a.q ? { q: a.q } : {}), ...(a.max_lines ? { max_lines: a.max_lines } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      const { W, H } = await sheetMeta(pid, sheet);
      const lines = r.json?.lines || [];
      const items = lines.map((l) => ({ str: l.text, ...(Array.isArray(l.bbox) ? { x: r1(l.bbox[0] * W), y: r1(l.bbox[3] * H) } : {}) }));
      return ctx.ok({ ...r.json, sheet, items, text: lines.map((l) => l.text).join(" ") });
    }
    case "find_text": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet ?? a.sheet_id);
      const r = await ctx.call("find_text", pid, { sheet_id: sheet, q: a.q, ...(a.limit ? { limit: Math.min(500, a.limit) } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      const { W, H } = await sheetMeta(pid, sheet);
      const reg = a.region ? await regionNorm(pid, sheet, a.region) : null;
      let hits = (r.json?.hits || []).map((h) => {
        const b = h.bbox_norm || h.bbox || [0, 0, 0, 0];
        return { str: h.text ?? h.str, bbox: [r1(b[0] * W), r1(b[1] * H), r1(b[2] * W), r1(b[3] * H)],
          center: [r1((b[0] + b[2]) / 2 * W), r1((b[1] + b[3]) / 2 * H)], bbox_norm: b };
      });
      if (reg) hits = hits.filter((h) => h.bbox_norm[0] <= reg.x1 && h.bbox_norm[2] >= reg.x0 && h.bbox_norm[1] <= reg.y1 && h.bbox_norm[3] >= reg.y0);
      return ctx.ok({ sheet, q: String(a.q || "").trim(), count: reg ? hits.length : (r.json?.count ?? hits.length), truncated: !!r.json?.truncated, hits });
    }
    case "get_sheet_vectors": {
      if (a.sheet_id && a.crop && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet ?? a.sheet_id);
      const crop = (await regionNorm(pid, sheet, a.region)) || a.crop || { x0: 0, y0: 0, x1: 1, y1: 1 };
      // `limit` pages the points (segments), as the open-source tool documents it; runs have their own cap, max_runs, and
      // min_width_pt drops thin pen runs (review 2026-12-03: limit capped the runs and min_width_pt was ignored)
      const maxRuns = Math.max(20, Math.min(600, Number(a.max_runs) || 600));
      const limit = Math.max(1, Math.min(100000, Number(a.limit) || 20000));
      const v = await ctx.raw("get_sheet_vectors", pid, { sheet_id: sheet, crop, max_runs: maxRuns, min_len_ft: Number(a.min_len_ft) || 0,
        ...(a.min_width_pt != null ? { min_width_pt: Number(a.min_width_pt) } : {}) });
      const { W, H } = await sheetMeta(pid, sheet);
      const points = [];
      for (const line of String(v.runs || "").split("\n").filter(Boolean)) {
        const [axis, fixed, from, to] = line.split(",");
        const f = Number(fixed), s = Number(from), e = Number(to);
        if (axis === "h") points.push(r1(s * W), r1(f * H), r1(e * W), r1(f * H));
        else if (axis === "v") points.push(r1(f * W), r1(s * H), r1(f * W), r1(e * H));
      }
      const offset = Math.max(0, Number(a.cursor) || 0);
      const page = points.slice(offset * 4, (offset + limit) * 4);
      const next = offset + page.length / 4 < points.length / 4 ? offset + page.length / 4 : null;
      // points: false leaves the flat points out (the runs say the same, far smaller)
      return ctx.ok({ sheet, sheet_px: [W, H], region: [r1(crop.x0 * W), r1(crop.y0 * H), r1(crop.x1 * W), r1(crop.y1 * H)],
        ...(a.points === false ? {} : { points: page, offset, returned: page.length / 4, ...(next != null ? { next_cursor: next } : {}) }),
        total: points.length / 4, dropped: v.capped ? 1 : 0, units_per_px: v.units_per_px ?? null, runs: v.runs, counts: v.counts, capped: !!v.capped });
    }
    case "sheet_context": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const crop = (await regionNorm(pid, sheet, a.region)) || { x0: 0, y0: 0, x1: 1, y1: 1 };
      const [text, vec] = await Promise.all([
        ctx.call("read_sheet_text", pid, { sheet_id: sheet, crop }),
        ctx.call("get_sheet_vectors", pid, { sheet_id: sheet, crop, max_runs: Math.max(20, Math.min(600, Number(a.max_segments) || 240)) }),
      ]);
      const { W, H } = await sheetMeta(pid, sheet);
      return ctx.ok({ sheet, sheet_px: [W, H], region: [r1(crop.x0 * W), r1(crop.y0 * H), r1(crop.x1 * W), r1(crop.y1 * H)],
        text: text.is_error ? { error: text.error } : { lines: text.json?.lines || [], count: text.json?.count ?? (text.json?.lines || []).length },
        has_vector_linework: !vec.is_error && !!vec.json?.runs,
        vectors: vec.is_error ? { error: vec.error } : { runs: vec.json?.runs, counts: vec.json?.counts, truncated: !!vec.json?.capped } });
    }
    case "view_sheet": {
      if (a.sheet_id && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const args2 = { sheet_id: sheet, ...(a.px ? { px: a.px } : {}), ...(a.overlay ? { overlay: true } : {}), ...(a.grid ? { grid: String(a.grid) } : {}) };
      const crop = await regionNorm(pid, sheet, a.region || a.crop);
      if (crop) args2.crop = crop;
      return answer(await ctx.call("get_sheet_image", pid, args2));
    }
    case "assistant_open": {
      st.bridge ??= new AssistantBridge(() => ctx.clientInfo());
      const o = await st.bridge.open();
      return ctx.ok({ ...o, next: o.already_paired ? "Already paired — the window is live. Call assistant_listen now."
        : `Tell the person: open ${o.link} (or, in the canvas, Assistant → enter code ${o.code}). Then call assistant_listen.` });
    }
    case "assistant_listen": {
      st.bridge ??= new AssistantBridge(() => ctx.clientInfo());
      if (!st.bridge.active) await st.bridge.open();
      return ctx.ok(await st.bridge.waitForMessage(a.wait_s ?? LISTEN_DEFAULT_S));
    }
    case "assistant_say": {
      st.bridge ??= new AssistantBridge(() => ctx.clientInfo());
      if (!st.bridge.active) await st.bridge.open();
      return ctx.ok(st.bridge.say(a.text));
    }
    case "open_suite": {
      const suites = { finishes: [], acoustical_ceilings: ["ceiling_takeoff"], roofing: ["roof_takeoff"], siding: ["siding_takeoff"],
        soffit_fascia: ["soffit_takeoff"], glazing: ["glazing_takeoff"], doors: [], plumbing: ["plumbing_rollup"], electrical: ["electrical_rollup"] };
      if (ctx.staged) await ctx.openStage("measure");
      if (!a.suite && !a.division) return ctx.ok({ suites: Object.entries(suites).map(([id, tools]) => ({ id, tools })), note: "Every trade tool is listed already on this server." });
      const id = a.suite || { "07": "roofing", "08": "glazing", "09": "finishes", "22": "plumbing", "26": "electrical" }[String(a.division).padStart(2, "0")];
      if (!id || !suites[id]) return ctx.fail(`No suite ${JSON.stringify(a.suite ?? a.division)}. Suites: ${Object.keys(suites).join(", ")}.`);
      let method = null;
      try { method = await ctx.raw("takeoff_method", null, { kind: id }); } catch { method = null; }
      return ctx.ok({ suite: id, enabled: suites[id], tools: suites[id], ...(method ? { method } : {}), note: "Every tool of this trade is available on this server." });
    }
    case "rotate_page":
    case "reorder_pages":
    case "extract_pages":
    case "merge_documents":
      return pageTool(name, a, ctx, sheetId);
    case "stitch_sheets": {
      if (a.sheet_ids && !a.sheets) return pass();
      const pid = ctx.pid(a);
      const ids = [];
      for (const s of a.sheets || []) ids.push(await sheetId(pid, s));
      const r = await ctx.call("stitch_sheets", pid, { sheet_ids: ids, ...(a.name ? { name: a.name } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      const id = r.json?.stitch_id || r.json?.id || r.json?.stitch?.id;
      let aligned = null;
      if (a.align?.anchor && a.align?.moving && id) {
        aligned = await runOs("align_stitch", { project_id: pid, stitch: id, anchor: a.align.anchor, moving: a.align.moving }, ctx);
      }
      return ctx.ok({ ...r.json, stitch: id, id, ...(aligned ? { align: aligned.structuredContent ?? firstText(aligned) } : {}) });
    }
    case "align_stitch": {
      if (a.stitch_id && !a.stitch) return pass();
      const pid = ctx.pid(a);
      const stitchId = a.stitch;
      const body = { stitch_id: stitchId };
      if (a.anchor && a.moving) {
        const list = (await ctx.raw("get_annotations", pid, { summary: true })).stitches || [];
        const stc = list.find((x) => x.id === stitchId || x.stitch_id === stitchId);
        const members = (stc?.members || stc?.sheet_ids || []).map((m) => (typeof m === "string" ? m : m.key || m.sheet_id));
        if (members.length < 2) return ctx.fail(`No stitch ${stitchId} with two member sheets; list_stitches names them.`);
        body.anchor = { sheet_id: members[0], point_norm: (await toNorm(pid, members[0], [a.anchor, a.anchor]))[0] };
        body.moving = { sheet_id: members[1], point_norm: (await toNorm(pid, members[1], [a.moving, a.moving]))[0] };
      } else {
        body.check_only = true;
      }
      return answer(await ctx.call("align_stitch", pid, body), { stitch: stitchId });
    }
    case "list_stitches": {
      const pid = ctx.pid(a);
      const s = await summary(pid);
      return ctx.ok({ stitches: (s.stitches || []).map((x) => ({ ...x, id: x.id || x.stitch_id })) });
    }

    // ── measure ─────────────────────────────────────────────────────────────────────────────────────────────────
    case "propose_takeoff": {
      if (a.shapes && a.label === undefined && a.rationale === undefined) return pass();
      const label = String(a.label ?? "").trim();
      const rationale = String(a.rationale ?? "").trim();
      if (a.shapes) {
        // the app's shapes with the open-source batch's label and rationale (both listed in this tool's schema): the batch
        // keeps them and the shapes join it, instead of "not an argument of this tool, dropped" (review 2026-12-03)
        const pid = ctx.pid(a);
        const id = `prop-${Math.random().toString(36).slice(2, 10)}`;
        const { label: _l, rationale: _r, project_id: _p, ...rest } = a;
        const r = await ctx.call("propose_takeoff", pid, rest);
        if (r.is_error) return ctx.fail(r.error || JSON.stringify(r.json));
        st.proposals.set(id, { label: label || "(unnamed batch)", rationale, shape_ids: new Set(), created_at: new Date().toISOString() });
        st.current = id;
        recorded(pid, name, r.json?.shape_ids || []);
        return answer(r, { proposal_id: id, label: label || "(unnamed batch)", rationale });
      }
      if (!label) return ctx.fail("label is required — name the batch the way the estimator will read it ('Level 2 rooms per finish schedule').");
      if (!rationale) return ctx.fail("rationale is required — say what decided the batch (the schedule row, the sheet, the rule).");
      const id = `prop-${Math.random().toString(36).slice(2, 10)}`;
      st.proposals.set(id, { label, rationale, shape_ids: new Set(), created_at: new Date().toISOString() });
      st.current = id;
      return ctx.ok({ proposal_id: id, label, rationale,
        note: "Open. Every shape you propose from now on (measure_*, sweeps, derives, cut_out) joins this batch until you open another or withdraw it. Every shape is pencil for the person's review; revise_proposal replaces the batch's pending shapes, withdraw_proposal removes them." });
    }
    case "measure_polygon":
    case "measure_line":
    case "measure_surface": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const ptsIn = (name === "measure_polygon" ? a.verts : a.pts) || [];
      const v = ptsIn.map(pt);
      const min = name === "measure_polygon" ? 3 : 2;
      if (v.length < min) return ctx.fail(`${name} needs at least ${min} points (image px).`);
      const m = await sheetMeta(pid, sheet);
      const closed = name === "measure_polygon";
      const quantities = (u) => (name === "measure_polygon" ? { area_sf: r2(shoelace(v) * u * u), perimeter_lf: r2(runLen(v, true) * u), nverts: v.length }
        : name === "measure_line" ? { length_lf: r2(runLen(v, false) * u), nverts: v.length }
          : { length_lf: r2(runLen(v, false) * u), height_ft: a.height_ft, wall_sf: r2(runLen(v, false) * u * (a.height_ft || 0)) });
      if (name === "measure_surface" && !(a.height_ft > 0)) {
        const c = await condByTag(pid, a.condition);
        if (!(c?.params?.height_ft > 0 || c?.height_ft > 0)) return ctx.fail(`A surface needs a height — pass height_ft, or set it on ${a.condition}.`);
      }
      if (typeof m.upp !== "number") {
        if (a.condition) return ctx.fail(needUppMsg(sheet));
        return ctx.ok({ ...(closed ? { area_px2: r1(shoelace(v)), perimeter_px: r1(runLen(v, true)) } : { length_px: r1(runLen(v, false)) }), nverts: v.length,
          warning: `No scale set for ${sheet} — quantities unavailable. Call set_scale.` });
      }
      const q = quantities(m.upp);
      if (!a.condition) return ctx.ok({ ...q, note: "Measured only. Pass condition (a finish tag) to propose it as a shape, pencil for the person's review." });
      const role = name === "measure_polygon" ? (a.role === "deduct" ? "deduct" : "floor_area") : name === "measure_line" ? "linear" : "surface_area";
      const condition_id = await conditionId(pid, a.condition, closed || role === "surface_area" ? "area" : "linear");
      const verts_norm = await toNorm(pid, sheet, v);
      const shape = { sheet_id: sheet, condition_id, measure_role: role, verts_norm, ...(a.label ? { label: a.label } : {}), ...(a.height_ft ? { height_ft: a.height_ft } : {}) };
      const { ids } = await proposeShapes(pid, name, [shape]);
      return ctx.ok({ ...q, shape_id: ids[0], condition: a.condition, pending_review: true });
    }
    case "place_count": {
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const points = (a.points || []).map(pt);
      if (!points.length) return ctx.fail("place_count needs points (image px).");
      const condition_id = await conditionId(pid, a.condition, "count");
      const shapes = [];
      for (const p of points) shapes.push({ sheet_id: sheet, condition_id, measure_role: "count", verts_norm: await toNorm(pid, sheet, [p, p]).then((x) => [x[0]]) });
      const { ids } = await proposeShapes(pid, name, shapes);
      const all = await allShapes(pid, { condition: condition_id });
      return ctx.ok({ committed: ids.length, shape_ids: ids, condition: a.condition, ea_total: all.filter((s) => s.measure_role === "count").length, pending_review: true });
    }
    case "one_click": {
      if (a.sheet_id && a.seed_norm) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const [seed] = await toNorm(pid, sheet, [[a.x, a.y], [a.x, a.y]]);
      const r = await ctx.call("one_click", pid, { sheet_id: sheet, seed_norm: seed, ...(a.sensitivity !== undefined ? { sensitivity: a.sensitivity } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      const res = r.json || {};
      if (res.status !== "ok" || !Array.isArray(res.verts_norm)) {
        if (res.status === "leak" || res.status === "escaped") return ctx.fail("That space isn't enclosed on the plan linework — the fill spilled through a gap or opening.");
        return ctx.fail(`Couldn't trace that space (${res.status || "no ring"}${res.reason ? `: ${res.reason}` : ""}). Trace it with measure_polygon instead.`);
      }
      const ring = await toPx(pid, sheet, res.verts_norm);
      const m = await sheetMeta(pid, sheet);
      const base = { status: "ok", nverts: ring.length, ...(a.return_verts ? { verts: ring } : {}) };
      if (typeof m.upp !== "number") return ctx.ok({ ...base, area_px2: r1(shoelace(ring)), perimeter_px: r1(runLen(ring, true)), warning: `No scale set for ${sheet} — quantities unavailable. Call set_scale.` });
      const q = { area_sf: r2(shoelace(ring) * m.upp * m.upp), perimeter_lf: r2(runLen(ring, true) * m.upp) };
      if (!a.condition) return ctx.ok({ ...base, ...q });
      const condition_id = await conditionId(pid, a.condition, "area");
      const { ids } = await proposeShapes(pid, name, [{ sheet_id: sheet, condition_id, measure_role: a.role === "deduct" ? "deduct" : "floor_area", verts_norm: res.verts_norm }]);
      return ctx.ok({ ...base, ...q, shape_id: ids[0], pending_review: true });
    }
    case "detect_rooms": {
      if (a.sheet_id && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const m = await sheetMeta(pid, sheet);
      const text = await ctx.raw("read_sheet_text", pid, { sheet_id: sheet });
      // the open-source detect_rooms seeds at every room-number label (detectRooms.ts ROOM_LABEL_RE: a room number)
      const labels = [];
      for (const l of text.lines || []) {
        for (const tok of String(l.text).split(/\s+/)) {
          if (/^[A-Z]?\d{2,4}[A-Z]?$/i.test(tok) && Array.isArray(l.bbox)) { labels.push({ label: tok, at: [(l.bbox[0] + l.bbox[2]) / 2, (l.bbox[1] + l.bbox[3]) / 2], box: l.bbox }); break; }
        }
      }
      const rooms = [];
      const withheld = [];
      const seen = new Map();
      for (const lb of labels) {
        let res = null;
        for (const dy of [0, 1, -1, 2]) {
          const h = (lb.box[3] - lb.box[1]) || 0.005;
          const seed = [lb.at[0], Math.max(0, Math.min(1, lb.at[1] + dy * h * 1.5))];
          const r = await ctx.call("one_click", pid, { sheet_id: sheet, seed_norm: seed, ...(a.sensitivity !== undefined ? { sensitivity: a.sensitivity } : {}) });
          if (!r.is_error && r.json?.status === "ok" && Array.isArray(r.json.verts_norm)) {
            const vn = r.json.verts_norm;
            const xs = vn.map((p) => p[0]), ys = vn.map((p) => p[1]);
            const bubble = Math.max(...xs) - Math.min(...xs) <= (lb.box[2] - lb.box[0]) * 1.6 && Math.max(...ys) - Math.min(...ys) <= (lb.box[3] - lb.box[1]) * 3;
            if (!bubble) { res = vn; break; }
          }
        }
        if (!res) { withheld.push({ label: lb.label, reason: "no enclosed room around the label" }); continue; }
        const ring = await toPx(pid, sheet, res);
        const sig = ring.map((p) => p.join(",")).sort().join(";");
        if (seen.has(sig)) { seen.get(sig).merged_labels = [...(seen.get(sig).merged_labels || []), lb.label]; continue; }
        const row = { label: lb.label, nverts: ring.length, ...(a.return_verts ? { verts: ring } : {}) };
        if (typeof m.upp === "number") {
          row.area_sf = r2(shoelace(ring) * m.upp * m.upp);
          row.perimeter_lf = r2(runLen(ring, true) * m.upp);
          if (row.area_sf < (a.min_area_sf ?? 5)) { withheld.push({ label: lb.label, reason: "implausible", area_sf: row.area_sf }); continue; }
        }
        row._vn = res;
        seen.set(sig, row);
        rooms.push(row);
      }
      if (a.condition || a.assign_from_schedule) {
        if (typeof m.upp !== "number") return ctx.fail(needUppMsg(sheet));
        for (const row of rooms) {
          let tag = a.condition;
          if (a.assign_from_schedule) {
            const res = await ctx.call("resolve_tag", pid, { tag: row.label });
            const floor = (res.json?.finishes || []).find((f) => /^FLOOR/i.test(String(f.surface || "")));
            if (floor?.code && !/[/,]|\bOR\b/i.test(floor.code)) tag = floor.code.trim();
            else if (!a.condition) { row.withheld = res.json?.reason || "the schedule states no single FLOOR finish"; continue; }
          }
          const condition_id = await conditionId(pid, tag, "area");
          const { ids } = await proposeShapes(pid, name, [{ sheet_id: sheet, condition_id, measure_role: a.role === "deduct" ? "deduct" : "floor_area", verts_norm: row._vn }]);
          row.shape_id = ids[0];
          row.condition = tag;
        }
      }
      for (const row of rooms) delete row._vn;
      return ctx.ok({ detected: rooms.length, rooms, withheld, labels: labels.length, pending_review: !!(a.condition || a.assign_from_schedule) });
    }
    case "cut_out": {
      const pid = ctx.pid(a);
      const parent = await shapeById(pid, a.parent_shape_id);
      if (!parent) return ctx.fail(`No shape with id ${JSON.stringify(a.parent_shape_id)}; list_shapes names them.`);
      const role = parent.measure_role || "floor_area";
      if (role !== "floor_area") return ctx.fail(`cut_out over this app cuts holes in floor areas; a ${role} run is shortened on the canvas, or withdrawn and proposed again (edit_shape).`);
      const vn = await toNorm(pid, parent.sheet_id, a.verts || []);
      const { ids } = await proposeShapes(pid, name, [{ sheet_id: parent.sheet_id, condition_id: parent.condition_id, measure_role: "deduct", verts_norm: vn }]);
      const m = await sheetMeta(pid, parent.sheet_id);
      const ring = (a.verts || []).map(pt);
      const hole = typeof m.upp === "number" ? r2(shoelace(ring) * m.upp * m.upp) : null;
      return ctx.ok({ deduct_shape_id: ids[0], parent_shape_id: a.parent_shape_id, hole_sf: hole, holes: 1, pending_review: true,
        note: "The hole is a deduct shape under the parent's condition: the condition's net area subtracts it. Withdraw the deduct to undo the cut." });
    }
    case "derive_base": {
      const pid = ctx.pid(a);
      const r = await ctx.call("derive_base", pid, { source_condition: a.source_condition, condition: a.condition, include_pencil: true,
        ...(a.openings ? { openings: a.openings } : { boundary_only: true }),
        // the open-source tool commits one base run per room (as pencil here); premium's default only measures, so the
        // runs never reached the canvas (E2E 2026-12-03: 317 LF reported, BASE-1 empty)
        propose: a.propose === undefined ? true : a.propose });
      if (r.is_error) return ctx.fail(r.error);
      recorded(pid, name, r.json?.shape_ids || (r.json?.rooms || []).map((x) => x.base_shape_id || x.shape_id));
      return ctx.ok({ ...r.json, condition: a.condition, source_condition: a.source_condition });
    }
    case "derive_transitions": {
      const pid = ctx.pid(a);
      const target = a.condition_id || a.condition;
      if (target == null || !String(target).trim()) return ctx.fail("derive_transitions needs the transition's condition tag (condition), e.g. \"T-1\".");
      // the app resolves the tag itself and measures without one; a condition is never minted up front, so a failed or
      // measure-only call leaves none behind (review 2026-12-03: a 502 still created AUDIT-T1)
      const hit = await condByTag(pid, target);
      const cid = hit ? hit.id : String(target).trim();
      const r = await ctx.call("derive_transitions", pid, { condition_a: a.condition_a, condition_b: a.condition_b, condition_id: cid,
        ...(a.max_gap_in !== undefined ? { max_gap_in: a.max_gap_in } : {}), ...(a.min_run_in !== undefined ? { min_run_in: a.min_run_in } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      recorded(pid, name, r.json?.shape_ids || []);
      return ctx.ok({ ...r.json, condition: target, between: [a.condition_a, a.condition_b] });
    }
    case "count_marks": {
      // The open-source census (session.ts countMarks), read off the same free sheet graph: the marks are the schedule
      // tables' row keys (or the ones stated); only PLAN-role sheets are counted; a tag inside a schedule table's own
      // region is a row label, never an instance; a tag counts when a value is drawn under it ("S1" over "200"), or, for
      // an equipment-schedule mark, when it is drawn amid linework (counted by label); every other tag is WITHHELD with
      // its reason. (The earlier census here counted every exact text hit on every sheet: the schedule's own row, the
      // note that mentions the mark and the legend all counted — C6 16 against the open-source 12.)
      const pid = ctx.pid(a);
      const canon = (k) => String(k ?? "").trim().toUpperCase().replace(/\s+/g, "");
      const MARK_RE = /^[A-Z]{1,3}-?\d{1,3}[A-Z]?$/;
      const VAL_RE = /^[0-9][0-9,]{0,6}$/;
      const graphKey = (k) => String(k ?? "").replace(/#1$/, "");
      // marks: a list of mark strings (QA: a string or numbers reached the census unchecked)
      if (a.marks !== undefined && (!Array.isArray(a.marks) || a.marks.some((x) => typeof x !== "string" || !x.trim()))) {
        return ctx.fail('count_marks: marks is a list of mark tags as printed, e.g. { marks: ["S1", "R1"] } (each a non-empty string). Omit it to take the marks from the schedule tables.');
      }
      if (Array.isArray(a.marks) && a.marks.length > 200) return ctx.fail("count_marks: at most 200 marks in one census.");
      // the free sheet graph (the open-source reader) answers on every account; a graph that cannot be read is said,
      // and the census goes on from the marks and the sheet stated (QA: a free account was sent to sheet_graph)
      const graphPart = (part) => ctx.raw("get_sheet_graph", pid, { part, limit: 1000 }).catch((e) => ({ items: [], error: String(e?.message || e) }));
      const [tablesRes, sheetsRes] = await Promise.all([graphPart("tables"), graphPart("sheets")]);
      const tables = tablesRes.items || [];
      const titleOf = (t) => (t.title && typeof t.title === "object" ? t.title.text : t.title) || `${t.kind} schedule`;
      const rowCite = new Map();
      for (const t of tables) for (const row of t.rows || []) for (const part of canon(row.key).split("/").filter(Boolean)) {
        if (!rowCite.has(part)) rowCite.set(part, { sheet: t.sheet, key: row.key, table: titleOf(t), kind: t.kind });
      }
      let markList;
      if (Array.isArray(a.marks) && a.marks.length) markList = [...new Set(a.marks.filter((x) => typeof x === "string").map(canon).filter(Boolean))];
      else {
        markList = [...rowCite.keys()].filter((k) => MARK_RE.test(k)).sort();
        if (!markList.length) return ctx.fail('No mark-shaped schedule row keys were read in the set to census — state the marks yourself: count_marks { marks: ["S1", "R1"] }' +
          (tablesRes.error ? ` (the schedule tables could not be read: ${tablesRes.error.slice(0, 160)})` : "") + ". " + INDEXER_HINT);
      }
      const roles = new Map((sheetsRes.items || []).map((g) => [graphKey(g.key ?? g.sheet), g.role]));
      const summ = await summary(pid);
      const allSheets = [...new Set([...(summ.sheets || []), ...(summ.source_pages || [])].map((x) => x.sheet_id))];
      const only = a.sheet ? [await sheetId(pid, a.sheet)] : null;
      const skipped = [];
      const planSheets = [];
      for (const sh of allSheets) {
        if (only && !only.includes(sh)) continue;
        const role = roles.get(graphKey(sh)) ?? "unknown";
        // a sheet the caller named is counted as the plan they say it is, whatever role its title text read as
        if (role === "plan" || only) planSheets.push(sh);
        else skipped.push({ sheet: sh, role, reason: role === "unknown" ? "role unknown (no classifiable title text) — tags here are not censused" : `a ${role} sheet — tags here are reference text, never installed work` });
      }
      if (!planSheets.length) {
        return ctx.fail("No sheet in the set reads as a floor plan from its title text (the free reader classifies sheets by the words in their title block; " +
          `${skipped.length} sheet(s) read as schedule / legend / detail / unknown). Name the plan sheet to count on: ` +
          'count_marks { sheet: "A-101", marks: ["S1", "R1"] } — a sheet you name is counted as a plan; list_sheets names them. ' + INDEXER_HINT);
      }
      const regionsOf = new Map();
      for (const t of tables) {
        const k = graphKey(t.sheet);
        if (Array.isArray(t.region) && t.region.length === 4) regionsOf.set(k, [...(regionsOf.get(k) || []), t.region]);
      }
      const perMark = new Map(markList.map((m) => [m, { counted: [], withheld: [] }]));
      const readFailures = [];   // a read that failed is said, never a silent zero
      let excludedInTables = 0;
      const perSheetRows = [];
      for (const sheet of planSheets) {
        const { W, H } = await sheetMeta(pid, sheet);
        const regions = regionsOf.get(graphKey(sheet)) || [];
        const counts = {};
        const found = await mapLimit(markList, LOAD_CONCURRENCY, async (m) => {
          const r = await ctx.call("find_text", pid, { sheet_id: sheet, q: m, limit: 500 });
          if (r.is_error) { readFailures.push({ sheet, mark: m, error: String(r.error).slice(0, 200) }); return []; }
          return (r.json?.hits || []).filter((h) => canon(h.text ?? h.str) === m).map((h) => ({ m, b: h.bbox_norm || h.bbox }));
        });
        for (const { m, b } of found.flat()) {
          if (!Array.isArray(b)) continue;
          const [x0, y0, x1, y1] = [b[0] * W, b[1] * H, b[2] * W, b[3] * H];
          const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, h = Math.max(y1 - y0, 6);
          const rec = perMark.get(m);
          const inTable = regions.some((r) => (b[0] + b[2]) / 2 >= r[0] && (b[0] + b[2]) / 2 <= r[2] && (b[1] + b[3]) / 2 >= r[1] && (b[1] + b[3]) / 2 <= r[3]);
          if (inTable) { excludedInTables++; continue; }
          // a value drawn under the tag: a number (the CFM, the GPM, a fixture count) in its column, 0.4 h above to 2.4 h below its foot
          const reach = Math.max(x1 - x0, 1.5 * h);
          const crop = { x0: Math.max(0, (cx - reach) / W), x1: Math.min(1, (cx + reach) / W), y0: Math.max(0, (y1 - 0.4 * h) / H), y1: Math.min(1, (y1 + 2.4 * h + h) / H) };
          const below = await ctx.call("read_sheet_text", pid, { sheet_id: sheet, crop, max_lines: 40 });
          const paired = (below.json?.lines || []).map((l) => ({ text: String(l.text).trim(), bb: l.bbox })).find((v) => VAL_RE.test(v.text) && Array.isArray(v.bb)
            && Math.abs((v.bb[0] + v.bb[2]) / 2 * W - cx) <= reach && v.bb[1] * H >= y1 - 0.4 * h && v.bb[1] * H <= y1 + 2.4 * h);
          const at = [r1(cx), r1(cy)];
          if (paired) { rec.counted.push({ at, value: paired.text, sheet, by: "value" }); counts[m] = (counts[m] || 0) + 1; continue; }
          const pad = 2.5 * h;
          const near = await ctx.call("get_sheet_vectors", pid, { sheet_id: sheet, max_runs: 20,
            crop: { x0: Math.max(0, (x0 - pad) / W), y0: Math.max(0, (y0 - pad) / H), x1: Math.min(1, (x1 + pad) / W), y1: Math.min(1, (y1 + pad) / H) } });
          const c = near.json?.counts || {};
          const lines = (c.h || 0) + (c.v || 0) + (c.d || 0) + (c.curve || 0);
          if (rowCite.get(m)?.kind === "equipment" && lines >= 3) { rec.counted.push({ at, sheet, by: "label" }); counts[m] = (counts[m] || 0) + 1; continue; }
          rec.withheld.push({ at, sheet, reason: lines >= 3
            ? "tag amid linework but no paired value — may be a device labeled without one, or a legend/detail reference; look before counting it"
            : "bare tag text — no paired value, no adjacent linework; likely a note mention, not an instance" });
        }
        perSheetRows.push({ sheet, counts });
      }
      const committed = {};
      if (a.commit) {
        for (const m of markList) {
          const rec = perMark.get(m);
          if (!rec.counted.length) continue;
          const condition_id = await conditionId(pid, m, "count");
          const shapes = [];
          for (const occ of rec.counted) shapes.push({ sheet_id: occ.sheet, condition_id, measure_role: "count", verts_norm: await toNorm(pid, occ.sheet, [occ.at, occ.at]).then((x) => [x[0]]) });
          const { ids } = await proposeShapes(pid, name, shapes);
          const all = await allShapes(pid, { condition: condition_id });
          committed[m] = { committed: ids.length, ea_total: all.filter((x) => x.measure_role === "count").length };
        }
      }
      const cap = (list, n) => (list.length > n ? { list: list.slice(0, n), elided: list.length - n } : { list, elided: 0 });
      const out = markList.map((m) => {
        const rec = perMark.get(m), cite = rowCite.get(m), c = cap(rec.counted, 150), w = cap(rec.withheld, 60);
        const byLabel = rec.counted.filter((x) => x.by === "label").length;
        return { mark: m, count: rec.counted.length, ...(byLabel ? { counted_by_label: byLabel } : {}),
          ...(cite ? { row: { sheet: cite.sheet, key: cite.key, table: cite.table } } : { unscheduled: true }),
          occurrences: c.list, ...(c.elided ? { occurrences_elided: c.elided } : {}), withheld: w.list, ...(w.elided ? { withheld_elided: w.elided } : {}),
          ...(committed[m] ? { committed: committed[m] } : {}) };
      });
      return ctx.ok({ marks: out, total: out.reduce((n, r) => n + r.count, 0), per_sheet: perSheetRows,
        ...(excludedInTables ? { excluded_in_tables: excludedInTables } : {}), skipped, complete: readFailures.length === 0,
        ...(readFailures.length ? { read_failures: readFailures } : {}),
        note: a.commit ? "Proposed as pencil count markers for the person's review." : "A census only: commit:true proposes the markers." });
    }
    case "symbol_sweep": {
      if (a.sheet_id && a.seed && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const r0 = Array.isArray(a.seed_rect?.[0]) ? a.seed_rect : [[a.seed_rect?.[0], a.seed_rect?.[1]], [a.seed_rect?.[2], a.seed_rect?.[3]]];
      const rect = await toNorm(pid, sheet, r0);
      const seed = { rect: [Math.min(rect[0][0], rect[1][0]), Math.min(rect[0][1], rect[1][1]), Math.max(rect[0][0], rect[1][0]), Math.max(rect[0][1], rect[1][1])] };
      const exclude = [];
      for (const e of a.exclude || []) { const n = await toNorm(pid, sheet, Array.isArray(e[0]) ? e : [[e[0], e[1]], [e[2], e[3]]]); exclude.push([Math.min(n[0][0], n[1][0]), Math.min(n[0][1], n[1][1]), Math.max(n[0][0], n[1][0]), Math.max(n[0][1], n[1][1])]); }
      const common = { sheet_id: sheet, seed, ...(exclude.length ? { exclude } : {}), ...(a.scope === "set" ? { scope: "all" } : {}),
        ...(a.rotations !== undefined ? { rotations: a.rotations } : {}), ...(a.mirror !== undefined ? { mirror: a.mirror } : {}),
        ...(a.tolerance_px !== undefined ? { tol_px: a.tolerance_px } : {}), ...(a.variant_guard !== undefined ? { variant_guard: a.variant_guard } : {}) };
      if (a.commit) {
        if (!a.condition) return ctx.fail("commit: true needs condition (the finish tag the markers go under).");
        const condition_id = await conditionId(pid, a.condition, "count");
        const r = await ctx.call("propose_symbol_count", pid, { ...common, condition_id, ...(a.commit_seed ? { include_seed: true } : {}) });
        if (r.is_error) return ctx.fail(r.error);
        recorded(pid, name, r.json?.shape_ids || []);
        return ctx.ok({ ...r.json, condition: a.condition, pending_review: true });
      }
      return answer(await ctx.call("symbol_sweep", pid, common));
    }
    case "sweep_schedule_row": {
      const pid = ctx.pid(a);
      const tag = String(a.tag || "").trim();
      if (!tag) return ctx.fail("Pass the schedule row's key, e.g. sweep_schedule_row { tag: \"T1\" }.");
      // the row: the free sheet graph's schedule tables, else the schedules read off the sheets' own text layer
      // (query_table answers free without the Plan Indexer; MCP audit 2026-12-03: row null on a set with schedules)
      let row = null;
      try { row = await ctx.raw("resolve_tag", pid, { tag }); } catch { row = null; }
      if (row?.status !== "resolved") {
        try {
          const q = await ctx.raw("query_table", pid, { row_key: tag, include_cells: true, limit: 5 });
          const m = (q?.matches || [])[0];
          row = m ? { status: "resolved", source: q?.coverage?.reader || q?.reader || "query_table", sheet: m.sheet,
            table: m.title?.text || null, kind: m.kind || null, key: m.row?.key, cells: m.row?.all_cells || m.row?.cells || {} } : row;
        } catch { /* no schedule read: the text occurrences still answer */ }
      }
      const hits = await ctx.raw("search_drawings", pid, { q: tag });
      const onPlans = (hits.hits || []).filter((h) => String(h.text || "").trim().toUpperCase() === tag.toUpperCase());
      if (!onPlans.length) return ctx.fail(`Schedule row "${tag}" cannot be geometrically anchored — its tag is not drawn on any plan sheet. Count it by hand (place_count) or report it.`);
      const text = onPlans.map((h) => ({ sheet: h.sheet_id, at: h.bbox_norm }));
      const bySheet = {};
      for (const h of onPlans) bySheet[h.sheet_id] = (bySheet[h.sheet_id] || 0) + 1;
      const first = onPlans[0];
      const b = first.bbox_norm;
      const pad = Math.max(b[2] - b[0], b[3] - b[1]) * 0.6;
      const seed = { rect: [Math.max(0, b[0] - pad), Math.max(0, b[1] - pad), Math.min(1, b[2] + pad), Math.min(1, b[3] + pad)] };
      const opts = { ...(a.rotations !== undefined ? { rotations: a.rotations } : {}),
        ...(a.mirror !== undefined ? { mirror: a.mirror } : {}), ...(a.tolerance_px !== undefined ? { tol_px: a.tolerance_px } : {}) };
      // Bounded: one sweep per sheet that draws the tag (the anchor sheet first, at most SWEEP_SHEETS), each its own
      // budget, instead of one sweep over the whole set (MCP audit 2026-12-03: memory_limit at 1.62 GB, no row). A sheet
      // whose sweep stops is said and the others still answer.
      const SWEEP_SHEETS = 4;
      const sheets = [first.sheet_id, ...Object.keys(bySheet).filter((s) => s !== first.sheet_id)].slice(0, SWEEP_SHEETS);
      const skipped = Object.keys(bySheet).filter((s) => !sheets.includes(s));
      const target = (s) => (s === first.sheet_id ? { scope: "sheet" } : { scope: "all", sheet_ids: [s], max_sheets: 1 });
      const rowOut = row?.status === "resolved" ? row : null;
      const base = { tag, row: rowOut, text_occurrences: text, tags_by_sheet: bySheet,
        ...(skipped.length ? { not_swept: skipped, not_swept_why: `swept the first ${SWEEP_SHEETS} sheets that draw the tag; run sweep_schedule_row again per sheet for the rest` } : {}) };
      if (a.commit) {
        const condition_id = await conditionId(pid, tag, "count");
        const runs = [];
        for (const s of sheets) {
          const r = await ctx.call("propose_symbol_count", pid, { sheet_id: first.sheet_id, seed, ...opts, ...target(s), condition_id, include_seed: s === first.sheet_id });
          runs.push({ sheet: s, ...(r.is_error ? { error: r.error } : r.json) });
          if (!r.is_error) recorded(pid, name, r.json?.shape_ids || []);
        }
        const shape_ids = runs.flatMap((r) => r.shape_ids || []);
        if (!shape_ids.length && runs.every((r) => r.error)) return ctx.fail(runs[0].error);
        return ctx.ok({ ...base, shape_ids, proposed: shape_ids.length, sweeps: runs, pending_review: true });
      }
      const sweeps = [];
      for (const s of sheets) {
        const r = await ctx.call("symbol_sweep", pid, { sheet_id: first.sheet_id, seed, ...opts, ...target(s) });
        sweeps.push({ sheet: s, ...(r.is_error ? { sweep_error: r.error } : { sweep: r.json }) });
      }
      return ctx.ok({ ...base, sweeps, ...(sweeps.length === 1 ? (sweeps[0].sweep ? { sweep: sweeps[0].sweep } : { sweep_error: sweeps[0].sweep_error }) : {}) });
    }
    case "ceiling_takeoff": {
      if (!a.module && !a.condition && (a.sheet_id || !Object.keys(a).length)) return pass();
      // the grid derive needs the ceiling condition whose areas are traced (the open-source tool's contract); without one
      // the call used to reach ceiling_grid with no condition and answer 422 (MCP audit 2026-12-02)
      if (!a.condition) return ctx.fail("ceiling_takeoff with a module derives the grid from a ceiling condition's traced areas: pass condition "
        + "(the ACT- tag the lay-in areas are under). For ceilings per room from the plan's rooms, call it with sheet_id only.");
      const pid = ctx.pid(a);
      return answer(await ctx.call("ceiling_grid", pid, { condition: a.condition, ...(a.module ? { module: a.module } : {}),
        ...(a.area_sf !== undefined ? { area_sf: a.area_sf } : {}), ...(a.perimeter_lf !== undefined ? { perimeter_lf: a.perimeter_lf } : {}),
        ...(ftOf(a.hanger_spacing_ft, a.hanger_spacing_m) ? { hanger_spacing_ft: ftOf(a.hanger_spacing_ft, a.hanger_spacing_m) } : {}),
        ...(ftOf(a.main_piece_ft, a.main_piece_m) ? { main_piece_ft: ftOf(a.main_piece_ft, a.main_piece_m) } : {}),
        ...(a.waste_pct !== undefined ? { waste_pct: a.waste_pct } : {}), ...(a.units === "metric" ? { metric: true } : {}),
        include_pencil: true, propose: !!a.apply }), { tool: "ceiling_takeoff", figured_by: "ceiling_grid (the lay-in grid from the condition's ceiling areas)" });
    }
    case "roof_takeoff": {
      if (a.pitch_in_12 !== undefined || a.sheet_id) return pass();
      const pid = ctx.pid(a);
      const edges = {};
      for (const k of ["eave", "rake", "ridge", "hip", "valley"]) if (a[k]) edges[k] = a[k];
      return answer(await ctx.call("roof_accessories", pid, { condition: a.field || "RF-FIELD", pitch: a.pitch, edge_conditions: edges,
        ...(a.waste_pct !== undefined ? { waste_pct: a.waste_pct } : {}),
        ...(a.ice_water ? { ice_water: { eave_ft: ftOf(a.ice_water.eave_ft, a.ice_water.eave_m), valley_ft: ftOf(a.ice_water.valley_ft, a.ice_water.valley_m) } } : {}),
        include_pencil: true, propose: !!a.apply }));
    }
    case "siding_takeoff": {
      const pid = ctx.pid(a);
      return answer(await ctx.call("siding_takeoff", pid, { ...(a.walls || a.condition ? { condition: a.walls || a.condition } : {}),
        ...(a.openings ? { openings_condition: a.openings } : {}), ...(a.outside_corners ? { outside_corner_condition: a.outside_corners } : {}),
        ...(a.inside_corners ? { inside_corner_condition: a.inside_corners } : {}), ...(a.door_openings ? { door_openings: a.door_openings } : {}),
        ...(a.waste_pct !== undefined ? { waste_pct: a.waste_pct } : {}),
        ...(a.exposure_in || a.exposure_mm ? { exposure_in: a.exposure_in ?? a.exposure_mm / 25.4 } : {}),
        ...(ftOf(a.piece_length_ft, a.piece_length_m) ? { piece_length_ft: ftOf(a.piece_length_ft, a.piece_length_m) } : {}),
        include_pencil: true, propose: !!(a.apply ?? a.propose) }));
    }
    case "soffit_takeoff": {
      const pid = ctx.pid(a);
      const inch = (i, mm) => (typeof i === "number" ? i : typeof mm === "number" ? mm / 25.4 : undefined);
      const soffit = a.condition || "SF-SOFFIT";
      if (!(await condByTag(pid, soffit))) await conditionId(pid, soffit, "area");
      return answer(await ctx.call("soffit_fascia_takeoff", pid, { condition: soffit, eave_condition: a.eave || "RF-EAVE", ...(a.rake ? { rake_condition: a.rake } : {}),
        ...(inch(a.overhang_in, a.overhang_mm) ? { overhang_in: inch(a.overhang_in, a.overhang_mm) } : {}),
        ...(inch(a.rake_overhang_in, a.rake_overhang_mm) ? { rake_overhang_in: inch(a.rake_overhang_in, a.rake_overhang_mm) } : {}),
        ...(a.pitch !== undefined ? { pitch: a.pitch } : {}), ...(a.outside_corners !== undefined ? { outside_corners: a.outside_corners } : {}),
        ...(a.waste_pct !== undefined ? { waste_pct: a.waste_pct } : {}),
        ...(a.vent ? { vent: { ratio: a.vent.ratio ?? 300, ...(a.vent.attic_sf || a.vent.attic_m2 ? { attic_sf: a.vent.attic_sf ?? a.vent.attic_m2 * 10.7639 } : {}),
          ...(a.vent.attic_condition ? { attic_condition: a.vent.attic_condition } : {}), ...(a.vent.intake_share ? { intake_share: a.vent.intake_share } : {}),
          ...(a.vent.nfa_in2_per_lf ? { nfa_in2_per_lf: a.vent.nfa_in2_per_lf } : {}) } } : {}),
        include_pencil: true, propose: !!a.apply }));
    }
    case "glazing_takeoff": {
      const pid = ctx.pid(a);
      return answer(await ctx.call("glazing_takeoff", pid, { condition: a.condition, ...(a.grid ? { grid: a.grid } : {}),
        ...(a.default_bays ? { default_bays: a.default_bays } : {}), ...(a.default_rows ? { default_rows: a.default_rows } : {}),
        ...(a.sightline_in || a.sightline_mm ? { sightline_in: a.sightline_in ?? a.sightline_mm / 25.4 } : {}),
        ...(a.sealant_sides ? { sealant_sides: a.sealant_sides } : {}), include_pencil: true, propose: !!(a.apply ?? a.propose) }));
    }
    case "plumbing_rollup": {
      const pid = ctx.pid(a);
      const pipes = (a.pipes || []).map((p) => ({ condition: p.condition, ...(ftOf(p.hanger_every_ft, p.hanger_every_m) ? { hanger_every_ft: ftOf(p.hanger_every_ft, p.hanger_every_m) } : {}),
        ...(p.fittings_per_100_lf ?? (p.fittings_per_100_m !== undefined ? p.fittings_per_100_m * M_PER_FT : undefined)) !== undefined ? { fittings_per_100_lf: p.fittings_per_100_lf ?? p.fittings_per_100_m * M_PER_FT } : {},
        ...(p.insulate !== undefined ? { insulate: p.insulate } : {}) }));
      return answer(await ctx.call("plumbing_rollup", pid, { ...(a.fixtures ? { fixtures: a.fixtures } : {}), ...(pipes.length ? { pipes } : {}), include_pencil: true, propose: !!(a.apply ?? a.propose) }));
    }
    case "electrical_rollup": {
      const pid = ctx.pid(a);
      return answer(await ctx.call("electrical_rollup", pid, { ...(a.runs ? { runs: a.runs } : {}), ...(a.devices ? { devices: a.devices } : {}),
        ...(a.fixtures ? { fixtures: a.fixtures.map((f) => ({ condition: f.condition, ...(ftOf(f.whip_ft, f.whip_m) ? { whip_ft: ftOf(f.whip_ft, f.whip_m) } : {}) })) } : {}),
        ...(ftOf(a.coupling_every_ft, a.coupling_every_m) ? { coupling_every_ft: ftOf(a.coupling_every_ft, a.coupling_every_m) } : {}),
        ...(ftOf(a.strap_every_ft, a.strap_every_m) ? { strap_every_ft: ftOf(a.strap_every_ft, a.strap_every_m) } : {}),
        include_pencil: true, propose: !!(a.apply ?? a.propose) }));
    }

    // ── revise ──────────────────────────────────────────────────────────────────────────────────────────────────
    case "list_shapes": {
      // where each shape is, in page fractions (review 2026-12-03: list_shapes gave no positions): its first point and box
      const where = (x) => {
        const p = x.verts_norm || [];
        if (!p.length) return x.box_norm ? { bbox_norm: x.box_norm } : {};
        const xs = p.map((q) => q[0]), ys = p.map((q) => q[1]), f = (n) => +Number(n).toFixed(4);
        return { at_norm: [f(p[0][0]), f(p[0][1])], bbox_norm: [f(Math.min(...xs)), f(Math.min(...ys)), f(Math.max(...xs)), f(Math.max(...ys))] };
      };
      const pid = ctx.pid(a);
      const filter = {};
      if (a.sheet) filter.sheet_id = await sheetId(pid, a.sheet);
      if (a.condition) filter.condition = (await needCondition(pid, a.condition)).id;
      const s = await summary(pid);
      const tags = new Map((s.conditions || []).map((c) => [c.id, c.finish_tag]));
      const shapes = await allShapes(pid, filter);
      return ctx.ok({ shapes: shapes.map((x) => ({ id: x.id, shape_id: x.id, sheet: x.sheet_id, condition: tags.get(x.condition_id) || x.condition_id, condition_id: x.condition_id,
        measure_role: x.measure_role, nverts: (x.verts_norm || []).length, ...where(x), ...(x.label ? { label: x.label } : {}), reviewed: x.origin?.reviewed !== false })), count: shapes.length });
    }
    case "delete_shape": {
      const pid = ctx.pid(a);
      const shape = await shapeById(pid, a.shape_id);
      if (!shape) return ctx.fail(`No shape with id ${JSON.stringify(a.shape_id)}.`);
      if (shape.origin?.reviewed !== false) return ctx.fail(`${a.shape_id} is accepted work (ink): the person removes it on the canvas. You can withdraw only your own pencil shapes.`);
      const r = await ctx.call("withdraw_proposal", pid, { shape_ids: [a.shape_id], reason: "delete_shape" });
      if (r.is_error) return ctx.fail(r.error);
      const batch = [...st.proposals.entries()].find(([, p]) => p.shape_ids.has(a.shape_id))?.[0] || null;
      for (const p of st.proposals.values()) p.shape_ids.delete(a.shape_id);
      undoWithdraw(pid, name, [shape], batch);
      return ctx.ok({ deleted: a.shape_id, shape_id: a.shape_id, ...r.json });
    }
    case "edit_shape": {
      const pid = ctx.pid(a);
      const shape = await shapeById(pid, a.shape_id);
      if (!shape) return ctx.fail(`No shape with id ${JSON.stringify(a.shape_id)}; list_shapes names them.`);
      const vn = a.verts ? await toNorm(pid, shape.sheet_id, a.verts) : shape.verts_norm;
      const condition_id = a.condition ? await conditionId(pid, a.condition, ["linear"].includes(a.role || shape.measure_role) ? "linear" : (a.role || shape.measure_role) === "count" ? "count" : "area") : shape.condition_id;
      const role = a.role || shape.measure_role;
      const changed = [a.verts && "verts", a.condition && "condition", a.role && "role", a.label !== undefined && "label"].filter(Boolean);
      if (shape.origin?.reviewed === false) {
        if (!changed.length) return ctx.fail("Nothing to change: pass verts, condition, role or label.");
        // revised in place, as revise_proposal does: the id stays (review 2026-12-03: every edit minted a new id and the
        // next call on the old one failed)
        const rev = { shape_id: a.shape_id, ...(a.verts ? { verts_norm: vn } : {}), ...(a.condition ? { condition_id } : {}),
          ...(a.role ? { measure_role: role } : {}), ...(a.label !== undefined ? { label: a.label } : {}) };
        const r = await ctx.call("revise_proposal", pid, rev);
        if (!r.is_error) {
          return ctx.ok({ shape_id: a.shape_id, changed, measure_role: role, nverts: vn.length, pending_review: true,
            note: "The pencil shape was revised in place: same id." });
        }
        // the revision was refused (e.g. a new corner off the drawn linework): withdrawn and proposed again, as before; the
        // old id keeps resolving to the new one in this session
        const w = await ctx.call("withdraw_proposal", pid, { shape_ids: [a.shape_id], reason: "edit_shape" });
        if (w.is_error) return ctx.fail(w.error);
        const { ids } = await proposeShapes(pid, name, [{ sheet_id: shape.sheet_id, condition_id, measure_role: role, verts_norm: vn,
          ...((a.label ?? shape.label) ? { label: a.label ?? shape.label } : {}), ...(shape.height_ft ? { height_ft: shape.height_ft } : {}) }]);
        for (const p of st.proposals.values()) if (p.shape_ids.delete(a.shape_id)) p.shape_ids.add(ids[0]);
        st.aliases.set(a.shape_id, ids[0]);
        return ctx.ok({ shape_id: ids[0], new_shape_id: ids[0], previous_shape_id: a.shape_id, id_changed: true, changed, measure_role: role,
          nverts: vn.length, pending_review: true, revise_refused: String(r.error || "").slice(0, 300),
          note: `NEW ID ${ids[0]}: the in-place revision was refused, so the pencil shape was withdrawn and proposed again. Use ${ids[0]} from now on (${a.shape_id} still resolves to it in this session).` });
      }
      if (!a.verts || a.condition || a.role) return ctx.fail("This shape is accepted work: only its outline can be corrected (verts). A new condition or role is the person's call on the canvas.");
      const ann = await ctx.raw("get_annotations", pid, { summary: true });
      return answer(await ctx.call("correct_accepted_shapes", pid, { base_rev: ann.rev, reason: "edit_shape (agent correction)", source: "agent",
        changes: [{ shape_id: a.shape_id, verts_norm: vn }] }), { shape_id: a.shape_id, changed });
    }
    case "undo_last": {
      const n = Math.max(1, Math.min(100, Number(a.n) || 1));
      const steps = [];
      for (let i = 0; i < n && st.journal.length; i++) {
        const step = st.journal.pop();
        try { await step.undo(); steps.push({ tool: step.tool, shapes: (step.shape_ids || []).length }); } catch (e) { steps.push({ tool: step.tool, error: e.message }); }
        for (const p of st.proposals.values()) for (const id of step.shape_ids || []) p.shape_ids.delete(id);
      }
      if (!steps.length) return ctx.fail("Nothing to undo: no step of yours in this session yet.");
      return ctx.ok({ undone: steps.length, steps, remaining: st.journal.length,
        note: "Undo reverses this agent's own steps of this session (its pencil shapes are withdrawn); the person's work is never touched." });
    }
    case "revise_proposal": {
      if (!a.proposal_id) return pass();
      const pid = ctx.pid(a);
      const p = st.proposals.get(a.proposal_id);
      if (!p) return ctx.fail(`No proposal ${JSON.stringify(a.proposal_id)} — propose_takeoff opens one.`);
      if (p.withdrawn_at) return ctx.fail(`Proposal ${a.proposal_id} (${p.label}) was withdrawn — open a new one with propose_takeoff.`);
      if (!Array.isArray(a.shapes) || !a.shapes.length) return ctx.fail("shapes is empty — to remove the batch, call withdraw_proposal instead.");
      const plan = [];
      for (const [i, r] of a.shapes.entries()) {
        const sheet = await sheetId(pid, r.sheet);
        const role = r.role || "floor_area";
        const min = role === "count" ? 1 : role === "linear" || role === "surface_area" ? 2 : 3;
        if (!Array.isArray(r.verts) || r.verts.length < min) return ctx.fail(`shapes[${i}]: a ${role} shape needs at least ${min} vertices. Nothing was revised.`);
        if (!r.condition) return ctx.fail(`shapes[${i}]: condition is required. Nothing was revised.`);
        const vn = role === "count" ? [(await toNorm(pid, sheet, [r.verts[0], r.verts[0]]))[0]] : await toNorm(pid, sheet, r.verts);
        plan.push({ sheet, r, role, vn });
      }
      const pending = [];
      for (const id of p.shape_ids) { const s = await shapeById(pid, id); if (s && s.origin?.reviewed === false) pending.push(id); }
      if (pending.length) await ctx.raw("withdraw_proposal", pid, { shape_ids: pending, reason: "revise_proposal" });
      for (const id of pending) p.shape_ids.delete(id);
      const shapes = [];
      for (const x of plan) shapes.push({ sheet_id: x.sheet, condition_id: await conditionId(pid, x.r.condition, x.role === "count" ? "count" : x.role === "linear" ? "linear" : "area"),
        measure_role: x.role, verts_norm: x.vn, ...(x.r.label ? { label: x.r.label } : {}), ...(x.r.height_ft ? { height_ft: x.r.height_ft } : {}) });
      const prev = st.current;
      st.current = a.proposal_id;
      let ids;
      try { ({ ids } = await proposeShapes(pid, name, shapes)); } finally { st.current = prev; }
      return ctx.ok({ proposal_id: a.proposal_id, label: p.label, replaced: pending.length, committed: ids.length, shape_ids: ids,
        note: "The batch's pending shapes were replaced; accepted shapes were not touched." });
    }
    case "withdraw_proposal": {
      if (!a.proposal_id) return pass();
      const pid = ctx.pid(a);
      const p = st.proposals.get(a.proposal_id);
      if (!p) return ctx.fail(`No proposal ${JSON.stringify(a.proposal_id)}.`);
      if (p.withdrawn_at) return ctx.fail(`Proposal ${a.proposal_id} (${p.label}) is already withdrawn.`);
      const pending = [];
      const gone = [];
      let kept = 0;
      for (const id of p.shape_ids) { const s = await shapeById(pid, id); if (s && s.origin?.reviewed === false) { pending.push(id); gone.push(s); } else if (s) kept += 1; }
      if (pending.length) await ctx.raw("withdraw_proposal", pid, { shape_ids: pending, reason: `withdraw_proposal ${p.label}` });
      if (gone.length) undoWithdraw(pid, name, gone, a.proposal_id);
      for (const id of pending) p.shape_ids.delete(id);
      p.withdrawn_at = new Date().toISOString();
      if (st.current === a.proposal_id) st.current = null;
      return ctx.ok({ proposal_id: a.proposal_id, label: p.label, withdrawn: pending.length, accepted_kept: kept,
        note: kept ? `${kept} shape(s) the person had already accepted stay — reviewed work is ink.` : "Every shape in the batch was still pending; all withdrawn." });
    }
    case "propose_condition_edit":
    case "edit_condition": {
      if (name === "propose_condition_edit" && a.condition_id && !a.condition) return pass();
      const pid = ctx.pid(a);
      const c = await needCondition(pid, a.condition);
      const tag = c.finish_tag || a.condition;
      const done = [];
      const pendingKeys = [];
      if (a.waste_pct !== undefined) {
        const r = await ctx.call("propose_estimate_changes", pid, { changes: [{ kind: "waste", finish_tags: [tag], waste_pct: a.waste_pct }],
          source: a.rationale || `${name} ${tag}` });
        if (!r.is_error) {
          done.push({ field: "waste_pct", value: a.waste_pct, ...(r.state === "awaiting_approval" ? { state: "awaiting_approval", review_url: r.review_url, approval_id: r.approval_id } : { result: r.json }) });
        } else if (/no model/i.test(r.error || "")) {
          // no estimate yet: waste rides the condition's build-up rows (a fraction), proposed for the person's review
          const rows = (await ctx.raw("get_annotations", pid, { summary: true, condition: c.id })).conditions?.find((x) => x.id === c.id)?.buildup || [];
          // rows already pending a proposal (an added row, a patch) are the person's to decide first
          const keys = rows.filter((x) => x.origin?.reviewed !== false || x.origin?.op === "patch").map((x) => x.key).filter(Boolean);
          if (keys.length) {
            const body = { condition_id: c.id, patch: keys.map((key) => ({ key, fields: { waste_pct: a.waste_pct / 100 } })) };
            let p = await ctx.call("propose_condition_edit", pid, body);
            if (p.is_error && /already has a pending proposal/i.test(p.error || "")) {
              // proposing again replaces the earlier proposal (the open-source rule: one pending proposal per condition)
              await ctx.call("withdraw_condition_edit", pid, { condition_id: c.id, keys });
              p = await ctx.call("propose_condition_edit", pid, body);
            }
            if (p.is_error) return ctx.fail(p.error);
            done.push({ field: "waste_pct", value: a.waste_pct, rows: keys.length, keys, pending_review: true });
          } else {
            pendingKeys.push("waste_pct");
          }
        } else {
          return ctx.fail(r.error);
        }
      }
      if (a.multiplier !== undefined) {
        if (!Number.isInteger(a.multiplier) || a.multiplier < 1) return ctx.fail("multiplier is a whole number ×N (1 or more) on this app.");
        const r = await ctx.call("set_multiplier", pid, { condition_id: c.id, multiplier: a.multiplier });
        if (r.is_error) return ctx.fail(r.error);
        done.push({ field: "multiplier", value: a.multiplier, ...(r.state === "awaiting_approval" ? { state: "awaiting_approval", review_url: r.review_url } : {}) });
      }
      if (a.roll_setup !== undefined && a.roll_setup !== null) {
        const r = await ctx.call("set_roll_setup", pid, { condition_id: c.id, roll_setup: a.roll_setup });
        if (r.is_error) return ctx.fail(r.error);
        done.push({ field: "roll_setup", value: a.roll_setup });
      }
      for (const k of ["height_ft", "rise_ft", "drop_ft", "finish_tag"]) if (a[k] !== undefined) pendingKeys.push(k);
      if (!done.length && !pendingKeys.length) return ctx.fail(`Nothing to change on ${tag} — pass waste_pct, multiplier, height_ft, rise_ft, drop_ft or roll_setup.`);
      const id = `cprop-${Math.random().toString(36).slice(2, 10)}`;
      if (name === "propose_condition_edit") st.cedits.set(id, { condition_id: c.id, tag, done });
      return ctx.ok({ ...(name === "propose_condition_edit" ? { proposal_id: id, rationale: a.rationale } : {}), condition: tag, condition_id: c.id,
        current: { multiplier: c.multiplier ?? 1 }, proposed: Object.fromEntries([...done.map((d) => [d.field, d.value]), ...pendingKeys.map((k) => [k, a[k]])]), changes: done,
        ...(pendingKeys.length ? { not_applied: pendingKeys, why: `${pendingKeys.join(", ")}: on this app ${pendingKeys.includes("waste_pct") ? "waste lives on the estimate (or the condition's build-up rows, none yet) and " : ""}these are the person's to set in the Conditions panel; tell them the values.` } : {}),
        note: "Waste and prices are estimate changes the person approves (review card); the condition shows the current values until then." });
    }
    case "withdraw_condition_edit": {
      if (a.condition_id && a.keys) return pass();
      const e = st.cedits.get(a.proposal_id);
      if (!e) return ctx.fail(`No condition-edit proposal with id ${JSON.stringify(a.proposal_id)}.${st.cedits.size ? ` Pending: ${[...st.cedits.keys()].join(", ")}.` : " Nothing is pending."}`);
      st.cedits.delete(a.proposal_id);
      const keys = e.done.flatMap((d) => d.keys || []);
      if (keys.length) {
        const r = await ctx.call("withdraw_condition_edit", ctx.pid(a), { condition_id: e.condition_id, keys });
        if (r.is_error && !/no pending|not pending/i.test(r.error || "")) return ctx.fail(r.error);
      }
      return ctx.ok({ proposal_id: a.proposal_id, condition: e.tag, withdrawn: true,
        note: "Withdrawn here; a review card the person has not decided yet is simply left undecided (it never applies without their approval)." });
    }
    case "edit_materials": {
      const pid = ctx.pid(a);
      const c = await needCondition(pid, a.condition);
      const basis = { area: "area_sf", linear: "perimeter_lf", count: "count", seam_lf: "manual" };
      const add = (a.add || []).map((x) => ({ item: x.name, ...(x.per ? { coverage: x.per } : {}), basis: basis[x.basis || "area"] || "area_sf", ...(x.unit ? { unit: x.unit } : {}),
        ...(x.note ? { spec: x.note } : {}) }));
      const patch = (a.patch || []).map((x) => ({ key: x.id, fields: { ...(x.fields?.name ? { item: x.fields.name } : {}), ...(x.fields?.per ? { coverage: x.fields.per } : {}),
        ...(x.fields?.unit ? { unit: x.fields.unit } : {}), ...(x.fields?.basis ? { basis: basis[x.fields.basis] || x.fields.basis } : {}) } }));
      const r = await ctx.call("propose_condition_edit", pid, { condition_id: c.id, ...(add.length ? { add } : {}), ...(a.remove?.length ? { remove: a.remove } : {}), ...(patch.length ? { patch } : {}) });
      return answer(r, { condition: c.finish_tag, pending_review: true });
    }
    case "duplicate_condition": {
      if (a.variant_label && !a.label) return pass();
      const pid = ctx.pid(a);
      const c = await needCondition(pid, a.condition);
      return answer(await ctx.call("duplicate_condition", pid, { condition_id: c.id, variant_label: a.label }), { source_condition: c.finish_tag });
    }
    case "split_condition": {
      const pid = ctx.pid(a);
      const c = await needCondition(pid, a.condition ?? a.tag ?? a.condition_id);
      return answer(await ctx.call("split_condition", pid, { condition_id: c.id }), { condition: c.finish_tag });
    }
    case "scope_duplicates": {
      // the open-source scope_duplicates: floor shapes that claim the same floor (scopeCollision.js), pairwise per sheet
      const pid = ctx.pid(a);
      const s = await summary(pid);
      const tags = new Map((s.conditions || []).map((c) => [c.id, c.finish_tag]));
      let shapes = (await allShapes(pid)).filter((x) => (x.measure_role || "floor_area") === "floor_area" && (x.verts_norm || []).length >= 3);
      if (a.sheet) { const sheet = await sheetId(pid, a.sheet); shapes = shapes.filter((x) => x.sheet_id === sheet); }
      const min = a.min_fraction ?? 0.05;
      const collisions = [];
      for (let i = 0; i < shapes.length; i++) for (let j = i + 1; j < shapes.length; j++) {
        const A = shapes[i], B = shapes[j];
        if (A.sheet_id !== B.sheet_id) continue;
        const m = await sheetMeta(pid, A.sheet_id);
        const pa = A.verts_norm.map(([x, y]) => [x * m.W, y * m.H]), pb = B.verts_norm.map(([x, y]) => [x * m.W, y * m.H]);
        const shared = overlapArea(pa, pb);
        if (shared <= 0) continue;
        const aa = shoelace(pa), ab = shoelace(pb);
        const frac = shared / Math.min(aa, ab);
        if (frac < min) continue;
        const sf = (px2) => (typeof m.upp === "number" ? r2(px2 * m.upp * m.upp) : null);
        const side = (x, area) => ({ shape_id: x.id, condition_id: x.condition_id, condition: tags.get(x.condition_id) || x.condition_id, area_sf: sf(area), reviewed: x.origin?.reviewed !== false });
        collisions.push({ sheet_id: A.sheet_id, a: side(A, aa), b: side(B, ab), shared_sf: sf(shared), fraction_of_smaller: r2(frac),
          iou: Math.round(shared / (aa + ab - shared) * 10000) / 10000, same_condition: A.condition_id === B.condition_id });
      }
      let items = null;
      const r = await ctx.call("scope_duplicates", pid, {});
      if (!r.is_error) items = r.json?.groups || [];
      return ctx.ok({ collisions, count: collisions.length, ...(items ? { scope_item_groups: items } : {}),
        note: collisions.length ? "Pairs of floor shapes claiming the same floor: resolve each with scope_merge {shape_a, shape_b, winner}." : "No two floor shapes claim the same floor." });
    }
    case "scope_merge": {
      if (a.keep_id) return pass();
      const pid = ctx.pid(a);
      let winner = a.winner;
      if (!winner) {
        const [sa, sb] = await Promise.all([shapeById(pid, a.shape_a), shapeById(pid, a.shape_b)]);
        const ra = sa?.origin?.reviewed !== false, rb = sb?.origin?.reviewed !== false;
        if (ra === rb) return ctx.fail(`${ra ? "Both shapes are reviewed" : "Neither shape is reviewed"} — state the winner (winner: "${a.shape_a}" or "${a.shape_b}").`);
        winner = ra ? a.shape_a : a.shape_b;
      }
      const loser = winner === a.shape_a ? a.shape_b : a.shape_a;
      const [W0, L0] = await Promise.all([shapeById(pid, winner), shapeById(pid, loser)]);
      if (!W0 || !L0) return ctx.fail(`No shape ${!W0 ? winner : loser}; scope_duplicates names the pairs.`);
      if (W0.sheet_id !== L0.sheet_id) return ctx.fail("The two shapes are on different sheets: they share no floor.");
      const m = await sheetMeta(pid, L0.sheet_id);
      const pw = W0.verts_norm.map(([x, y]) => [x * m.W, y * m.H]), pl = L0.verts_norm.map(([x, y]) => [x * m.W, y * m.H]);
      const shared = overlapArea(pw, pl);
      if (shared <= 0) return ctx.fail(`${a.shape_a} and ${a.shape_b} share no floor — nothing to merge.`);
      if (L0.origin?.reviewed !== false) return ctx.fail(`${loser} is accepted work (ink): the person trims or deletes it on the canvas.`);
      const frac = shared / shoelace(pl);
      if (frac >= 0.98) {
        await ctx.raw("withdraw_proposal", pid, { shape_ids: [loser], reason: `scope_merge: the same floor as ${winner}` });
        undoWithdraw(pid, name, [L0]);
        for (const p of st.proposals.values()) p.shape_ids.delete(loser);
        return ctx.ok({ winner, loser, action: "deleted", shared_sf: typeof m.upp === "number" ? r2(shared * m.upp * m.upp) : null,
          note: "The loser claimed the same floor (≥ 98%): withdrawn. undo_last puts it back." });
      }
      const cut = clipConvex(pl, pw);
      if (!cut) return ctx.fail("The winner is not convex: trim the loser with cut_out over the shared floor instead.");
      const { ids } = await proposeShapes(pid, name, [{ sheet_id: L0.sheet_id, condition_id: L0.condition_id, measure_role: "deduct", verts_norm: cut.map(([x, y]) => [x / m.W, y / m.H]) }]);
      return ctx.ok({ winner, loser, action: "trimmed", deduct_shape_id: ids[0], shared_sf: typeof m.upp === "number" ? r2(shared * m.upp * m.upp) : null,
        note: "The loser gives up the shared floor as a deduct under its condition (pencil, for review)." });
    }
    case "annotate": {
      if (a.sheet_id && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const sheet = await sheetId(pid, a.sheet);
      const p1 = async (p) => (p ? (await toNorm(pid, sheet, [p, p]))[0] : undefined);
      const body = { sheet_id: sheet, text: a.text || "" };
      if (a.condition) body.condition_id = (await needCondition(pid, a.condition)).id;
      const type = a.type;
      if (type === "cloud" || type === "highlight") { body.type = type; body.rect = [await p1(a.rect?.[0]), await p1(a.rect?.[1])]; }
      else if (type === "text") { body.type = "text"; body.at = await p1(a.at); }
      else if (type === "callout") { body.type = "callout"; body.at = await p1(a.at); body.target = await p1(a.target); }
      else if (type === "arrow") { body.type = "callout"; body.at = await p1(a.from); body.target = await p1(a.to); }
      else if (type === "bubble") { body.type = "text"; body.at = await p1(a.at); }
      else if (type === "dimension") { body.type = "joint"; body.from = await p1(a.from); body.to = await p1(a.to); }
      else return ctx.fail(`type must be one of cloud, text, callout, highlight, arrow, bubble, dimension`);
      const r = await ctx.call("annotate", pid, body);
      if (r.is_error) return ctx.fail(r.error);
      const id = r.json?.id;
      st.journal.push({ tool: name, pid, undo: async () => ctx.raw("edit_annotation", pid, { annotation_id: id, text: "" }) });
      return ctx.ok({ ...r.json, id, annotation_id: id, sheet, type, text: a.text || "", condition: a.condition || "",
        ...(type !== body.type ? { drawn_as: body.type } : {}) });
    }
    case "list_annotations": {
      const pid = ctx.pid(a);
      const args2 = {};
      if (a.sheet || a.sheet_id) args2.sheet_id = await sheetId(pid, a.sheet ?? a.sheet_id);
      if (a.condition) args2.condition = a.condition;
      return answer(await ctx.call("list_annotations", pid, args2));
    }
    case "edit_annotation":
      return answer(await ctx.call("edit_annotation", ctx.pid(a), { annotation_id: a.annotation_id, text: a.text ?? "" }));
    case "link_annotation": {
      const pid = ctx.pid(a);
      const cid = a.condition_id ?? (a.condition ? (await needCondition(pid, a.condition)).id : "");
      return answer(await ctx.call("link_annotation", pid, { annotation_id: a.annotation_id, condition_id: cid }), { condition: a.condition ?? "" });
    }
    case "mark_verdict": {
      if (a.sheet_id && !a.sheet) return pass();
      const pid = ctx.pid(a);
      const body = { ...(a.text ? { note: a.text } : {}) };
      if (a.shape_id) {
        const s = await shapeById(pid, a.shape_id);
        if (!s) return ctx.fail(`No shape ${a.shape_id}; list_shapes names them.`);
        body.shape_id = a.shape_id;
        body.sheet_id = s.sheet_id;
      } else {
        body.sheet_id = await sheetId(pid, a.sheet);
        if (a.at) body.at = (await toNorm(pid, body.sheet_id, [a.at, a.at]))[0];
      }
      const r = await ctx.call("mark_verdict", pid, body);
      if (r.is_error) return ctx.fail(r.error);
      const id = r.json?.verdict?.id || r.json?.id || r.json?.approval_id || r.json?.verdict_id;
      return ctx.ok({ ...r.json, id, verdict_id: id, actor: "agent", sheet: body.sheet_id, ...(a.at ? { at: a.at } : {}), text: a.text || "" });
    }
    case "delete_verdict":
      return answer(await ctx.call("delete_verdict", ctx.pid(a), { approval_id: a.approval_id || a.verdict_id }), { verdict_id: a.verdict_id || a.approval_id });
    case "create_rfi": {
      const pid = ctx.pid(a);
      await estimateRead(pid);
      const sheet = a.sheet ? await sheetId(pid, a.sheet).catch(() => a.sheet) : "";
      const r = await ctx.call("create_rfi", pid, { title: a.title, ...(a.question || a.rationale ? { rationale: a.question || a.rationale } : {}),
        ...(sheet || a.reference ? { reference: [sheet, a.reference].filter(Boolean).join(", ") } : {}),
        ...(a.priority ? { priority: a.priority } : {}), ...(a.alternative ? { alternative: a.alternative } : {}), ...(a.suggested_recipient ? { suggested_recipient: a.suggested_recipient } : {}) });
      if (r.is_error) return ctx.fail(r.error);
      const list = r.json?.rfis || [];
      const rfi = r.json?.rfi || [...list].reverse().find((x) => x.title === a.title) || list[list.length - 1] || r.json || {};
      const id = rfi.id || r.json?.rfi_id || r.json?.id;
      return ctx.ok({ ...r.json, id, rfi_id: id, number: rfi.number ?? r.json?.number, subject: a.title, question: a.question, sheet, status: rfi.status || "open", actor: "agent" });
    }
    case "list_rfis": {
      const r = await ctx.call("list_rfis", ctx.pid(a), {});
      if (r.is_error) return ctx.fail(r.error);
      return ctx.ok({ ...r.json, rfis: (r.json?.rfis || []).map((x) => ({ ...x, subject: x.subject ?? x.title, question: x.question ?? x.rationale })) });
    }
    case "resolve_rfi":
      await estimateRead(ctx.pid(a));
      // the answer is stored as the RFI's answer, not only its note (review 2026-12-03: answer read "")
      return answer(await ctx.call("resolve_rfi", ctx.pid(a), { rfi_id: a.rfi_id, status: a.status || "resolved",
        ...(a.answer ? { answer: a.answer } : {}),
        ...(a.answer || a.resolution_note ? { resolution_note: a.resolution_note || a.answer } : {}) }), { rfi_id: a.rfi_id, response: a.answer });
    case "delete_rfi":
      await estimateRead(ctx.pid(a));
      return answer(await ctx.call("delete_rfi", ctx.pid(a), { rfi_id: a.rfi_id, ...(a.approval_id ? { approval_id: a.approval_id } : {}) }), { rfi_id: a.rfi_id });
    case "set_pricing": {
      const pid = ctx.pid(a);
      const c = await needCondition(pid, a.condition);
      const unit = String(a.line || a.unit || (c.measure_kind === "linear" ? "LF" : c.measure_kind === "count" ? "EA" : "SF")).toLowerCase();
      const changes = [];
      if (typeof a.material === "number") changes.push({ kind: "price", target: "finish_price", finish_tags: [c.finish_tag], amount: a.material, unit });
      if (typeof a.labor === "number") changes.push({ kind: "price", target: "labor_override", finish_tags: [c.finish_tag], amount: a.labor, unit });
      for (const m of a.materials || []) if (typeof m.price === "number") changes.push({ kind: "price", target: "finish_price", label: m.name, finish_tags: [c.finish_tag], amount: m.price, unit });
      if (!changes.length) return ctx.fail("Nothing to price: pass material and/or labor ($ per unit), or materials [{name, price}].");
      return answer(await ctx.call("propose_estimate_changes", pid, { changes, source: `set_pricing ${c.finish_tag}` }), { condition: c.finish_tag, unit: unit.toUpperCase() });
    }
    case "set_estimate_settings": {
      const pid = ctx.pid(a);
      const out = {};
      const p = a.proposal || {};
      const lines = (s) => String(s || "").split("\n").map((x) => x.trim()).filter(Boolean);
      if (p.inclusions) { const r = await ctx.call("set_bid_terms", pid, { target: "inclusions", fields: { inclusions: lines(p.inclusions) } }); out.inclusions = r.is_error ? { error: r.error } : r.json ?? { state: r.state }; }
      if (p.exclusions) { const r = await ctx.call("set_bid_terms", pid, { target: "exclusions", fields: { exclusions: lines(p.exclusions) } }); out.exclusions = r.is_error ? { error: r.error } : r.json ?? { state: r.state }; }
      if (a.client && (a.client.name || a.client.address)) {
        const r = await ctx.call("set_project_info", pid, { ...(a.client.name ? { building_owner: a.client.name } : {}), ...(a.client.address ? { address: a.client.address } : {}) });
        out.client = r.is_error ? { error: r.error } : r.json ?? { state: r.state };
      }
      const rates = Object.fromEntries(["tax_pct", "overhead_pct", "profit_pct", "profit_mode"].filter((k) => a[k] !== undefined).map((k) => [k, a[k]]));
      return ctx.ok({ settings: rates, applied: out,
        ...(Object.keys(rates).length ? { rates_for_the_person: rates, note: "Tax, overhead and profit on this app are the person's Estimate settings (the estimate's own decision): tell them the rates; inclusions, exclusions and the client were set here." } : {}) });
    }
    case "estimate_summary":
      return answer(await ctx.call("estimate_summary", ctx.pid(a), {}));
    case "apply_rules": {
      const pid = ctx.pid(a);
      const s = await summary(pid);
      const rules = s.estimating_rules || s.rules || [];
      return ctx.ok({ rules: rules.length, applied: 0, rules_in_force: rules,
        note: "This app applies the project's estimating rules inside every takeoff and estimate (set_estimating_rule changes one); there is no separate pass to run. Correction rules taught on the canvas apply the same way." });
    }
    case "compare_sheets": {
      const pid = ctx.pid(a);
      const [sa, sb] = [await sheetId(pid, a.sheet_a), await sheetId(pid, a.sheet_b)];
      return answer(await ctx.call("compare_sheets", pid, { sheet_a: sa, sheet_b: sb, ...(a.alignment ? { alignment: a.alignment } : {}), ...(a.mode ? { mode: a.mode } : {}) }));
    }

    // ── handoff ─────────────────────────────────────────────────────────────────────────────────────────────────
    case "takeoff_summary": {
      const pid = ctx.pid(a);
      const { shapes, rows: out } = await conditionRows(pid);
      return ctx.ok({ conditions: out, shapes: shapes.length, pencil_shapes: out.reduce((n, r) => n + r.pencil_shapes, 0),
        proposals: [...st.proposals.entries()].map(([id, p]) => ({ proposal_id: id, label: p.label, rationale: p.rationale, shapes: p.shape_ids.size, ...(p.withdrawn_at ? { withdrawn: true } : {}), ...(st.current === id ? { current: true } : {}) })),
        note: "Quantities per condition from each shape's computed value: SF for areas, LF for linear runs, EA for counts. 'pencil' is still awaiting the person's review; the estimate prices accepted work." });
    }
    case "export_takeoff": {
      // csv / xlsx are the app's estimate-line files; json (or none) is the open-source canvas file below (Michael
      // 2026-12-03: format "json" with a path wrote estimate lines that import_takeoff could not read back)
      if (a.format && a.format !== "json") return pass();
      // the open-source tool: the canvas payload itself (conditions, shapes, scales), the file import_takeoff reads back.
      // It went through the estimate export, which is empty until the takeoff is sent to the estimate, so no file was
      // written and the reply read ok:false next to a byte count (MCP audit 2026-12-02; os_parity import ENOENT).
      const pid = ctx.pid(a);
      const doc = canvasFile(await ctx.raw("get_annotations", pid, {}));
      const out = a.path || a.save_to;
      const counts = { conditions: (doc.conditions || []).length, shapes: (doc.shapes || []).length, sheets: (doc.sheets || []).length };
      if (!out) return ctx.ok(doc);
      const saved = await ctx.save(out, Buffer.from(JSON.stringify(doc)), a.overwrite === true);
      return ctx.ok({ ok: true, path: saved.path, saved_to: saved.path, bytes: saved.bytes, ...counts,
        note: counts.shapes ? "The takeoff file is saved: import_takeoff reads it back." : "Saved, but the takeoff has no shapes yet." });
    }
    case "export_report": {
      const pid = ctx.pid(a);
      // the open-source report (opentakeoff.report.v1), figured from the shapes with each condition's x N multiplier,
      // pencil kept apart and labelled unreviewed (MCP audit 2026-12-02 ask 4). Always this document: it used to be the
      // estimate-line export whenever the estimate had lines, the same bytes as export_takeoff (Michael 2026-12-03).
      const { s, shapes, rows } = await conditionRows(pid);
      const mult = new Map((s.conditions || []).map((c) => [c.id, Math.max(1, Number(c.multiplier) || 1)]));
      const conditions = rows.map((r) => { const n = mult.get(r.condition_id) || 1;
        return { ...r, multiplier: n, accepted_net: r2(r.accepted * n), pencil_net: r2(r.pencil * n), total_net: r2(r.total * n) }; });
      const pencil = conditions.reduce((n, r) => n + r.pencil_shapes, 0);
      const unconfirmed = (s.sheets || []).filter((x) => x.scale_origin && x.scale_origin.confirmed === false).map((x) => x.sheet_id);
      const unitSum = (u, k) => r2(conditions.filter((r) => r.unit === u).reduce((n, r) => n + r[k], 0));
      const sheetsOut = (s.sheets || []).map((x) => ({ sheet_id: x.sheet_id, sheet: x.sheet_id,
        scale_source: !x.units_per_px ? "none" : !x.scale_origin ? "unrecorded" : x.scale_origin.confirmed === false ? "agent_unconfirmed"
          : (x.scale_origin.via === "mcp/agent" || x.scale_origin.actor === "agent") ? "agent_confirmed" : "person" }));
      const report = { schema: "opentakeoff.report.v1", project_id: pid, project_name: a.project_name || s.project_name || null,
        generated_with: "OpenTakeoff MCP (app)", source: "shapes", sheets: sheetsOut, conditions,
        totals: { total_sf: unitSum("SF", "total"), total_sf_net: unitSum("SF", "total_net"), lf: unitSum("LF", "total"),
          lf_net: unitSum("LF", "total_net"), ea: unitSum("EA", "total") },
        shapes: shapes.length, pencil_shapes: pencil,
        ...(unconfirmed.length ? { scale_unconfirmed_sheets: unconfirmed } : {}),
        note: (pencil ? `${pencil} shape(s) are pencil: traced by the agent and not yet reviewed by the estimator. Their quantities are in `
          + "pencil / pencil_net and in total; the estimate prices only accepted work, so say the report is unreviewed." : "Every shape is accepted.")
          + (unconfirmed.length ? ` The scale of ${unconfirmed.length} sheet(s) is not yet confirmed by a person: say so with the quantities.` : "") };
      const outPath = a.path || a.save_to;
      if (!outPath) return ctx.ok(report);
      const saved = await ctx.save(outPath, Buffer.from(JSON.stringify(report, null, 1)), a.overwrite === true);
      return ctx.ok({ ...report, path: saved.path, saved_to: saved.path, bytes: saved.bytes });
    }
    case "export_estimate": {
      // the Estimate workbook (Estimate, Materials and, while anything is unentered, Unpriced tabs), never the takeoff
      // data file; a file with unpriced lines is still the file (ok, complete:false), an estimate with no lines is an
      // error naming what to do (Michael 2026-12-03: "Takeoff data (bid prices).xlsx" with ok:false)
      const pid = ctx.pid(a);
      const res = await save(await ctx.call("export_takeoff", pid, { format: "xlsx", prices: "bid", view: "estimate" }), a.path);
      if (res.is_error) return answer(res);
      const data = res.json || {};
      // no lines yet (the takeoff was never sent to the estimate): no file, said plainly; not a tool error, as the
      // open-source server answers an export on this takeoff (os_parity)
      if (data.nothing_to_export) return ctx.ok({ ok: false, written: false, nothing_to_export: true, reason: data.reason,
        note: `No estimate file was written: ${data.reason || "the estimate has no lines yet"}. Keep the takeoff and send it to ` +
          "the estimate (send_takeoff_to_estimate), then price it (set_pricing), and export again. Do not tell the estimator a file is ready." });
      let est = null;
      try { est = await ctx.raw("estimate_summary", pid, {}); } catch { est = null; }
      const unpriced = est ? Number(est.needs_attention_count ?? 0) : null;
      const complete = est ? unpriced === 0 && !data.unpriced : !data.unpriced;
      const { ok: _ok, unpriced: _u, reason: _r, note: _n, ...rest } = data;
      return ctx.ok({ ...rest, ok: true, tabs: ["Estimate", "Materials", ...(complete ? [] : ["Unpriced"]), "About"],
        complete, ...(unpriced !== null ? { unpriced } : {}), ...(est?.totals?.bid_total !== undefined ? { total: est.totals.bid_total } : {}),
        note: complete ? "The priced estimate workbook is saved." : "The estimate workbook is saved; some lines have no price yet, so its total " +
          "is only priced so far (the Unpriced tab lists them): tell the estimator." });
    }
    case "export_proposal": {
      const ext = String(a.path || a.save_to || "").toLowerCase().match(/\.(pdf|html|docx)$/)?.[1];
      return answer(await save(await ctx.call("export_proposal", ctx.pid(a), { format: a.format || ext || "pdf" }), a.path));
    }
    case "export_marked_pdf":
      // the open-source marked set drew the agent's unreviewed shapes and said so (headless, nobody is there to keep them)
      return answer(await save(await ctx.call("export_marked_set", ctx.pid(a), { include_pencil: true }), a.path));
    case "export_dxf": {
      const pid = ctx.pid(a);
      const sheet = a.sheet ? await sheetId(pid, a.sheet) : undefined;
      return answer(await save(await ctx.call("export_dxf", pid, { ...(sheet ? { sheet } : {}), ...(a.units ? { units: a.units } : {}),
        include_pencil: true }), a.path));
    }
    case "import_takeoff": {
      const pid = ctx.pid(a);
      let doc;
      try { doc = JSON.parse(await readFile(path.resolve(String(a.path)), "utf8")); } catch (e) { return ctx.fail(`Could not read ${a.path} as a takeoff file: ${e.message}`); }
      // only a takeoff file: anything else (an estimate-line export, a report) was accepted and added nothing, with no
      // error (Michael 2026-12-03)
      if (!isCanvasFile(doc)) {
        const got = doc && typeof doc === "object" && !Array.isArray(doc) ? doc.schema : undefined;
        return ctx.fail(`${path.basename(String(a.path))} is not a takeoff file: expected schema "${TAKEOFF_SCHEMA}"` +
          `${got ? `, got "${got}"` : " (it has no schema)"}. Nothing was imported. export_takeoff (json, or no format) writes one.`);
      }
      const conds = Array.isArray(doc.conditions) ? doc.conditions : [];
      const shapes = Array.isArray(doc.shapes) ? doc.shapes : [];
      const have = await allShapes(pid);
      const haveIds = new Set(have.map((x) => x.id));
      let added = 0, skipped = 0, merged = 0, newConds = 0;
      const idMap = new Map();
      for (const c of conds) {
        const tag = c.finish_tag || c.tag;
        if (!tag) continue;
        const hit = await condByTag(pid, tag);
        if (hit) { merged += 1; idMap.set(c.id, hit.id); continue; }
        idMap.set(c.id, await conditionId(pid, tag, c.measure_kind || (c.unit_type === "LF" ? "linear" : c.unit_type === "EA" ? "count" : "area")));
        newConds += 1;
      }
      const toPropose = [];
      for (const s of shapes) {
        if (haveIds.has(s.id) || !Array.isArray(s.verts_norm) || !s.sheet_id) { skipped += 1; continue; }
        const cid = idMap.get(s.condition_id);
        if (!cid) { skipped += 1; continue; }
        toPropose.push({ sheet_id: s.sheet_id, condition_id: cid, measure_role: s.measure_role || "floor_area", verts_norm: s.verts_norm, ...(s.label ? { label: s.label } : {}), ...(s.height_ft ? { height_ft: s.height_ft } : {}) });
      }
      if (toPropose.length) { const { ids } = await proposeShapes(pid, name, toPropose); added = ids.length; }
      return ctx.ok({ file: path.basename(String(a.path)), replaced: false, shapes_added: added, shapes_pending: added, conditions_merged: merged, conditions_added: newConds,
        shapes_skipped: skipped, shapes_total: have.length + added,
        note: "Merged: same finish tags joined this project's conditions, new shapes came in as pencil for the person's review, shapes already here were skipped (re-import is idempotent). A whole project file goes in with the app's Projects → Import." });
    }
    default:
      return ctx.fail(`${name}: no mapping on this server.`);
  }
}

export const TAKEOFF_SCHEMA = "opentakeoff.takeoff_canvas.v1";
const SERVER_KEYS = ["project_id", "rev", "base_rev"];   // stamped by this app's writer, not part of the file
/** The app's canvas document as the open-source takeoff file (opentakeoff.takeoff_canvas.v1). */
export function canvasFile(doc) {
  const out = { schema: TAKEOFF_SCHEMA };
  for (const [k, v] of Object.entries(doc || {})) if (k !== "schema" && !SERVER_KEYS.includes(k)) out[k] = v;
  for (const k of ["sheets", "conditions", "shapes"]) if (!Array.isArray(out[k])) out[k] = [];
  return out;
}
/** A takeoff file import_takeoff reads: the open-source schema, or this app's own save of the same canvas. */
export const isCanvasFile = (doc) => !!doc && typeof doc === "object" && !Array.isArray(doc)
  && (doc.schema === TAKEOFF_SCHEMA || doc.schema === "spline.takeoff_canvas.v1");

/** Area of A ∩ B (simple polygons, px): scanline integration of the even-odd intervals of both rings. */
function overlapArea(A, B) {
  const ys = (P) => P.map((p) => p[1]);
  const y0 = Math.max(Math.min(...ys(A)), Math.min(...ys(B))), y1 = Math.min(Math.max(...ys(A)), Math.max(...ys(B)));
  const xs = (P) => P.map((p) => p[0]);
  if (y1 <= y0 || Math.min(Math.max(...xs(A)), Math.max(...xs(B))) <= Math.max(Math.min(...xs(A)), Math.min(...xs(B)))) return 0;
  const spans = (P, y) => {
    const hits = [];
    for (let i = 0; i < P.length; i++) {
      const [ax, ay] = P[i], [bx, by] = P[(i + 1) % P.length];
      if ((ay <= y && by > y) || (by <= y && ay > y)) hits.push(ax + (y - ay) / (by - ay) * (bx - ax));
    }
    hits.sort((p, q) => p - q);
    const out = [];
    for (let i = 0; i + 1 < hits.length; i += 2) out.push([hits[i], hits[i + 1]]);
    return out;
  };
  const N = 400;
  const dy = (y1 - y0) / N;
  let area = 0;
  for (let k = 0; k < N; k++) {
    const y = y0 + (k + 0.5) * dy;
    for (const [a0, a1] of spans(A, y)) for (const [b0, b1] of spans(B, y)) area += Math.max(0, Math.min(a1, b1) - Math.max(a0, b0)) * dy;
  }
  return area;
}

/** subject ∩ clip for a CONVEX clip ring (Sutherland–Hodgman), or null when clip is not convex. */
function clipConvex(subject, clip) {
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const signs = clip.map((p, i) => Math.sign(cross(p, clip[(i + 1) % clip.length], clip[(i + 2) % clip.length]))).filter(Boolean);
  if (signs.some((x) => x !== signs[0])) return null;
  const orient = signs[0];
  let out = subject;
  for (let i = 0; i < clip.length && out.length; i++) {
    const c0 = clip[i], c1 = clip[(i + 1) % clip.length];
    const inside = (p) => orient * cross(c0, c1, p) >= -1e-9;
    const meet = (p, q) => { const a1 = cross(c0, c1, p), a2 = cross(c0, c1, q); const t = a1 / (a1 - a2); return [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]; };
    const input = out;
    out = [];
    for (let j = 0; j < input.length; j++) {
      const p = input[j], q = input[(j + 1) % input.length];
      if (inside(q)) { if (!inside(p)) out.push(meet(p, q)); out.push(q); } else if (inside(p)) out.push(meet(p, q));
    }
  }
  return out.length >= 3 ? out : null;
}

/** The standard scale label whose feet per image px (1 paper inch = 144 px) is within 1% of upp, else null. */
function standardLabel(upp) {
  const arch = [["1/32", 1 / 32], ["1/16", 1 / 16], ["3/32", 3 / 32], ["1/8", 1 / 8], ["3/16", 3 / 16], ["1/4", 1 / 4], ["3/8", 3 / 8],
    ["1/2", 1 / 2], ["3/4", 3 / 4], ["1", 1], ["1-1/2", 1.5], ["3", 3]].map(([t, inch]) => [`${t}" = 1'-0"`, 1 / inch / 144]);
  const eng = [10, 20, 30, 40, 50, 60, 80, 100, 200].map((n) => [`1" = ${n}'`, n / 144]);
  let best = null;
  for (const [label, u] of [...arch, ...eng]) { const d = Math.abs(u - upp) / u; if (d <= 0.01 && (!best || d < best[1])) best = [label, d]; }
  return best ? best[0] : null;
}

const needUppMsg = (sheet) => `No scale set for ${sheet} — quantities unavailable. Call set_scale first (use_detected: true takes the printed scale).`;

/** rotate_page / reorder_pages / extract_pages / merge_documents: the open-source pdf-lib page tools (web/src/lib/pdfPageTools.ts). */
async function pageTool(name, a, ctx, sheetId) {
  const st = ctx.state;
  const fileBytes = async (f) => {
    const local = st.files.get(path.basename(String(f))) || (String(f).includes("/") || String(f).includes("\\") ? path.resolve(String(f)) : null);
    if (!local) throw new Error(`${f} is not a file this server loaded from this computer — load_plan it (or pass its path).`);
    return new Uint8Array(await readFile(local));
  };
  const out = async (bytes, p, def) => {
    const target = p || def;
    const saved = await ctx.save(target, Buffer.from(bytes), a.overwrite === true);
    return saved.path;
  };
  const dflt = (file, suffix) => path.join(path.dirname(st.files.get(file) || path.resolve(file)), `${path.basename(file, ".pdf")}_${suffix}.pdf`);
  if (name === "rotate_page") {
    const angle = Number(a.angle);
    if (![90, 180, 270].includes(angle)) return ctx.fail("angle must be 90, 180 or 270");
    const pid = ctx.pid(a);
    const key = await sheetId(pid, a.sheet);
    const [file, pageStr] = key.split("#");
    const page = Number(pageStr || 1);
    const doc = await PDFDocument.load(await fileBytes(file), { updateMetadata: false });
    if (page < 1 || page > doc.getPageCount()) return ctx.fail(`Page ${page} out of range (1..${doc.getPageCount()})`);
    const p = doc.getPage(page - 1);
    p.setRotation(degrees(((p.getRotation().angle + angle) % 360 + 360) % 360));
    doc.setProducer("OpenTakeoff");
    const saved = await out(await doc.save({ useObjectStreams: false }), a.output_path, dflt(file, "rotated"));
    return ctx.ok({ sheet: key, angle, output_file: saved,
      note: `Rotated ${key} ${angle}° clockwise into ${saved}. The project keeps its original file: upload this one (upload_documents) to work on the rotated page.` });
  }
  if (name === "reorder_pages" || name === "extract_pages") {
    const file = path.basename(String(a.file || ""));
    const list = (name === "reorder_pages" ? a.order : a.pages) || [];
    const src = await PDFDocument.load(await fileBytes(file), { updateMetadata: false });
    const total = src.getPageCount();
    if (!list.length) return ctx.fail(name === "reorder_pages" ? "order is empty" : "Must specify at least one page to extract");
    if (name === "reorder_pages") {
      if (list.length !== total) return ctx.fail(`pageOrder length (${list.length}) must match document page count (${total})`);
      if (new Set(list).size !== list.length || list.some((p) => p < 1 || p > total)) return ctx.fail(`Invalid pageOrder: ${list.join(",")}`);
    } else if (list.some((p) => p < 1 || p > total)) return ctx.fail(`Page out of range (1..${total})`);
    const pages = src.getPages();
    for (const p of list) src.addPage(pages[p - 1]);
    for (let i = 0; i < total; i++) src.removePage(0);
    src.setProducer("OpenTakeoff");
    const saved = await out(await src.save({ useObjectStreams: false }), a.output_path, dflt(file, name === "reorder_pages" ? "reordered" : "extracted"));
    return ctx.ok({ file, ...(name === "reorder_pages" ? { order: list } : { pages: list }), page_count: list.length, output_file: saved,
      note: `Wrote ${saved}. The project keeps its original file: upload this one (upload_documents) to work on it.` });
  }
  // merge_documents
  const files = a.files || [];
  if (!files.length) return ctx.fail("Must provide at least one PDF to merge");
  if (!a.output_path) return ctx.fail("output_path is required");
  const merged = await PDFDocument.load(await fileBytes(files[0]), { updateMetadata: false });
  for (const f of files.slice(1)) {
    const src = await PDFDocument.load(await fileBytes(f), { updateMetadata: false });
    for (const p of await merged.copyPages(src, src.getPageIndices())) merged.addPage(p);
  }
  merged.setProducer("OpenTakeoff");
  const saved = await out(await merged.save({ useObjectStreams: false }), a.output_path, a.output_path);
  return ctx.ok({ files: files.map((f) => path.basename(String(f))), page_count: merged.getPageCount(), output_file: saved,
    note: `Merged into ${saved}. load_plan it (or upload_documents) to work on the merged set.` });
}
