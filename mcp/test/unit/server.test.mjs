import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { connect, fakeApp, tempHome } from "./helpers.mjs";
import { snapshot } from "../../app/catalog.js";
import { GATED_TOOLS, OS_NAMES } from "../../app/oscompat.js";
// the open-source server's tools the app has no tool of that name for, listed for parity (oscompat.js)
const OLD = OS_NAMES.filter((n) => !GATED_TOOLS.includes(n) && !snapshot().tools.some((t) => t.name === n)).length;

const stageOf = new Map(snapshot().tools.map((t) => [t.name, t.stage]));
const LOCAL = ["connection_status", "upload_documents", "kentucky_status", "kentucky_sign_in", "kentucky_sign_out",
  "list_kentucky_tools", "open_tool_stage"];

// ── staging ─────────────────────────────────────────────────────────────────
test("staged: only setup tools at start; each stage opens its tools and says so", async () => {
  const m = await connect();
  const names = (await m.client.listTools()).tools.map((t) => t.name);
  assert.ok(names.includes("list_projects") && names.includes("get_sheet_image") && names.includes("open_tool_stage"));
  assert.ok(!names.includes("propose_takeoff") && !names.includes("export_bidsheet"));
  for (const n of names) if (stageOf.has(n)) assert.equal(stageOf.get(n), "setup", n);
  const opened = await m.call("open_tool_stage", { stage: "measure" });
  assert.ok(opened.data.enabled.includes("propose_takeoff"));
  assert.deepEqual(opened.data.closed_stages, ["revise", "handoff"]);
  assert.deepEqual((await m.call("open_tool_stage", { stage: "measure" })).data.enabled, []);   // idempotent
  await m.call("open_tool_stage", { stage: "revise" });
  await m.call("open_tool_stage", { stage: "handoff" });
  const all = (await m.client.listTools()).tools.map((t) => t.name);
  assert.equal(all.length, 202 + LOCAL.length + OLD);
  assert.equal(new Set(all).size, all.length);
});

test("set_scale is listed from the start and callable with a project; discover_tools searches this server's own tools", async () => {
  // live 2026-11-27: set_scale sat in "revise" and the agent said it had no scale tool; QA: discover_tools searched the in-app
  // Assistant's 18 tools, not the MCP's own list
  const app = fakeApp({ answers: { discover_tools: () => ({ is_error: false, json: { tools: [{ name: "assistant_only_tool" }] } }) } });
  const m = await connect({ client: app });
  assert.ok((await m.client.listTools()).tools.some((t) => t.name === "set_scale"));
  const r = await m.call("set_scale", { project_id: "p1", sheet_id: "A.pdf#2", label: "1/8\" = 1'-0\"" });
  assert.equal(r.isError ?? false, false);
  const before = app.calls.length;
  const found = await m.call("discover_tools", { q: "scale" });
  assert.equal(app.calls.filter((c) => c.name === "discover_tools").length, 0, "the app's Assistant catalog is not what is searched");
  assert.equal(found.data.namespace, "mcp");
  assert.ok(found.data.available_count > 100, `every tool of this server is searched (${found.data.available_count})`);
  assert.ok(!found.data.tools.some((t) => t.name === "assistant_only_tool"));
  assert.equal(found.data.tools[0].name, "set_scale", JSON.stringify(found.data.tools.map((t) => t.name)));
  assert.equal(found.data.tools[0].mcp_stage, undefined);   // already listed
  const take = (await m.call("discover_tools", { q: "propose takeoff" })).data.tools.find((t) => t.name === "propose_takeoff");
  assert.equal(take.mcp_stage, "measure");
  assert.match(take.mcp_note, /open_tool_stage \{stage:"measure"\}/);
  const exact = await m.call("discover_tools", { q: "export_bidsheet", limit: 1 });
  assert.equal(exact.data.tools[0].name, "export_bidsheet");
  const pageTwo = await m.call("discover_tools", { offset: 20, limit: 20 });
  assert.equal(pageTwo.data.tools.length, 20);
  assert.equal(pageTwo.data.count, found.data.available_count);
  assert.equal(app.calls.length, before, "discovery is answered here");
});

test("a closed stage's tool is refused with the move that opens it, and nothing reaches the app", async () => {
  const app = fakeApp();
  const m = await connect({ client: app });
  const r = await m.call("propose_takeoff", { project_id: "p1", shapes: [] });
  assert.equal(r.isError, true);
  assert.match(r.text, /open_tool_stage \{stage:"measure"\}/);
  assert.equal(app.calls.length, 0);
});

