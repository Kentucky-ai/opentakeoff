// The founder's retest findings (2026-11-28), each as the MCP behaviour a person's agent sees, against a real local app on a
// FREE account (no Plan Indexer): count_marks, derive_base, scale confirmation, exports of a hand-drawn takeoff.
// OPENTAKEOFF_OS_CHECKOUT=<Kentucky-ai/opentakeoff checkout with `npm ci` in mcp/ and web/> runs the open-source server
// beside it on the same calls and compares (the founder's method); without it only the recorded open-source answers are used.
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { ROOT, pythonBin, mcpClient } from "./harness.mjs";
import { startFreeApp } from "./os_parity/free_app.mjs";

const ready = spawnSync(pythonBin(), ["-c", "import fastapi, uvicorn, pypdfium2"], { cwd: join(ROOT, "backend") }).status === 0;
const skip = ready ? false : `backend Python packages not importable with ${pythonBin()} (set OTP_PYTHON)`;
const MEP = join(ROOT, "backend/tests/fixtures/os/mep-set.pdf");
const SAMPLE = join(ROOT, "backend/tests/fixtures/os/sample-plan.pdf");
const OS = process.env.OPENTAKEOFF_OS_CHECKOUT;

/** The open-source server's answers to the same calls on the same plan (only with OPENTAKEOFF_OS_CHECKOUT). */
function openSource(plan, calls) {
  const r = spawnSync(process.execPath, ["--import", "tsx", join(ROOT, "mcp/test/os_parity/os_calls.mjs"), OS, plan, JSON.stringify(calls)],
    { cwd: join(OS, "mcp"), encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  const out = (r.stdout || "").split("@@RESULT@@")[1];
  if (!out) throw new Error(`the open-source server did not answer: ${(r.stderr || "").slice(-1500)}`);
  return JSON.parse(out);
}

let app, m;
const open = async () => { await m?.close(); await app?.stop(); app = await startFreeApp(); m = await mcpClient({ home: app.home, staged: false }); };
after(async () => { await m?.close(); await app?.stop(); });

test("count_marks reads the marks off the schedule and counts what the drawing shows, as the open-source census does", { skip, timeout: 600_000 }, async () => {
  await open();
  const loaded = await m.call("load_plan", { path: MEP });
  assert.equal(loaded.isError, undefined, loaded.text);
  const pid = loaded.data.project_id;
  // no marks passed: they come off the schedule tables (this returned total 0 and "no equipment schedule read" before)
  const census = await m.call("count_marks", {});
  assert.equal(census.isError, undefined, census.text);
  const by = Object.fromEntries(census.data.marks.map((x) => [x.mark, x]));
  assert.deepEqual(Object.keys(by).sort(), ["CPT-1", "EBB-1", "EBB-2", "EBB-3", "EF-1", "RB-1", "SR-1"]);
  // the plan draws each device once: EBB-1..3 and EF-1 by label (a leader to the drawn device), SR-1 by the value under it
  for (const t of ["EBB-1", "EBB-2", "EBB-3", "EF-1"]) { assert.equal(by[t].count, 1, t); assert.equal(by[t].occurrences[0].by, "label", t); }
  assert.equal(by["SR-1"].count, 1);
  assert.equal(by["SR-1"].occurrences[0].by, "value");
  assert.equal(by["SR-1"].occurrences[0].value, "150");
  // the general note that only MENTIONS EBB-1 is withheld, not counted; the schedule sheet is skipped as a reference sheet, so its row labels are never instances
  assert.equal(by["EBB-1"].withheld.length, 1);
  assert.match(by["EBB-1"].withheld[0].reason, /bare tag text/);
  assert.equal(census.data.total, 5);
  assert.deepEqual(census.data.skipped.map((x) => [x.sheet, x.role]), [["mep-set.pdf#2", "schedule"]]);
  // marks passed by hand count the same (before: EBB-1 3, EBB-2 2, EF-1 2, SR-1 2, CPT-1 1 = 10: schedule rows and the note counted)
  const stated = await m.call("count_marks", { marks: ["EBB-1", "EBB-2", "EF-1", "SR-1", "CPT-1"] });
  assert.deepEqual(stated.data.marks.map((x) => [x.mark, x.count]), [["EBB-1", 1], ["EBB-2", 1], ["EF-1", 1], ["SR-1", 1], ["CPT-1", 0]]);
  assert.equal(stated.data.total, 4);
  // commit proposes one pencil count marker per counted instance under the mark's own condition
  const done = await m.call("count_marks", { commit: true });
  assert.equal(done.isError, undefined, done.text);
  assert.deepEqual(done.data.marks.filter((x) => x.committed).map((x) => [x.mark, x.committed.committed, x.committed.ea_total]).sort(),
    [["EBB-1", 1, 1], ["EBB-2", 1, 1], ["EBB-3", 1, 1], ["EF-1", 1, 1], ["SR-1", 1, 1]]);
  const shapes = (await m.call("list_shapes", { project_id: pid })).data.shapes;
  assert.equal(shapes.filter((x) => x.measure_role === "count").length, 5);
  if (OS) {
    const [sideBySide] = openSource(MEP, [{ tool: "count_marks", args: {} }]);
    assert.equal(census.data.total, sideBySide.data.total);
    assert.deepEqual(census.data.marks.map((x) => [x.mark, x.count, x.counted_by_label ?? 0, x.withheld.length]),
      sideBySide.data.marks.map((x) => [x.mark, x.count, x.counted_by_label ?? 0, x.withheld.length]));
  }
});

const ROOM = [[240, 784], [1220, 784], [1220, 1364], [240, 1364]];   // OFFICE 101 of the open-source demo plan, image px

test("derive_base makes the base condition when it is missing, as the open-source server does; door reading stays paid", { skip, timeout: 600_000 }, async () => {
  await open();
  const loaded = await m.call("load_plan", { path: SAMPLE });
  const pid = loaded.data.project_id;
  assert.equal((await m.call("set_scale", { sheet: "sample-plan.pdf", use_detected: true })).isError, undefined);
  const floor = await m.call("measure_polygon", { sheet: "sample-plan.pdf", verts: ROOM, condition: "CPT-1" });
  assert.equal(floor.isError, undefined, floor.text);
  const tags = async () => (await m.call("takeoff_summary", {})).data.conditions.map((c) => c.finish_tag).sort();
  assert.deepEqual(await tags(), ["CPT-1"]);

  // the app's own arguments (propose, boundary_only) used to refuse "no condition 'RB-2'"; open-source arguments worked
  const base = await m.call("derive_base", { source_condition: "CPT-1", condition: "RB-2", propose: true, include_pencil: true, boundary_only: true });
  assert.equal(base.isError, undefined, base.text);
  assert.equal(base.data.proposed, 1);
  assert.equal(base.data.condition_created.tag, "RB-2");
  assert.equal(base.data.condition_created.measure_kind, "linear");
  assert.deepEqual(await tags(), ["CPT-1", "RB-2"]);
  const lf = base.data.total_lf;
  assert.ok(Math.abs(lf - floor.data.perimeter_lf) < 0.05, `base ${lf} LF is the room's perimeter ${floor.data.perimeter_lf}`);
  const shapes = (await m.call("list_shapes", { project_id: pid })).data.shapes;
  assert.equal(shapes.filter((x) => x.measure_role === "linear").length, 1);

  // the open-source arguments mint it the same way
  const osStyle = await m.call("derive_base", { source_condition: "CPT-1", condition: "RB-1" });
  assert.equal(osStyle.isError, undefined, osStyle.text);
  assert.deepEqual(await tags(), ["CPT-1", "RB-1", "RB-2"]);

  // automatic door reading is the Plan Indexer: still refused, saying what works, and no stray condition is left behind
  const fills = await m.call("derive_base", { source_condition: "CPT-1", condition: "RB-9", propose: true, include_pencil: true });
  assert.equal(fills.isError, true);
  assert.match(fills.text, /Plan Indexer/);
  assert.match(fills.text, /boundary_only/);
  assert.deepEqual(await tags(), ["CPT-1", "RB-1", "RB-2"]);
  // a missing SOURCE is still a refusal
  const nosrc = await m.call("derive_base", { source_condition: "NOPE-1", condition: "RB-8", propose: true, boundary_only: true });
  assert.equal(nosrc.isError, true);
  assert.deepEqual(await tags(), ["CPT-1", "RB-1", "RB-2"]);

  if (OS) {
    const os = openSource(SAMPLE, [{ tool: "set_scale", args: { sheet: "sample-plan.pdf", use_detected: true } },
      { tool: "measure_polygon", args: { sheet: "sample-plan.pdf", verts: ROOM, condition: "CPT-1" } },
      { tool: "derive_base", args: { source_condition: "CPT-1", condition: "RB-2" } }, { tool: "takeoff_summary", args: {} }]);
    assert.equal(os[2].isError, false, os[2].text);
    assert.deepEqual(os[3].data.conditions.map((c) => c.finish_tag).sort(), ["CPT-1", "RB-2"]);       // the same tags
    assert.ok(Math.abs(os[2].data.total_lf - lf) < 0.05, `the same base LF as the open-source server: ${os[2].data.total_lf} / ${lf}`);
  }
});

test("an agent confirms a scale (set_scale confirm:true), it is recorded as the agent's, and a person's confirmation is never replaced", { skip, timeout: 600_000 }, async () => {
  await open();
  const loaded = await m.call("load_plan", { path: SAMPLE });
  const pid = loaded.data.project_id;
  const sheetScale = async () => (await app.person("GET", `/api/projects/${pid}/canvas/annotations`)).sheets.find((s) => s.sheet_id === "sample-plan.pdf");

  // unconfirmed by default: the person's click is still needed
  const first = await m.call("set_scale", { sheet: "sample-plan.pdf", use_detected: true });
  assert.equal(first.isError, undefined, first.text);
  assert.equal(first.data.confirmed, false);
  assert.equal((await sheetScale()).scale_origin.confirmed, false);

  // confirm:true: the agent confirms, the record says so (open-source arguments, and the app's own)
  const confirmed = await m.call("set_scale", { sheet: "sample-plan.pdf", use_detected: true, confirm: true });
  assert.equal(confirmed.isError, undefined, confirmed.text);
  assert.equal(confirmed.data.confirmed, true);
  assert.equal(confirmed.data.confirmed_by, "agent");
  const entry = await sheetScale();
  assert.deepEqual([entry.scale_origin.confirmed, entry.scale_origin.actor, entry.scale_origin.via], [true, "agent", "mcp/agent"]);
  assert.ok(entry.scale_origin.ts);
  const native = await m.call("set_scale", { project_id: pid, sheet_id: "sample-plan.pdf", label: "1/4\" = 1'-0\"", confirm: true });
  assert.equal(native.isError, undefined, native.text);
  assert.equal(native.data.confirmed, true);
  // its tool documentation names confirm
  const doc = (await m.client.listTools()).tools.find((t) => t.name === "set_scale");
  assert.ok(doc.inputSchema.properties.confirm, "set_scale lists confirm");
  assert.match(doc.description, /confirm:true/);

  // a scale a person confirmed is never replaced by an agent
  await app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: "sample-plan.pdf", label: "1/8\" = 1'-0\"" });
  assert.equal((await sheetScale()).scale_origin.via, "chat");
  const kept = await m.call("set_scale", { sheet: "sample-plan.pdf", label: "1/4\" = 1'-0\"", confirm: true });
  assert.equal(kept.isError, undefined, kept.text);
  assert.equal(kept.data.kept, true);
  const after = await sheetScale();
  assert.equal(after.scale_origin.via, "chat");
  assert.ok(Math.abs(after.units_per_px - 1 / 18) < 1e-9, "still the person's 1/8\" scale");
});

