import { test } from "node:test";
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { discover, probe, DEFAULT_PORTS } from "../../app/discovery.js";
import { AppClient, AppUnavailable, NotConnected } from "../../app/client.js";
import { tempHome } from "./helpers.mjs";

const HELLO = { app: "opentakeoff", mcp_api: 1, local: true };
const fakeFetch = (answering) => async (url, init = {}) => {
  const u = new URL(url);
  const handler = answering[`${u.host}${u.pathname}`];
  if (!handler) throw Object.assign(new Error("ECONNREFUSED"), { name: "TypeError" });
  return handler(init, u);
};
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const suitePeer = "-----BEGIN CERTIFICATE-----\nunit-test transport placeholder";
function connected(url, token) {
  return { url, apps: { [url]: { workspace: "fixture-workspace", tls: { port: Number(new URL(url).port), certificate: suitePeer } } },
    grants: { "fixture-workspace": token } };
}
function update(home, file) {
  writeFileSync(join(home, "mcp.json"), JSON.stringify(file), { mode: 0o600 });
}
function client(env, fetchImpl) {
  return new AppClient({ env, fetchImpl, localFetchImpl(url, init, cert) {
    assert.equal(new URL(url).protocol, "https:");
    assert.equal(cert, suitePeer);
    assert.equal(init.redirect, "manual");
    return fetchImpl(url, init);
  } });
}

function home(file) {
  const h = tempHome();
  if (file) { mkdirSync(h, { recursive: true }); update(h, file); }
  return h;
}

test("probe accepts only an OpenTakeoff app", async () => {
  assert.deepEqual(await probe("http://127.0.0.1:1", fakeFetch({ "127.0.0.1:1/api/mcp/hello": () => json(HELLO) })), HELLO);
  assert.equal(await probe("http://127.0.0.1:1", fakeFetch({ "127.0.0.1:1/api/mcp/hello": () => json({ app: "other" }) })), null);
  assert.equal(await probe("http://127.0.0.1:1", fakeFetch({})), null);
});

test("the discovery file names the app and its token", async () => {
  const env = { OPENTAKEOFF_HOME: home(connected("http://127.0.0.1:43001", "spl_fictional")) };
  const f = await discover({ env, fetchImpl: fakeFetch({ "127.0.0.1:43001/api/mcp/hello": () => json(HELLO) }) });
  assert.equal(f.url, "http://127.0.0.1:43001");
  assert.equal(f.token, "spl_fictional");
  assert.equal(f.source, "discovery_file");
});

test("a stale file can find an app on the usual ports without attaching an ambient credential", async () => {
  const env = { OPENTAKEOFF_HOME: home(connected("http://127.0.0.1:43001", "spl_file")), OPENTAKEOFF_AGENT_TOKEN: "spl_env" };
  const port = DEFAULT_PORTS[1];
  const f = await discover({ env, fetchImpl: fakeFetch({ [`127.0.0.1:${port}/api/mcp/hello`]: () => json(HELLO) }) });
  assert.equal(f.url, `http://127.0.0.1:${port}`);
  assert.equal(f.source, "port_probe");
  assert.equal(f.token, "");
});

test("OPENTAKEOFF_URL (or the legacy SPLINE_URL) names the app outright", async () => {
  const f = await discover({ env: { OPENTAKEOFF_HOME: home(), SPLINE_URL: "https://otp.example.test/" }, fetchImpl: fakeFetch({}) });
  assert.equal(f.url, "https://otp.example.test");
  assert.equal(f.source, "env");
});

test("no app: the call says how to open and connect it", async () => {
  const c = new AppClient({ env: { OPENTAKEOFF_HOME: home() }, fetchImpl: fakeFetch({}) });
  await assert.rejects(c.tools(), (e) => e instanceof AppUnavailable && /Connect your own AI agent/.test(e.message));
});

test("an app without a token for this install says to click Connect", async () => {
  const env = { OPENTAKEOFF_HOME: home({ url: "http://127.0.0.1:43001" }) };
  const c = new AppClient({ env, fetchImpl: fakeFetch({ "127.0.0.1:43001/api/mcp/hello": () => json(HELLO) }) });
  await assert.rejects(c.tools(), (e) => e instanceof NotConnected);
});

test("a 401 re-reads the discovery file once (the token was re-minted in Settings)", async () => {
  const h = home(connected("http://127.0.0.1:43001", "spl_old"));
  const seen = [];
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools": (init) => {
      seen.push(init.headers["X-Spline-Agent-Token"]);
      if (init.headers["X-Spline-Agent-Token"] === "spl_old") {
        update(h, connected("http://127.0.0.1:43001", "spl_new"));
        return json({ detail: "invalid agent token" }, 401);
      }
      return json({ tools: [] });
    },
  });
  const c = client({ OPENTAKEOFF_HOME: h }, fetchImpl);
  assert.deepEqual(await c.tools(), { tools: [] });
  assert.deepEqual(seen, ["spl_old", "spl_new"]);
});

