// lib/track.js, the app's only door to product analytics: without the analytics module (the open-source app) track() and the
// "once" helpers relay each step to the app's own server (POST /api/app/activity) and the rest answer sensibly; in a page, the module
// the platform serves is loaded when the app's server offers it (loader -> forward), and the relay stays the fallback (never both);
// with a compiled-in module (the Kentucky AI build), calls reach that module unchanged.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
const server = (dir) => createServer({ root: dir, configFile: false, logLevel: "silent", appType: "custom",
  server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });

// 1. alone in a folder (what the open-source build compiles): the glob finds nothing
const lone = fs.mkdtempSync(path.join(os.tmpdir(), "track-shim-"));
fs.mkdirSync(path.join(lone, "lib"));
fs.copyFileSync(path.join(fe, "src/lib/track.js"), path.join(lone, "lib/track.js"));
fs.copyFileSync(path.join(fe, "src/lib/platformModules.js"), path.join(lone, "lib/platformModules.js"));
let vite = await server(lone);
try {
  const sent = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (url, init) => { sent.push({ url, init }); return Promise.resolve({ ok: true }); };
  try {
    const T = await vite.ssrLoadModule("/lib/track.js");
    assert.equal(T.analyticsAvailable, false);
    assert.equal(sent.length, 0, "no app_opened outside a page (no window)");
    assert.equal(T.track("marketplace_viewed", { a: 1 }), undefined);
    assert.equal(sent.length, 1);
    assert.equal(sent[0].url, "/api/app/activity");
    assert.equal(sent[0].init.method, "POST");
    assert.deepEqual(JSON.parse(sent[0].init.body), { event: "marketplace_viewed", props: { a: 1 } });
    T.track("estimate_created");
    assert.deepEqual(JSON.parse(sent[1].init.body), { event: "estimate_created", props: {} });
    assert.equal(T.trackOnce("k", "setup_step_completed", { step_id: "scale" }), true);
    assert.equal(T.trackOnce("k", "setup_step_completed", { step_id: "scale" }), false);
    assert.equal(T.trackOncePersistent("p", "first_measurement_made", { tool: "line" }), true);
    assert.equal(T.trackOncePersistent("p", "first_measurement_made", { tool: "line" }), false);
    assert.equal(sent.length, 4);
    assert.equal(T.isIndexed("p1"), false);
    T.noteIndexed("p1", true); assert.equal(T.isIndexed("p1"), true);
    T.noteIndexed("p1", false); assert.equal(T.isIndexed("p1"), false);
    assert.equal(T.isFeatureEnabled("x"), false);
    assert.equal(typeof T.onFeatureFlags(() => {}), "function");
    assert.equal(T.bucket(3), "2-5");
    assert.equal(T.bucket(0), "0");
    assert.equal(T.cleanPath("/projects/p_1"), "");
    for (const fn of ["captureException", "setAccountProperties", "setContext"]) assert.doesNotThrow(() => T[fn]({}));
    globalThis.fetch = () => { throw new Error("offline"); };
    assert.doesNotThrow(() => T.track("marketplace_viewed"));
  } finally {
    globalThis.fetch = realFetch;
  }
} finally {
  await vite.close();
  fs.rmSync(lone, { recursive: true, force: true });
}

// 2. in the app: when the analytics module is part of this build, the shim forwards to it
if (fs.existsSync(path.join(fe, "src/lib/analytics.js"))) {   // public-build: optional
  vite = await server(fe);
  try {
    const T = await vite.ssrLoadModule("/src/lib/track.js");
    const A = await vite.ssrLoadModule("/src/lib/analytics.js");   // public-build: optional
    assert.equal(T.analyticsAvailable, true);
    const captured = [];
    A.__resetForTests(async () => ({ init() {}, register() {}, opt_in_capturing() {}, startSessionRecording() {},
      capture: (...a) => captured.push(a) }));
    A.init({ key: "test-key" }); A.setConsent(true);
    await new Promise((r) => setTimeout(r, 10));
    T.track("marketplace_viewed", { n: 2, project_name: "x" });
    assert.deepEqual(captured, [["marketplace_viewed", { n: 2 }]]);
    assert.equal(T.bucket(3), "2-5");
    assert.equal(T.cleanPath("/projects/p_1/canvas?x=1"), "/projects/:id/canvas");
    T.noteIndexed("p9", true); assert.equal(T.isIndexed("p9"), true);
    assert.equal(T.trackOnce("once", "app_opened"), true); assert.equal(T.trackOnce("once", "app_opened"), false);
  } finally {
    await vite.close();
  }
  console.log("track shim: ok (relays alone, forwards in this build)");
} else {
  console.log("track shim: ok (relays to the app server; this build has no analytics module)");
}
// 3. in a page of the open-source app: the platform's module is loaded at runtime (fetch and document are stand-ins)
const MANIFEST = { load: true, ready: true, url: "https://platform.example.test/ka/app/modules/analytics.0123456789abcdef.js",
  integrity: "sha384-" + "A".repeat(64), version: "1.0.0", config: { key: "k", capture: "always", signed_in: true, terms_accepted: true },
  consent: { toggle: true }, base: { app_version: "9.9.9" }, person: { email: "pat@example.test" } };
