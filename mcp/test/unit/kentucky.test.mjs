// The Kentucky AI tools come from the platform's own catalogue (GET /api/ka/v1/tools, kentuck-ai-train 845ab63):
// the fake platform below answers the contract's exact shapes — schema kentucky.tools.v1, a content-hash version,
// ETag / If-None-Match / 304 — and the routes its tools name. Nothing in the server knows any model.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { createHash } from "node:crypto";
import { writeFileSync, existsSync, statSync } from "node:fs";
import { join } from "node:path";
import { Kentucky, KentuckyError, SIGN_IN_HELP, SIGN_IN_UNAVAILABLE, buildRequest, oauthIssuer } from "../../app/kentucky.js";
import { connect, fakeApp, tempHome } from "./helpers.mjs";

const PNG_B64 = Buffer.from("89504e470d0a1a0a", "hex").toString("base64");

function tool(name, method, path, { params = [], body = "json", props = {}, model, source = "own" } = {}) {
  return { name, title: name.replaceAll("_", " "), description: `${name} (fictional)`, access: "use", source,
    http: { method, path, path_params: params, body },
    input_schema: { $schema: "https://json-schema.org/draft/2020-12/schema", type: "object", properties: props,
      ...(params.length ? { required: params } : {}) },
    output: { summary: "x" }, ...(model ? { model } : {}) };
}

const PREDICT_PROPS = {
  slug: { type: "string" },
  image: { type: "string", contentEncoding: "base64", description: "A PNG or JPEG, base64" },
  pdf: { type: "string", contentEncoding: "base64", description: "A PDF, base64" },
  confidence: { type: "number" },
};

/** A platform as the contract describes it; `tools` can change mid-test. */
function platform({ owner = "Fictional Owner" } = {}) {
  const p = {
    seen: [],
    refuse: {},
    tools: [
      tool("door_finder_predict", "POST", "/api/ka/v1/models/{slug}/predict", { params: ["slug"], props: PREDICT_PROPS,
        model: { slug: "door-finder", name: "Door finder", version: 3, task: "object_detection",
          page_url: "https://app.kentucky-ai.com/ka/models/41/", price_per_call_usd: 0.01 } }),
      tool("list_models", "GET", "/api/ka/v1/models", { body: "none", source: "builtin" }),
      tool("usage", "GET", "/api/ka/v1/usage", { body: "query", source: "builtin",
        props: { period: { type: "string", enum: ["month", "30d", "last_month"] } } }),
    ],
    get version() { return createHash("sha256").update(JSON.stringify(this.tools)).digest("hex").slice(0, 20); },
  };
  const json = (b, status = 200, headers = {}) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json", ...headers } });
  p.fetchImpl = async (url, init = {}) => {
    const u = new URL(url);
    const h = init.headers || {};
    p.seen.push({ method: init.method || "GET", path: u.pathname, query: u.search, auth: h.Authorization,
      inm: h["If-None-Match"], body: init.body ? JSON.parse(init.body) : undefined });
    if (u.pathname === "/api/ka/v1/tools") {
      if (!h.Authorization) return json({ error: { code: "unauthorized", message: "no credentials" } }, 401);
      const etag = `"${p.version}"`;
      if (h["If-None-Match"] === etag) return new Response(null, { status: 304, headers: { ETag: etag } });
      return json({ schema: "kentucky.tools.v1", version: p.version, company_id: "c1", tools: p.tools }, 200,
        { ETag: etag, "Cache-Control": "private, no-cache", Vary: "Authorization" });
    }
    if (u.pathname === "/api/ka/app/me/") return json({ user: { name: "Fictional Estimator" }, company: { name: "Fictional Floors", owner_name: owner, can_add_paid: false } });
    if (p.refuse[u.pathname]) {
      const [status, code] = p.refuse[u.pathname];
      return json({ error: { code, message: code === "spend_limit" ? "Monthly spending limit reached." : "Add this model to My models first." } }, status);
    }
    if (u.pathname === "/api/ka/v1/models/door-finder/predict") return json({ task: "object_detection", predictions: [{ label: "door", confidence: 0.9 }] });
    if (u.pathname === "/api/ka/v1/models/window-finder/predict") return json({ predictions: [{ label: "window" }] });
    if (u.pathname === "/api/ka/v1/usage") return json({ period: u.searchParams.get("period"), charge_usd: 1.5 });
    if (u.pathname === "/api/ka/v1/models") return json({ data: [{ id: "door-finder", source: "own" }] });
    return json({ error: { code: "not_found", message: "no such route" } }, 404);
  };
  return p;
}

