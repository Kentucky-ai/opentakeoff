// A reusable browser helper for the revision / addenda e2e scripts (e2e/revision-flow.mjs, e2e/revision-60.mjs,
// e2e/free-addenda.mjs): one signed-out, local-mode session against a disposable local server, the fictional clinic
// fixtures (e2e/revision_fixtures.py), and the few steps every addenda flow repeats. See e2e/README.md "Revisions and
// addenda".
//
//   const app = await connect({ viewport: { width: 1280, height: 800 } });   // OTP_E2E_URL + OTP_LOCAL_TOKEN
//   const pid = await app.createProject("Maple Street Clinic", [fx("clinic_bid_set.pdf")]);
//   await app.openAddenda(pid);  await app.shot("01-addenda");  ...  await app.close();   // throws on page errors
//
// Environment: OTP_E2E_URL (default http://127.0.0.1:8765; local addresses only), OTP_LOCAL_TOKEN (the server's token:
// sent as X-OTP-Local-Token and exchanged for the session cookie through /api/local/session — no /api/login, which a
// local app answers 401), OTP_REVISION_FX (a directory e2e/revision_fixtures.py wrote; made in a temp dir when unset,
// with OTP_E2E_PYTHON or python3), OTP_REVISION_SHOTS (screenshots), OTP_PLAYWRIGHT_MODULE / OTP_CHROMIUM_PATH as the
// other e2e scripts.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";

const HERE = path.dirname(new URL(import.meta.url).pathname);
export const E2E = path.resolve(HERE, "..");

async function playwright() {
  try { return await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright"); } catch { /* not beside e2e/ */ }
  return createRequire(import.meta.url)("playwright");        // a global install on NODE_PATH
}

/** The fixtures directory: OTP_REVISION_FX, or one made now by e2e/revision_fixtures.py (about 20 s). */
let fxDir = process.env.OTP_REVISION_FX || "";
export function fixturesDir() {
  if (fxDir && fs.existsSync(path.join(fxDir, "ground_truth.json"))) return fxDir;
  fxDir = fxDir || fs.mkdtempSync(path.join(os.tmpdir(), "otp-revision-fx-"));
  execFileSync(process.env.OTP_E2E_PYTHON || "python3", [path.join(E2E, "revision_fixtures.py"), fxDir], { stdio: "inherit" });
  return fxDir;
}
export const fx = (name) => path.join(fixturesDir(), name);
export const groundTruth = () => JSON.parse(fs.readFileSync(fx("ground_truth.json"), "utf8"));
/** The app's sheet key: page 1 is the bare file name, page n > 1 is `${file}#${n}`. */
export const sheetId = (file, page = 1) => (page > 1 ? `${file}#${page}` : file);
/** units_per_px for 1/8" = 1'-0" on the clinic fixtures (2 canvas px per PDF point; 9 pt per foot). */
export const UPP_EIGHTH = 1 / 18;

export async function until(fn, what = "condition", timeoutMs = 60000, every = 500) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const v = await fn();
    if (v) return v;
    await new Promise((r) => setTimeout(r, every));
  }
  throw Error(`timed out waiting for ${what}`);
}

/**
 * One signed-out local session. opts: viewport, theme ("light" | "dark"), quietTour (default true), skipAccount (default
 * true: POST /api/account/skip, as every e2e script does, so the first-run sign-in card does not cover the screen),
 * shots (directory), timeout, init ({fn, arg}: one more init script), base / token (instead of the environment).
 */
