// Screenshots of the onboarding pieces (2026-12-02): the sample project's recorded, cited Assistant answers, a citation
// opened on the sheet, the add-a-card card with "first plan set on us", and a teammate's "Ask the owner".
// Run from the repo root: node e2e/onboarding-sample-shots.mjs  (OTP_E2E_SHOTS: where the PNGs go)
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { randomBytes } from "node:crypto";

const require = createRequire(import.meta.url);
const ROOT = resolve(new URL("..", import.meta.url).pathname);
const PY = process.env.OTP_PYTHON || "python3";
const SHOTS = process.env.OTP_E2E_SHOTS || join(ROOT, "e2e-shots", "onboarding");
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

const workspace = mkdtempSync(join(tmpdir(), "otp-onboarding-"));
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

const browser = await chromium.launch();
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }
  await fetch(`${KA}/__test/stacks?on=1&card=0&free=1`);
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2,
    extraHTTPHeaders: { "X-OTP-Local-Token": process.env.OTP_LOCAL_TOKEN } });
  await ctx.addInitScript(() => { try { localStorage.setItem("spline_tour_seen", "1"); } catch { /* storage blocked */ } });
  const page = await ctx.newPage();
  const signIn = async (who) => {
    await fetch(`${KA}/__test/user?name=${who}&allow=1`);
    const terms = await json("GET", "/api/account/terms");   // the Terms box (ka_terms.py) comes before sign-in
    await json("POST", "/api/account/terms/accept", { terms_version: terms.terms_version, privacy_version: terms.privacy_version });
    const { authorize_url } = await json("POST", "/api/account/start", { intent: "signin" });
    const tab = await ctx.newPage();
    await tab.goto(authorize_url);
    await tab.locator("#continue").click();
    await tab.waitForURL(/\/auth\/callback/);
    await tab.close();
  };
  await signIn("olive");
  await json("POST", "/api/settings", { trades_in_scope: ["flooring"] });
  const made = await json("POST", "/api/demo/reset");
  if (!made.ok) throw new Error("no sample: " + JSON.stringify(made));

  // 1. the sample project, its Assistant open on the recorded answers
  await page.goto(APP + "/projects/demo-tour");
  await page.waitForTimeout(3000);
  const launcher = page.locator('[data-tour="assistant"]');
  if (await launcher.count()) await launcher.click();
  await page.getByTestId("assistant-sample-banner").waitFor({ timeout: 30_000 });
  await page.getByText("What's on the takeoff").first().waitFor({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: join(SHOTS, "01-sample-assistant.png") });

  // 2. a citation opened: the source on the sheet
  const cite = page.locator(".as-cite-inline").first();
  if (await cite.count()) {
    await cite.click();
    await page.waitForTimeout(2500);
    await page.screenshot({ path: join(SHOTS, "02-citation-on-the-sheet.png") });
  }

  // 3. the owner on their own work, no card yet: the add-a-card card with "first plan set on us"
  const openPanel = async (ready) => {
    for (let i = 0; i < 3 && !(await ready.isVisible().catch(() => false)); i++) {
      const l = page.locator('[data-tour="assistant"]');
      if (await l.isVisible().catch(() => false)) await l.click();
      await page.waitForTimeout(1500);
    }
    await ready.waitFor({ timeout: 20_000 }).catch(async (e) => { await page.screenshot({ path: join(SHOTS, "zz-debug.png") }); throw e; });
  };
  await page.goto(APP + "/library");   // the Assistant runs on a project or the Library
  await page.waitForTimeout(2000);
  await openPanel(page.getByTestId("assistant-needs-card"));
  await page.waitForTimeout(800);
  await page.screenshot({ path: join(SHOTS, "03-add-a-card-first-set-free.png") });

  // 4. a teammate (pat, a member) who may not add the card: "Ask Olive Owner to add a card", then sent
  await json("POST", "/api/account/signout");
  await signIn("pat");
  await page.goto(APP + "/library");   // the Assistant runs on a project or the Library
  await page.waitForTimeout(2000);
  const ask = page.getByTestId("ask-owner").first();   // the card and the composer both offer it
  await openPanel(ask);
  await page.waitForTimeout(600);
  await page.screenshot({ path: join(SHOTS, "04-ask-the-owner.png") });
  await ask.click();
  await page.getByTestId("ask-owner-sent").waitFor({ timeout: 10_000 });
  await page.screenshot({ path: join(SHOTS, "05-ask-the-owner-sent.png") });
  console.log("SHOTS=" + SHOTS);
} finally {
  await browser.close();
  app.child.kill();
  fake.child.kill();
}