const KEY = { OPENTAKEOFF_KA_KEY: "ka_fictional" };

test("with no Kentucky AI credential: no catalogue tools, and the core tool says how to sign in", async () => {
  const p = platform();
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl });
  const names = (await m.client.listTools()).tools.map((t) => t.name);
  assert.ok(names.includes("list_kentucky_tools") && names.includes("kentucky_sign_in"));
  assert.ok(!names.includes("door_finder_predict") && !names.includes("usage"));
  const r = await m.call("list_kentucky_tools");
  assert.equal(r.isError, true);
  assert.equal(r.text, SIGN_IN_HELP);
  assert.equal((await m.call("kentucky_status")).data.connected, false);
  assert.equal(p.seen.length, 0);                        // nothing was sent anywhere without a credential
});

test("a pasted key lists the company's tools from the catalogue, with their own schema, price and page", async () => {
  const p = platform();
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const tools = (await m.client.listTools()).tools;
  const predict = tools.find((t) => t.name === "door_finder_predict");
  assert.ok(predict && tools.find((t) => t.name === "usage") && tools.find((t) => t.name === "list_models"));
  assert.equal(predict.inputSchema.properties.confidence.type, "number");
  assert.ok(predict.inputSchema.properties.image_path && predict.inputSchema.properties.sheet_image && predict.inputSchema.properties.pdf_path);
  assert.match(predict.description, /\$0\.01 a call/);
  assert.match(predict.description, /ka\/models\/41/);
  assert.equal(predict.annotations.openWorldHint, true);
  const listed = await m.call("list_kentucky_tools");
  assert.equal(listed.data.via, "pasted_key");
  assert.equal(listed.data.count, 3);
  assert.equal(listed.data.tools[0].model.price_per_call_usd, 0.01);
  assert.equal(p.seen[0].auth, "Bearer ka_fictional");
});

test("a catalogue tool is called exactly as its entry says: path params, JSON body, query", async () => {
  const p = platform();
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const img = join(m.home, "crop.png");
  writeFileSync(img, Buffer.from("89504e470d0a1a0a", "hex"));
  const r = await m.call("door_finder_predict", { slug: "door-finder", image_path: img, confidence: 0.4, confirmed: true });
  assert.equal(r.isError, undefined, r.text);
  assert.equal(r.data.result.predictions[0].label, "door");
  const sent = p.seen.at(-1);
  assert.equal(sent.method, "POST");
  assert.equal(sent.path, "/api/ka/v1/models/door-finder/predict");
  assert.deepEqual(sent.body, { confidence: 0.4, image: PNG_B64 });     // slug went into the path; image_path stayed here
  const u = await m.call("usage", { period: "30d" });
  assert.equal(u.data.result.period, "30d");
  assert.equal(p.seen.at(-1).query, "?period=30d");
});

test("a priced model is quoted first and runs only with confirmed: true (the owner's spend control)", async () => {
  // App closed (pasted key): the owner's auto-approve setting lives in the app, so its $0 default applies
  const p = platform();
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const def = (await m.client.listTools()).tools.find((t) => t.name === "door_finder_predict");
  assert.equal(def.inputSchema.properties.confirmed.type, "boolean");
  assert.match(def.description, /needs_confirmation.*confirmed: true/);
  assert.equal((await m.client.listTools()).tools.find((t) => t.name === "usage").inputSchema.properties.confirmed, undefined);
  const before = p.seen.length;
  const q = await m.call("door_finder_predict", { slug: "door-finder", image: PNG_B64 });
  assert.equal(q.isError, undefined, q.text);
  assert.equal(q.data.state, "needs_confirmation");
  assert.equal(q.data.quote.estimate_usd, 0.01);
  assert.match(q.data.quote.price, /1¢ per call/);
  assert.match(q.data.next, /nothing was billed/);
  assert.equal(p.seen.length, before, "nothing reached the platform");
  const r = await m.call("door_finder_predict", { slug: "door-finder", image: PNG_B64, confirmed: true });
  assert.equal(r.data.result.predictions[0].label, "door");
  assert.equal(p.seen.at(-1).body.confirmed, undefined, "confirmed never reaches the platform");
  assert.equal((await m.call("usage", { period: "30d" })).data.result.period, "30d");     // no price: never asks
});

