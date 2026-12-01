// Every tool of the open-source OpenTakeoff MCP server (Kentucky-ai/opentakeoff mcp/, pinned in app/os_tools.json) is
// served here with the open-source arguments (app/oscompat.js). This suite fails when one goes missing from tools/list,
// when its listed schema stops accepting the open-source inputs, or when a translation breaks. The live run against
// the app on a free account is test/os_parity.e2e.test.mjs.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PDFDocument } from "pdf-lib";
import { connect, fakeApp, tempHome } from "./helpers.mjs";
import { OS_TOOLS, OS_NAMES, GATED_TOOLS, GATE_MESSAGE } from "../../app/oscompat.js";

// a 612 × 396 pt sheet = 1224 × 792 px at render scale 2; 0.1 ft per px
const shapes = [{ id: "s-pend", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], origin: { reviewed: false } },
  { id: "s-ink", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], origin: { reviewed: true } }];
let proposed = 0;
const answers = {
  get_sheet_vectors: { is_error: false, json: { page_pt: [612, 396], units_per_px: 0.1, runs: "h,0.5,0.1,0.9,10,1" } },
  get_annotations: (a) => ({ is_error: false, json: a.compact_shapes
    ? { shapes: shapes.filter((s) => !a.shape_ids || a.shape_ids.includes(s.id)) }
    : { rev: 3, sheets: [{ sheet_id: "plan.pdf", units_per_px: 0.1 }], source_pages: [{ sheet_id: "plan.pdf", file: "plan.pdf", page: 1 }],
      conditions: [{ id: "c1", finish_tag: "LVT-1" }] } }),
  add_condition: { is_error: false, json: { condition_id: "c-new" } },
  create_project: { is_error: false, json: { project: { id: "p-new" } } },
  name_sheets: { is_error: false, json: { sheets: [{ sheet_id: "plan.pdf", number: "A-101" }] } },
  read_printed_scale: { is_error: false, json: { suggestion: { label: "1/4\" = 1'-0\"" } } },
  propose_takeoff: () => ({ is_error: false, json: { shape_ids: [`s-new-${++proposed}`] } }),
  withdraw_proposal: { is_error: false, json: { withdrawn: 1 } },
};
const setup = async (extra = {}) => {
  const app = fakeApp({ answers });
  app.request = async (method, path) => { app.calls.push({ method, path }); return { json: async () => ({ added: 1, source_files: ["plan.pdf"] }) }; };
  const m = await connect({ client: app, staged: false, ...extra });
  return { app, m, sent: (name) => app.calls.filter((c) => c.name === name) };
};

test("every tool of the open-source server is listed, the trade suites' included; One-Click's flood is gated as there", async () => {
  assert.equal(OS_TOOLS.length, 79, "app/os_tools.json pins Kentucky-ai/opentakeoff's 79 tools (70 default + 2 One-Click + 7 suite)");
  for (const staged of [false, true]) {
    const { m } = await setup({ staged });
    if (staged) for (const stage of ["measure", "revise", "handoff"]) await m.call("open_tool_stage", { stage });
    const names = new Set((await m.client.listTools()).tools.map((t) => t.name));
    for (const g of GATED_TOOLS) assert.ok(!names.has(g), `${g} must not be listed (the open-source server gates it)`);
    const missing = OS_NAMES.filter((n) => !GATED_TOOLS.includes(n) && !names.has(n));
    assert.deepEqual(missing, [], `open-source tools missing from tools/list (staged ${staged}): ${missing.join(", ")}`);
  }
  const off = await connect({ client: fakeApp(), staged: false, env: { OPENTAKEOFF_LEGACY_TOOLS: "0" } });
  const offNames = new Set((await off.client.listTools()).tools.map((t) => t.name));
  assert.ok(!offNames.has("load_plan") && !offNames.has("measure_polygon"));
});