test("a takeoff nobody indexed exports and builds an estimate: seeded from the canvas, right quantities, no Plan Indexer", { skip, timeout: 900_000 }, async () => {
  const { existsSync, readFileSync, rmSync, mkdtempSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  await open();
  const loaded = await m.call("load_plan", { path: SAMPLE });
  const pid = loaded.data.project_id;
  assert.equal((await m.call("set_scale", { sheet: "sample-plan.pdf", use_detected: true, confirm: true })).isError, undefined);
  const B = { a: [[240, 784], [1220, 784], [1220, 1364], [240, 1364]], b: [[1220, 784], [2200, 784], [2200, 1364], [1220, 1364]] };
  const calls = [["measure_polygon", { sheet: "sample-plan.pdf", verts: B.a, condition: "CPT-1" }], ["measure_polygon", { sheet: "sample-plan.pdf", verts: B.b, condition: "CPT-1" }],
    ["measure_line", { sheet: "sample-plan.pdf", pts: [[240, 784], [1220, 784]], condition: "RB-1" }],
    ["place_count", { sheet: "sample-plan.pdf", points: [[700, 1000], [1700, 1000]], condition: "FD-1" }]];
  for (const [tool, args] of calls) assert.equal((await m.call(tool, args)).isError, undefined, tool);
  const listed = (await m.call("list_shapes", { project_id: pid })).data.shapes;
  assert.equal(listed.length, 5);
  await app.person("POST", `/api/projects/${pid}/canvas/shape-review`, { op: "keep", shape_ids: listed.map((x) => x.id) });   // the person accepts them
  // a takeoff drawn on the canvas and never indexed or parsed has no estimate model: take away what the drawing calls made
  const modelFile = join(app.workspace, "projects", pid, "model.json");
  rmSync(modelFile, { force: true });
  assert.equal(existsSync(modelFile), false);
  await assert.rejects(app.person("GET", `/api/projects/${pid}/model`), /404/);

  const out = mkdtempSync(join(tmpdir(), "otp-export-"));
  const ok = async (tool, args) => { const r = await m.call(tool, { project_id: pid, ...args }); assert.equal(r.isError, undefined, `${tool}: ${r.text}`); return r; };
  // before: each of these answered "404 — no model — run parse first"
  await ok("export_takeoff", { format: "json", save_to: join(out, "takeoff.json") });
  const data = JSON.parse(readFileSync(join(out, "takeoff.json"), "utf8"));
  const by = Object.fromEntries(data.measures.map((x) => [x.finish_tag, x]));
  assert.ok(Math.abs(by["CPT-1"].area_sf - 877.16) < 0.05, `CPT-1 ${by["CPT-1"].area_sf} SF`);       // two 438.58 SF rooms
  assert.ok(Math.abs(by["RB-1"].perimeter_lf - 27.22) < 0.05, `RB-1 ${by["RB-1"].perimeter_lf} LF`);
  assert.equal(by["FD-1"].count, 2);
  for (const [tool, file] of [["export_bidsheet", "bid.xlsx"], ["export_condition_report", "cond.xlsx"], ["export_proposal", "prop.pdf"]]) {
    const r = await ok(tool, { save_to: join(out, file) });
    assert.ok(r.data.bytes > 1000, `${tool}: ${r.text}`);
  }
  for (const f of ["xlsx", "csv"]) { await ok("export_takeoff", { format: f, save_to: join(out, `takeoff.${f}`) }); assert.ok(existsSync(join(out, `takeoff.${f}`))); }
  assert.equal(readFileSync(join(out, "bid.xlsx")).subarray(0, 2).toString(), "PK");
  assert.match(readFileSync(join(out, "takeoff.csv"), "utf8"), /877\.16/);
  const built = await ok("build_estimate", {});
  assert.equal(built.data.line_count, 3);
  assert.deepEqual(Object.keys(built.data.by_finish_counts).sort(), ["CPT-1", "FD-1", "RB-1"]);
  const priced = await ok("estimate_summary", {});
  assert.ok(priced.data.totals, priced.text);
  const model = await app.person("GET", `/api/projects/${pid}/model`);
  assert.equal(model.units_system, "imperial");
  assert.ok("currency" in model);
  assert.equal(model.scope_items.length, 3);

  if (OS) {   // the open-source server's own numbers for the same drawing
    const os = openSource(SAMPLE, [{ tool: "set_scale", args: { sheet: "sample-plan.pdf", use_detected: true } },
      ...calls.map(([tool, args]) => ({ tool, args })), { tool: "takeoff_summary", args: {} }]);
    const conds = Object.fromEntries(os.at(-1).data.conditions.map((c) => [c.finish_tag, c]));
    assert.ok(Math.abs(conds["CPT-1"].floor_sf - by["CPT-1"].area_sf) < 0.05);
    assert.ok(Math.abs(conds["RB-1"].lf - by["RB-1"].perimeter_lf) < 0.05);
    assert.equal(conds["FD-1"].ea, by["FD-1"].count);
  }
});