export async function connect(opts = {}) {
  const base = (opts.base || process.env.OTP_E2E_URL || "http://127.0.0.1:8765").replace(/\/$/, "");
  if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local app (127.0.0.1)");
  const token = (opts.token ?? process.env.OTP_LOCAL_TOKEN ?? "").trim();
  const shots = opts.shots ?? process.env.OTP_REVISION_SHOTS ?? "";
  if (shots) fs.mkdirSync(shots, { recursive: true });
  const { chromium } = await playwright();
  const browser = await chromium.launch({ headless: opts.headless !== false, executablePath: process.env.OTP_CHROMIUM_PATH || undefined });
  const context = await browser.newContext({ viewport: opts.viewport || { width: 1600, height: 1000 }, deviceScaleFactor: 1,
    ...(token ? { extraHTTPHeaders: { "X-OTP-Local-Token": token } } : {}), acceptDownloads: true });
  await context.addInitScript(({ theme, quietTour }) => {
    try {
      localStorage.setItem("spline.workspace-look.v1", theme === "dark" ? "graphite" : "light");
      if (quietTour) localStorage.setItem("spline_tour_seen", "1");
    } catch { /* storage blocked */ }
  }, { theme: opts.theme || "light", quietTour: opts.quietTour !== false });
  if (opts.init) await context.addInitScript(opts.init.fn, opts.init.arg);       // e.g. a guide state preset
  // the local-session flow: the token becomes the session cookie (what the app's own one-time link does)
  if (token) {
    const s = await context.request.get(`${base}/api/local/session?token=${encodeURIComponent(token)}&next=%2F`, { maxRedirects: 0 });
    if (![200, 302, 303, 307].includes(s.status())) throw Error(`local session: ${s.status()}`);
  }
  if (opts.skipAccount !== false) await context.request.post(`${base}/api/account/skip`).catch(() => {});

  const log = { pageErrors: [], consoleErrors: [], failedRequests: [], httpErrors: [] };
  let step = 0;
  const app = {
    base, token, browser, context, log, shots, page: null,
    watch(page) {
      page.on("pageerror", (e) => log.pageErrors.push(String(e?.message || e)));
      page.on("console", (m) => { if (m.type() === "error") log.consoleErrors.push(m.text().slice(0, 500)); });
      page.on("requestfailed", (r) => {
        const f = r.failure()?.errorText || "";
        if (!(/ERR_ABORTED/.test(f) && r.resourceType() !== "document")) log.failedRequests.push(`${r.method()} ${r.url()} ${f}`);
      });
      page.on("response", (r) => { if (r.status() >= 500 && r.url().startsWith(base)) log.httpErrors.push(`${r.status()} ${r.request().method()} ${r.url()}`); });
      page.setDefaultTimeout(opts.timeout || 30000);
      return page;
    },
    async api(method, p, data) {
      const r = await context.request[method.toLowerCase()](base + p, { timeout: 300000, ...(data !== undefined ? { data } : {}) });
      const text = await r.text();
      let json = null; try { json = JSON.parse(text); } catch { /* not json */ }
      return { status: r.status(), json, text };
    },
    async ok(method, p, data) {
      const r = await app.api(method, p, data);
      if (r.status !== 200) throw Error(`${method} ${p}: ${r.status} ${r.text.slice(0, 300)}`);
      return r.json;
    },
    async createProject(name, files = []) {
      const pid = (await app.ok("post", "/api/projects", { name })).id;
      if (files.length) await app.upload(pid, files);
      return pid;
    },
    async upload(pid, files) {
      for (const f of [].concat(files)) {
        const r = await context.request.post(`${base}/api/projects/${pid}/upload`, { timeout: 300000,
          multipart: { files: { name: path.basename(f), mimeType: "application/pdf", buffer: fs.readFileSync(f) } } });
        if (r.status() !== 200) throw Error(`upload ${f}: ${r.status()} ${(await r.text()).slice(0, 300)}`);
      }
    },
    /** Project > Documents, one view: "Plan set" | "Specifications" | "Addenda" | "All files". */
    async openDocuments(pid, view = "Plan set") {
      await app.page.goto(`${base}/projects/${encodeURIComponent(pid)}#documents`);
      const tab = app.page.getByRole("tab", { name: new RegExp(`^${view}`) }).first();
      await tab.waitFor({ timeout: 60000 });
      await tab.click();
    },
    async openAddenda(pid) {
      await app.openDocuments(pid, "Addenda");
      await app.page.getByText("Record an addendum").first().waitFor({ timeout: 60000 });
    },
    async openSheet(pid, sid) {
      await app.page.goto(`${base}/projects/${encodeURIComponent(pid)}/canvas${sid ? `?sheet=${encodeURIComponent(sid)}` : ""}`);
      await app.page.locator("canvas").first().waitFor({ timeout: 90000 });
    },
    /** The canvas header's Sheets button (aria-label "Sheets", data-testid "canvas-sheets"): visible at every width. */
    sheetsButton() { return app.page.getByTestId("canvas-sheets"); },
    /** Record an addendum in the open Addenda panel: number, date, the files it delivered. Returns the record. */
    async recordUI(pid, { number, date, files }) {
      const page = app.page;
      const list = page.getByText("Files this addendum delivered:").locator("..");
      for (const f of files) await list.locator("label", { hasText: f }).locator("input").check();
      if (number) await page.locator('input[name="addendum-number"]').fill(String(number));
      if (date) await page.locator('input[name="addendum-date"]').fill(date);
      await page.getByRole("button", { name: "Record addendum" }).click();
      return until(async () => (await app.ok("get", `/api/projects/${pid}/addenda`)).addenda.find((a) => files.every((f) => (a.files || []).includes(f))),
        "the addendum record", 120000);
    },
    /** Pair one addendum page with the earlier sheet in the open picker ([data-sheet-picker]). */
    async pairUI(page_id, target_id) {
      const picker = app.page.locator("[data-sheet-picker]").first();
      await picker.locator(`[data-page="${page_id}"] .slp-pick`).click();
      await picker.locator(`[data-target="${target_id}"] .slp-pick`).click();
      await picker.locator(`[data-page="${page_id}"][data-status="linked"]`).waitFor({ timeout: 30000 });
    },
    async scaleAPI(pid, sids, upp = UPP_EIGHTH, label = "1/8\" = 1'-0\"") {
      const ann = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
      const keep = (ann.sheets || []).filter((s) => !sids.includes(s.sheet_id));
      return app.ok("put", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev,
        sheets: [...keep, ...sids.map((sheet_id) => ({ sheet_id, units_per_px: upp, scale_label: label,
          scale_origin: { actor: "e2e", confirmed: true, ts: new Date().toISOString() } }))] });
    },
    async shot(name, { fullPage = false, page = app.page } = {}) {
      step += 1;
      if (!app.shots) return "";
      const file = path.join(app.shots, `${String(step).padStart(2, "0")}-${name.replace(/[^\w.-]+/g, "_")}.png`);
      await page.screenshot({ path: file, fullPage });
      return file;
    },
    /** No page errors, console errors, failed requests or 5xx so far (ignore: regexes for known noise). */
    clean(ignore = []) {
      const bad = [...log.pageErrors, ...log.consoleErrors, ...log.failedRequests, ...log.httpErrors]
        .filter((t) => !ignore.some((re) => re.test(t)));
      if (bad.length) throw Error(`browser errors:\n${bad.slice(0, 20).join("\n")}`);
    },
    async close() {
      if (app.shots) fs.writeFileSync(path.join(app.shots, "console.json"), JSON.stringify(log, null, 1));
      await browser.close().catch(() => {});
    },
  };
  context.on("page", (p) => { if (p !== app.page) app.watch(p); });
  app.page = app.watch(await context.newPage());
  return app;
}