test("one_click and detect_rooms are refused with the tools that work, and OPENTAKEOFF_ONE_CLICK=1 lifts the gate", async () => {
  const { app, m, sent } = await setup();
  for (const g of GATED_TOOLS) {
    const r = await m.call(g, { sheet: "plan.pdf", x: 100, y: 100 });
    assert.equal(r.isError, true);
    assert.equal(r.text, GATE_MESSAGE);
    assert.match(r.text, /trace_room/); assert.match(r.text, /floor_takeoff/); assert.match(r.text, /measure_polygon/);
  }
  assert.equal(sent("one_click").length, 0, "nothing reached the app");
  const lab = await connect({ client: fakeApp(), staged: false, env: { OPENTAKEOFF_ONE_CLICK: "1" } });
  const names = new Set((await lab.client.listTools()).tools.map((t) => t.name));
  assert.ok(names.has("one_click") && names.has("detect_rooms"));
});

test("each listed schema accepts the open-source inputs: every argument it has, nothing more required", async () => {
  const { m } = await setup();
  const listed = new Map((await m.client.listTools()).tools.map((t) => [t.name, t.inputSchema]));
  for (const os of OS_TOOLS.filter((t) => !GATED_TOOLS.includes(t.name))) {
    const s = listed.get(os.name);
    for (const k of Object.keys(os.inputSchema.properties || {})) assert.ok(k in (s.properties || {}), `${os.name} does not take ${k}`);
    const extra = (s.required || []).filter((k) => !(os.inputSchema.required || []).includes(k));
    assert.deepEqual(extra, [], `${os.name} requires ${extra.join(", ")}, which the open-source server does not`);
  }
});

test("load_plan on a big set: one sheet read, no per-sheet calls when the rows carry size and scale, six at a time when they do not", async () => {
  const pdf = join(tempHome(), "set.pdf"); writeFileSync(pdf, "%PDF-1.4 fictional");
  const N = 14, pages = Array.from({ length: N }, (_, i) => ({ sheet_id: i ? `set.pdf#${i + 1}` : "set.pdf", file: "set.pdf", page: i + 1 }));
  const run = async (rowOf) => {
    let live = 0, peak = 0;
    const slow = (json) => async () => { live++; peak = Math.max(peak, live); await new Promise((r) => setTimeout(r, 15)); live--; return { is_error: false, json }; };
    const app = fakeApp({ answers: {
      ...answers,
      get_annotations: { is_error: false, json: { rev: 1, sheets: [], source_pages: pages, conditions: [] } },
      name_sheets: { is_error: false, json: { sheets: pages.map((p, i) => ({ sheet: p.sheet_id, number: `A-${100 + i}`, ...rowOf(i) })) } },
      get_sheet_vectors: slow({ page_pt: [612, 396], units_per_px: null }),
      read_printed_scale: slow({ suggestion: { label: "1/8\" = 1'-0\"" } }),
    } });
    app.request = async (method, path) => { app.calls.push({ method, path }); return { json: async () => ({ added: 1 }) }; };
    const m = await connect({ client: app, staged: false });
    const r = await m.call("load_plan", { path: pdf });
    assert.equal(r.isError, undefined, r.text);
    assert.equal(r.data.sheets.length, N);
    return { r, peak, count: (n) => app.calls.filter((c) => c.name === n).length };
  };
  // the free reader's name_sheets rows carry the page size and printed scale: nothing is asked per sheet
  const quick = await run((i) => ({ width_pt: 3024, height_pt: 2160, detected_scale: i % 2 ? null : "1/4\" = 1'-0\"" }));
  assert.equal(quick.count("get_sheet_vectors"), 0);
  assert.equal(quick.count("read_printed_scale"), 0);
  assert.equal(quick.count("name_sheets"), 1);
  assert.deepEqual([quick.r.data.sheets[0].width_pt, quick.r.data.sheets[0].width_px, quick.r.data.sheets[0].detected_scale], [3024, 6048, "1/4\" = 1'-0\""]);
  assert.equal(quick.r.data.sheets[1].detected_scale, undefined);
  // rows without them (a paid reader's): per-sheet calls, never more than six at once
  const slowPath = await run(() => ({}));
  assert.equal(slowPath.count("get_sheet_vectors"), N);
  assert.equal(slowPath.count("read_printed_scale"), N);
  assert.ok(slowPath.peak > 1 && slowPath.peak <= 6, `peak concurrency ${slowPath.peak}`);
  assert.equal(slowPath.r.data.sheets[3].width_px, 1224);
  assert.equal(slowPath.r.data.sheets[3].detected_scale, "1/8\" = 1'-0\"");
});

