// stdio end-to-end: opentakeoff-mcp (node index.js) against a REAL local app (backend/local_server.py, OTP_LOCAL=1).
// Skipped (with the reason) when the backend's Python packages are not installed. OTP_PYTHON picks the interpreter.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createServer } from "node:http";
import { rootCertificates } from "node:tls";
import { AppClient, AppUnavailable } from "../app/client.js";
import { createHash } from "node:crypto";
import { ToolListChangedNotificationSchema } from "@modelcontextprotocol/sdk/types.js";
import { ROOT, pythonBin, startLocalApp, mcpClient } from "./harness.mjs";
import { snapshot } from "../app/catalog.js";

const PLAN = join(ROOT, "evals/mcp-workflow-bench/plan-set/control/sample-plan.pdf");
const SHEET = "sample-plan.pdf";   // page 1 is the bare file name (the open-source sheet keys)
const ready = spawnSync(pythonBin(), ["-c", "import fastapi, uvicorn, pypdfium2"], { cwd: join(ROOT, "backend") }).status === 0;
const skip = ready ? false : `backend Python packages not importable with ${pythonBin()} (set OTP_PYTHON)`;

test("an agent connected from Settings drives the local app over stdio", { skip, timeout: 600_000 }, async () => {
  const app = await startLocalApp({ env: { OTP_REQUIRE_SIGN_IN: "0" } });   // a developer checkout: no Kentucky AI account asked for
  let m;
  try {
    // the person clicks Connect: the token lands in the discovery file, never in a command
    const connected = await app.person("POST", "/api/mcp/connect");
    assert.equal(connected.install.claude_code, "claude mcp add --scope user opentakeoff -- npx -y opentakeoff-mcp");
    const disc = JSON.parse(readFileSync(join(app.home, "mcp.json"), "utf8"));
    assert.equal(disc.url, app.url);
    const grant = disc.grants[disc.apps[app.url].workspace];
    assert.equal(grant, connected.token);
    assert.ok(disc.apps[app.url].tls.certificate.startsWith("-----BEGIN CERTIFICATE-----"));

    // Pin a different trust anchor at the correct listener address. The actual TLS request must fail.
    const discoveryPath = join(app.home, "mcp.json");
    const wrong = structuredClone(disc);
    wrong.apps[app.url].tls.certificate = rootCertificates[0];
    writeFileSync(discoveryPath, JSON.stringify(wrong));
    const pinned = new AppClient({ env: { OPENTAKEOFF_HOME: app.home } });
    await assert.rejects(pinned.request("GET", "/api/mcp/whoami"), AppUnavailable);
    writeFileSync(discoveryPath, JSON.stringify(disc));
    assert.equal((await pinned.request("GET", "/api/mcp/whoami")).personal, true);

    m = await mcpClient({ home: app.home, staged: true });
    const init = m.client.getInstructions();
    assert.match(init, /PENCIL/);
    assert.match(init, /TOOL EXPOSURE IS STAGED/);
    const start = (await m.client.listTools()).tools.map((t) => t.name);
    assert.ok(start.includes("open_tool_stage") && !start.includes("propose_takeoff"));

    const status = await m.call("connection_status");
    assert.equal(status.data.app.connected, true);
    assert.equal(status.data.app.acting_for, "Local estimator");
    assert.equal(status.data.tools.source, "app");
    assert.equal(status.data.tools.app_tools, snapshot().total);  // the catalog's own count (pinned in unit/catalog.test.mjs)
    // every tool this server serves, the number discover_tools gives (review 2026-12-03: 200 here, 243 there)
    assert.equal(status.data.tools.count, (await m.call("discover_tools", {})).data.available_count);
    assert.ok(!status.text.includes(grant));

    const pid = (await m.call("create_project", { name: "E2E fictional clinic" })).data.project.id;
    const up = await m.call("upload_documents", { project_id: pid, paths: [PLAN] });
    assert.equal(up.isError, undefined, up.text);
    assert.equal(up.data.source_files[0].sha256, "8bddc98ecd11f4dde7b6e3c606fbc45eda18bb7319b5413a9102b2f984f35c14");
    assert.equal((await m.call("open_sheet", { project_id: pid, sheet_id: SHEET })).data.opened, true);

    // the board's Rename, over MCP (founder test 2026-11-25: "there is no rename tool")
    const renamed = await m.call("rename_project", { project_id: pid, name: "E2E fictional clinic - renamed" });
    assert.equal(renamed.isError, undefined, renamed.text);
    assert.deepEqual(renamed.data, { id: pid, name: "E2E fictional clinic - renamed" });
    assert.equal((await app.person("GET", `/api/projects/${pid}`)).name, "E2E fictional clinic - renamed");
    // sheet lists carry page_index beside the sheet-number order
    const named = await m.call("name_sheets", { project_id: pid });
    assert.equal(named.isError, undefined, named.text);
    assert.equal(named.data.order, "sheet_number");
    assert.ok(named.data.sheets.every((s) => Number.isInteger(s.page_index)), named.text);   // empty until the set is read

    // the scale is the person's: the agent has no tool that confirms it
    await app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: SHEET, label: "1/4\" = 1'-0\"" });
    const sheets = JSON.parse((await m.client.readResource({ uri: `takeoff://project/${pid}/sheets` })).contents[0].text);
    assert.equal(sheets.sheets[0].sheet_id, SHEET);
    assert.equal(sheets.sheets[0].scale_set, true);
    const text = (await m.client.readResource({ uri: `takeoff://project/${pid}/sheet/${encodeURIComponent(SHEET)}/text` })).contents[0].text;
    assert.match(text, /OFFICE 101/);
    const img = (await m.client.readResource({ uri: `takeoff://project/${pid}/sheet/${encodeURIComponent(SHEET)}/image` })).contents[0];
    assert.equal(img.mimeType, "image/png");
    assert.ok(Buffer.from(img.blob, "base64").subarray(1, 4).toString() === "PNG");

    const refused = await m.call("propose_takeoff", { project_id: pid, shapes: [] });
    assert.match(refused.text, /open_tool_stage/);
    for (const stage of ["measure", "revise", "handoff"]) await m.call("open_tool_stage", { stage });

    const cid = (await m.call("add_condition", { project_id: pid, trade: "flooring", measure_kind: "area", tag: "LVT-1" })).data.condition_id;
    const ring = [[243, 1361], [1217, 1361], [1217, 787], [243, 787]].map(([x, y]) => [x / 2448, y / 1584]);
    const prop = await m.call("propose_takeoff", { project_id: pid, shapes: [{ sheet_id: SHEET, condition_id: cid, measure_role: "floor_area", label: "OFFICE 101", verts_norm: ring }] });
    assert.equal(prop.isError, undefined, prop.text);
    assert.equal(prop.data.pending_review, true);                       // pencil
    const ids = prop.data.shape_ids;

    const ann = await app.person("GET", `/api/projects/${pid}/canvas/annotations`);
    const shape = ann.shapes.find((s) => s.id === ids[0]);
    assert.equal(shape.origin.actor, "agent:mcp");
    assert.equal(shape.origin.reviewed, false);

    // exact-action approval: nothing runs until the person decides in the app
    const keep = await m.call("propose_shape_review", { project_id: pid, op: "keep", shape_ids: ids, reason: "e2e" });
    assert.equal(keep.data.state, "awaiting_approval");
    assert.match(keep.data.review_url, new RegExp(`/approvals/${pid}/`));
    assert.equal((await m.call("verify_takeoff", { project_id: pid, shape_ids: ids })).data.pending_review, true);
    const decided = await app.person("POST", `/api/projects/${pid}/agent-approvals/${keep.data.approval.approval_id}/decision`, { approve: true, execute: true });
    assert.equal(decided.state, "committed");
    assert.equal((await m.call("verify_takeoff", { project_id: pid, shape_ids: ids })).data.pending_review, false);

    // the approved shape reaches the estimate with its measured quantity, no browser canvas involved: 974 x 574 px at
    // 0.027778 ft/px (1/4" = 1'-0", 2 px per point) = 27.056 x 15.944 ft = 431.39 SF
    // (the shape keeps the ruler's exact area; the canvas, the receipt and the estimate line show it to the hundredth)
    const exact = (await app.person("GET", `/api/projects/${pid}/canvas/annotations`)).shapes.find((s) => s.id === ids[0]).computed.area_sf;
    assert.equal(Math.round(exact * 100) / 100, 431.39);
    const sent = await m.call("send_takeoff_to_estimate", { project_id: pid });
    assert.equal(sent.isError, undefined, sent.text);
    assert.equal(sent.data.committed[0].area_sf, 431.39);

    // handoff into the "job folder"; a file the server did not write is refused
    const dxf = join(app.base, "job", "office.dxf");
    // the open-source server's own argument, `path` (OS parity, mcp/app/oscompat.js)
    const saved = await m.call("export_dxf", { project_id: pid, sheet: SHEET, path: dxf });
    assert.equal(saved.isError, undefined, saved.text);
    assert.match(readFileSync(dxf, "latin1"), /SECTION/);
    const theirs = join(app.base, "job", "theirs.dxf");
    writeFileSync(theirs, "estimator's own");
    assert.equal((await m.call("export_dxf", { project_id: pid, sheet: SHEET, path: theirs })).isError, true);
    assert.equal(readFileSync(theirs, "utf8"), "estimator's own");

    // the person disconnects in Settings: the next call says how to reconnect; reconnecting works without a restart
    await app.person("DELETE", "/api/mcp/connect");
    const after = await m.call("list_projects");
    assert.equal(after.isError, true);
    assert.match(after.text, /Connect/);
    await app.person("POST", "/api/mcp/connect");
    assert.equal((await m.call("list_projects")).isError, undefined);
  } finally {
    await m?.close();
    await app.stop();
  }
});

