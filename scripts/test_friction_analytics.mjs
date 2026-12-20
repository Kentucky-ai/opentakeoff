// The analytics gaps from the 2026-12 friction review (funnels were wrong):
//  * hash tabs: tab_viewed {page, tab} each time a tab is shown, and estimate_viewed for the project's Estimate (page views drop #hash);
//  * plans_uploaded: one event per upload batch, file and page counts bucketed;
//  * a per-session measurement summary (takeoff_tool_used stays once per tool per sheet), and a bulk scale set is one scale_set;
//  * condition_created always carries kind and via;
//  * every event name is on both allowlists (the compiled module's EVENTS and the relay's backend app_events.ACTIVITY).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const imp = (p) => import(pathToFileURL(path.join(fe, "src", p)).href);

// 1. hash tabs
{
  const { createTabViews } = await imp("lib/tabViews.js");
  const sent = [];
  const t = createTabViews((n, p) => sent.push([n, p]));
  assert.equal(t.shown("project", "overview", "p1"), true);
  assert.equal(t.shown("project", "overview", "p1"), false, "a re-render is not a view");
  t.shown("project", "estimate", "p1");
  t.shown("project", "estimate/placeholder", "p1");   // not a tab name: never free text
  t.shown("settings", "account-ai");
  t.left("project", "p1");
  t.shown("project", "estimate", "p1");                 // back to the page: its first tab counts again
  assert.equal(t.shown("nowhere", "x"), false);
  assert.deepEqual(sent, [
    ["tab_viewed", { page: "project", tab: "overview" }],
    ["tab_viewed", { page: "project", tab: "estimate" }], ["estimate_viewed", {}],
    ["tab_viewed", { page: "project", tab: "other" }],
    ["tab_viewed", { page: "settings", tab: "account-ai" }],
    ["tab_viewed", { page: "project", tab: "estimate" }], ["estimate_viewed", {}],
  ]);
  const pd = fs.readFileSync(path.join(fe, "src/pages/ProjectDetail.jsx"), "utf8");
  assert.ok(pd.indexOf("tabViews.shown(\"project\", active, id)") > pd.indexOf("const [active, setActive]"), "after the state it reads");
  assert.match(fs.readFileSync(path.join(fe, "src/pages/Settings.jsx"), "utf8"), /tabViews\.shown\("settings", tab\)/);
}