const tick = () => new Promise((r) => setTimeout(r, 5));

function fakeModule() {
  const m = { calls: [] };
  for (const name of ["configure", "track", "reset", "setAccountProperties", "setContext", "captureException", "noteIndexed"]) m[name] = (...a) => { m.calls.push([name, ...a]); };
  m.isFeatureEnabled = () => true;
  m.cleanPath = () => "/projects/:id";
  m.onFeatureFlags = (cb) => { m.calls.push(["onFeatureFlags"]); cb(); return () => m.calls.push(["flagsOff"]); };
  m.tracked = () => m.calls.filter((c) => c[0] === "track").map((c) => c[1]);
  return m;
}

// a page: window, document, localStorage and fetch, answered by `answers` (the manifest) and recording the relay's posts
async function page({ manifest, script = "load", module = fakeModule() }) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "track-loader-"));
  fs.mkdirSync(path.join(dir, "lib"));
  fs.copyFileSync(path.join(fe, "src/lib/track.js"), path.join(dir, "lib/track.js"));
  fs.copyFileSync(path.join(fe, "src/lib/platformModules.js"), path.join(dir, "lib/platformModules.js"));
  const listeners = {};
  const win = {
    addEventListener: (t, f) => { (listeners[t] ||= []).push(f); },
    removeEventListener: (t, f) => { listeners[t] = (listeners[t] || []).filter((g) => g !== f); },
    dispatchEvent: (e) => { for (const f of listeners[e.type] || []) f(e); },
  };
  const scripts = [];
  const doc = {
    head: { appendChild: (s) => {
      scripts.push(s);
      setTimeout(() => {
        if (script === "load") { win.__otAnalytics = module; s.onload?.(); } else s.onerror?.();
      }, 1);
    } },
    createElement: (tag) => ({ tag }),
  };
  const store = new Map();
  const relayed = [], asked = [];
  let answer = manifest;
  const saved = { window: globalThis.window, document: globalThis.document, localStorage: globalThis.localStorage, fetch: globalThis.fetch };
  globalThis.window = win;
  globalThis.document = doc;
  globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) };
  globalThis.fetch = (url, init) => {
    if (url === "/api/app/modules/analytics") { asked.push(url); return Promise.resolve({ ok: true, json: async () => (typeof answer === "function" ? answer() : answer) }); }
    relayed.push(JSON.parse(init.body).event);
    return Promise.resolve({ ok: true });
  };
  const v = await server(dir);
  const T = await v.ssrLoadModule("/lib/track.js");
  return {
    T, module, scripts, relayed, asked, win,
    setAnswer: (a) => { answer = a; },
    close: async () => { await v.close(); Object.assign(globalThis, saved); fs.rmSync(dir, { recursive: true, force: true }); },
  };
}

