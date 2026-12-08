// lib/track.js, the app's only door to product analytics: without the analytics module (the open-source app) every function
// is a harmless no-op with a sensible answer; with it (the Kentucky AI build), calls reach that module unchanged.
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
let vite = await server(lone);
try {
  const T = await vite.ssrLoadModule("/lib/track.js");
  assert.equal(T.analyticsAvailable, false);
  assert.equal(T.track("marketplace_viewed", { a: 1 }), undefined);
  assert.equal(T.trackOnce("k", "app_opened"), false);
  assert.equal(T.trackOncePersistent("k", "app_opened"), false);
  assert.equal(T.isIndexed("p1"), false);
  assert.equal(T.isFeatureEnabled("x"), false);
  assert.equal(typeof T.onFeatureFlags(() => {}), "function");
  assert.equal(T.bucket(3), "0");
  assert.equal(T.cleanPath("/projects/p_1"), "");
  for (const fn of ["captureException", "setAccountProperties", "setContext", "noteIndexed"]) assert.doesNotThrow(() => T[fn]({}));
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
    A.init({ key: "phc_test" }); A.setConsent(true);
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
  console.log("track shim: ok (no-op alone, forwards in this build)");
} else {
  console.log("track shim: ok (no-op; this build has no analytics module)");
}
