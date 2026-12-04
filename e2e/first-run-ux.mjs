// First run, signed in to Kentucky AI (founder test 2026-11-25), in a real browser against the fake Kentucky AI platform
// (backend/tests/fake_ka_platform.py) and a disposable local server (OTP_LOCAL=1). Every account and company is fictional.
//
//   1. one company and one person: a workspace on a default name ("Olive's Space") takes the account's company on
//      sign-in; the person row is the account's name and role with the signed-in dot; there is no second account card.
//      A company name the person set is never replaced.
//   2. the empty Projects page leads with New project; plan files chosen or dropped there open the New project form
//      with them in its Plans box, and no project is made until the form is sent.
//   3. the sidebar's nav scrolls under a pinned person row at 1440x900 and 1440x700: Help's items are reachable and
//      never under the footer.
//   4. no sidebar item changes the sidebar's open/collapsed state (Settings used to collapse it).
//
//   npm --prefix frontend run build && node e2e/first-run-ux.mjs
//
// Screenshots: OTP_SHOTS (default docs/screenshots/first-run-ux/). Playwright: OTP_PLAYWRIGHT_MODULE, else require("playwright").
// Python: OTP_PYTHON, else python3.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";
import assert from "node:assert/strict";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SHOTS = process.env.OTP_SHOTS || join(ROOT, "docs", "screenshots", "first-run-ux");
const PY = process.env.OTP_PYTHON || "python3";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");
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

const workspace = mkdtempSync(join(tmpdir(), "otp-first-run-ux-"));
const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
const fake = await start(PY, ["backend/tests/fake_ka_platform.py", "--port", "0", "--no-extensions"], noProxy, /FAKE_KA=(\S+)/);
const KA = fake.value;
process.env.OTP_LOCAL_TOKEN = randomBytes(24).toString("hex");
await import("./lib/local_token.mjs");
const app = await start(PY, ["backend/local_server.py", "--port", "0", "--log-level", "warning"], {
  ...noProxy, OTP_LOCAL: "1", OTP_REQUIRE_SIGN_IN: "0", OTP_LOCAL_TOKEN: process.env.OTP_LOCAL_TOKEN, SPLINE_WORKSPACE: workspace, KENTUCKY_AI_URL: KA,
  SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
}, /OTP_LOCAL_PORT=(\d+)/);
const APP = `http://127.0.0.1:${app.value}`;
const json = async (method, path, body) => (await fetch(APP + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined })).json();
const pdf = join(workspace, "A-101 Floor Plan.pdf");
writeFileSync(pdf, "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n");

