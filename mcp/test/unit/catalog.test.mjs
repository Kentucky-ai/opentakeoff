import { test } from "node:test";
import assert from "node:assert/strict";
import { snapshot, toMcpTool, splitArgs, loadCatalog } from "../../app/catalog.js";
import { STAGES } from "../../app/staging.js";
import { tempHome, fakeApp } from "./helpers.mjs";

test("the snapshot names every agent tool once, each with a stage and an object schema", () => {
  const { tools, total } = snapshot();
  assert.equal(tools.length, total);
  assert.equal(tools.length, 210);
  assert.equal(new Set(tools.map((t) => t.name)).size, tools.length);
  for (const t of tools) {
    assert.ok(STAGES.includes(t.stage), t.name);
    assert.equal(t.input_schema.type, "object", t.name);
  }
});

test("a scoped tool requires project_id first; an unscoped one has none", () => {
  const byName = new Map(snapshot().tools.map((t) => [t.name, t]));
  const review = toMcpTool(byName.get("review_hvac_schedule"));
  assert.equal(review.annotations.readOnlyHint, true);
  assert.deepEqual(review.inputSchema.required, ["project_id", "sheet_id"]);
  const read = toMcpTool(byName.get("read_sheet_text"));
  assert.equal(read.inputSchema.properties.project_id.type, "string");
  assert.equal(read.inputSchema.required[0], "project_id");
  assert.equal(read.annotations.readOnlyHint, true);
  const list = toMcpTool(byName.get("list_projects"));
  assert.equal(list.inputSchema.properties.project_id, undefined);
  assert.ok(!(list.inputSchema.required || []).includes("project_id"));
});

test("a binary export takes save_to and overwrite; pencil and confirm-first say so", () => {
  const byName = new Map(snapshot().tools.map((t) => [t.name, t]));
  const exp = toMcpTool(byName.get("export_bidsheet"));
  assert.ok(exp.inputSchema.properties.save_to && exp.inputSchema.properties.overwrite);
  assert.match(toMcpTool(byName.get("propose_takeoff")).description, /pencil/i);
  assert.match(toMcpTool(byName.get("apply_estimate_template")).description, /ask the person first/);
  assert.equal(toMcpTool(byName.get("delete_rfi")).annotations.destructiveHint, true);
});

test("MCP-side arguments never reach the app", () => {
  assert.deepEqual(splitArgs({ project_id: "p", save_to: "/x", overwrite: true, format: "csv" }),
    { sent: { format: "csv" }, local: { project_id: "p", save_to: "/x", overwrite: true } });
});

test("the catalog comes from the app, is cached, and the cache serves when the app is closed", async () => {
  const env = { OPENTAKEOFF_HOME: tempHome() };
  const tools = snapshot().tools.slice(0, 3);
  const live = await loadCatalog(fakeApp({ tools }), env);
  assert.equal(live.source, "app");
  assert.equal(live.tools.length, 3);
  const closed = await loadCatalog(fakeApp({ down: true }), env);
  assert.equal(closed.source, "cache");
  assert.equal(closed.tools.length, 3);
  const fresh = await loadCatalog(fakeApp({ down: true }), { OPENTAKEOFF_HOME: tempHome() });
  assert.equal(fresh.source, "snapshot");
  assert.equal(fresh.tools.length, 210);
});

test("rename_project renames the project (setup stage, project_id + name); the sheet lists take order", () => {
  // founder test 2026-11-25: no rename tool over MCP, and sheets listed in PDF page order (A203 before A200)
  const byName = new Map(snapshot().tools.map((t) => [t.name, t]));
  const rename = toMcpTool(byName.get("rename_project"));
  assert.equal(byName.get("rename_project").stage, "setup");
  assert.deepEqual(rename.inputSchema.required, ["project_id", "name"]);
  assert.equal(rename.inputSchema.properties.name.minLength, 1);
  assert.equal(rename.annotations.readOnlyHint, false);
  assert.doesNotMatch(rename.description, /ask the person first/);   // a direct metadata write, like set_project_info
  for (const name of ["get_plan_index", "name_sheets"]) {
    const order = byName.get(name).input_schema.properties.order;
    assert.deepEqual(order.enum, ["sheet_number", "page"], name);
    assert.match(byName.get(name).description, /page_index/, name);
  }
});
