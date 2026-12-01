#!/usr/bin/env node
// The UI parity suite: every user-facing feature of the open-source app (e2e/ui_parity/features.mjs, the inventory in
// docs/UI_PARITY.md) driven in Premium's own UI in a real browser, as a FREE Kentucky AI account (the local app,
// OTP_LOCAL=1, signed in to a fictional platform with no paid extension — mcp/test/os_parity/free_app.mjs), on the
// open-source demo plans. Fails when a feature's probe fails, or a row says a feature is there without a probe.
//
//   node e2e/ui_parity/run.mjs [--os <opentakeoff checkout>] [--write] [--only <id,...>]
//
//   --os     also run the open-source side's probes on that checkout's web build (built into a temp folder; the
//            checkout is not written), and read the demo plans from it (else backend/tests/fixtures/os or OTP_OS_DEMO)
//   --write  regenerate docs/UI_PARITY.md from the inventory and the run
//   OTP_PLAYWRIGHT_MODULE  the playwright module to load (default: frontend's playwright)
import { createServer } from "node:http";
import { existsSync, mkdtempSync, readFileSync, writeFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, extname, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import { F, STATUSES } from "./features.mjs";
import { startFreeApp } from "../../mcp/test/os_parity/free_app.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "../..");
const args = process.argv.slice(2);
const opt = (k) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const OS = opt("--os") || process.env.OTP_OS_CHECKOUT || "";
const ONLY = (opt("--only") || "").split(",").filter(Boolean);
const WRITE = args.includes("--write");
const pwPath = process.env.OTP_PLAYWRIGHT_MODULE || join(ROOT, "frontend/node_modules/playwright/index.mjs");
const { chromium } = await import(pathToFileURL(pwPath).href);
const chromePath = process.env.OTP_CHROMIUM_PATH || undefined;

// the open-source demo plans: from the checkout when given, else the copies the backend tests already carry
const demoDir = OS ? join(OS, "demo") : process.env.OTP_OS_DEMO || join(ROOT, "backend/tests/fixtures/os");
const DEMO = ["sample-finish-plan.pdf", "sample-plan.pdf"].map((n) => join(demoDir, n));
for (const p of DEMO) if (!existsSync(p)) { console.error(`ui parity: the open-source demo plan ${p} is missing (pass --os <checkout>)`); process.exit(2); }

// ── the Premium app as a free account, with the cloud providers configured (fictional ids: nothing signs in) ──────
const app = await startFreeApp({ env: { OTP_GOOGLE_CLIENT_ID: "fictional-client.apps.example", OTP_MSAL_CLIENT_ID: "00000000-0000-0000-0000-000000000000", OTP_GRAPH_DRIVE_ID: "b!fictional-library" } });
const results = new Map();
let browser;
try {
  const proj = await app.person("POST", "/api/projects", { name: "UI parity demo" });
  const pid = proj.id || proj.project?.id;
  const fd = new FormData();
  for (const p of DEMO) fd.append("files", new Blob([readFileSync(p)], { type: "application/pdf" }), p.split("/").pop());
  const up = await fetch(`${app.url}/api/projects/${pid}/upload`, { method: "POST", headers: { "X-OTP-Local-Token": app.localToken }, body: fd });
  if (!up.ok) throw new Error(`upload ${up.status}`);
  // a takeoff to look at: an ACT ceiling at 9'-0" with an 8'-0" soffit inside it (3D ceilings), a carpet room, and
  // a shape on the finish plan's page 2 (the delete-page dialog)
  const doc = await app.person("GET", `/api/projects/${pid}/canvas/annotations`);
  const sq = (x, y, s) => [[x, y], [x + s, y], [x + s, y + s], [x, y + s]];
  await app.person("PUT", `/api/projects/${pid}/canvas/annotations`, { ...doc, base_rev: doc.rev || 0,
    sheets: [{ sheet_id: "sample-finish-plan.pdf", units_per_px: 0.0347222 }, { sheet_id: "sample-finish-plan.pdf#2", units_per_px: 0.0347222 }],
    conditions: [{ id: "c-act", finish_tag: "ACT-1", name: "Acoustical ceiling tile", color: "#9ab0c4" }, { id: "c-cpt", finish_tag: "CPT-1", name: "Carpet tile", color: "#c49a6c" }],
    shapes: [
      { id: "ceil-host", sheet_id: "sample-finish-plan.pdf", condition_id: "c-act", measure_role: "floor_area", verts_norm: sq(0.30, 0.30, 0.10), label: "9'-0\" AFF", origin: { reviewed: true } },
      { id: "ceil-soffit", sheet_id: "sample-finish-plan.pdf", condition_id: "c-act", measure_role: "floor_area", verts_norm: sq(0.33, 0.33, 0.03), label: "8'-0\" AFF", origin: { reviewed: true } },
      { id: "carpet", sheet_id: "sample-finish-plan.pdf", condition_id: "c-cpt", measure_role: "floor_area", verts_norm: sq(0.55, 0.55, 0.08), origin: { reviewed: true } },
      { id: "on-p2", sheet_id: "sample-finish-plan.pdf#2", condition_id: "c-cpt", measure_role: "floor_area", verts_norm: sq(0.2, 0.2, 0.05), origin: { reviewed: true } },
    ] });

  browser = await chromium.launch({ executablePath: chromePath });
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => d.dismiss().catch(() => {}));
  await page.goto(`${app.url}/api/local/session?token=${app.localToken}`);
  const h = makeHelpers(page, app, pid);
  const rows = F.filter((f) => !ONLY.length || ONLY.includes(f.id));
  for (const f of rows) {
    if (f.kind === "none") { results.set(f.id, { ok: f.status !== "missing" ? true : null, note: f.status }); continue; }
    if (f.kind === "source") { results.set(f.id, sourceProbe(f)); continue; }
    if (typeof f.probe !== "function") { results.set(f.id, { ok: false, note: "no probe" }); continue; }
    const t0 = Date.now();
    try {
      await f.probe(h);
      results.set(f.id, { ok: true, ms: Date.now() - t0 });
    } catch (e) {
      results.set(f.id, { ok: false, note: String(e?.message || e).split("\n")[0].slice(0, 200) });
      if (/crashed|Target .*closed/i.test(String(e?.message || e))) {
        const fresh = await ctx.newPage();
        fresh.on("pageerror", (x) => errors.push(x.message)); fresh.on("dialog", (d) => d.dismiss().catch(() => {}));
        h.replacePage(fresh);
        try { await f.probe(h); results.set(f.id, { ok: true, ms: Date.now() - t0, note: "after a renderer crash" }); }
        catch (e2) { results.set(f.id, { ok: false, note: String(e2?.message || e2).split("\n")[0].slice(0, 200) }); }
      }
      await h.page.screenshot({ path: join(tmpdir(), `ui-parity-${f.id}.png`) }).catch(() => {});
      await h.page.keyboard.press("Escape").catch(() => {});
    }
    process.stdout.write(`${results.get(f.id).ok ? "ok  " : "FAIL"} ${f.id}${results.get(f.id).note ? ` — ${results.get(f.id).note}` : ""}\n`);
  }
  for (const fn of h.later) {   // steps that change the plan set run last (a page reorder makes a new file revision)
    const [id, run] = fn;
    try { await run(); } catch (e) { results.set(id, { ok: false, note: `after: ${String(e?.message || e).split("\n")[0].slice(0, 200)}` }); process.stdout.write(`FAIL ${id} (final step) — ${results.get(id).note}\n`); }
  }
  if (errors.length) console.log(`page errors seen: ${[...new Set(errors)].slice(0, 5).join(" | ")}`);

  // ── the open-source side, where its build is given ─────────────────────────────────────────────────────────────
  if (OS) await osSide(browser);
} finally {
  await browser?.close().catch(() => {});
  await app.stop();
}

