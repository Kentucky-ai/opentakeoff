import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { randomBytes } from "node:crypto";

const require = createRequire(import.meta.url);
const ROOT = resolve(new URL("..", import.meta.url).pathname);
const PY = process.env.OTP_PYTHON || "python3";
const SHOTS = process.env.OTP_E2E_SHOTS || join(ROOT, "e2e-shots", "schedules-models");
const { chromium } = require("playwright");
mkdirSync(SHOTS, { recursive: true });

function start(cmd, args, env, marker) {
  const child = spawn(cmd, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error(`${args.join(" ")} did not start:\n${log.slice(-2000)}`)), 90_000);
    const read = (b) => { log += b.toString(); const m = log.match(marker); if (m) { clearTimeout(timer); ok({ child, value: m[1] }); } };
    child.stdout.on("data", read); child.stderr.on("data", read);
    child.on("exit", (code) => { clearTimeout(timer); fail(new Error(`exited ${code}:\n${log.slice(-2000)}`)); });
  });
}

const workspace = mkdtempSync(join(tmpdir(), "otp-schedmodels-"));
const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
const fake = await start(PY, ["backend/tests/fake_ka_platform.py", "--port", "0", "--no-extensions"], noProxy, /FAKE_KA=(\S+)/);
const KA = fake.value;
process.env.OTP_LOCAL_TOKEN = randomBytes(24).toString("hex");
await import("./lib/local_token.mjs");
const app = await start(PY, ["backend/local_server.py", "--port", "0", "--log-level", "warning"], {
  ...noProxy, OTP_LOCAL: "1", OTP_REQUIRE_SIGN_IN: "0", OTP_LOCAL_TOKEN: process.env.OTP_LOCAL_TOKEN, SPLINE_WORKSPACE: workspace, KENTUCKY_AI_URL: KA,
  OTP_MARKETPLACE_OPEN: "1", SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
}, /OTP_LOCAL_PORT=(\d+)/);
const APP = `http://127.0.0.1:${app.value}`;
const json = async (method, path, body) => (await fetch(APP + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined })).json();


// An HVAC estimator on a mechanical sheet (owner 2026-12-02): no Models tab, no doors they never asked for; a model
// takeoff's results open under Schedules; closing and reopening them never blanks the page (React error #300).
const assert = (ok, msg) => { if (!ok) throw new Error("FAILED: " + msg); console.log("ok - " + msg); };
const browser = await chromium.launch();
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }
  await fetch(`${KA}/__test/stacks?on=1&card=1&free=0`);
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1,
    extraHTTPHeaders: { "X-OTP-Local-Token": process.env.OTP_LOCAL_TOKEN } });
  await ctx.addInitScript(() => { try { localStorage.setItem("spline_tour_seen", "1"); } catch { /* storage blocked */ } });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e.message || e)));
  page.on("console", (m) => { if (m.type() === "error" && /Minified React error|Rendered (fewer|more) hooks/.test(m.text())) errors.push(m.text()); });
  await fetch(`${KA}/__test/user?name=olive&allow=1`);
  const terms = await json("GET", "/api/account/terms");   // the Terms box (ka_terms.py) comes before sign-in
    await json("POST", "/api/account/terms/accept", { terms_version: terms.terms_version, privacy_version: terms.privacy_version });
    const { authorize_url } = await json("POST", "/api/account/start", { intent: "signin" });
  const tab = await ctx.newPage(); await tab.goto(authorize_url); await tab.locator("#continue").click(); await tab.waitForURL(/\/auth\/callback/); await tab.close();
  await json("POST", "/api/settings", { trades_in_scope: ["flooring"] });
  const made = await json("POST", "/api/demo/reset");
  if (!made.ok) throw new Error("no sample: " + JSON.stringify(made));
  const blank = () => page.getByText("This page hit an error").count();
  const sheet = encodeURIComponent("Porterville ADU Plan 3 - Public Set.pdf#12");   // A3-111, the MEP plan
  await page.goto(`${APP}/projects/demo-tour/canvas?sheet=${sheet}`);
  await page.locator(".cv-dock").waitFor({ timeout: 60_000 });
  await page.waitForTimeout(4000);
  await page.screenshot({ path: join(SHOTS, "01-hvac-sheet.png") });
  assert(await page.getByTestId("dock-models").count() === 0, "no Models button on the dock");
  assert(await page.locator('.ps-launcher[aria-label="Find with models"]').count() === 0, "no Models launcher on the edge");
  assert(await page.getByText(/^Doors on /).count() === 0, "no doors panel on an HVAC sheet nobody asked about doors on");
  assert(await page.getByText(/doors? (leaves )?ready/i).count() === 0, "no doors ready to price");

  // a model takeoff's result (the Assistant's result card sends otp:open-suite) opens under Schedules
  for (const kind of ["walls", "doors"]) {
    await page.evaluate((k) => window.dispatchEvent(new CustomEvent("otp:open-suite", { detail: { projectId: "demo-tour", kind: k }, cancelable: true })), kind);
    await page.waitForTimeout(2500);
    await page.screenshot({ path: join(SHOTS, `02-${kind}-result-under-schedules.png`) });
    const sched = page.locator(".cv-dock-btn", { hasText: "Schedules" });
    assert(await sched.count() === 1, `${kind}: the dock shows Schedules`);
    assert(await sched.getAttribute("aria-pressed") === "true", `${kind}: Schedules is pressed while the results are open`);
    const others = { walls: ["Doors", "Windows"], doors: ["Windows", "Walls"] }[kind];
    for (const o of others) assert(await page.locator(".cv-switch button", { hasText: o }).count() === 0, `${kind}: no ${o} tab added alongside`);
    for (let i = 0; i < 3; i++) {   // close and reopen: the page never blanks
      await sched.click(); await page.waitForTimeout(800);
      assert(await blank() === 0 && errors.length === 0, `${kind}: close #${i + 1} keeps the page (${errors.join(" | ")})`);
      assert(await sched.getAttribute("aria-pressed") === "false", `${kind}: closed`);
      await sched.click(); await page.waitForTimeout(800);
      assert(await blank() === 0 && errors.length === 0, `${kind}: reopen #${i + 1} keeps the page`);
      assert(await sched.getAttribute("aria-pressed") === "true", `${kind}: reopened`);
    }
    await page.screenshot({ path: join(SHOTS, `03-${kind}-after-close-reopen.png`) });
  }
  // and another sheet after all that: still alive
  await page.goto(`${APP}/projects/demo-tour/canvas?sheet=${encodeURIComponent("Porterville ADU Plan 3 - Public Set.pdf#11")}`);
  await page.locator(".cv-dock").waitFor({ timeout: 60_000 }); await page.waitForTimeout(2500);
  assert(await blank() === 0 && errors.length === 0, "a fresh sheet opens cleanly");
  assert(await page.getByText(/^Doors on /).count() === 0, "no doors panel on a fresh visit");
  console.log("SHOTS=" + SHOTS);
} finally {
  await browser.close();
  app.child.kill();
  fake.child.kill();
}