const browser = await chromium.launch();
const shot = (page, name) => page.screenshot({ path: join(SHOTS, `${name}.png`) });
let failed = null;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  // the tour offer and the first-run company setup are other tests' business
  await ctx.addInitScript(() => { try { localStorage.setItem("spline_tour_seen", "1"); } catch { /* storage blocked */ } });
  const page = await ctx.newPage();
  const signIn = async () => {
    await fetch(`${KA}/__test/user?name=olive&allow=1`);
    const terms = await json("GET", "/api/account/terms");   // the Terms box (ka_terms.py) comes before sign-in
    await json("POST", "/api/account/terms/accept", { terms_version: terms.terms_version, privacy_version: terms.privacy_version });
    const { authorize_url } = await json("POST", "/api/account/start", { intent: "signin" });
    const tab = await ctx.newPage();
    await tab.goto(authorize_url);
    await tab.locator("#continue").click();
    await tab.waitForURL(/\/auth\/callback/);
    await tab.close();
  };
  const foot = page.locator(".ot-side-foot");
  const personRow = foot.locator("[data-user-menu-button]");

  // ── signed out: today's local look (company card, the local seat, "Sign in with Kentucky AI")
  await json("POST", "/api/settings", { company_name: "Olive's Space" });
  await json("POST", "/api/account/skip");
  await page.goto(APP + "/");
  await page.locator('[data-first-project]').waitFor();
  await page.locator(".ot-workspace-name").filter({ hasText: "Olive's Space" }).waitFor();
  await foot.getByTestId("account-chip").filter({ hasText: "Sign in with Kentucky AI" }).waitFor();
  assert.match(await personRow.innerText(), /Local estimator\s+Admin/);

  // ── 1. sign in: the default company name becomes the account's company; one person row
  await signIn();
  await page.goto(APP + "/");
  await page.locator(".ot-workspace-name").filter({ hasText: "Fictional Floors LLC" }).waitFor({ timeout: 20_000 });
  for (let i = 0; i < 20 && (await json("GET", "/api/settings")).company_name !== "Fictional Floors LLC"; i++) await page.waitForTimeout(250);
  assert.equal((await json("GET", "/api/settings")).company_name, "Fictional Floors LLC", "the adopted company name is saved");
  await personRow.filter({ hasText: "Olive Owner" }).waitFor();
  assert.match(await personRow.innerText(), /Olive Owner\s+Owner/);
  assert.equal(await personRow.getAttribute("data-account"), "signed_in");
  assert.equal(await personRow.locator(".ot-ka-dot").count(), 1, "the signed-in dot is on the person row");
  assert.equal(await foot.getByTestId("account-chip").count(), 0, "no second account card");
  assert.doesNotMatch(await page.locator(".ot-sidebar").innerText(), /Local estimator/);
  // the person row's menu keeps the account and sign out
  await personRow.click();
  const menu = page.getByRole("menu", { name: "Account" });
  await menu.getByRole("menuitem", { name: "Kentucky AI account" }).waitFor();
  await menu.getByRole("menuitem", { name: "Sign out" }).waitFor();
  assert.match(await menu.innerText(), /Kentucky AI · Fictional Floors LLC/);
  await page.waitForTimeout(400);   // the menu's fade-in
  await shot(page, "01-signed-in-menu-1440x900");
  await page.keyboard.press("Escape");

  // ── 2. the empty Projects page: New project leads; chosen plan files open the form with them in Plans
  const empty = page.locator("[data-first-project]");
  const primary = empty.locator(".ot-btn-primary");
  assert.equal((await primary.innerText()).trim(), "New project");
  assert.equal(await primary.getAttribute("href"), "/projects/new");
  assert.equal(await empty.getByText("Start without plans").count(), 0);
  await empty.getByRole("button", { name: "Import from OpenTakeoff" }).waitFor();
  await shot(page, "02-empty-projects-1440x900");
  await page.setViewportSize({ width: 1440, height: 700 });
  await shot(page, "02-empty-projects-1440x700");
  await page.setViewportSize({ width: 1440, height: 900 });
  await empty.locator('input[type="file"]').setInputFiles(pdf);
  await page.waitForURL(/\/projects\/new$/);
  const plansBox = page.locator(".np-files");
  await plansBox.getByText("A-101 Floor Plan.pdf").waitFor();
  assert.equal(await page.locator("#np-name").inputValue(), "A-101 Floor Plan", "the name is suggested, and can be changed");
  assert.equal((await json("GET", "/api/projects")).length, 0, "choosing files made no project");
  await shot(page, "03-new-project-with-plans-1440x900");
  // a drop on the empty state does the same
  await page.goto(APP + "/");
  await empty.waitFor();
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File([new Uint8Array([37, 80, 68, 70])], "Harbor Clinic plans.pdf", { type: "application/pdf" }));
    document.querySelector("[data-first-project]").dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
  });
  await page.waitForURL(/\/projects\/new$/);
  await page.locator(".np-files").getByText("Harbor Clinic plans.pdf").waitFor();
  assert.equal((await json("GET", "/api/projects")).length, 0, "dropping files made no project");
  // the New project form makes a project with no plans too (what "Start without plans" did)
  await page.goto(APP + "/projects/new");
  await page.locator("#np-name").fill("No plans yet");
  await page.getByRole("button", { name: "Create project", exact: true }).click();
  await page.waitForURL(/\/projects\/(?!new)[^/]+/);
  assert.equal((await json("GET", "/api/projects")).length, 1);

  // ── 3. the sidebar at a laptop height: the nav scrolls, the person row stays pinned, nothing overlaps
  for (const [w, h] of [[1440, 900], [1440, 700]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.goto(APP + "/");
    await page.locator(".ot-side-scroll").waitFor();
    const m = await page.evaluate(() => {
      const scroll = document.querySelector(".ot-side-scroll"), foot = document.querySelector(".ot-side-foot");
      scroll.scrollTop = scroll.scrollHeight;
      const guide = [...scroll.querySelectorAll(".ot-nav-item")].find((a) => /User guide/.test(a.textContent));
      const s = scroll.getBoundingClientRect(), f = foot.getBoundingClientRect(), g = guide.getBoundingClientRect();
      return { overflowY: getComputedStyle(scroll).overflowY, scrollH: scroll.scrollHeight, clientH: scroll.clientHeight,
        guideBottom: g.bottom, scrollBottom: s.bottom, footTop: f.top, footBottom: f.bottom, vh: innerHeight };
    });
    assert.equal(m.overflowY, "auto", "the nav scrolls");
    assert.ok(m.guideBottom <= m.scrollBottom + 0.5 && m.guideBottom <= m.footTop + 0.5, `User guide is visible above the person row at ${w}x${h}: ${JSON.stringify(m)}`);
    assert.ok(Math.abs(m.footBottom - m.vh) < 1, `the person row is pinned to the bottom at ${w}x${h}`);
    await page.evaluate(() => { document.querySelector(".ot-side-scroll").scrollTop = 0; });
    await shot(page, `04-sidebar-${w}x${h}`);
    await page.evaluate(() => { const s = document.querySelector(".ot-side-scroll"); s.scrollTop = s.scrollHeight; });
    await shot(page, `04-sidebar-${w}x${h}-scrolled`);
  }

  // ── 4. no sidebar item changes the sidebar's open/collapsed state (Settings collapsed it)
  await page.setViewportSize({ width: 1440, height: 900 });
  const railed = () => page.locator("#ot-sidebar").evaluate((el) => el.classList.contains("is-rail"));
  for (const collapsed of [false, true]) {
    await page.goto(APP + "/");
    await page.locator(".ot-side-scroll").waitFor();
    if ((await railed()) !== collapsed) await page.getByRole("button", { name: collapsed ? "Collapse sidebar" : "Expand sidebar" }).click();
    assert.equal(await railed(), collapsed);
    const links = await page.locator(".ot-side-scroll a.ot-nav-item").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
    assert.ok(links.some((h) => h.startsWith("/settings")), "Settings is in the nav");
    for (const href of links) {
      await page.locator(`.ot-side-scroll a.ot-nav-item[href="${href}"]`).click();
      await page.waitForURL((u) => u.pathname === href.split("#")[0]);
      await page.waitForTimeout(150);
      assert.equal(await railed(), collapsed, `clicking ${href} ${collapsed ? "expanded" : "collapsed"} the sidebar`);
    }
    if (!collapsed) { await page.goto(APP + "/settings#company"); await page.locator(".st-nav").waitFor(); await shot(page, "05-settings-sidebar-open-1440x900"); }
  }

  // ── a company name the person set is never replaced: sign out, name it, sign in again
  await json("POST", "/api/account/signout");
  await json("POST", "/api/settings", { company_name: "Harbor Tile & Stone" });
  await signIn();
  await page.goto(APP + "/");
  await page.locator(".ot-side-scroll").waitFor();
  if (await railed()) await page.getByRole("button", { name: "Expand sidebar" }).click();
  await personRow.filter({ hasText: "Olive Owner" }).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(1000);
  await page.locator(".ot-workspace-name").filter({ hasText: "Harbor Tile & Stone" }).waitFor();
  assert.equal((await json("GET", "/api/settings")).company_name, "Harbor Tile & Stone");
  await personRow.filter({ hasText: "Owner · Fictional Floors LLC" }).waitFor({ timeout: 10_000 });   // the account's company, when it differs
  console.log(`first-run UX: one company and one person when signed in, New project from the empty state, the sidebar scrolls and keeps its state (${SHOTS})`);
} catch (e) {
  failed = e;
} finally {
  await browser.close();
  fake.child.kill(); app.child.kill();
  await new Promise((r) => setTimeout(r, 500));   // the server lets go of its files
  try { rmSync(workspace, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* a temp dir */ }
}
if (failed) { console.error(failed); process.exit(1); }
process.exit(0);