test("load_plan makes a project and uploads the PDF; later calls use it without project_id", async () => {
  const { app, m, sent } = await setup();
  const pdf = join(m.home, "plan.pdf");
  writeFileSync(pdf, "%PDF-1.4 fictional");
  const r = await m.call("load_plan", { path: pdf });
  assert.equal(r.isError, undefined, r.text);
  assert.equal(r.data.project_id, "p-new");
  assert.equal(r.data.sheets[0].sheet, "plan.pdf");
  assert.equal(r.data.sheets[0].sheet_number, "A-101");
  assert.equal(r.data.sheets[0].width_px, 1224);
  assert.equal(sent("create_project")[0].args.name, "plan");
  assert.ok(app.calls.some((c) => c.path === "/api/projects/p-new/upload"));
  await m.call("takeoff_summary");
  assert.equal(sent("get_annotations").at(-1).projectId, "p-new");
});

test("load_plan checks the file first, reopens the project that holds it, and says when it made a new one (QA)", async () => {
  const { app, m, sent } = await setup();
  // a missing path and a file that is not a PDF: refused, and no project is made
  for (const bad of [join(m.home, "missing.pdf"), (() => { const p = join(m.home, "notes.pdf"); writeFileSync(p, "just text, not a plan"); return p; })()]) {
    const r = await m.call("load_plan", { path: bad });
    assert.equal(r.isError, true, bad);
    assert.match(r.text, /Nothing was created|not a PDF/);
  }
  assert.equal(sent("create_project").length, 0, "no orphan project");
  const pdf = join(m.home, "plan.pdf");
  writeFileSync(pdf, "%PDF-1.4 fictional");
  // no project holds it: one is made, and the answer says so
  answers.list_projects = { is_error: false, json: { projects: [] } };
  const first = await m.call("load_plan", { path: pdf });
  assert.equal(first.data.project, "created");
  assert.match(first.data.note, /NEW project p-new/);
  // the second load of the same file reopens it: no new project, no second upload
  answers.list_projects = { is_error: false, json: { projects: [{ id: "p-new", name: "plan" }, { id: "p-other", name: "other" }] } };
  const uploads = app.calls.filter((c) => c.path === "/api/projects/p-new/upload").length;
  const again = await m.call("load_plan", { path: pdf });
  assert.equal(again.isError, undefined, again.text);
  assert.equal(again.data.project_id, "p-new");
  assert.equal(again.data.project, "reopened");
  assert.equal(sent("create_project").length, 1);
  assert.equal(app.calls.filter((c) => c.path === "/api/projects/p-new/upload").length, uploads);
  // new_project: true makes another, on purpose
  const fresh = await m.call("load_plan", { path: pdf, new_project: true });
  assert.equal(fresh.data.project, "created");
  assert.equal(sent("create_project").length, 2);
  const def = (await m.client.listTools()).tools.find((t) => t.name === "load_plan");
  assert.doesNotMatch(def.description, /replace the whole session/);
  assert.ok("new_project" in def.inputSchema.properties);
  delete answers.list_projects;
});

