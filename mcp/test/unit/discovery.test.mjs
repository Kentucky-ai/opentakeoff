import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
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

function home(file) {
  const h = tempHome();
  if (file) { mkdirSync(h, { recursive: true }); writeFileSync(join(h, "mcp.json"), JSON.stringify(file)); }
  return h;
}

test("probe accepts only an OpenTakeoff app", async () => {
  assert.deepEqual(await probe("http://127.0.0.1:1", fakeFetch({ "127.0.0.1:1/api/mcp/hello": () => json(HELLO) })), HELLO);
  assert.equal(await probe("http://127.0.0.1:1", fakeFetch({ "127.0.0.1:1/api/mcp/hello": () => json({ app: "other" }) })), null);
  assert.equal(await probe("http://127.0.0.1:1", fakeFetch({})), null);
});

test("the discovery file names the app and its token", async () => {
  const env = { OPENTAKEOFF_HOME: home({ url: "http://127.0.0.1:43001", agent_token: "spl_fictional" }) };
  const f = await discover({ env, fetchImpl: fakeFetch({ "127.0.0.1:43001/api/mcp/hello": () => json(HELLO) }) });
  assert.equal(f.url, "http://127.0.0.1:43001");
  assert.equal(f.token, "spl_fictional");
  assert.equal(f.source, "discovery_file");
});

test("a stale file falls back to the usual ports; the env token wins over the file's", async () => {
  const env = { OPENTAKEOFF_HOME: home({ url: "http://127.0.0.1:43001", agent_token: "spl_file" }), OPENTAKEOFF_AGENT_TOKEN: "spl_env" };
  const port = DEFAULT_PORTS[1];
  const f = await discover({ env, fetchImpl: fakeFetch({ [`127.0.0.1:${port}/api/mcp/hello`]: () => json(HELLO) }) });
  assert.equal(f.url, `http://127.0.0.1:${port}`);
  assert.equal(f.source, "port_probe");
  assert.equal(f.token, "spl_env");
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
  const h = home({ url: "http://127.0.0.1:43001", agent_token: "spl_old" });
  const seen = [];
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools": (init) => {
      seen.push(init.headers["X-Spline-Agent-Token"]);
      if (init.headers["X-Spline-Agent-Token"] === "spl_old") {
        writeFileSync(join(h, "mcp.json"), JSON.stringify({ url: "http://127.0.0.1:43001", agent_token: "spl_new" }));
        return json({ detail: "invalid agent token" }, 401);
      }
      return json({ tools: [] });
    },
  });
  const c = new AppClient({ env: { OPENTAKEOFF_HOME: h }, fetchImpl });
  assert.deepEqual(await c.tools(), { tools: [] });
  assert.deepEqual(seen, ["spl_old", "spl_new"]);
});

test("a restarted app on a new port is found again without restarting the agent", async () => {
  const h = home({ url: "http://127.0.0.1:43001", agent_token: "spl_t" });
  let moved = false;
  const fetchImpl = async (url, init) => {
    const u = new URL(url);
    if (u.port === "43001" && moved) throw Object.assign(new Error("ECONNREFUSED"), { name: "TypeError" });
    if (u.pathname === "/api/mcp/hello") return json(HELLO);
    if (u.pathname === "/api/mcp/tools") return json({ tools: [{ name: u.port }] });
    throw new Error("unexpected");
  };
  const c = new AppClient({ env: { OPENTAKEOFF_HOME: h }, fetchImpl });
  assert.equal((await c.tools()).tools[0].name, "43001");
  moved = true;
  writeFileSync(join(h, "mcp.json"), JSON.stringify({ url: "http://127.0.0.1:43002", agent_token: "spl_t" }));
  assert.equal((await c.tools()).tools[0].name, "43002");
});

test("the token never appears in a status answer", async () => {
  const h = home({ url: "http://127.0.0.1:43001", agent_token: "spl_secret_value" });
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/whoami": () => json({ acting_for: "Fictional Estimator", personal: true }),
  });
  const s = await new AppClient({ env: { OPENTAKEOFF_HOME: h }, fetchImpl }).status();
  assert.equal(s.connected, true);
  assert.ok(!JSON.stringify(s).includes("spl_secret_value"));
});

test("a Connect clicked after a refusal is picked up on the next call, without restarting the agent", async () => {
  const h = home({ url: "http://127.0.0.1:43001" });
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/tools": () => json({ tools: [] }),
  });
  const c = new AppClient({ env: { OPENTAKEOFF_HOME: h }, fetchImpl });
  await assert.rejects(c.tools(), NotConnected);
  writeFileSync(join(h, "mcp.json"), JSON.stringify({ url: "http://127.0.0.1:43001", agent_token: "spl_new" }));
  assert.deepEqual(await c.tools(), { tools: [] });
});