// 2. one upload batch, bucketed
{
  const U = await imp("lib/uploadEvents.js");
  const b = U.createUploadBatch();
  b.add({ added: 1, pages_added: 40 }); b.add({ added: 1, pages_added: 92 }); b.add({ added: 0 }); b.add(null);
  assert.deepEqual(b.props(), { file_count_bucket: "2-5", page_count_bucket: "101-250" });
  assert.deepEqual(b.sums(), { added: 2, pages_added: 132 });
  assert.deepEqual(U.batchProps({ files: 1, pages: 0 }), { file_count_bucket: "1", page_count_bucket: "0" });
  assert.equal(U.pageBucket(251), "251+"); assert.equal(U.pageBucket(50), "26-50"); assert.equal(U.fileBucket(26), "26+");
  const api = fs.readFileSync(path.join(fe, "src/api.js"), "utf8");
  assert.match(api, /if \(batchEvent && batch\.count\(\)\) track\("plans_uploaded", batch\.props\(\)\)/, "one per call, unless the caller batches");
  assert.doesNotMatch(api, /track\("plans_uploaded", \{ file_count: files\.length/, "not one per file with a fixed count");
  const pu = fs.readFileSync(path.join(fe, "src/lib/projectUpload.mjs"), "utf8");
  assert.match(pu, /batchEvent: false/, "the New project page's files are one batch");
  const { createProjectUpload } = await imp("lib/projectUpload.mjs");
  const batches = [];
  let fail = true;
  const up = createProjectUpload({ async createProject() { return { id: "p" }; },
    async uploadDocuments(id, [f], _p, _t, opts) { assert.equal(opts.batchEvent, false); if (f.name === "b.pdf" && fail) { fail = false; throw new Error("blip"); } return { added: 1, pages_added: f.name === "a.pdf" ? 12 : 30 }; } });
  const files = [{ name: "a.pdf", size: 1 }, { name: "b.pdf", size: 1 }];
  await assert.rejects(up.run({}, files, null, null, { onBatch: (s) => batches.push(s) }));
  assert.equal(batches.length, 0, "not until every file is through");
  await up.run({}, files, null, null, { onBatch: (s) => batches.push(s) });
  assert.deepEqual(batches, [{ added: 2, pages_added: 42 }], "a retry finishes the same batch, once");
}

// 3. condition_created always has kind and via
{
  const { conditionCreatedProps } = await imp("lib/conditionEvents.js");
  assert.deepEqual(conditionCreatedProps("linear", "auto"), { kind: "linear", via: "auto" });
  assert.deepEqual(conditionCreatedProps("", ""), { kind: "area", via: "dialog" });
  assert.deepEqual(conditionCreatedProps("floor_area", "library"), { kind: "area", via: "library" });
  assert.deepEqual(conditionCreatedProps("count", "Typed by Bob"), { kind: "count", via: "other" });
  const canvas = fs.readFileSync(path.join(fe, "src/pages/TakeoffCanvas.jsx"), "latin1");
  assert.match(canvas, /track\("condition_created", conditionCreatedProps\(measure, via\)\)/);
  assert.match(canvas, /trackConditionCreated\(made\[i\]\.measure_kind \|\| "area", "schedule"\)/, "schedule imports count too");
}

// 4. the measurement summary and the one-event bulk scale (lib/capture.js, through Vite: it imports lib/track.js)
{
  const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
  const vite = await createServer({ root: fe, configFile: false, logLevel: "silent", appType: "custom",
    server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });
  try {
    const { createCapture } = await vite.ssrLoadModule("/src/lib/capture.js");
    const sent = [];
    const rec = (n, p) => sent.push([n, p]);
    const c = createCapture({ sink: { track: rec, trackOnce: () => true, trackOncePersistent: () => true } });
    c.setProject("p1", "");
    for (const [sheet, tool, n] of [["A1", "linear", 20], ["A2", "area", 7], ["A2", "count", 3]]) {
      c.setSheet(sheet); c.emit("tool_select", { tool });
      for (let i = 0; i < n; i++) c.endEpisode("draw", { gid: `${sheet}-${tool}-${i}` });
    }
    c.flush("commit");
    assert.equal(sent.filter(([n]) => n === "takeoff_session_summary").length, 0, "a commit is not the end of a session");
    c.flush("unmount");
    c.flush("unmount");
    assert.deepEqual(sent.filter(([n]) => n === "takeoff_session_summary"), [["takeoff_session_summary", { measurements: "26-100", tools: 3, sheets: "2-5" }]]);
    c.setProject("p2", ""); c.setSheet("B1"); c.emit("tool_select", { tool: "area" }); c.endEpisode("draw", { gid: "x" });
    c.setProject("p3", "");   // another project opened: p2's summary goes
    assert.deepEqual(sent.filter(([n]) => n === "takeoff_session_summary").at(-1), ["takeoff_session_summary", { measurements: "1", tools: 1, sheets: "1" }]);
    sent.length = 0;
    for (let i = 0; i < 5; i++) c.emit("scale_set", { sheet: `S${i}`, via: "same_size", upp: 0.1, bulk: true, bulk_first: i === 0, bulk_count: 5 });
    c.emit("scale_set", { sheet: "S9", via: "standard_select", upp: 0.1 });
    assert.deepEqual(sent, [["scale_set", { method: "same_size", was_detected: false, bulk: true, sheets: 5 }], ["scale_set", { method: "preset", was_detected: false }]]);
  } finally { await vite.close(); }
}

// 5. every event the app sends is on both allowlists, with its properties (the Kentucky AI build only: lib/analytics.js is private,
//    scripts/private_paths.txt, and the public tree records nothing)
if (fs.existsSync(path.join(fe, "src/lib/analytics.js"))) {   // public-build: optional
  const A = await imp("lib/analytics.js").catch(() => null);
  const src = fs.readFileSync(path.join(fe, "src/lib/analytics.js"), "utf8");
  const events = JSON.parse(`[${src.match(/export const EVENTS = Object\.freeze\(\[([\s\S]*?)\]\);/)[1].replace(/,\s*$/, "")}]`);
  const backend = fs.readFileSync(path.join(root, "backend/app_events.py"), "utf8");
  for (const e of ["estimate_viewed", "tab_viewed", "takeoff_session_summary", "card_added", "card_form_abandoned", "card_form_opened", "plans_uploaded",
    "model_run_started", "model_run_finished", "model_run_failed", "model_added", "condition_created", "scale_set"]) {
    assert.ok(events.includes(e), `${e}: compiled module allowlist`);
    assert.match(backend, new RegExp(`"${e}": \\{`), `${e}: relay allowlist`);
  }
  if (A?.sanitize) assert.deepEqual(A.sanitize({ file_count_bucket: "2-5", page_count_bucket: "26-50", file_name: "x.pdf" }), { file_count_bucket: "2-5", page_count_bucket: "26-50" });
}
console.log("friction analytics: ok");
