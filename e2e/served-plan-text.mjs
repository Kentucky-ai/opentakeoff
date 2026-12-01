// The canvas reads no plan text in the browser: sheet numbers, printed scales, the schedule marquee and the room
// reconcile come from the backend (the Plan Indexer's reads), never from pdf.js getTextContent.
//
//   npm --prefix frontend run build && node e2e/served-plan-text.mjs
//
// Self-contained: a static server over the built app (backend/static) and every /api route mocked in the page
// (page.route), so it needs no backend, database or Kentucky AI. The drawing is a fictional fixture
// (scripts/fixtures/room-plan-set.pdf). Uses the preinstalled Playwright (OTP_PLAYWRIGHT_MODULE, else
// require('playwright')); OTP_CHROMIUM_PATH picks a browser binary.
//
// How "never read in the browser" is checked: pdf.js runs every getTextContent() in its worker, asked over the worker's
// message port with action "GetTextContent". An init script wraps Worker.prototype.postMessage before the app loads
// and counts those requests, so any getTextContent call — from any bundle, chunk or lib — is seen, whatever the
// minifier named PDFPageProxy. The count must stay 0 through sheet load, the label/scale reads, the marquee and the
// reconcile, with and without the Plan Indexer.
import http from "node:http";
import { createRequire } from "node:module";
import { readFileSync, existsSync, statSync } from "node:fs";
import { dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const STATIC = join(ROOT, "backend", "static");
const PDF = readFileSync(join(ROOT, "scripts", "fixtures", "room-plan-set.pdf"));
const FILE = "room-plan-set.pdf", PID = "p-fixture";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");
assert(existsSync(join(STATIC, "index.html")), "build the frontend first: npm --prefix frontend run build");

// ── the built app, served the way the backend serves it (SPA: unknown paths answer index.html) ──
const TYPES = { ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml",
  ".png": "image/png", ".woff2": "font/woff2", ".json": "application/json", ".wasm": "application/wasm", ".ico": "image/x-icon" };
const server = http.createServer((req, res) => {
  const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
  let f = join(STATIC, p);
  if (!f.startsWith(STATIC) || !existsSync(f) || statSync(f).isDirectory()) f = join(STATIC, "index.html");
  res.writeHead(200, { "content-type": TYPES[extname(f)] || "application/octet-stream" });
  res.end(readFileSync(f));
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const APP = `http://127.0.0.1:${server.address().port}`;

// ── fictional backend replies ──
const account = (planIndexer) => ({ signed_in: true, account: { email: "estimator@example.invalid", name: "Fictional Estimator", company: "Fictional Flooring" },
  features: { plan_indexer: planIndexer, hosted_models: false, mail_ingestion: false, teams: false }, error: null, sign_in_url: "/marketplace", add_urls: {} });
const LOCKED = { code: "paid_feature_locked", feature: "plan_indexer", title: "Add Plan Indexer", message: "The Plan Indexer reads the text on your drawings.", signed_in: true };
const planIndex = (planIndexer) => planIndexer
  ? { state: "ready", files: [{ name: FILE, pages: 2, indexed: true }],
      sheets: [{ sheet_id: FILE, file: FILE, page: 1, sheet_no: "A-901", title: "FICTIONAL FLOOR PLAN", scale: null, has_text: true, shx_labels: 0 }] }
  : { state: "locked", locked: LOCKED, files: [{ name: FILE, pages: 2, indexed: false }], sheets: [] };
// the sheet's words (page fractions): a room finish schedule's header and rows in the upper left
const WORDS = [["ROOM", .05, .05], ["NAME", .12, .05], ["FLOOR", .22, .05], ["BASE", .3, .05], ["101", .05, .08], ["OFFICE", .12, .08], ["CPT-1", .22, .08], ["RB-1", .3, .08]]
  .map(([str, x, y]) => ({ str, x0: x, y0: y, x1: x + .05, y1: y + .015 }));
const SCHEDULE = { sheet_id: FILE, source: "plan_index", finishes: [{ tag: "CPT-1", surfaces: ["floor"], rooms: 1, rooms_by_surface: { floor: 1 } }, { tag: "RB-1", surfaces: ["base"], rooms: 1, rooms_by_surface: { base: 1 } }],
  tables: [{ headers: ["ROOM", "NAME", "FLOOR", "BASE"], rooms: [{ number: "101", name: "OFFICE", floor: ["CPT-1"], base: ["RB-1"], walls: {}, ceiling: [],
    as_written: { number: "101", name: "OFFICE", floor: "CPT-1", base: "RB-1" }, cells_norm: { number: [.05, .08, .1, .095], floor: [.22, .08, .27, .095] } }] }], note: "1 room row(s) in 1 table(s)" };
const RECONCILE = { source: "plan_index", sheets_read: 1, schedules: 1,
  resolved: [{ room: "101", name: "OFFICE", sheet_id: FILE, bbox_norm: [.5, .5, .55, .52], status: "scheduled", finishes: [{ surface: "FLOOR", code: "CPT-1", cell: { sheet_id: FILE, bbox_norm: [.22, .08, .27, .095] } }] }],
  typical: [], unmatched: [{ room: "177", name: "STORAGE", sheet_id: FILE, bbox_norm: [.6, .6, .65, .62], reason: "no schedule row" }], not_drawn: [], note: "fictional" };

async function run(planIndexer) {
  const browser = await chromium.launch({ ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  await ctx.addInitScript(() => {
    try { localStorage.setItem("spline_tour_seen", "1"); } catch { /* storage off */ }
    window.__textReads = 0;
    window.__workerActions = {};
    const post = Worker.prototype.postMessage;
    Worker.prototype.postMessage = function (msg, ...rest) {
      if (msg && typeof msg === "object" && msg.action) window.__workerActions[msg.action] = (window.__workerActions[msg.action] || 0) + 1;
      if (msg && typeof msg === "object" && msg.action === "GetTextContent") window.__textReads++;
      return post.call(this, msg, ...rest);
    };
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  const errors = [], calls = [], unknown = new Set();
  page.on("pageerror", (e) => errors.push(e.message));
  if (process.env.OTP_E2E_DEBUG) page.on("console", async (msg) => { if (msg.type() === "error") console.error("console:", msg.text().slice(0, 300), await Promise.all(msg.args().map((a) => a.evaluate((e) => e?.stack || "").catch(() => ""))).then((x) => x.join(" | ").slice(0, 1500))); });
  let annotations = { rev: 1, units: "imperial", conditions: [], shapes: [], markups: [], sheets: [{ sheet_id: FILE, units_per_px: 1 / 18 }], sheet_tabs: [FILE] };
  await page.route("**/api/**", async (route) => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.replace(/^\/api/, ""), m = req.method();
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    calls.push(`${m} ${p}`);
    const paid = (body) => (planIndexer ? json(body) : json({ detail: LOCKED }, 402));
    if (p === "/roster") return json({ users: [], gated: false, login: "email", session: true });
    if (p === "/me") return json({ name: "Fictional Estimator", role: "estimator", email: "estimator@example.invalid" });
    if (p === "/ka/account") return json(account(planIndexer));
    if (p === `/projects/${PID}`) return json({ id: PID, name: "Fictional served-text project", source_files: [{ name: FILE, sha256: "f".repeat(64), pages: 2 }] });
    if (p === `/projects/${PID}/capabilities`) return json({ version: 0, work_packages: [{ id: "legacy-flooring", label: "Flooring", trade: "flooring", suite_id: "flooring" }],
      active_work_package_id: "legacy-flooring", legacy_defaults: true, core: { source_browsing: true, measurements: ["area", "linear", "count"], company_assemblies: true, can_edit: true }, suites: [] });
    if (p === "/learning/settings") return json({ enabled: false, sessions: [] });
    if (p === "/notifications") return json({ notifications: [], unread: 0 });
    if (p === "/announcements") return json({ announcements: [] });
    if (p === "/trades") return json({ trades: [], general: { id: "general", label: "General" }, company: { trades: [], set: false } });
    if (p === `/projects/${PID}/canvas/sheets`) return json({ sheets: [{ name: FILE, kind: "", sha256: "f".repeat(64), pages: 2 }] });
    if (p.startsWith(`/projects/${PID}/canvas/source/`)) return route.fulfill({ status: 200, contentType: "application/pdf", body: PDF });
    if (p.startsWith(`/projects/${PID}/canvas/thumb/`)) return route.fulfill({ status: 404, body: "" });
    if (p === `/projects/${PID}/canvas/annotations/rev`) return json({ rev: annotations.rev });
    if (p === `/projects/${PID}/canvas/annotations`) {
      if (m === "PUT") { const b = req.postDataJSON(); annotations = { ...annotations, ...b, rev: annotations.rev + 1 }; return json({ ok: true, rev: annotations.rev }); }
      return json(annotations);
    }
    if (p === `/projects/${PID}/plan-index`) return json(planIndex(planIndexer));
    if (p === `/projects/${PID}/canvas/plan-scale`) return paid({ sheet_id: url.searchParams.get("sheet_id"), suggestion: { label: '1/8" = 1\'-0"', why: "printed under FICTIONAL FLOOR PLAN", source: "text", printed: true } });
    if (p === `/projects/${PID}/canvas/sheet-words`) return paid({ sheet: url.searchParams.get("sheet"), words: WORDS });
    if (p === `/projects/${PID}/canvas/schedule-read`) return paid(SCHEDULE);
    if (p === `/projects/${PID}/canvas/rooms-reconcile`) return paid(RECONCILE);
    unknown.add(`${m} ${p}`);
    return json(m === "GET" ? {} : { ok: true });
  });

  const out = { planIndexer, calls, errors };
  const shot = (name) => (process.env.OTP_E2E_DEBUG ? page.screenshot({ path: `${process.env.OTP_E2E_DEBUG}/${name}-${planIndexer}.png` }) : null);
  const served = (route) => calls.filter((c) => c.endsWith(`/canvas/${route}`));
  const bodies = {};
  page.on("request", (r) => { const m = r.url().match(/\/canvas\/(schedule-read|rooms-reconcile)$/); if (m) bodies[m[1]] = r.postDataJSON(); });
  // The schedule marquee. Its "Import conditions from a schedule" entry sits in the Automate section of the canvas's
  // tool list, which the current tool palette does not show, so no click arms it: the tool is armed here through the
  // canvas's own tool state (React's hook queue on the canvas component, found as the component holding "select" among
  // hundreds of hooks; each candidate is tried until the status bar names "Import from schedule"), then the sheet gets
  // the same two corner clicks a person makes.
  const armSchedule = () => page.evaluate(async () => {
    const node = document.querySelector("[data-presence-stage]");
    const fk = Object.keys(node).find((k) => k.startsWith("__reactFiber$"));
    const statusSays = () => [...document.querySelectorAll("body *")].some((el) => el.childElementCount === 0 && el.textContent.trim() === "Import from schedule");
    for (let f = node[fk]; f; f = f.return) {
      if (typeof f.type !== "function") continue;
      const hooks = [];
      for (let h = f.memoizedState; h; h = h.next) hooks.push(h);
      if (hooks.length < 200) continue;
      for (const h of hooks) {
        if (h.memoizedState !== "select" || !h.queue?.dispatch) continue;
        h.queue.dispatch("schedule");
        await new Promise((r) => setTimeout(r, 150));
        if (statusSays()) return true;
        h.queue.dispatch("select");
        await new Promise((r) => setTimeout(r, 50));
      }
    }
    return false;
  });
  const marquee = async () => {
    assert(await armSchedule(), "the schedule tool could not be armed");
    const b = await page.locator("[data-presence-stage] > canvas").first().boundingBox(); assert(b);
    await page.mouse.click(b.x + b.width * .015, b.y + b.height * .015);
    await page.mouse.click(b.x + b.width * .985, b.y + b.height * .985);
  };
  try {
    await page.goto(`${APP}/projects/${PID}/canvas`);
    await page.locator("[data-tool-rail]").waitFor();
    await page.locator("[data-presence-stage] > canvas").first().waitFor();
    await page.locator('[data-render-status="ready"]').waitFor();
    if (planIndexer) {
      // labels and the printed scale: the plan index summary row and the plan-scale reply
      await page.getByText("A-901", { exact: false }).first().waitFor();
      await page.getByRole("button", { name: /Use 1\/8" = 1'-0"/ }).first().waitFor();
      assert(served("plan-scale").length >= 1 && served("sheet-words").length >= 1, "plan-scale and sheet-words were asked");
      await marquee();
      const panel = page.locator("[data-room-finish]");
      await panel.waitFor();
      await panel.locator('[data-rf-room="101"]').waitFor();
      assert.equal(await panel.locator("[data-rf-room]").count(), 1, "the room rows are the schedule-read reply's");
      await panel.locator('[data-rf-room="101"]').click();
      await page.locator("[data-rf-cell]").waitFor();   // the cited cell, placed from cells_norm
      await panel.getByRole("button", { name: /^Finishes/ }).click();
      await panel.locator('[data-rf-tag="RB-1"]').waitFor();
      await panel.getByRole("button", { name: /^Plan/ }).click();
      await panel.locator('[data-rf-plan-room="177"]').waitFor();   // the reconcile reply's unmatched room
      await panel.locator('[data-rf-plan-room="101"]').waitFor();
      await panel.locator('[data-rf-plan-room="177"]').click();
      await page.locator("[data-rf-cell]").waitFor();
      assert.equal(served("schedule-read").length, 1);
      assert.equal(served("rooms-reconcile").length, 1);
      assert.equal(bodies["schedule-read"].sheet_id, FILE);
      const c = bodies["schedule-read"].crop;
      assert(c && c.x0 >= 0 && c.y0 >= 0 && c.x1 <= 1 && c.y1 <= 1 && c.x1 > c.x0 && c.y1 > c.y0, JSON.stringify(c));
      // every page of the file, the schedule's own sheet first (the fixture has two pages)
      assert.deepEqual(bodies["rooms-reconcile"].sheet_ids, [FILE, `${FILE}#2`]);
      await shot("with-plan-indexer");
    } else {
      // locked: nothing is read; the marquee answers with the Plan Indexer note
      await page.waitForTimeout(1500);
      assert.equal(await page.getByRole("button", { name: /Use 1\/8" = 1'-0"/ }).count(), 0, "no scale offered without the Plan Indexer");
      await marquee();
      await page.getByText("Reading a schedule off the sheet needs the Plan Indexer", { exact: false }).first().waitFor();
      await page.getByRole("button", { name: "Add Plan Indexer" }).first().waitFor();
      assert.equal(await page.locator("[data-room-finish]").count(), 0);
      for (const r of ["sheet-words", "plan-scale", "schedule-read", "rooms-reconcile"]) assert.equal(served(r).length, 0, `${r} must not be asked when locked`);
      await shot("locked");
    }
    out.textReads = await page.evaluate(() => window.__textReads);
    // the counter sees pdf.js's worker traffic (positive control: the page's own GetPage / GetOperatorList asks)
    const actions = await page.evaluate(() => window.__workerActions);
    assert(actions.GetPage > 0 && actions.GetOperatorList > 0, `the worker hook saw no pdf.js requests: ${JSON.stringify(actions)}`);
    assert.equal(out.textReads, 0, "pdf.js getTextContent was called in the page");
    assert.deepEqual(errors, []);
  } catch (e) {
    await page.screenshot({ path: process.env.OTP_E2E_SHOT || "/tmp/served-plan-text-failure.png" });
    console.error(JSON.stringify({ planIndexer, calls, errors, unmocked: [...unknown] }, null, 1));
    throw e;
  } finally {
    await browser.close();
  }
  return out;
}

try {
  const withIt = await run(true);
  console.log(`with the Plan Indexer: label, scale, schedule marquee and room reconcile served; getTextContent calls: ${withIt.textReads}`);
  const without = await run(false);
  console.log(`without it: nothing asked, locked note shown; getTextContent calls: ${without.textReads}`);
  console.log("served plan text: ok");
} finally {
  server.close();
}