test("flat: every tool listed at once, no open_tool_stage", async () => {
  const m = await connect({ staged: false });
  const names = (await m.client.listTools()).tools.map((t) => t.name);
  assert.equal(names.length, 202 + LOCAL.length - 1 + OLD);
  assert.ok(!names.includes("open_tool_stage"));
});

// ── the agent tools, through the app ───────────────────────────────────────
test("a scoped tool needs project_id; its other arguments go to the app unchanged", async () => {
  const app = fakeApp();
  const m = await connect({ client: app, staged: false });
  assert.match((await m.call("read_sheet_text", { sheet_id: "a.pdf#1" })).text, /pass project_id/);
  await m.call("read_sheet_text", { project_id: "p1", sheet_id: "a.pdf#1", q: "FLOOR" });
  assert.deepEqual(app.calls.at(-1), { name: "read_sheet_text", projectId: "p1", args: { sheet_id: "a.pdf#1", q: "FLOOR" } });
  await m.call("list_projects", {});
  assert.deepEqual(app.calls.at(-1), { name: "list_projects", projectId: null, args: {} });
});

test("an exact-action approval passes through as the answer, not an error", async () => {
  const pending = { is_error: false, state: "awaiting_approval", review_url: "http://127.0.0.1:1/approvals/p1/apr_1",
    approval: { approval_id: "apr_1" }, message: "propose_price_edit: nothing ran yet." };
  const m = await connect({ client: fakeApp({ answers: { propose_price_edit: pending } }), staged: false });
  const r = await m.call("propose_price_edit", { project_id: "p1", target: "finish_price", fields: {} });
  assert.equal(r.isError, undefined);
  assert.equal(r.data.state, "awaiting_approval");
  assert.equal(r.data.review_url, pending.review_url);
});

test("the app's refusal is an error the agent reads, conflicts included", async () => {
  const m = await connect({ client: fakeApp({ answers: {
    floor_takeoff: { is_error: true, error: "floor_takeoff: that is a ceiling plan", guard: "wrong_sheet" },
    propose_quantity_edit: { is_error: true, error: "stale", conflict: { status: 409, detail: { error: "stale_model_rev" } } },
  } }), staged: false });
  const a = await m.call("floor_takeoff", { project_id: "p1", sheet_id: "x" });
  assert.equal(a.isError, true);
  assert.match(a.text, /ceiling plan/);
  const b = await m.call("propose_quantity_edit", { project_id: "p1" });
  assert.match(b.text, /stale_model_rev/);
});

test("a sheet image comes back as an image block plus its frame", async () => {
  const png = Buffer.from("89504e47", "hex").toString("base64");
  const m = await connect({ client: fakeApp({ answers: {
    get_sheet_image: { is_error: false, json: { rendered: true, width_px: 800, height_px: 518 }, image: { media_type: "image/png", data: png } },
  } }) });
  const r = await m.call("get_sheet_image", { project_id: "p1", sheet_id: "a.pdf#1" });
  assert.equal(r.content[0].type, "image");
  assert.equal(r.content[0].data, png);
  assert.equal(r.data.width_px, 800);
});

test("scale warnings ride the proposal's answer", async () => {
  const m = await connect({ client: fakeApp({ answers: {
    propose_takeoff: { is_error: false, json: { proposed: 1 }, scale_warnings: [{ sheet_id: "a.pdf#1", warning: "Scale note …" }] },
  } }), staged: false });
  const r = await m.call("propose_takeoff", { project_id: "p1", shapes: [] });
  assert.equal(r.data.scale_warnings[0].sheet_id, "a.pdf#1");
});

test("an export saves into the job folder with save_to, and never over a file it didn't write", async () => {
  const app = fakeApp({ answers: { export_bidsheet: { is_error: false, json: { ok: true, filename: "bid.xlsx", download_path: "/api/projects/p1/bidsheet" } } },
    downloads: { "/api/projects/p1/bidsheet": Buffer.from("fictional workbook") } });
  const m = await connect({ client: app, staged: false });
  const dir = join(m.home, "job");
  mkdirSync(dir);
  const out = join(dir, "bid.xlsx");
  const r = await m.call("export_bidsheet", { project_id: "p1", save_to: out });
  assert.equal(r.data.saved_to, out);
  assert.equal(readFileSync(out, "utf8"), "fictional workbook");
  assert.ok(!app.calls.find((c) => c.name === "export_bidsheet").args.save_to);       // never sent to the app
  assert.equal((await m.call("export_bidsheet", { project_id: "p1", save_to: out })).isError, undefined);   // our own: fine
  const theirs = join(dir, "theirs.xlsx");
  writeFileSync(theirs, "the estimator's");
  const refused = await m.call("export_bidsheet", { project_id: "p1", save_to: theirs });
  assert.equal(refused.isError, true);
  assert.equal(readFileSync(theirs, "utf8"), "the estimator's");
  const without = await m.call("export_bidsheet", { project_id: "p1" });
  assert.match(without.data.note, /save_to/);
});