test("a restarted app on a new port is found again without restarting the agent", async () => {
  const h = home(connected("http://127.0.0.1:43001", "spl_t"));
  let moved = false;
  const fetchImpl = async (url, init) => {
    const u = new URL(url);
    if (u.port === "43001" && moved) throw Object.assign(new Error("ECONNREFUSED"), { name: "TypeError" });
    if (u.pathname === "/api/mcp/hello") return json(HELLO);
    if (u.pathname === "/api/mcp/tools") return json({ tools: [{ name: u.port }] });
    throw new Error("unexpected");
  };
  const c = client({ OPENTAKEOFF_HOME: h }, fetchImpl);
  assert.equal((await c.tools()).tools[0].name, "43001");
  moved = true;
  update(h, connected("http://127.0.0.1:43002", "spl_t"));
  assert.equal((await c.tools()).tools[0].name, "43002");
});

test("the token never appears in a status answer", async () => {
  const h = home(connected("http://127.0.0.1:43001", "spl_secret_value"));
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/whoami": () => json({ acting_for: "Fictional Estimator", personal: true }),
  });
  const s = await client({ OPENTAKEOFF_HOME: h }, fetchImpl).status();
  assert.equal(s.connected, true);
  assert.ok(!JSON.stringify(s).includes("spl_secret_value"));
});

test("a Connect clicked after a refusal is picked up on the next call, without restarting the agent", async () => {
  const h = home({ url: "http://127.0.0.1:43001" });
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools": () => json({ tools: [] }),
  });
  const c = client({ OPENTAKEOFF_HOME: h }, fetchImpl);
  await assert.rejects(c.tools(), NotConnected);
  update(h, connected("http://127.0.0.1:43001", "spl_new"));
  assert.deepEqual(await c.tools(), { tools: [] });
});


test("a legacy local entry and an explicit HTTP URL cannot send either reusable credential", async () => {
  const url = "http://127.0.0.1:43001";
  const env = { OPENTAKEOFF_HOME: home({ url, agent_token: "spl_old", apps: { [url]: { agent_token: "spl_old" } } }),
    OPENTAKEOFF_URL: url, OPENTAKEOFF_AGENT_TOKEN: "spl_env", OTP_LOCAL_TOKEN: "local-seat" };
  let probes = 0;
  const fetchImpl = fakeFetch({ "127.0.0.1:43001/api/mcp/hello": (init) => {
    assert.equal(init.headers, undefined);
    assert.equal(init.redirect, "error");
    probes++;
    return json(HELLO);
  } });
  await assert.rejects(client(env, fetchImpl).tools(), NotConnected);
  assert.ok(probes > 0);
});

test("a replaced or revoked grant is never re-minted by the connector", async () => {
  const url = "http://127.0.0.1:43001";
  const env = { OPENTAKEOFF_HOME: home(connected(url, "spl_refused")), OTP_LOCAL_TOKEN: "local-seat" };
  const paths = [];
  const fetchImpl = async (target, init) => {
    const path = new URL(target).pathname;
    paths.push(path);
    return path === "/api/mcp/hello" ? json(HELLO) : json({}, 401);
  };
  await assert.rejects(client(env, fetchImpl).tools(), NotConnected);
  assert.deepEqual([...new Set(paths)], ["/api/mcp/hello", "/api/mcp/tools"]);
});

test("an explicit hosted HTTPS URL uses only its configured agent credential, with redirects disabled", async () => {
  const url = "https://example.test";
  const env = { OPENTAKEOFF_HOME: home(), OPENTAKEOFF_URL: url, OPENTAKEOFF_AGENT_TOKEN: "spl_hosted" };
  const fetchImpl = fakeFetch({ "example.test/api/mcp/hello": () => json({ ...HELLO, local: false }),
    "example.test/api/mcp/tools": (init) => {
      assert.equal(init.headers["X-Spline-Agent-Token"], "spl_hosted");
      assert.equal(init.redirect, "manual");
      return json({ tools: [] });
    } });
  assert.deepEqual(await client(env, fetchImpl).tools(), { tools: [] });
});

test("a write with an unconfirmed result is not replayed", async () => {
  const url = "http://127.0.0.1:43001";
  const h = home(connected(url, "spl_test"));
  let sent = 0;
  const fetchImpl = fakeFetch({ "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools/test": () => { sent++; throw new Error("response lost"); } });
  await assert.rejects(client({ OPENTAKEOFF_HOME: h }, fetchImpl).runTool("test", null, {}), /Read the current state/);
  assert.equal(sent, 1);
});

test("a connector bound to one workspace does not switch to another on the same port", async () => {
  const url = "http://127.0.0.1:43001";
  const h = home(connected(url, "spl_first"));
  const fetchImpl = fakeFetch({ "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools": () => json({ tools: [] }) });
  const c = client({ OPENTAKEOFF_HOME: h }, fetchImpl);
  await c.tools();
  const other = connected(url, "spl_second");
  other.apps[url].workspace = "other-workspace";
  other.grants = { "other-workspace": "spl_second" };
  update(h, other);
  assert.equal((await c.status()).connected, false);
  await assert.rejects(c.tools(), AppUnavailable);
});

test("local trust data needs a user-private file", { skip: process.platform === "win32" }, async () => {
  const url = "http://127.0.0.1:8765";
  const h = home(connected(url, "spl_private"));
  chmodSync(join(h, "mcp.json"), 0o644);
  const c = client({ OPENTAKEOFF_HOME: h }, fakeFetch({ "127.0.0.1:8765/api/mcp/hello": () => json(HELLO) }));
  await assert.rejects(c.tools(), NotConnected);
});