test("through the app, a quote from /api/mcp/ka/call comes back as needs_confirmation", async () => {
  const { Kentucky } = await import("../../app/kentucky.js");
  const sent = [];
  const app = { request: async (method, path, body) => {
    sent.push(body);
    if (path === "/api/mcp/ka/call") return body.arguments.confirmed ? { tool: body.name, status: 200, data: { ok: 1 } }
      : { tool: body.name, status: "needs_confirmation", quote: { estimate_usd: 0.05, message: "ask" } };
    return {};
  } };
  const k = new Kentucky({ app, env: {} });
  k.route = async () => ({ via: "app_sign_in" });
  assert.deepEqual(await k.callTool("tile_counter_predict", { image: "x" }), { via: "app_sign_in", quote: { estimate_usd: 0.05, message: "ask" } });
  assert.deepEqual(await k.callTool("tile_counter_predict", { image: "x", confirmed: true }), { via: "app_sign_in", data: { ok: 1 } });
  assert.equal(sent[1].arguments.confirmed, true, "the app decides; confirmed is passed through to it");
});

test("sheet_image renders an app sheet into the model's image and says how pixels map back", async () => {
  const p = platform();
  const app = fakeApp({ answers: { get_sheet_image: { is_error: false, json: { width_px: 1000, height_px: 500 }, image: { media_type: "image/png", data: PNG_B64 } } } });
  const m = await connect({ client: app, staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const r = await m.call("door_finder_predict", { slug: "door-finder", sheet_image: { project_id: "p1", sheet_id: "a.pdf#1", crop: [0, 0, 0.5, 0.5] }, confirmed: true });
  assert.deepEqual(app.calls[0], { name: "get_sheet_image", projectId: "p1", args: { sheet_id: "a.pdf#1", crop: [0, 0, 0.5, 0.5] } });
  assert.equal(p.seen.at(-1).body.image, PNG_B64);
  assert.equal(p.seen.at(-1).body.sheet_image, undefined);
  assert.equal(r.data.frame.width_px, 1000);
});

test("the catalogue changing mid-session sends tools/list_changed and the new tool works without a restart", async () => {
  const p = platform();
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY, kaPollS: 0.05 });
  assert.ok(!(await m.client.listTools()).tools.find((t) => t.name === "window_finder_predict"));
  await new Promise((r) => setTimeout(r, 200));                         // a few unchanged polls
  const unchanged = p.seen.filter((s) => s.path === "/api/ka/v1/tools" && s.inm);
  assert.ok(unchanged.length >= 1, "polls ask with If-None-Match");
  assert.equal(m.changed.length, 0, "an unchanged catalogue sends no list_changed");
  p.tools.push(tool("window_finder_predict", "POST", "/api/ka/v1/models/{slug}/predict", { params: ["slug"], props: PREDICT_PROPS,
    model: { slug: "window-finder", name: "Window finder", version: 1, task: "object_detection", price_per_call_usd: 0.02 } }));
  for (let i = 0; i < 40 && !m.changed.length; i++) await new Promise((r) => setTimeout(r, 25));
  assert.ok(m.changed.length >= 1, "list_changed after the platform added a model");
  assert.ok((await m.client.listTools()).tools.find((t) => t.name === "window_finder_predict"));
  const r = await m.call("window_finder_predict", { slug: "window-finder", image: PNG_B64, confirmed: true });
  assert.equal(r.data.result.predictions[0].label, "window");
  p.tools = p.tools.filter((t) => t.name !== "window_finder_predict");             // removed again
  const before = m.changed.length;
  for (let i = 0; i < 40 && m.changed.length === before; i++) await new Promise((r) => setTimeout(r, 25));
  assert.ok(!(await m.client.listTools()).tools.find((t) => t.name === "window_finder_predict"));
  const gone = await m.call("window_finder_predict", { slug: "window-finder" });
  assert.equal(gone.isError, true);
  await m.client.close();
});

test("a 403 not_added or a 402 spend limit names the owner to ask", async () => {
  const p = platform();
  p.refuse["/api/ka/v1/models/door-finder/predict"] = [403, "not_added"];
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const r = await m.call("door_finder_predict", { slug: "door-finder", image: PNG_B64, confirmed: true });
  assert.equal(r.isError, true);
  assert.match(r.text, /Ask Fictional Owner to add this \(add it on the Marketplace\)/);
  p.refuse["/api/ka/v1/models/door-finder/predict"] = [402, "spend_limit"];
  assert.match((await m.call("door_finder_predict", { slug: "door-finder", image: PNG_B64, confirmed: true })).text, /Ask Fictional Owner.*raise the spending limit/);
});