test("export_proposal saves with save_to too", async () => {
  // review 2026-12-03: export_proposal {save_to} went to the open-source handler, which read only `path`, and saved nothing
  const app = fakeApp({ answers: { export_proposal: { is_error: false, json: { ok: true, filename: "proposal.pdf", download_path: "/api/projects/p1/proposal" } } },
    downloads: { "/api/projects/p1/proposal": Buffer.from("fictional proposal") } });
  const m = await connect({ client: app, staged: false });
  const dir = join(m.home, "job");
  mkdirSync(dir);
  const out = join(dir, "proposal.pdf");
  const r = await m.call("export_proposal", { project_id: "p1", save_to: out });
  assert.equal(r.isError, undefined, r.text);
  assert.equal(readFileSync(out, "utf8"), "fictional proposal");
});

test("upload_documents checks every path before anything moves", async () => {
  const app = fakeApp();
  const m = await connect({ client: app });
  const r = await m.call("upload_documents", { project_id: "p1", paths: [join(m.home, "missing.pdf")] });
  assert.equal(r.isError, true);
  assert.match(r.text, /no such file/);
  assert.equal(app.calls.length, 0);
});

// ported from the legacy server's conformance (scripts/conformance.mjs, removed with mcp/server.js): schema-invalid
// arguments and a backend that dies mid-session are clean tool errors, and the session survives both
test("schema-invalid arguments come back as the app's refusal, and the session carries on", async () => {
  const app = fakeApp({ answers: {
    get_sheet_image: (args) => (args.px < 200
      ? { is_error: true, error: "get_sheet_image: arguments.px: does not satisfy minimum=200." }
      : { is_error: false, json: { ok: true } }),
  } });
  const m = await connect({ client: app, staged: false });
  const bad = await m.call("get_sheet_image", { project_id: "p1", sheet_id: "s1", px: 50 });
  assert.equal(bad.isError, true);
  assert.match(bad.text, /px: does not satisfy minimum=200/);
  const good = await m.call("list_projects", {});
  assert.ok(!good.isError);
});

test("an app that stops mid-session is a clean error, never a crash, and the next call works once it is back", async () => {
  const app = fakeApp();
  const m = await connect({ client: app, staged: false });
  assert.ok(!(await m.call("list_projects", {})).isError);
  const run = app.runTool;
  app.runTool = async () => { throw new Error("fetch failed (ECONNREFUSED)"); };
  const dead = await m.call("list_projects", {});
  assert.equal(dead.isError, true);
  assert.match(dead.text, /ECONNREFUSED/);
  app.runTool = run;
  assert.ok(!(await m.call("list_projects", {})).isError);
});

