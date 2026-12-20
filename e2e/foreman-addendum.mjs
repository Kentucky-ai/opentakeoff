// Foreman's "Addendum in" mission (revisions plan 1.5): record → pair → compare → carry, on the fictional clinic fixtures
// (e2e/revision_fixtures.py), against the fake Kentucky AI platform (backend/tests/fake_ka_platform.py: no guide
// endpoints, so the app's shipped flow runs, as e2e/foreman-guide.mjs). Every account and company is fictional.
//
//   OTP_PYTHON=<backend python> [OTP_REVISION_FX=<dir>] [OTP_E2E_WIDTH=1280] [OTP_REVISION_SHOTS=/tmp/fm-add] \
//   [FM_KA_PORT=0 FM_APP_PORT=0] node e2e/foreman-addendum.mjs        (needs the built app in backend/static)
//
// Part A, signed out: the guide is off, and the Addenda screen and the sidebar's Setup guide say so in ONE line ("The
// guide needs a free Kentucky AI account.") instead of silence. Part B, signed in: the mission is offered on the Addenda
// screen, walks the four steps as the person does each one (no step moves on by itself), and ends on "Nothing is
// acknowledged until you say so"; the acknowledgement list is exactly what recording left (the mission ticks nothing).
// Part C: an upload that re-issues sheets (the app's ot:revision-detected event) offers the same mission.
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";
import assert from "node:assert/strict";
import { connect, fx, sheetId, until } from "./lib/revisionApp.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.OTP_PYTHON || "python3";
const width = Number(process.env.OTP_E2E_WIDTH || 1280);
const viewport = { width, height: width >= 1600 ? 1000 : 800 };

function start(cmd, args, env, marker) {
  const child = spawn(cmd, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error(`${args.join(" ")} did not start:\n${log.slice(-2000)}`)), 120_000);
    const read = (b) => { log += b.toString(); const m = log.match(marker); if (m) { clearTimeout(timer); ok({ child, value: m[1] }); } };
    child.stdout.on("data", read); child.stderr.on("data", read);
    child.on("exit", (code) => { clearTimeout(timer); fail(new Error(`exited ${code}:\n${log.slice(-2000)}`)); });
  });
}

fx("clinic_bid_set.pdf");                                    // make the fixtures first (OTP_REVISION_FX or a temp dir)
const workspace = mkdtempSync(join(tmpdir(), "otp-foreman-addendum-"));
const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
const fake = await start(PY, ["backend/tests/fake_ka_platform.py", "--port", process.env.FM_KA_PORT || "0", "--no-extensions"], noProxy, /FAKE_KA=(\S+)/);
const KA = fake.value;
const token = randomBytes(24).toString("hex");
process.env.OTP_LOCAL_TOKEN = token;
await import("./lib/local_token.mjs");                       // node's fetch toward the app carries the token
const server = await start(PY, ["backend/local_server.py", "--port", process.env.FM_APP_PORT || "0", "--log-level", "warning"], {
  ...noProxy, OTP_LOCAL: "1", OTP_REQUIRE_SIGN_IN: "0", OTP_LOCAL_TOKEN: token, SPLINE_WORKSPACE: workspace, KENTUCKY_AI_URL: KA,
  SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
}, /OTP_LOCAL_PORT=(\d+)/);
const base = `http://127.0.0.1:${server.value}`;
const json = async (method, path, body) => (await fetch(base + path, { method, headers: body ? { "Content-Type": "application/json" } : {},
  body: body ? JSON.stringify(body) : undefined })).json();