test("staged: GET tools sit in setup, a model run in measure", async () => {
  const m = await connect({ client: fakeApp(), staged: true, fetchImpl: platform().fetchImpl, env: KEY });
  const names = (await m.client.listTools()).tools.map((t) => t.name);
  assert.ok(names.includes("usage") && !names.includes("door_finder_predict"));
  assert.match((await m.call("door_finder_predict", { slug: "door-finder" })).text, /open_tool_stage \{stage:"measure"\}/);
  await m.call("open_tool_stage", { stage: "measure" });
  assert.ok((await m.client.listTools()).tools.map((t) => t.name).includes("door_finder_predict"));
});

test("a catalogue name that collides with an app tool is listed with a ka_ prefix", async () => {
  const p = platform();
  p.tools.push(tool("list_projects", "GET", "/api/ka/v1/models", { body: "none" }));
  const m = await connect({ client: fakeApp(), staged: false, fetchImpl: p.fetchImpl, env: KEY });
  const names = (await m.client.listTools()).tools.map((t) => t.name);
  assert.equal(names.filter((n) => n === "list_projects").length, 1);          // the app's own
  assert.ok(names.includes("ka_list_projects"));
  assert.equal((await m.call("ka_list_projects")).data.tool, "list_projects");
});

test("with the app signed in, the catalogue and calls go through the app; its credential never leaves it", async () => {
  const p = platform();
  const seen = [];
  const app = fakeApp({ kaConnected: true, answers: { __ka: (method, path, body, opts) => {
    seen.push({ method, path, body, inm: opts.headers?.["If-None-Match"] });
    if (path === "/api/mcp/ka/tools") {
      if (opts.headers?.["If-None-Match"] === `"${p.version}"`) return { status: 304, etag: `"${p.version}"`, data: null };
      return { status: 200, etag: `"${p.version}"`, data: { schema: "kentucky.tools.v1", version: p.version, company_id: "c1", tools: p.tools } };
    }
    if (path === "/api/mcp/ka/call") return { tool: body.name, status: 200, data: { predictions: [] } };
    throw new Error(path);
  } } });
  const m = await connect({ client: app, staged: false, fetchImpl: p.fetchImpl });
  assert.equal((await m.call("list_kentucky_tools")).data.via, "app_sign_in");
  await m.server.refreshKa();
  assert.equal(seen.filter((s) => s.path === "/api/mcp/ka/tools").at(-1).inm, `"${p.version}"`);
  const r = await m.call("door_finder_predict", { slug: "door-finder", image: PNG_B64 });
  assert.equal(r.data.via, "app_sign_in");
  assert.deepEqual(seen.at(-1).body, { name: "door_finder_predict", arguments: { slug: "door-finder", image: PNG_B64 } });
  assert.equal(p.seen.length, 0);                        // nothing went to the platform from this process
});

test("buildRequest: path params encoded and checked, query and none bodies", () => {
  const predict = tool("x_predict", "POST", "/api/ka/v1/models/{slug}/predict", { params: ["slug"] });
  assert.deepEqual(buildRequest(predict, { slug: "door-finder", image: "aGk=" }),
    { method: "POST", path: "/api/ka/v1/models/door-finder/predict", body: { image: "aGk=" } });
  assert.throws(() => buildRequest(predict, { slug: "../../admin" }), KentuckyError);
  assert.throws(() => buildRequest(predict, {}), /slug is required/);
  const status = tool("plan_indexer_status", "GET", "/api/ka/v1/indexer/jobs/{uid}", { params: ["uid"], body: "none" });
  assert.deepEqual(buildRequest(status, { uid: "job_1" }), { method: "GET", path: "/api/ka/v1/indexer/jobs/job_1", body: undefined });
  const usage = tool("usage", "GET", "/api/ka/v1/usage", { body: "query" });
  assert.equal(buildRequest(usage, { period: "month" }).path, "/api/ka/v1/usage?period=month");
  assert.throws(() => buildRequest(tool("evil", "GET", "https://evil.example/x"), {}), /no callable route/);
});