// A Kentucky AI platform on the 845ab63 contract (GET /api/ka/v1/tools with ETag / 304) and the routes its tools name.
async function fakePlatform() {
  const state = { tools: [], seen: [] };
  const predict = (slug) => ({ name: `${slug.replaceAll("-", "_")}_predict`, title: `${slug} predict`, description: `Find things with ${slug} (fictional).`,
    access: "use", source: "own", http: { method: "POST", path: "/api/ka/v1/models/{slug}/predict", path_params: ["slug"], body: "json" },
    input_schema: { type: "object", required: ["slug"], properties: { slug: { type: "string", const: slug },
      image: { type: "string", contentEncoding: "base64" } } }, output: { summary: "predictions" },
    model: { slug, name: slug, version: 1, task: "object_detection", price_per_call_usd: 0.01 } });
  state.tools.push(predict("door-finder"));
  const version = () => createHash("sha256").update(JSON.stringify(state.tools)).digest("hex").slice(0, 20);
  const srv = createServer(async (req, res) => {
    const u = new URL(req.url, "http://x");
    let body = "";
    for await (const c of req) body += c;
    state.seen.push({ method: req.method, path: u.pathname, auth: req.headers.authorization, inm: req.headers["if-none-match"] });
    const send = (status, obj, headers = {}) => { res.writeHead(status, { "Content-Type": "application/json", ...headers }); res.end(obj === null ? "" : JSON.stringify(obj)); };
    if (req.headers.authorization !== "Bearer ka_e2e_fictional") return send(401, { error: { code: "unauthorized", message: "no credentials" } });
    if (u.pathname === "/api/ka/v1/models") return send(200, { data: [] });   // the account's extensions: none needed
    if (u.pathname === "/api/ka/v1/tools") {
      const etag = `"${version()}"`;
      if (req.headers["if-none-match"] === etag) return send(304, null, { ETag: etag });
      return send(200, { schema: "kentucky.tools.v1", version: version(), company_id: "c1", tools: state.tools }, { ETag: etag, "Cache-Control": "private, no-cache" });
    }
    const m = /^\/api\/ka\/v1\/models\/([a-z-]+)\/predict$/.exec(u.pathname);
    if (m && state.refuse) return send(state.refuse[0], { error: { code: state.refuse[1], message: "refused (fictional platform)" } });
    if (m && state.tools.some((t) => t.model?.slug === m[1])) {
      const b = JSON.parse(body || "{}");
      return send(200, { predictions: [{ label: m[1], image_bytes: Buffer.from(b.image || "", "base64").length }] });
    }
    return send(404, { error: { code: "not_found", message: "no such model" } });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  return { state, predict, url: `http://127.0.0.1:${srv.address().port}`, close: () => srv.close() };
}

test("Kentucky AI tools come from the platform's catalogue through the app, and update mid-session", { skip, timeout: 600_000 }, async () => {
  const platform = await fakePlatform();
  // the app holds the credential (the person's Kentucky AI sign-in); the MCP server never sees it
  const app = await startLocalApp({ env: { KENTUCKY_AI_URL: platform.url },
    kaSignIn: { token: "ka_e2e_fictional", profile: { name: "Pat Manager", owner_name: "Fictional Owner", can_add_paid: false } } });
  let m;
  try {
    await app.person("POST", "/api/mcp/connect");
    m = await mcpClient({ home: app.home, staged: false, env: { OPENTAKEOFF_KA_POLL_S: "1" } });
    let changed = 0;
    m.client.setNotificationHandler(ToolListChangedNotificationSchema, () => { changed++; });
    const listed = await m.call("list_kentucky_tools");
    assert.equal(listed.data.via, "app_sign_in");
    assert.deepEqual(listed.data.tools.map((t) => t.name), ["door_finder_predict"]);
    assert.ok((await m.client.listTools()).tools.some((t) => t.name === "door_finder_predict"));
    const img = Buffer.from("89504e470d0a1a0a", "hex");
    // priced ($0.01), under the default auto-approve ($25 a call; the monthly spend limit caps the total): runs straight away
    const calls = () => platform.state.seen.filter((s) => s.path.endsWith("/predict")).length;
    const r = await m.call("door_finder_predict", { slug: "door-finder", image: img.toString("base64") });
    assert.equal(calls(), 1);
    assert.equal(r.isError, undefined, r.text);
    assert.deepEqual(r.data.result.predictions, [{ label: "door-finder", image_bytes: 8 }]);

    platform.state.tools.push(platform.predict("window-finder"));          // the company adds a model on the platform
    for (let i = 0; i < 100 && !changed; i++) await new Promise((res) => setTimeout(res, 100));
    assert.ok(changed >= 1, "tools/list_changed reached the agent");
    assert.ok((await m.client.listTools()).tools.some((t) => t.name === "window_finder_predict"));
    const w = await m.call("window_finder_predict", { slug: "window-finder", image: img.toString("base64"), confirmed: true });
    assert.equal(w.data.result.predictions[0].label, "window-finder");
    assert.ok(platform.state.seen.some((s) => s.path === "/api/ka/v1/tools" && s.inm), "the app asked with If-None-Match");
    assert.ok(platform.state.seen.every((s) => s.auth === "Bearer ka_e2e_fictional"));
    assert.ok(!m.stderr.join("").includes("ka_e2e_fictional"));
  } finally {
    await m?.close();
    await app.stop();
    platform.close();
  }
});

test("the owner's auto-approve setting decides when a priced Kentucky AI call needs confirmation", { skip, timeout: 600_000 }, async () => {
  const platform = await fakePlatform();
  const member = { token: "ka_e2e_fictional", profile: { name: "Pat Manager", owner_name: "Fictional Owner", can_add_paid: false } };
  const app = await startLocalApp({ env: { KENTUCKY_AI_URL: platform.url, OTP_SECRET_KEY: "e2e-fixed-seal-key" }, kaSignIn: member });
  let m;
  try {
    await app.person("POST", "/api/mcp/connect");
    m = await mcpClient({ home: app.home, staged: false, env: { OPENTAKEOFF_KA_POLL_S: "1" } });
    const img = Buffer.from("89504e470d0a1a0a", "hex").toString("base64");
    const calls = () => platform.state.seen.filter((s) => s.path.endsWith("/predict")).length;
    // a member cannot raise the limit; the refusal names the owner and nothing changes
    const denied = await fetch(app.url + "/api/agent/settings", { method: "PUT", headers: { "Content-Type": "application/json", "X-OTP-Local-Token": app.localToken },
      body: JSON.stringify({ auto_approve_usd_per_call: 5 }) });
    assert.equal(denied.status, 403);
    assert.match(JSON.stringify(await denied.json()), /account owner/);
    // the default ($25 a call) runs a $0.01 call straight away, member or owner
    const first = await m.call("door_finder_predict", { slug: "door-finder", image: img });
    assert.equal(first.isError, undefined, first.text);
    assert.equal(calls(), 1);
    // the owner signs in: a $0.05 limit runs a $0.01 call straight away, a $0.005 limit quotes it again
    const { spawnSync } = await import("node:child_process");
    const owner = spawnSync(pythonBin(), ["-c", "import json, os, time, ka_account\nka_account.token_store().save({'access_token': 'ka_e2e_fictional', 'refresh_token': 'rt', 'access_expires_at': time.time() + 86400, 'profile': {'name': 'Fictional Owner', 'can_add_paid': True}, 'profile_at': time.time()})"],
      { cwd: join(ROOT, "backend"), encoding: "utf8", env: { ...process.env, OPENTAKEOFF_HOME: app.home, OTP_SECRET_KEY: "e2e-fixed-seal-key", SPLINE_WORKSPACE: join(app.base, "ws") } });
    assert.equal(owner.status, 0, owner.stderr);
    const put = async (usd) => fetch(app.url + "/api/agent/settings", { method: "PUT", headers: { "Content-Type": "application/json", "X-OTP-Local-Token": app.localToken }, body: JSON.stringify({ auto_approve_usd_per_call: usd }) });
    assert.equal((await put(0.05)).status, 200);
    const ran = await m.call("door_finder_predict", { slug: "door-finder", image: img });
    assert.equal(ran.isError, undefined, ran.text);
    assert.equal(ran.data.result.predictions[0].label, "door-finder");
    assert.equal(calls(), 2);
    assert.equal((await put(0.005)).status, 200);
    assert.equal((await m.call("door_finder_predict", { slug: "door-finder", image: img })).data.state, "needs_confirmation");
    assert.equal(calls(), 2, "a quote is not a billed call");
  } finally {
    await m?.close();
    await app.stop();
    platform.close();
  }
});

test("a platform refusal reaches the agent naming the owner to ask (403 not added, 402 spend limit)", { skip, timeout: 600_000 }, async () => {
  const platform = await fakePlatform();
  const app = await startLocalApp({ env: { KENTUCKY_AI_URL: platform.url },
    kaSignIn: { token: "ka_e2e_fictional", profile: { name: "Pat Manager", owner_name: "Fictional Owner", can_add_paid: false } } });
  let m;
  try {
    await app.person("POST", "/api/mcp/connect");
    m = await mcpClient({ home: app.home, staged: false, env: { OPENTAKEOFF_KA_POLL_S: "1" } });
    const img = Buffer.from("89504e470d0a1a0a", "hex").toString("base64");
    for (const [status, code, ask] of [[403, "not_added", /Fictional Owner/], [402, "spend_limit", /Fictional Owner/]]) {
      platform.state.refuse = [status, code];
      const r = await m.call("door_finder_predict", { slug: "door-finder", image: img, confirmed: true });
      assert.equal(r.isError, true, r.text);
      assert.match(r.text, ask, `${status} ${code}: ${r.text}`);
      assert.ok(!r.text.includes("ka_e2e_fictional"));
    }
    platform.state.refuse = null;            // the owner fixed it: the same call works, no restart
    assert.equal((await m.call("door_finder_predict", { slug: "door-finder", image: img, confirmed: true })).isError, undefined);
  } finally {
    await m?.close();
    await app.stop();
    platform.close();
  }
});

test("money end to end: an outside agent's takeoff, the person's approval, a fictional price list and stated rates reach the bid total to the cent", { skip, timeout: 600_000 }, async () => {
  const app = await startLocalApp({ env: { OTP_SECRET_KEY: "e2e-fixed-seal-key", OTP_REQUIRE_SIGN_IN: "0" } });
  let m;
  try {
    // a fictional supplier price list (backend/tests/fixtures/cost_imports) goes into the company cost book through the
    // app's own importer, exactly as the Library import wizard commits it
    const code = `import costbook, costbook_imports
from pathlib import Path
name = "supplier_pricelist_messy.csv"
data = (Path("tests/fixtures/cost_imports") / name).read_bytes()
opts = costbook_imports.options(data, name, max_bytes=costbook.MAX_BYTES, sheet=None)
first = costbook.preview("items", data, name, sheet=opts.get("sheet") or None, header_row=opts["header_row"])
p = costbook.preview("items", data, name, mapping=first["suggested_mapping"], sheet=opts.get("sheet") or None, header_row=opts["header_row"])
assert costbook.commit(p["preview_id"])["applied"]`;
    const imp = spawnSync(pythonBin(), ["-c", code], { cwd: join(ROOT, "backend"), encoding: "utf8",
      env: { ...process.env, SPLINE_WORKSPACE: join(app.base, "ws"), OPENTAKEOFF_HOME: app.home, OTP_LOCAL: "1", OTP_SECRET_KEY: "e2e-fixed-seal-key" } });
    assert.equal(imp.status, 0, imp.stderr);
    const lvt = (await app.person("GET", "/api/library/costbook")).items.find((i) => i.code === "NG-LVT-0748");
    assert.equal(lvt.unit_cost, 3.25);                                  // the list's own $3.25 / SF

    // the company's own sales tax (a new estimate starts at 0% until the company types a rate)
    await app.person("POST", "/api/settings", { default_tax_rate_pct: 6 });
    await app.person("POST", "/api/mcp/connect");
    m = await mcpClient({ home: app.home, staged: true });
    for (const stage of ["measure", "revise", "handoff"]) await m.call("open_tool_stage", { stage });
    const pid = (await m.call("create_project", { name: "Money end to end", trades: ["flooring"] })).data.project.id;
    await m.call("upload_documents", { project_id: pid, paths: [PLAN] });
    await m.call("open_sheet", { project_id: pid, sheet_id: SHEET });
    await app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: SHEET, label: "1/4\" = 1'-0\"" });
    const cid = (await m.call("add_condition", { project_id: pid, trade: "flooring", flooring_type: "lvt", measure_kind: "area", tag: "LVT-1" })).data.condition_id;
    const ring = [[243, 1361], [1217, 1361], [1217, 787], [243, 787]].map(([x, y]) => [x / 2448, y / 1584]);
    const ids = (await m.call("propose_takeoff", { project_id: pid, shapes: [{ sheet_id: SHEET, condition_id: cid, measure_role: "floor_area", label: "OFFICE 101", verts_norm: ring }] })).data.shape_ids;
    const decide = async (r) => {
      assert.equal(r.data.state, "awaiting_approval", r.text);
      await app.person("POST", `/api/projects/${pid}/agent-approvals/${r.data.approval.approval_id}/decision`, { approve: true, execute: true });
    };
    await decide(await m.call("propose_shape_review", { project_id: pid, op: "keep", shape_ids: ids, reason: "money" }));
    assert.equal((await m.call("send_takeoff_to_estimate", { project_id: pid })).data.committed[0].area_sf, 431.39);
    await m.call("build_estimate", { project_id: pid });
    const read = async () => (await m.call("estimate_summary", { project_id: pid, line_limit: 10, line_offset: 0 })).data;
    await read();
    // the person states the material price (the list's $3.25) and a labor rate ($2.10 / SF); each is a card they approve
    await decide(await m.call("propose_price_edit", { project_id: pid, target: "finish_price", fields: { label: "LVT-1", price: lvt.unit_cost, unit: "sf" } }));
    await read();
    await decide(await m.call("propose_price_edit", { project_id: pid, target: "labor_override", fields: { label: "Luxury Vinyl Tile Labor", rate: 2.1, unit: "sf" } }));
    const sum = await read();
    const line = (role) => sum.lines.find((l) => l.role === role);
    // by hand: 431.39 SF x $3.25 = $1,402.02 material; x $2.10 = $905.92 labor
    assert.equal(line("finish").extended, 1402.02);
    assert.equal(line("labor").extended, 905.92);
    const t = sum.totals;
    assert.equal(t.freight, 28.04);                       // 2% of the material
    assert.equal(t.hard_material_cost, 1430.06);          // 1,402.02 + 28.04
    assert.equal(t.hard_material_bid, 2042.94);           // 1,430.06 / (1 - 30% margin)
    assert.equal(t.labor_bid, 1294.17);                   // 905.92 / 0.70
    assert.equal(t.tax, 122.58);                          // 6% of the material at sell
    assert.equal(t.bid_total, 3459.69);                   // 1,294.17 + 2,042.94 + 122.58
  } finally {
    await m?.close();
    await app.stop();
  }
});