for (let i = 0; i < 120; i++) { try { if ((await fetch(`${base}/api/health`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }

const BID = "clinic_bid_set.pdf", ADD = "addendum_01.pdf";
// first sign-in's own missions (company basics, first win) are done: this run is about the addendum
// (once: an init script runs on every page load, and must not wipe the mission that is running)
const guideDone = { fn: (now) => { try { if (!localStorage.getItem("otp:guide:v1")) localStorage.setItem("otp:guide:v1", JSON.stringify({ m: { company_basics: { done: now }, first_win: { done: now } }, savedAt: now })); } catch { /* blocked */ } }, arg: Date.now() };
let failed = null;
const apps = [];
try {
  // ── A. signed out: one line, never silence ──────────────────────────────────────────────────────────────────────────
  const a = await connect({ base, token, viewport, shots: process.env.OTP_REVISION_SHOTS });
  apps.push(a);
  assert.equal((await json("GET", "/api/guide/flow?lang=en")).reason, "signed_out");
  const pid = await a.createProject("Maple Street Clinic", [fx(BID), fx(ADD)]);
  await a.openAddenda(pid);
  const offLine = a.page.locator("[data-guide-off]");
  await offLine.waitFor({ timeout: 15000 });
  assert.match(await offLine.innerText(), /The guide needs a free Kentucky AI account\./);
  await a.shot(`fm-${width}-A1-signed-out-addenda`);
  await offLine.getByRole("button", { name: "Close" }).click();
  await a.page.getByText("Setup guide").first().click();                 // asked for: said again
  await offLine.waitFor({ timeout: 5000 });
  a.clean();
  await a.close();

  // ── B. signed in: the mission on the Addenda screen ─────────────────────────────────────────────────────────────────
  await fetch(`${KA}/__test/user?name=olive&allow=1`);
  const { authorize_url } = await json("POST", "/api/account/start", { intent: "signin" });
  const b = await connect({ base, token, viewport, shots: process.env.OTP_REVISION_SHOTS, init: guideDone });
  apps.push(b);
  const tab = await b.context.newPage();
  await tab.goto(authorize_url); await tab.locator("#continue").click(); await tab.waitForURL(/\/auth\/callback/); await tab.close();
  const flow = await json("GET", "/api/guide/flow?lang=en");
  assert.equal(flow.enabled, true, "the guide runs signed in");
  assert.ok(flow.flow.missions.some((m) => m.id === "addendum_in"), "the shipped flow has the mission");
  const page = b.page;
  const bubble = page.locator(".fm-bubble");
  const sayIs = (re, timeout = 30_000) => bubble.locator(".fm-say").filter({ hasText: re }).waitFor({ timeout });
  await b.openAddenda(pid);
  const chip = page.locator(".fm-chip");
  await chip.filter({ hasText: /An addendum in\?/ }).waitFor({ timeout: 30_000 });
  await b.shot(`fm-${width}-B1-offered`);
  await chip.getByRole("button", { name: "Show me" }).click();
  await sayIs(/Record it first/);
  await b.shot(`fm-${width}-B2-record`);
  const rec = await b.recordUI(pid, { number: "1", date: "2026-11-16", files: [ADD] });
  const acknowledged = (await b.ok("get", `/api/projects/${pid}/addenda`)).acknowledged;
  await sayIs(/Pair each page/);
  await b.shot(`fm-${width}-B3-pair`);
  await b.pairUI(sheetId(ADD, 2), sheetId(BID, 3));                      // A2.1 (Add 1) replaces bid A2.1
  await sayIs(/Open a re-issued sheet and press Compare/);
  await b.shot(`fm-${width}-B4-compare-step`);
  await b.openSheet(pid, sheetId(ADD, 2));
  await page.locator('[data-guide="revision-compare"]').click({ timeout: 60_000 });
  await page.getByRole("dialog", { name: "Compare revisions" }).locator(".rvo-list button").first().waitFor({ timeout: 90_000 });
  await b.shot(`fm-${width}-B5-compared`);
  // Foreman steps aside while the Compare dialog is open; closed, he says the last step
  await page.getByRole("dialog", { name: "Compare revisions" }).getByRole("button", { name: /Close/ }).click();
  await sayIs(/Carry takeoffs forward/);
  assert.match(await bubble.innerText(), /Nothing is acknowledged until you say so/);
  await b.shot(`fm-${width}-B6-carry-step`);
  await b.openAddenda(pid);
  await page.locator(`[data-addendum="${rec.id}"] [data-guide="addendum-carry"]`).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60_000 });
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg.getByRole("status").waitFor({ timeout: 120_000 });
  await dlg.getByRole("button", { name: "Done" }).click();
  const st = await until(async () => {
    const v = await page.evaluate(() => JSON.parse(localStorage.getItem("otp:guide:v1") || "{}"));
    return v.m?.addendum_in?.done ? v : null;
  }, "the mission is done", 30_000);
  assert.ok(st.m.addendum_in.done && !st.run, "the mission ended");
  assert.deepEqual((await b.ok("get", `/api/projects/${pid}/addenda`)).acknowledged, acknowledged, "the mission acknowledged nothing");
  await b.shot(`fm-${width}-B7-done`);
  b.clean([/\/api\/guide\//]);
  await b.close();

  // ── C. an upload that re-issues sheets offers it too (the app's ot:revision-detected) ───────────────────────────────
  const c = await connect({ base, token, viewport, shots: process.env.OTP_REVISION_SHOTS, init: guideDone });
  apps.push(c);
  const pid2 = await c.createProject("Maple Street Clinic 2", [fx(BID)]);
  await c.openDocuments(pid2, "Plan set");
  await c.page.waitForTimeout(1500);
  await c.page.evaluate(() => window.dispatchEvent(new CustomEvent("ot:revision-detected", { detail: { files: ["addendum_02.pdf"] } })));
  await c.page.locator(".fm-chip").filter({ hasText: /re-issue sheets you already have/ }).waitFor({ timeout: 30_000 });
  await c.shot(`fm-${width}-C1-detected-offer`);
  c.clean([/\/api\/guide\//]);
  await c.close();
  console.log(`foreman-addendum: ok at ${width} px`);
} catch (e) {
  failed = e;
  for (const x of apps) {
    await x.shot?.("fm-failure").catch(() => {});
    console.error("guide state:", await x.page?.evaluate(() => localStorage.getItem("otp:guide:v1")).catch(() => ""));
  }
} finally {
  for (const x of apps) await x.close().catch(() => {});
  server.child.kill("SIGTERM"); fake.child.kill("SIGTERM");
}
if (failed) { console.error(failed); process.exit(1); }