// Two apps on one computer (2026-11-21: a test server restarting on 8772 rewrote mcp.json and the agent on 8773 lost
// its token): the token used is the one kept for the URL this server talks to.
import { tokenFor } from "../../app/discovery.js";
test("the token belongs to the app URL, never another app's", () => {
  const file = { url: "http://127.0.0.1:8772", agent_token: "t-8772",
    apps: { "http://127.0.0.1:8772": { agent_token: "t-8772" }, "http://127.0.0.1:8773/": { agent_token: "t-8773" } } };
  assert.equal(tokenFor(file, "http://127.0.0.1:8773"), "t-8773");
  assert.equal(tokenFor(file, "http://127.0.0.1:8772/"), "t-8772");
  assert.equal(tokenFor(file, "http://127.0.0.1:8765"), "");
  assert.equal(tokenFor({ url: "http://127.0.0.1:8765", agent_token: "old" }, "http://127.0.0.1:8765"), "old");   // a file from before apps{}
  assert.equal(tokenFor({ url: "http://127.0.0.1:8765", agent_token: "old" }, "http://127.0.0.1:8773"), "");
});

// Review 2026-12-03: after an app restart the file's token was refused and only a signed-in Connect fixed it.
test("a refused token is re-minted by the local app for its local seat, with the local seat token", async () => {
  const h = home({ url: "http://127.0.0.1:43001", agent_token: "spl_stale" });
  const connects = [];
  const fetchImpl = fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(HELLO),
    "127.0.0.1:43001/api/mcp/connect": (init) => {
      connects.push(init.headers["X-OTP-Local-Token"]);
      return init.headers["X-OTP-Local-Token"] === "seat-secret" ? json({ connected: true, token: "spl_fresh" }) : json({ detail: "sign in" }, 401);
    },
    "127.0.0.1:43001/api/mcp/tools": (init) => init.headers["X-Spline-Agent-Token"] === "spl_fresh"
      ? json({ tools: [] }) : json({ detail: "invalid agent token" }, 401),
  });
  const c = new AppClient({ env: { OPENTAKEOFF_HOME: h, OTP_LOCAL_TOKEN: "seat-secret" }, fetchImpl });
  assert.deepEqual(await c.tools(), { tools: [] });
  assert.deepEqual(connects, ["seat-secret"]);
  // without the seat token the app refuses, and the call says to Connect (asked once for that token, not in a loop)
  const c2 = new AppClient({ env: { OPENTAKEOFF_HOME: h }, fetchImpl });
  await assert.rejects(c2.tools(), NotConnected);
  await assert.rejects(c2.tools(), NotConnected);
  assert.deepEqual(connects, ["seat-secret", undefined]);
});

test("no re-mint for a hosted app, an env token, or an install nobody connected", async () => {
  let asked = 0;
  const answers = (hello) => fakeFetch({
    "127.0.0.1:43001/api/mcp/hello": () => json(hello),
    "otp.example.test/api/mcp/hello": () => json(hello),
    "127.0.0.1:43001/api/mcp/connect": () => { asked++; return json({ token: "spl_fresh" }); },
    "otp.example.test/api/mcp/connect": () => { asked++; return json({ token: "spl_fresh" }); },
    "127.0.0.1:43001/api/mcp/tools": () => json({ detail: "invalid" }, 401),
    "otp.example.test/api/mcp/tools": () => json({ detail: "invalid" }, 401),
  });
  const file = { url: "http://127.0.0.1:43001", agent_token: "spl_stale" };
  await assert.rejects(new AppClient({ env: { OPENTAKEOFF_HOME: home(file) }, fetchImpl: answers({ ...HELLO, local: false }) }).tools(), NotConnected);
  await assert.rejects(new AppClient({ env: { OPENTAKEOFF_HOME: home(file), OPENTAKEOFF_AGENT_TOKEN: "spl_env" }, fetchImpl: answers(HELLO) }).tools(), NotConnected);
  await assert.rejects(new AppClient({ env: { OPENTAKEOFF_HOME: home(), OPENTAKEOFF_URL: "https://otp.example.test", OPENTAKEOFF_AGENT_TOKEN: "" }, fetchImpl: answers(HELLO) }).tools(), NotConnected);
  await assert.rejects(new AppClient({ env: { OPENTAKEOFF_HOME: home({ url: "http://127.0.0.1:43001" }) }, fetchImpl: answers(HELLO) }).tools(), NotConnected);
  assert.equal(asked, 0);
});
