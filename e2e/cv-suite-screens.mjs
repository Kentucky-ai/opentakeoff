// The suite screen in the real app (owner 2026-12-01: one screen every computer-vision model plugs into, laid out as the
// open-source Doors suite): the canvas at 1440x900, dark theme, on a fictional four-sheet set (e2e/cv-suite-set.py),
// with each trade's own schedule or legend open below the plan.
//
//   (a) Doors    the free open-source Doors suite on A101, the DOOR SCHEDULE (A601) open below
//   (b) Windows  the window model's finds on A101, the WINDOW SCHEDULE (A601) open below
//   (c) Walls    the wall model's runs on A101, the WALL TYPES legend (A501) open below
//
// It starts its own server: e2e/cv-suite-server.py (the real backend/local_server.py, with the paid services' answers
// seeded from the set's seed.json: see that file) on the built frontend (npm --prefix frontend run build).
//
//   node e2e/cv-suite-screens.mjs          screenshots in docs/screens/cv-suite/ (OTP_SHOTS overrides)
//
// Uses the preinstalled Playwright (OTP_PLAYWRIGHT_MODULE, else require('playwright'); OTP_CHROMIUM_PATH for a browser
// of its own). Python: OTP_PYTHON, else python3.
import { spawn, execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";
import assert from "node:assert/strict";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SHOTS = process.env.OTP_SHOTS || path.join(ROOT, "docs", "screens", "cv-suite");
const PY = process.env.OTP_PYTHON || "python3";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");
fs.mkdirSync(SHOTS, { recursive: true });

const work = fs.mkdtempSync(path.join(tmpdir(), "cv-suite-"));
const setDir = path.join(work, "set");
execFileSync(PY, [path.join(ROOT, "e2e", "cv-suite-set.py"), setDir], { stdio: "inherit" });
const seed = JSON.parse(fs.readFileSync(path.join(setDir, "seed.json"), "utf8"));
const pdf = path.join(setDir, seed.name);
const workspace = path.join(work, "ws");
fs.mkdirSync(workspace);
const token = randomBytes(16).toString("hex");
const port = 8790 + Math.floor(Math.random() * 100);
const server = spawn(PY, [path.join(ROOT, "e2e", "cv-suite-server.py"), path.join(setDir, "seed.json"), "--port", String(port)], {
  cwd: path.join(ROOT, "backend"),
  env: { ...process.env, OTP_LOCAL: "1", OTP_REQUIRE_SIGN_IN: "0", OTP_LOCAL_TOKEN: token, SPLINE_WORKSPACE: workspace,
    SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(24).toString("hex"), OTP_MARKETPLACE_OPEN: "1" },
  stdio: ["ignore", "pipe", "pipe"],
});
let log = "";
server.stdout.on("data", (b) => { log += b; });
server.stderr.on("data", (b) => { log += b; });
const base = `http://127.0.0.1:${port}`;
for (let i = 0; ; i++) {
  try { if ((await fetch(base + "/api/health", { headers: { "X-OTP-Local-Token": token } })).status < 500) break; } catch { /* not up yet */ }
  if (i > 120) { console.error(log.slice(-3000)); throw new Error("the server did not start"); }
  await new Promise((r) => setTimeout(r, 500));
}

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: "dark", extraHTTPHeaders: { "X-OTP-Local-Token": token } });
// the "Add Plan Indexer" next-step card, closed as a person closes it (lib/nextStepCard.js dismissLockedCardEverywhere)
await context.addInitScript(() => { try { localStorage.setItem("otp:locked-index-card:any", "1"); } catch { /* none */ } });
const page = await context.newPage();
page.setDefaultTimeout(60000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const api = async (method, url, data) => {
  const r = await context.request[method](base + "/api" + url, data ? { data } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};

try {
  const packages = [
    { id: "doors", label: "Doors, frames & hardware", trade: "doors_windows", suite_id: "doors_windows" },
    { id: "drywall", label: "Drywall & framing", trade: "drywall", suite_id: "drywall" },
  ];
  const pid = (await api("post", "/projects", { name: "Fictional Clinic", work_packages: packages })).id;
  const up = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: seed.name, mimeType: "application/pdf", buffer: fs.readFileSync(pdf) } } });
  assert(up.ok(), await up.text());
  const a = await api("get", `/projects/${pid}/canvas/annotations`);
  const sheets = [seed.name, `${seed.name}#2`, `${seed.name}#3`];
  await api("put", `/projects/${pid}/canvas/annotations`, { ...a, base_rev: a.rev, sheets: sheets.map((id) => ({ sheet_id: id, units_per_px: 1 / 18, scale_origin: { confirmed: true } })), sheet_tabs: sheets });
  // the window and wall models' reads of A101, where the app keeps them (plan_models.cache_path): no model is called
  const store = path.join(workspace, "projects", pid, "index", "plan_models");
  fs.mkdirSync(store, { recursive: true });
  for (const [kind, doc] of Object.entries(seed.reads)) fs.writeFileSync(path.join(store, `${kind}.json`), JSON.stringify(doc));

  const activate = async (id) => {
    const cap = await api("get", `/projects/${pid}/capabilities`);
    await api("put", `/projects/${pid}/work-packages`, { work_packages: packages, active_work_package_id: id, base_version: cap.version ?? cap.work_package_version ?? 0 });
  };
  const open = async () => {
    await page.goto(base + `/projects/${pid}/canvas?sheet=${encodeURIComponent(seed.name)}`);
    await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor();
    // the welcome dialog of a fresh workspace (the seeded account is the server's; this browser has no sign-in of its own)
    const fr = page.getByTestId("first-run");
    if (await fr.count()) { await page.getByTestId("first-run-skip").click(); await fr.waitFor({ state: "detached" }); }
    await page.locator("[data-cv-suite] .ds-summary").waitFor();
  };
  const compare = async () => {
    // the trade's own schedule below the plan (already open when the last suite's schedule is on the same sheet)
    const btn = page.getByRole("button", { name: /^Compare with schedule/ });
    if (await btn.count()) await btn.click();
    await page.locator("[data-reference-pane] [data-reference-suite-rows] rect").first().waitFor();
    await page.waitForTimeout(1500);
    // the plan, refitted to the top half of the split
    await page.getByRole("button", { name: "Fit sheet to view" }).first().click();
  };
  const shot = async (name) => { await page.waitForTimeout(800); await page.screenshot({ path: path.join(SHOTS, name) }); console.log("shot", path.join(SHOTS, name)); };
  const dismissCoach = async () => { const g = page.getByRole("button", { name: "Got it" }); if (await g.count()) await g.click(); };

  // (a) doors
  await activate("doors");
  await open();
  await dismissCoach();
  await page.locator("[data-cv-suite=doors] [data-cv-item]").first().waitFor().catch(() => {});
  await page.waitForSelector("[data-cv-overlay=doors] [data-cv-item]");
  await compare();
  await shot("a-doors-door-schedule.png");

  // (b) windows: the Doors & Windows trade's other suite
  await page.getByRole("group", { name: "Suite" }).getByRole("button", { name: "Windows" }).click();
  await page.locator("[data-cv-suite=windows] .ds-summary").waitFor();
  await page.waitForSelector("[data-cv-overlay=windows] [data-cv-item]");
  await compare();
  await shot("b-windows-window-schedule.png");

  // (c) walls: the drywall trade
  await activate("drywall");
  await open();
  await page.waitForSelector("[data-cv-overlay=walls] [data-cv-item]");
  await compare();
  await shot("c-walls-wall-types.png");
  // (d) a takeoff read with the company's wall model (the Assistant's result card, otp:open-suite): from the Doors trade,
  // no split open, the Walls panel opens with the wall-type legend below the plan
  await activate("doors");
  await open();
  const close = page.getByRole("button", { name: "Close reference" });
  if (await close.count()) await close.click();
  await page.evaluate((projectId) => window.dispatchEvent(new CustomEvent("otp:open-suite", { detail: { projectId, kind: "walls" }, cancelable: true })), pid);
  await page.locator("[data-cv-suite=walls] .ds-summary").waitFor();
  await page.locator("[data-reference-pane] [data-reference-suite-rows] rect").first().waitFor();
  await page.waitForTimeout(1200);
  await shot("d-takeoff-opens-walls.png");
  if (process.env.OTP_PROBE) console.log(await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => { const r = e.getBoundingClientRect(); return r.left > 1200 && r.left < 1220 && r.width > 150 && r.height > 300; }).map((e) => `${e.tagName}.${e.className} ${JSON.stringify(Object.keys(e.dataset))}`).slice(0, 8)));
  if (errors.length) console.error("page errors:", errors);
} finally {
  await browser.close();
  server.kill("SIGTERM");
}
