// Foreman's "Use the practice set" in a brand-new account (P1, first run: the button did nothing, two tries running). A new
// account lands on the blank canvas (/projects/start); Foreman's button there only navigated to the same page. It now loads
// the set exactly as the canvas's own "Try the practice set" button does, and the project opens. Run twice over: once
// from the new-account landing (/projects/start), once from the home page (Projects, "/").
// Every account and company is fictional; the app runs against the fake Kentucky AI platform and a disposable workspace.
//
//   npm --prefix frontend run build && node e2e/practice-set-first-run.mjs
//
// Playwright: OTP_PLAYWRIGHT_MODULE, else require("playwright"). Python: OTP_PYTHON, else python3.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";
import assert from "node:assert/strict";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.OTP_PYTHON || "python3";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");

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

const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
process.env.OTP_LOCAL_TOKEN = randomBytes(24).toString("hex");
await import("./lib/local_token.mjs");
const browser = await chromium.launch();

async function walk(from) {
  const workspace = mkdtempSync(join(tmpdir(), "otp-practice-first-run-"));
  const fake = await start(PY, ["backend/tests/fake_ka_platform.py", "--port", "0", "--no-extensions"], noProxy, /FAKE_KA=(\S+)/);
  const KA = fake.value;
  const app = await start(PY, ["backend/local_server.py", "--port", "0", "--log-level", "warning"], {
    ...noProxy, OTP_LOCAL: "1", OTP_LOCAL_TOKEN: process.env.OTP_LOCAL_TOKEN, SPLINE_WORKSPACE: workspace, KENTUCKY_AI_URL: KA,
    SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
  }, /OTP_LOCAL_PORT=(\d+)/);
  const APP = `http://127.0.0.1:${app.value}`;
  const json = async (method, path, body) => (await fetch(APP + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined })).json();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, extraHTTPHeaders: { "X-OTP-Local-Token": process.env.OTP_LOCAL_TOKEN } });
  try {
    for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }
    if (from === "home") await ctx.addInitScript(() => { try { localStorage.setItem("ot.firstCanvas", "1"); } catch { /* blocked */ } });
    const page = await ctx.newPage();
    await fetch(`${KA}/__test/user?name=pat&allow=1`);
    const { authorize_url } = await json("POST", "/api/account/start", { intent: "signin" });
    const tab = await ctx.newPage();
    await tab.goto(authorize_url); await tab.locator("#continue").click(); await tab.waitForURL(/\/auth\/callback/); await tab.close();

    const bubble = page.locator(".fm-bubble");
    const sayIs = (re, timeout = 20_000) => bubble.locator(".fm-say").filter({ hasText: re }).waitFor({ timeout });
    const btn = (name) => bubble.getByRole("button", { name });
    // a new account lands on the blank canvas, where Foreman asks first what they bid
    await page.goto(APP + "/");
    await bubble.waitFor({ timeout: 20_000 });
    if (from === "start") await page.waitForURL(/\/projects\/start/, { timeout: 20_000 });
    await bubble.locator('[data-guide="fm-trades"]').getByText(/^Drywall/).first().click();
    await btn("That's what I bid").click();
    // "home" goes to Projects first
    if (from === "home") { await page.goto(APP + "/"); await page.waitForURL((u) => u.pathname === "/"); }
    await sayIs(/Let's start with your plans/, 30_000);
    await btn("Use the practice set").click();
    // the set loads on the blank canvas and its project opens, as the canvas's own button does
    await page.waitForURL(/\/projects\/(?!(?:start|new)(?:[/?#]|$))[^/?#]+\/canvas\?sheet=Suite(\+|%20)100(\+|%20)Practice/, { timeout: 60_000 });
    const projects = await json("GET", "/api/projects");
    const list = Array.isArray(projects) ? projects : projects.projects || [];
    assert.equal(list.length, 1, `one project made (${from})`);
    console.log(`  ${from}: practice set loaded into ${new URL(page.url()).pathname}`);
  } finally {
    await ctx.close();
    for (const c of [app.child, fake.child]) { c.removeAllListeners("exit"); const gone = new Promise((r) => c.once("exit", r)); c.kill(); await gone; }
    try { rmSync(workspace, { recursive: true, force: true }); } catch { /* the OS tidies tmp */ }
  }
}

let failed = null;
try {
  await walk("start");
  await walk("home");
} catch (e) { failed = e; } finally { await browser.close(); }
if (failed) { console.error(failed); process.exit(1); }
console.log("practice set first run: ok");