test("count_marks checks marks and, on the free reader, says how to go on instead of sending to sheet_graph (QA)", async () => {
  const { m, sent } = await setup();
  for (const marks of ["S1", [1, 2], [""], [{ tag: "S1" }]]) {
    const r = await m.call("count_marks", { project_id: "p1", marks });
    assert.equal(r.isError, true, JSON.stringify(marks));
    assert.match(r.text, /marks is a list of mark tags/);
  }
  assert.equal(sent("get_sheet_graph").length, 0, "nothing read for bad input");
  // the free graph read no plan-role sheet: the answer names the free path and offers the Plan Indexer
  answers.get_sheet_graph = { is_error: false, json: { state: "ready", items: [] } };
  const r = await m.call("count_marks", { project_id: "p1", marks: ["S1"] });
  assert.equal(r.isError, true);
  assert.doesNotMatch(r.text, /sheet_graph/);
  assert.match(r.text, /count_marks \{ sheet: "A-101"/);
  assert.match(r.text, /Plan Indexer/);
  // a named sheet is counted as a plan on the free path
  answers.find_text = { is_error: false, json: { hits: [] } };
  const named = await m.call("count_marks", { project_id: "p1", marks: ["S1"], sheet: "plan.pdf" });
  assert.equal(named.isError, undefined, named.text);
  delete answers.get_sheet_graph; delete answers.find_text;
});

test("an open-source call with no project says how to pick one", async () => {
  const { m } = await setup();
  const r = await m.call("list_shapes");
  assert.equal(r.isError, true);
  assert.match(r.text, /project_id|load_plan/);
});

test("measure_polygon: px → verts_norm under the tag's condition, OS quantities back; without condition it only measures", async () => {
  const { m, sent } = await setup();
  const r = await m.call("measure_polygon", { project_id: "p1", sheet: "plan.pdf", verts: [[0, 0], [100, 0], [100, 100], [0, 100]], condition: "LVT-1" });
  assert.equal(r.isError, undefined, r.text);
  assert.equal(r.data.area_sf, 100);
  assert.equal(r.data.perimeter_lf, 40);
  assert.ok(r.data.shape_id);
  const shape = sent("propose_takeoff").at(-1).args.shapes[0];
  assert.deepEqual(shape.verts_norm[2], [100 / 1224, 100 / 792]);
  assert.equal(shape.condition_id, "c1");
  const only = await m.call("measure_polygon", { project_id: "p1", sheet: "plan.pdf", verts: [[0, 0], [10, 0], [10, 10]] });
  assert.equal(only.data.area_sf, 0.5);
});

test("an off-sheet point or a normalized ring is refused, never committed", async () => {
  const { m, sent } = await setup();
  const off = await m.call("measure_line", { project_id: "p1", sheet: "plan.pdf", pts: [[0, 0], [5000, 0]], condition: "LVT-1" });
  assert.equal(off.isError, true);
  const norm = await m.call("measure_polygon", { project_id: "p1", sheet: "plan.pdf", verts: [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], condition: "LVT-1" });
  assert.equal(norm.isError, true);
  assert.equal(sent("propose_takeoff").length, 0);
});

test("the app's own arguments still reach the app tool unchanged", async () => {
  const { m, sent } = await setup();
  const shapesArg = [{ sheet_id: "plan.pdf", condition_id: "c1", verts_norm: [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]] }];
  await m.call("propose_takeoff", { project_id: "p1", shapes: shapesArg });
  assert.deepEqual(sent("propose_takeoff")[0].args, { shapes: shapesArg });
  await m.call("set_scale", { project_id: "p1", sheet_id: "plan.pdf", label: "1/4\" = 1'-0\"" });
  assert.deepEqual(sent("set_scale")[0].args, { sheet_id: "plan.pdf", label: "1/4\" = 1'-0\"" });
});

test("set_scale takes use_detected, upp and calibrate as the open-source server does", async () => {
  const { m, sent } = await setup();
  await m.call("set_scale", { project_id: "p1", sheet: "plan.pdf", use_detected: true });
  assert.equal(sent("set_scale").at(-1).args.label, "1/4\" = 1'-0\"");
  await m.call("set_scale", { project_id: "p1", sheet: "plan.pdf", upp: 8 / 144 });
  assert.equal(sent("set_scale").at(-1).args.label, "1/8\" = 1'-0\"");
  await m.call("set_scale", { project_id: "p1", sheet: "plan.pdf", calibrate: { p1: [0, 0], p2: [144, 0], feet: 20 } });
  assert.equal(sent("set_scale").at(-1).args.label, "1\" = 20'");
});