// 3a. offered: calls made while loading wait, then go to the module only; the script is the manifest's, with SRI
{
  const p = await page({ manifest: MANIFEST });
  try {
    assert.equal(p.T.analyticsRoute().mode, "pending");
    p.T.track("sheet_opened", { sheet_index_bucket: "1" });
    p.T.setAccountProperties({ company_id: "co_1" });
    const off = p.T.onFeatureFlags(() => {});
    await tick(); await tick();
    assert.equal(p.T.analyticsRoute().mode, "module");
    assert.equal(p.scripts.length, 1);
    const s = p.scripts[0];
    assert.equal(s.type, "module"); assert.equal(s.src, MANIFEST.url); assert.equal(s.integrity, MANIFEST.integrity); assert.equal(s.crossOrigin, "anonymous");
    const cfg = p.module.calls.find((c) => c[0] === "configure")[1];
    assert.deepEqual(cfg, { config: MANIFEST.config, consent: MANIFEST.consent, base: MANIFEST.base, person: MANIFEST.person });
    assert.deepEqual(p.module.tracked(), ["app_opened", "sheet_opened"]);
    assert.ok(p.module.calls.some((c) => c[0] === "setAccountProperties" && c[1].company_id === "co_1"));
    assert.ok(p.module.calls.some((c) => c[0] === "onFeatureFlags"));
    p.T.track("estimate_created");
    assert.equal(p.T.trackOnce("o", "app_opened"), true); assert.equal(p.T.trackOnce("o", "app_opened"), false);
    assert.deepEqual(p.module.tracked(), ["app_opened", "sheet_opened", "estimate_created", "app_opened"]);
    assert.deepEqual(p.relayed, [], "never relayed while the module runs: no double capture");
    assert.equal(p.T.isFeatureEnabled("x"), true);
    assert.equal(p.T.cleanPath("/projects/1"), "/projects/:id");
    off();
    assert.ok(p.module.calls.some((c) => c[0] === "flagsOff"));
    // sign-out (or Terms not accepted any more): the module is told to stop and forget, and steps go back to the relay
    p.setAnswer({ load: false, reason: "signed_out" });
    p.win.dispatchEvent({ type: "otp:account", detail: { loaded: true, state: "signed_in", profile: { user_id: "42" } } });
    p.win.dispatchEvent({ type: "otp:account", detail: { loaded: true, state: "signed_out", profile: null } });
    await tick();
    assert.ok(p.module.calls.some((c) => c[0] === "configure" && c[1].config === null));
    assert.ok(p.module.calls.some((c) => c[0] === "reset"));
    p.T.track("marketplace_viewed");
    assert.deepEqual(p.relayed, ["marketplace_viewed"]);
    assert.equal(p.module.tracked().includes("marketplace_viewed"), false);
  } finally { await p.close(); }
}

// 3b. not offered (signed out, Terms not accepted): what waited goes to the relay, no script is added
{
  const p = await page({ manifest: { load: false, reason: "terms_not_accepted" } });
  try {
    p.T.track("sheet_opened");
    await tick();
    assert.equal(p.T.analyticsRoute().mode, "relay");
    assert.equal(p.scripts.length, 0);
    assert.deepEqual(p.relayed, ["app_opened", "sheet_opened"]);
    assert.equal(p.T.isFeatureEnabled("x"), false);
    assert.equal(p.T.cleanPath("/projects/1"), "");
  } finally { await p.close(); }
}

// 3c. the script fails (offline, blocked, wrong bytes for its integrity hash): the relay
{
  const p = await page({ manifest: MANIFEST, script: "error" });
  try {
    p.T.track("sheet_opened");
    await tick(); await tick();
    assert.equal(p.T.analyticsRoute().mode, "relay");
    assert.deepEqual(p.relayed, ["app_opened", "sheet_opened"]);
    assert.deepEqual(p.module.tracked(), []);
  } finally { await p.close(); }
}

// 3d. offered but this page's policy predates it (ready false), or a manifest without an SRI hash: the relay
for (const bad of [{ ...MANIFEST, ready: false }, { ...MANIFEST, integrity: "" }, { ...MANIFEST, url: "javascript:alert(1)" }]) {
  const p = await page({ manifest: bad });
  try {
    await tick();
    assert.equal(p.T.analyticsRoute().mode, "relay");
    assert.equal(p.scripts.length, 0);
    assert.deepEqual(p.relayed, ["app_opened"]);
  } finally { await p.close(); }
}

// 3e. the app's server cannot answer: the relay, and nothing throws
{
  const p = await page({ manifest: () => { throw new Error("down"); } });
  try {
    await tick();
    assert.equal(p.T.analyticsRoute().mode, "relay");
    assert.doesNotThrow(() => p.T.track("sheet_opened"));
  } finally { await p.close(); }
}

console.log("track shim: loader -> forward -> fallback ok");