test("with the app closed, tools still list and a call says how to open it", async () => {
  const m = await connect({ client: fakeApp({ down: true }) });
  assert.ok((await m.client.listTools()).tools.length > 50);
  const r = await m.call("list_projects", {});
  assert.equal(r.isError, true);
  assert.match(r.text, /isn't running/);
});

// ── resources ──────────────────────────────────────────────────────────────
test("wiki resources read with the app closed; tool-index lists every tool", async () => {
  const m = await connect({ client: fakeApp({ down: true }) });
  const list = (await m.client.listResources()).resources.map((r) => r.uri);
  for (const u of ["takeoff://projects", "takeoff://sheets", "takeoff://wiki", "takeoff://wiki/guards", "takeoff://wiki/tool-index"]) assert.ok(list.includes(u), u);
  const idx = (await m.client.readResource({ uri: "takeoff://wiki/tool-index" })).contents[0].text;
  assert.equal(idx.split("\n").filter((l) => l.startsWith("| `")).length, 202);
  assert.match((await m.client.readResource({ uri: "takeoff://wiki" })).contents[0].text, /takeoff:\/\/wiki\/workflow/);
  const templates = (await m.client.listResourceTemplates()).resourceTemplates.map((t) => t.uriTemplate);
  assert.ok(templates.includes("takeoff://project/{project_id}/sheet/{sheet_id}/image"));
});

test("project, sheets, sheet text and sheet image resources read through the app's own tools", async () => {
  const png = Buffer.from("89504e47", "hex").toString("base64");
  const app = fakeApp({ answers: {
    list_projects: { is_error: false, json: { projects: [{ id: "p1", name: "Fictional Clinic" }] } },
    get_annotations: { is_error: false, json: { sheets: [{ sheet_id: "a.pdf#1", label: "A-101", units_per_px: 0.0277 }, { sheet_id: "a.pdf#2" }] } },
    read_sheet_text: { is_error: false, json: { lines: [{ text: "FLOOR PLAN" }, { text: "SCALE: 1/4\" = 1'-0\"" }] } },
    get_sheet_image: { is_error: false, json: { rendered: true }, image: { media_type: "image/png", data: png } },
  } });
  const m = await connect({ client: app });
  assert.match((await m.client.readResource({ uri: "takeoff://projects" })).contents[0].text, /Fictional Clinic/);
  assert.match((await m.client.readResource({ uri: "takeoff://sheets" })).contents[0].text, /No project picked/);
  const sheets = JSON.parse((await m.client.readResource({ uri: "takeoff://project/p1/sheets" })).contents[0].text);
  assert.equal(sheets.count, 2);
  assert.equal(sheets.sheets[0].scale_set, true);
  assert.equal(sheets.sheets[1].scale_set, false);
  const enc = encodeURIComponent("a.pdf#1");
  assert.equal((await m.client.readResource({ uri: `takeoff://project/p1/sheet/${enc}/text` })).contents[0].text, "FLOOR PLAN\nSCALE: 1/4\" = 1'-0\"");
  assert.equal((await m.client.readResource({ uri: `takeoff://project/p1/sheet/${enc}/image` })).contents[0].blob, png);
  assert.equal(JSON.parse((await m.client.readResource({ uri: `takeoff://project/p1/sheet/${enc}` })).contents[0].text).label, "A-101");
  assert.match((await m.client.readResource({ uri: "takeoff://sheets" })).contents[0].text, /a\.pdf#1/);   // current project
});

test("connection_status reports the app and Kentucky AI without any secret", async () => {
  const m = await connect({ client: fakeApp(), env: { OPENTAKEOFF_KA_KEY: "ka_fictional_secret" } });
  const r = await m.call("connection_status");
  assert.equal(r.data.app.connected, true);
  assert.equal(r.data.kentucky_ai.via, "pasted_key");
  assert.ok(!r.text.includes("ka_fictional_secret"));
});

// review 2026-12-03: connection_status said 200 tools while discover_tools said 243
test("connection_status counts the same tools discover_tools does, and says what each part is", async () => {
  const m = await connect({ client: fakeApp() });
  const st = (await m.call("connection_status")).data.tools;
  const found = (await m.call("discover_tools", {})).data;
  assert.equal(st.count, found.available_count);
  assert.equal(st.app_tools + st.other_tools, st.count);
  assert.equal(st.listed, (await m.client.listTools()).tools.length);
});

// review 2026-12-03: kentucky_sign_in waited for the person and answered without the link to give them
test("kentucky_sign_in answers with the link at once and finishes the sign-in in the background", async () => {
  const { Kentucky } = await import("../../app/kentucky.js");
  const ka = new Kentucky({ env: { OPENTAKEOFF_HOME: tempHome() } });
  let finish;
  ka.signIn = ({ onUrl }) => { onUrl("https://ka.example.test/oauth/authorize/?state=s"); return new Promise((r) => { finish = r; }); };
  const m = await connect({ client: fakeApp(), kentucky: ka });
  const r = await m.call("kentucky_sign_in", { wait_s: 30 });
  assert.equal(r.isError ?? false, false);
  assert.equal(r.data.url, "https://ka.example.test/oauth/authorize/?state=s");
  assert.equal(r.data.waiting, true);
  assert.match(r.data.next, /kentucky_status/);
  finish({ signed_in: true });
  // nothing to open: refused, no link
  ka.signIn = async () => { throw new Error("Kentucky AI sign-in is unavailable"); };
  const bad = await m.call("kentucky_sign_in", { wait_s: 30 });
  assert.equal(bad.isError, true);
  assert.ok(!/https:/.test(bad.text));
});

// review 2026-12-03: "setup" was described as orientation only while it holds set_scale, rename_project, rotate_page and
// add_bid_terms, and read-only list_shapes and scope_duplicates sat under "revise"
test("the stages say what they hold: setup includes the project's setup writes, and the read-only lists are setup", async () => {
  const m = await connect();
  const names = (await m.client.listTools()).tools;
  for (const n of ["list_shapes", "scope_duplicates", "list_annotations", "list_rfis"]) assert.ok(names.some((t) => t.name === n), n);
  const open = names.find((t) => t.name === "open_tool_stage").description;
  assert.match(open, /setup writes/);
  assert.match(open, /scale/);
  const { STAGED_INSTRUCTIONS } = await import("../../app/staging.js");
  assert.match(STAGED_INSTRUCTIONS, /which does write/);
  for (const w of ["set_scale", "rename_project", "add_bid_terms"]) assert.equal(stageOf.get(w), "setup", w);
});