test("set_scale is advertised with what it really needs: the sheet required, confirm and override listed (QA)", async () => {
  const { m, sent } = await setup();
  const def = (await m.client.listTools()).tools.find((t) => t.name === "set_scale");
  assert.deepEqual(def.inputSchema.required, ["sheet"]);
  for (const k of ["sheet", "sheet_id", "label", "upp", "calibrate", "use_detected", "confirm", "override"]) assert.ok(k in def.inputSchema.properties, k);
  assert.match(def.description, /exactly ONE of label, upp, calibrate or use_detected/);
  assert.match(def.description, /confirm:true/);
  assert.doesNotMatch(def.description, /confirm_scale/);
  // either spelling of the sheet reaches the app, and confirm / override ride along
  await m.call("set_scale", { project_id: "p1", sheet: "plan.pdf", label: "1/4\" = 1'-0\"", confirm: true, override: true });
  assert.deepEqual(sent("set_scale").at(-1).args, { sheet_id: "plan.pdf", label: "1/4\" = 1'-0\"", confirm: true, override: true });
  // a tool both servers require the same field of keeps it required
  const tools = (await m.client.listTools()).tools;
  for (const t of tools.filter((x) => x._meta?.["opentakeoff/os"])) {
    const os = OS_TOOLS.find((o) => o.name === t.name);
    for (const k of t.inputSchema.required || []) assert.ok(k in t.inputSchema.properties, `${t.name}.${k} is required but not a property`);
    if (os && !(os.inputSchema.required || []).length) assert.ok(!(t.inputSchema.required || []).length, t.name);
  }
});

test("propose_takeoff opens a batch; withdraw_proposal takes back its pencil shapes; undo_last puts them back", async () => {
  const { m, sent } = await setup();
  const p = await m.call("propose_takeoff", { project_id: "p1", label: "Level 1", rationale: "per plan" });
  assert.ok(p.data.proposal_id);
  await m.call("measure_polygon", { sheet: "plan.pdf", verts: [[0, 0], [100, 0], [100, 100]], condition: "LVT-1" });
  shapes.push({ id: `s-new-${proposed}`, sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [0.1, 0], [0.1, 0.1]], origin: { reviewed: false } });
  const w = await m.call("withdraw_proposal", { proposal_id: p.data.proposal_id });
  assert.equal(w.isError, undefined, w.text);
  assert.equal(w.data.withdrawn, 1);
  assert.deepEqual(sent("withdraw_proposal").at(-1).args.shape_ids, [`s-new-${proposed}`]);
  const before = sent("propose_takeoff").length;
  const u = await m.call("undo_last");
  assert.equal(u.data.undone, 1);
  assert.equal(sent("propose_takeoff").length, before + 1);
  shapes.pop();
});

test("page tools write the PDF with the open-source pdf-lib operations", async () => {
  const { m } = await setup();
  const doc = await PDFDocument.create();
  doc.addPage([612, 396]); doc.addPage([612, 396]);
  const src = join(m.home, "set.pdf");
  writeFileSync(src, await doc.save());
  m.server.osState = undefined;
  const pdf = join(m.home, "plan.pdf");
  writeFileSync(pdf, await doc.save());
  await m.call("load_plan", { path: pdf });
  const out = join(m.home, "rot.pdf");
  const r = await m.call("rotate_page", { sheet: "plan.pdf", angle: 90, output_path: out });
  assert.equal(r.isError, undefined, r.text);
  assert.equal((await PDFDocument.load(readFileSync(out))).getPage(0).getRotation().angle, 90);
  const ex = join(m.home, "ex.pdf");
  await m.call("extract_pages", { file: "plan.pdf", pages: [2], output_path: ex });
  assert.equal((await PDFDocument.load(readFileSync(ex))).getPageCount(), 1);
  const merged = join(m.home, "merged.pdf");
  await m.call("merge_documents", { files: [pdf, src], output_path: merged });
  assert.equal((await PDFDocument.load(readFileSync(merged))).getPageCount(), 4);
});

test("takeoff://project/{id}/sheets lists pages not opened on the canvas yet", async () => {
  const app = fakeApp({ answers: { get_annotations: { is_error: false, json: {
    sheets: [{ sheet_id: "set.pdf#13", units_per_px: 0.05 }],
    source_pages: [{ sheet_id: "set.pdf#13", on_canvas: true }, { sheet_id: "set.pdf#26", on_canvas: false }] } } } });
  const m = await connect({ client: app, staged: false });
  const r = await m.client.readResource({ uri: "takeoff://project/p1/sheets" });
  const data = JSON.parse(r.contents[0].text);
  assert.deepEqual(data.sheets.map((s) => s.sheet_id), ["set.pdf#13", "set.pdf#26"]);
  assert.equal(data.sheets[1].on_canvas, false);
});