const counts = Object.fromEntries(STATUSES.map((s) => [s, F.filter((f) => f.status === s).length]));
const failed = F.filter((f) => results.get(f.id)?.ok === false && (!ONLY.length || ONLY.includes(f.id)));
console.log(`\nui parity: ${F.length} features — ${STATUSES.map((s) => `${counts[s]} ${s}`).join(", ")}`);
if (WRITE) writeDoc(counts);
if (failed.length) { console.error(`ui parity: ${failed.length} feature(s) FAILED: ${failed.map((f) => f.id).join(", ")}`); process.exit(1); }
console.log("ui parity: every open-source feature that Premium carries was found and worked for a free account");

// ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
function sourceProbe(f) {
  for (const spec of f.files) {
    const [file, pattern] = spec.split(":");
    const p = join(ROOT, file);
    if (!existsSync(p)) return { ok: false, note: `${file} missing` };
    if (pattern && !new RegExp(pattern).test(readFileSync(p, "utf8"))) return { ok: false, note: `${file} has no ${pattern}` };
  }
  return { ok: true, note: "source" };
}

function makeHelpers(firstPage, app, pid) {
  let page = firstPage;
  const h = { page, app, pid, later: [] };
  // a crashed renderer (a long run on a small machine) gets a fresh tab with the same sign-in; the run goes on
  h.replacePage = (p) => { page = p; h.page = p; onCanvas = false; };
  const T = 30_000;
  h.go = async (path) => {
    for (let i = 0; ; i++) {   // a navigation the app starts itself (a redirect, a hash) can abort ours: settle and retry
      try { await page.goto(app.url + path); break; }
      catch (e) { if (i >= 3 || !/ERR_ABORTED|interrupted/.test(String(e))) throw e; await page.waitForTimeout(1500); }
    }
    await page.waitForLoadState("domcontentloaded");
  };
  h.see = async (re, timeout = T) => { await page.getByText(re).locator("visible=true").first().waitFor({ timeout }); };
  h.key = async (k) => { await page.keyboard.press(k); };
  h.fetch = (path) => page.evaluate(async (u) => { const r = await fetch(u, { credentials: "include" }); return { ok: r.ok, status: r.status }; }, path).then((r) => ({ ok: r.ok, status: r.status }));
  h.project = async (hash = "") => { await h.go(`/projects/${pid}${hash}`); await h.see(/Documents/); };
  let onCanvas = false;
  h.canvas = async () => {
    const more = page.getByRole("button", { name: "More tools" }).first();
    if (onCanvas && page.url().endsWith(`/projects/${pid}/canvas`)) {
      if (await page.getByText("Plan set", { exact: true }).isVisible().catch(() => false)) await h.closeGallery();
      if (await more.isVisible().catch(() => false)) { await page.keyboard.press("Escape"); return; }
    }
    await h.go(`/projects/${pid}/canvas`);
    await more.waitFor({ timeout: 90_000 });
    await page.waitForTimeout(800);
    onCanvas = true;
  };
  h.gallery = async () => { await h.canvas(); await page.getByRole("button", { name: /^Sheets/ }).first().click(); await h.see(/Plan set/); };
  h.closeGallery = async () => { await page.getByRole("button", { name: "Close" }).first().click().catch(() => page.keyboard.press("Escape")); await page.waitForTimeout(300); };
  h.btn = async (name, { download = false } = {}) => {
    const b = page.getByRole("button", { name }).first();
    if (!download) { await b.click(); return; }
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: T }), b.click()]);
    if (!(await dl.suggestedFilename())) throw new Error("no file downloaded");
  };
  h.menu = async (label, { click = false, download = false } = {}) => {
    await page.locator('button[title^="More —"]').first().click();
    const item = page.locator('[role="menu"]').getByText(label).first();
    await item.waitFor({ timeout: T });
    if (click) {
      if (download) { const [dl] = await Promise.all([page.waitForEvent("download", { timeout: T }), item.click()]); if (!(await dl.suggestedFilename())) throw new Error("no file"); }
      else await item.click();
    } else await page.keyboard.press("Escape");
  };
  h.tray = async (label, { notLocked = false } = {}) => {
    await h.canvas();
    await page.getByRole("button", { name: "More tools" }).first().click();
    const b = page.locator("#cv-tool-tray").getByRole("button", { name: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`) }).first();
    await b.waitFor({ timeout: T });
    if (notLocked && /Needs Plan Indexer/.test(await b.innerText())) throw new Error(`${label} is locked for a free account`);
    await page.keyboard.press("Escape");
  };
  h.quantities = async () => {
    await h.canvas();
    if (!(await page.getByRole("button", { name: "By sheet" }).first().isVisible().catch(() => false))) {
      await page.locator('button[title^="More —"]').first().click();
      await page.locator('[role="menu"]').getByText("Quantities", { exact: true }).first().click();
    }
    await page.getByRole("button", { name: /^Takeoffs/ }).first().waitFor();
  };

  // ── the four named ports, driven end to end ──
  h.sheetTree = async () => {
    await h.gallery();
    await page.locator('button[data-view="tree"]').click();
    const tree = page.getByRole("tree", { name: "Sheets" });
    await tree.waitFor();
    // the title-block numbers arrive from the free open-source reader
    for (const n of ["AF101", "AF600", "A-101"]) await tree.getByText(n, { exact: true }).waitFor({ timeout: 90_000 });
    const folder = tree.locator('[data-tree-file="sample-finish-plan.pdf"]');
    if ((await folder.getAttribute("aria-expanded")) !== "true") throw new Error("the multi-page PDF is not an open folder");
    if ((await tree.locator("[data-tree-sheet][draggable=true]").count()) < 2) throw new Error("pages are not draggable");
    await page.locator('button[data-view="small"], .sheet-preview-controls button').first().click();
    await h.closeGallery();
    h.later.push(["sheet-tree", async () => {   // drag page 2 above page 1: the file's new revision lists AF600 first
      await h.gallery();
      await page.locator('button[data-view="tree"]').click();
      const t = page.getByRole("tree", { name: "Sheets" });
      const rows = t.locator('[data-tree-sheet^="sample-finish-plan.pdf"]');
      await rows.nth(1).dragTo(rows.nth(0));
      await page.getByText(/Moved — sample-finish-plan\.pdf/).waitFor({ timeout: 60_000 });
      const folder2 = t.locator('[data-tree-file="sample-finish-plan-2.pdf"]');
      await folder2.waitFor({ timeout: 60_000 });
      const first = folder2.locator("xpath=following-sibling::*[1]");
      await first.getByText("AF600").waitFor({ timeout: 90_000 });
      await h.closeGallery();
    }]);
  };
  h.deletePageDialog = async () => {
    await h.gallery();
    const p2 = page.locator('[data-sheetkey="sample-finish-plan.pdf#2"] .sg-check');
    await p2.click();
    await page.getByRole("button", { name: /^Pages/ }).first().click();
    await page.getByRole("button", { name: "Delete pages" }).first().click();
    const dlg = page.locator("[data-delete-page-dialog]");
    await dlg.waitFor({ timeout: T });
    if (!/carries 1 takeoff item/.test(await dlg.innerText())) throw new Error("the dialog does not say what the page carries");
    await dlg.getByRole("button", { name: "Cancel" }).click();
    await p2.click();
    await h.closeGallery();
  };
  h.report = async () => {
    await h.quantities();
    await page.getByRole("button", { name: "Report", exact: true }).click();
    const tab = page.locator("[data-report-tab]");
    await tab.getByText("ACT-1").first().waitFor();
    await tab.getByRole("button", { name: "Columns" }).click();
    await tab.getByRole("button", { name: "Labor view" }).click();
    const heads = await tab.locator("thead th").allInnerTexts();
    if (!heads.includes("Total SF") || heads.some((x) => /SF w\/Waste|^Waste$/.test(x))) throw new Error(`Labor view columns: ${heads.join(", ")}`);
    await tab.getByRole("button", { name: "Reset" }).click();
    await tab.getByRole("button", { name: /^Templates/ }).click();
    await tab.getByLabel("Template name").fill("Parity layout");
    await tab.getByRole("button", { name: "Save" }).click();
    await tab.getByRole("button", { name: "Parity layout", exact: true }).waitFor();
    await tab.getByLabel("Group the report").selectOption("sheet");
    await tab.locator(".rpt-group h4").first().waitFor();
    await tab.getByLabel("Group the report").selectOption("");
    await tab.getByRole("button", { name: "Theme" }).click();
    await tab.getByRole("button", { name: "Import theme…" }).waitFor();
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: T }), tab.getByRole("button", { name: "CSV", exact: true }).click()]);
    const csv = readFileSync(await dl.path(), "utf8");
    if (!/^Finish,/m.test(csv) || !/^ACT-1,/m.test(csv) || !/^TOTAL,/m.test(csv)) throw new Error("the report CSV has no condition rows");
  };
  h.ceilings3d = async () => {
    await h.canvas();
    await page.evaluate(() => { window.__spline3dBuild = null; });
    await page.getByRole("button", { name: /3D/ }).first().click();
    const built = await page.waitForFunction(() => window.__spline3dBuild, null, { timeout: 90_000 }).then((x) => x.jsonValue());
    const st = built.stats || {};
    if (!(st.ceilings >= 2)) throw new Error(`3D drew ${st.ceilings} ceilings`);
    if (!(st.soffits >= 1)) throw new Error("the soffit was not cut out of its host ceiling");
    if ((built.notes || []).some((n) => /omitted from 3D/.test(n))) throw new Error("a ceiling was omitted");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: /Close 3D|Back to the plan|Close/ }).first().click().catch(() => {});
    onCanvas = false;
  };
  // Read page text on a fictional scan: the control shows, Read asks before downloading (the open-source notice), Cancel
  h.ocrRead = async () => {
    const fd = new FormData();
    fd.append("files", new Blob([readFileSync(join(HERE, "fixtures/fictional-scan.pdf"))], { type: "application/pdf" }), "fictional-scan.pdf");
    const up = await fetch(`${app.url}/api/projects/${pid}/upload`, { method: "POST", headers: { "X-OTP-Local-Token": app.localToken }, body: fd });
    if (!up.ok) throw new Error(`scan upload ${up.status}`);
    await h.go(`/projects/${pid}/canvas?sheet=${encodeURIComponent("fictional-scan.pdf")}`);
    onCanvas = false;
    const st = await page.evaluate(async (u) => (await fetch(u, { credentials: "include" })).json(), `/api/projects/${pid}/canvas/ocr-text?sheet=fictional-scan.pdf`);
    if (st.text_runs !== 0) throw new Error("the fictional scan has a text layer");
    await page.getByRole("button", { name: "Read page text" }).waitFor({ timeout: 90_000 });
    await page.getByRole("button", { name: "Read page text" }).click();
    await h.see(/Download the text reader\?/);
    await page.getByRole("button", { name: "Cancel" }).last().click();
  };
  // Import an .svg through the stamp palette's Import, as the open-source app does
  h.svgStamp = async () => {
    await h.canvas();
    await page.getByRole("button", { name: "More tools" }).first().click();
    await page.locator("#cv-tool-tray").getByRole("button", { name: /^Stamp library/ }).first().click();
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><polygon points="5,0 10,10 5,7 0,10" fill="#0d9488"/></svg>';
    await page.locator('input[name="stamp-import-file"]').setInputFiles({ name: "North arrow.svg", mimeType: "image/svg+xml", buffer: Buffer.from(svg) });
    await h.see(/Imported “North arrow” as a stamp/);
    await page.keyboard.press("Escape");
  };
  // Reset my settings to defaults, under Settings → My estimating defaults
  h.resetMine = async () => {
    await h.go("/settings#account");
    await page.getByRole("button", { name: "Reset my settings to defaults" }).click();
    await page.getByRole("button", { name: "Reset my settings" }).last().click();
    await h.see(/settings are back to the defaults/);
  };
  h.cloudSync = async (provider) => {
    await h.canvas();
    await h.menu("Sync with Drive / OneDrive", { click: true });
    const dlg = page.locator("[data-cloud-sync]");
    await dlg.waitFor();
    const block = dlg.locator(`[data-provider="${provider}"]`);
    await block.waitFor({ timeout: T });
    await block.getByRole("button", { name: provider === "folder" ? "Pick folder" : "Sign in" }).waitFor();
    if (provider === "google") {
      const res = await page.request.get(`${app.url}/api/cloud-sync/config`);
      const csp = res.headers()["content-security-policy"] || "";
      if (!/connect-src[^;]*https:\/\/www\.googleapis\.com/.test(csp)) throw new Error("the CSP does not let the browser reach Google Drive");
    }
    await page.keyboard.press("Escape");
  };
  h.dragControls = async () => {
    await h.canvas();
    const view = page.locator(".cv-float-view").first();
    const box = await view.boundingBox();
    if (!box) throw new Error("no view controls");
    const x = box.x + box.width / 2, y0 = box.y + 3;
    await page.mouse.move(x, y0); await page.mouse.down(); await page.mouse.move(x, y0 + 40, { steps: 4 }); await page.mouse.move(x, y0 + 120, { steps: 6 }); await page.mouse.up();
    if ((await view.getAttribute("data-dragged")) === null) throw new Error("the view controls did not move");
    const moved = await view.boundingBox();
    if (Math.abs(moved.y - box.y) < 60) throw new Error(`moved only ${Math.round(moved.y - box.y)} px`);
    const kept = await page.evaluate(() => localStorage.getItem("otp.canvas.view-controls-top"));
    if (!kept) throw new Error("the place is not kept");
    await view.dblclick({ position: { x: box.width / 2, y: 2 } });
    if ((await view.getAttribute("data-dragged")) !== null) throw new Error("double-click did not put it back");
    const dock = page.locator(".cv-dock").first();
    if ((await dock.getAttribute("title") || "").indexOf("drag") < 0) throw new Error("the side tabs are not draggable");
  };
  return h;
}

async function osSide(browser) {
  // build the open-source web app into a temp folder (the checkout is not written) and serve it
  const out = mkdtempSync(join(tmpdir(), "os-web-"));
  const b = spawnSync("npx", ["vite", "build", "--outDir", out, "--emptyOutDir", "--logLevel", "error"], { cwd: join(OS, "web"), encoding: "utf8" });
  if (b.status !== 0) { console.log(`open-source build failed; its side is skipped:\n${(b.stderr || "").slice(-1500)}`); return; }
  const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".pdf": "application/pdf", ".wasm": "application/wasm", ".svg": "image/svg+xml", ".json": "application/json", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".png": "image/png", ".woff2": "font/woff2" };
  const srv = createServer((req, res) => {
    let p = join(out, decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (!existsSync(p) || statSync(p).isDirectory()) p = join(out, "index.html");
    res.writeHead(200, { "Content-Type": types[extname(p)] || "application/octet-stream" }); res.end(readFileSync(p));
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${srv.address().port}/`;
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  const o = { page, see: (re) => page.getByText(re).first().waitFor({ timeout: 30_000 }),
    osReport: async () => { await page.locator('[data-tour="report"]').first().waitFor({ timeout: 30_000 }); } };
  try {
    await page.goto(url);
    await page.getByTitle("Open a real floor finish plan and try a takeoff").first().click({ timeout: 30_000 });
    await page.waitForTimeout(5000);
    for (const f of F.filter((x) => typeof x.osProbe === "function" && (!ONLY.length || ONLY.includes(x.id)))) {
      try { await f.osProbe(o); results.get(f.id) && (results.get(f.id).os = "ok"); console.log(`os  ok   ${f.id}`); }
      catch (e) { results.get(f.id) && (results.get(f.id).os = "not seen"); console.log(`os  ??   ${f.id} — ${String(e?.message || e).split("\n")[0]}`); }
    }
  } finally { await page.close(); srv.close(); }
}

function writeDoc(counts) {
  const esc = (s) => String(s ?? "").replace(/\|/g, "\\|").replace(/\n/g, " ");
  const res = (f) => { const r = results.get(f.id); if (!r) return "not run"; if (r.ok === null) return "reported"; return `${r.ok ? "pass" : "FAIL"}${r.note && r.note !== f.status ? ` (${esc(r.note)})` : ""}${r.os ? `; OS ${r.os}` : ""}`; };
  const lines = [
    "# UI parity with the open-source app",
    "",
    "Generated by `node e2e/ui_parity/run.mjs --os <opentakeoff checkout> --write` from `e2e/ui_parity/features.mjs` against",
    "Kentucky-ai/opentakeoff@2950ae40 (`web/src`). Do not edit by hand. Owner's rule: everything a person can do in the open-source",
    "app is doable in Premium on a free account (no paid add-ons); Premium's own UI is the base, and each open-source feature lives",
    "in Premium's existing panels and menus (\"how it appears in Premium\" says where, and names every button or menu item added).",
    "The MCP side is `docs/MCP_PARITY.md`. The earlier audit this extends is the 2026-11-24 capability audit (OS at `5570658`);",
    "the one open-source commit since then, #647 (undo/redo badge overlap, delete-page dialog, draggable side tabs and view",
    "controls), is in the rows marked #647.",
    "",
    "Status: **identical** — the same capability in Premium's UI; **ported** — missing or partial before this branch, brought in",
    "here; **premium-richer** — Premium's own richer version (a free account gets at least the open-source behaviour);",
    "**removed** — left out on purpose by the owner; **n/a** — not a feature of the open-source default build;",
    "**missing** — still missing, with the reason. Test: \"pass\" = driven in the browser as a free account on the open-source",
    "demo plans (`e2e/ui_parity/run.mjs`, CI job `ui-parity`); \"source\" = the demo plans cannot show it, the shipped code path",
    "is checked; \"OS ok\" = the same check passed on the open-source build.",
    "",
    `**${F.length} features: ${STATUSES.map((s) => `${counts[s]} ${s}`).join(", ")}.**`,
    "",
    "## New buttons and menu items in Premium",
    "",
    "| Where | Added |",
    "|---|---|",
    "| Sheets (gallery) | **Tree** button beside Compact / Medium / Large; in the tree, a drag handle and a ↻ rotate button on each page row |",
    "| Sheets → page tools | **Insert pages from…** picker and **Insert after this page** button; a confirm dialog (**Delete page and takeoff** / Cancel) when a page carries takeoff |",
    "| Quantities panel | **Report** tab (Group, Columns with **Labor view** / Reset, Templates with **Push to drive** / **Load from drive** once a drive is signed in, Theme, Print, CSV, JSON, Shapes CSV, Shapes JSON) |",
    "| Canvas More menu (⋯) | **Sync with Drive / OneDrive…** (dialog: Google Drive, Microsoft 365, a shared folder; Sign in / Pick folder, Link and sync, Sync now, Keep in sync, Unlink) and **Export takeoff (JSON)…** |",
    "| Canvas | the view controls and the Conditions / Assistant dock drag up or down (double-click resets); no new buttons |",
    "| More tools tray | **From schedule** no longer locked for a free account (no new tile) |",
    "| Canvas | **Read page text** / **Read picture text** beside the bottom-left corner, only on a scan or a sheet with pictures (then Cancel, Read again); the download notice (**Download** / Cancel) before the first read |",
    "| Doors panel (free drawn-door list) | **Find more doors** (and Find more doors again) |",
    "| Stamp library | no new button: **Import** also takes an .svg |",
    "| Settings → My estimating defaults | **Reset my settings to defaults** (confirm: **Reset my settings** / Cancel) |",
    "| 3D view | no new buttons: ceilings stand at their height; ceiling chips gain Soffit and Grid rows |",
    "",
  ];
  for (const area of [...new Set(F.map((f) => f.area))]) {
    lines.push(`## ${area}`, "", "| Feature | OS location | Premium location | How it appears in Premium | Status | Test |", "|---|---|---|---|---|---|");
    for (const f of F.filter((x) => x.area === area)) lines.push(`| ${esc(f.feature)} | ${esc(f.os)} | ${esc(f.premium)} | ${esc(f.how)} | ${f.status} | ${res(f)} |`);
    lines.push("");
  }
  writeFileSync(join(ROOT, "docs/UI_PARITY.md"), lines.join("\n"));
  console.log("wrote docs/UI_PARITY.md");
}