test("kentucky_sign_in: loopback PKCE with the app's client, tokens saved 0600, refreshed when stale", async () => {
  const home = tempHome();
  const tokens = [];
  let verifier = null;
  const srv = createServer(async (req, res) => {
    const u = new URL(req.url, "http://x");
    let body = "";
    for await (const c of req) body += c;
    if (u.pathname === "/oauth/.well-known/openid-configuration") {
      const base = `http://127.0.0.1:${srv.address().port}`;
      return res.end(JSON.stringify({ issuer: `${base}/oauth`, authorization_endpoint: `${base}/oauth/authorize/`, token_endpoint: `${base}/oauth/token/` }));
    }
    if (u.pathname === "/oauth/token/") {
      const f = new URLSearchParams(body);
      tokens.push(Object.fromEntries(f));
      if (f.get("grant_type") === "authorization_code") {
        verifier = f.get("code_verifier");
        return res.end(JSON.stringify({ access_token: "at_1", refresh_token: "rt_1", expires_in: 1 }));
      }
      return res.end(JSON.stringify({ access_token: "at_2", refresh_token: "rt_2", expires_in: 900 }));
    }
    if (u.pathname === "/api/ka/app/me/") return res.end(JSON.stringify({ user: { name: "Fictional Estimator" }, company: { name: "Fictional Floors", can_add_paid: false, owner_name: "Fictional Owner" } }));
    if (u.pathname === "/api/ka/v1/tools") {
      res.setHeader("ETag", '"v1"');
      return res.end(JSON.stringify({ schema: "kentucky.tools.v1", version: "v1", company_id: "c1", tools: [], auth: req.headers.authorization }));
    }
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const env = { OPENTAKEOFF_HOME: home, KENTUCKY_AI_URL: `http://127.0.0.1:${srv.address().port}` };
  const ka = new Kentucky({ env });
  try {
    let challenge = null;
    const r = await ka.signIn({ waitMs: 10_000, onUrl: (url) => {
      const a = new URL(url);
      assert.equal(a.searchParams.get("client_id"), "opentakeoff");
      assert.equal(a.searchParams.get("code_challenge_method"), "S256");
      challenge = a.searchParams.get("code_challenge");
      const redirect = new URL(a.searchParams.get("redirect_uri"));
      assert.equal(redirect.hostname, "127.0.0.1");
      assert.equal(redirect.pathname, "/auth/callback");
      setTimeout(() => fetch(`${redirect}?code=c_1&state=${a.searchParams.get("state")}`), 10);
    } });
    assert.equal(r.signed_in, true);
    assert.equal(r.profile.company, "Fictional Floors");
    assert.equal(r.profile.owner_name, "Fictional Owner");
    assert.equal(createHash("sha256").update(verifier).digest("base64url"), challenge);
    const file = join(home, "ka-account.json");
    assert.ok(existsSync(file));
    if (process.platform !== "win32") assert.equal(statSync(file).mode & 0o777, 0o600);
    await new Promise((res) => setTimeout(res, 1100));              // at_1 is now stale
    const c = await ka.catalogue();
    assert.equal(c.via, "mcp_sign_in");
    assert.equal(tokens.at(-1).refresh_token, "rt_1");
    assert.equal((await ka.status()).via, "mcp_sign_in");
    await ka.signOut();
    assert.equal((await ka.status()).connected, false);
  } finally {
    srv.close();
  }
});

test("a sign-in with the wrong state is refused", async () => {
  const ka = new Kentucky({ env: { OPENTAKEOFF_HOME: tempHome(), KENTUCKY_AI_URL: "http://127.0.0.1:9" },
    fetchImpl: async () => Response.json({ issuer: "http://127.0.0.1:9/oauth", authorization_endpoint: "http://127.0.0.1:9/oauth/authorize/" }) });
  await assert.rejects(ka.signIn({ waitMs: 5000, onUrl: (url) => {
    const redirect = new URL(new URL(url).searchParams.get("redirect_uri"));
    setTimeout(() => fetch(`${redirect}?code=c&state=forged`).catch(() => {}), 10);
  } }), (e) => e instanceof KentuckyError);
});

// ── OAuth discovery, as the app (backend/ka_account.py; backend/tests/test_ka_oauth_discovery.py) ──

test("the OAuth issuer is the API base's origin + /oauth, as the app derives it", () => {
  const cases = [
    [{}, "https://app.kentucky-ai.com/oauth"],
    [{ KENTUCKY_AI_API_BASE: "https://app.kentucky-ai.com/api/ka" }, "https://app.kentucky-ai.com/oauth"],
    [{ KENTUCKY_AI_API_BASE: "http://ka-staging.example.test:8443/api/ka" }, "http://ka-staging.example.test:8443/oauth"],
    [{ KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka/" }, "https://ka.example.test/oauth"],
    [{ KENTUCKY_AI_API_BASE: "https://ka.example.test/" }, "https://ka.example.test/oauth"],
    [{ KENTUCKY_AI_URL: "https://site.example.test/" }, "https://site.example.test/oauth"],
    [{ KENTUCKY_AI_URL: "http://[::1]:8000" }, "http://[::1]:8000/oauth"],
    [{ KENTUCKY_AI_API_BASE: "https://ka.example.test:443/api/ka" }, "https://ka.example.test/oauth"],
    [{ KENTUCKY_AI_API_BASE: "HTTPS://KA.Example.Test/api/ka" }, "https://ka.example.test/oauth"],
    [{ KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka", KENTUCKY_AI_OAUTH_ISSUER: "https://login.ka.example.test/oauth/" }, "https://login.ka.example.test/oauth"],
  ];
  for (const [env, issuer] of cases) assert.equal(oauthIssuer(env), issuer, JSON.stringify(env));
});

function discoveryFetch(doc, seen = []) {
  return async (url) => {
    seen.push(String(url));
    if (typeof doc === "number") return new Response("{}", { status: doc });
    if (doc instanceof Error) throw doc;
    return Response.json(doc);
  };
}

const ISS = "https://ka.example.test/oauth";
const GOOD = { issuer: ISS, authorization_endpoint: `${ISS}/authorize/`, token_endpoint: `${ISS}/token/` };

test("discovery is asked for at the root issuer and its endpoints are used", async () => {
  const seen = [];
  const ka = new Kentucky({ env: { KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka" },
    fetchImpl: discoveryFetch({ ...GOOD, authorization_endpoint: `${ISS}/authorize/?tenant=fictional` }, seen) });
  const e = await ka.endpoints({ required: true });
  assert.deepEqual(e, { authorize: `${ISS}/authorize/?tenant=fictional`, token: `${ISS}/token/` });
  await ka.endpoints({ required: true });
  assert.deepEqual(seen, [`${ISS}/.well-known/openid-configuration`]);   // once, then cached; never under /api/ka
});

test("a missing endpoint falls back to the documented path under the issuer", async () => {
  const ka = new Kentucky({ env: { KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka" },
    fetchImpl: discoveryFetch({ issuer: ISS, authorization_endpoint: `${ISS}/authorize/` }) });
  assert.equal((await ka.endpoints({ required: true })).token, `${ISS}/token/`);
});

for (const [what, doc] of [
  ["an issuer mismatch", { ...GOOD, issuer: "https://elsewhere.example.test/oauth" }],
  ["an authorize endpoint on another host", { ...GOOD, authorization_endpoint: "https://elsewhere.example.test/oauth/authorize/" }],
  ["a token endpoint on another host", { ...GOOD, token_endpoint: "https://elsewhere.example.test/oauth/token/" }],
  ["a discovery 404", 404],
  ["an unreachable platform", new TypeError("fetch failed")],
]) {
  test(`kentucky_sign_in with ${what}: unavailable, and no link is handed out`, async () => {
    const urls = [];
    const ka = new Kentucky({ env: { OPENTAKEOFF_HOME: tempHome(), KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka" },
      fetchImpl: discoveryFetch(doc), openUrl: (u) => urls.push(u) });
    await assert.rejects(ka.signIn({ waitMs: 2000, onUrl: (u) => urls.push(u) }),
      (e) => e instanceof KentuckyError && e.code === "unavailable" && e.message === SIGN_IN_UNAVAILABLE);
    assert.deepEqual(urls, []);
  });
}

test("a token refresh still uses the documented path when discovery fails", async () => {
  const ka = new Kentucky({ env: { KENTUCKY_AI_API_BASE: "https://ka.example.test/api/ka" }, fetchImpl: discoveryFetch(503) });
  assert.equal((await ka.endpoints()).token, `${ISS}/token/`);
});

test("the app and this server say the same words when sign-in is unavailable", async () => {
  const { readFile: read } = await import("node:fs/promises");
  const py = await read(new URL("../../../backend/ka_account.py", import.meta.url), "utf8");
  assert.ok(py.includes(`SIGNIN_UNAVAILABLE = "${SIGN_IN_UNAVAILABLE}"`));
});
