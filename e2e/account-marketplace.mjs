// First run -> the Marketplace = the Kentucky AI portal in a pane (an iframe in a browser) -> sign in INSIDE the pane (one login
// signs the app and the portal in) -> add an extension there and watch the feature unlock -> Settings › Account & AI -> the
// pane's other states (not allowed, unreachable, framing refused), light and dark, against the fake Kentucky AI platform
// (backend/tests/fake_ka_platform.py, with its stand-in portal pages) and a disposable local server (OTP_LOCAL=1).
// Every account, company and token is fictional. Screenshots land in docs/screenshots/account/ (OTP_SHOTS overrides).
//
//   node e2e/account-marketplace.mjs
//
// Uses the preinstalled Playwright (OTP_PLAYWRIGHT_MODULE, else require('playwright')) and the built frontend
// (npm --prefix frontend run build). Python: OTP_PYTHON, else python3.
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { randomBytes } from "node:crypto";
import assert from "node:assert/strict";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SHOTS = process.env.OTP_SHOTS || join(ROOT, "docs", "screenshots", "account");
const PY = process.env.OTP_PYTHON || "python3";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");
mkdirSync(SHOTS, { recursive: true });

function start(cmd, args, env, marker) {
  const child = spawn(cmd, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error(`${args.join(" ")} did not start:\n${log.slice(-2000)}`)), 90_000);
    const read = (b) => {
      log += b.toString();
      const m = log.match(marker);
      if (m) { clearTimeout(timer); ok({ child, value: m[1] }); }
    };
    child.stdout.on("data", read); child.stderr.on("data", read);
    child.on("exit", (code) => { clearTimeout(timer); fail(new Error(`exited ${code}:\n${log.slice(-2000)}`)); });
  });
}

const workspace = mkdtempSync(join(tmpdir(), "otp-account-e2e-"));
const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
const fake = await start(PY, ["backend/tests/fake_ka_platform.py", "--port", "0", "--portal-session", "--no-extensions"], noProxy, /FAKE_KA=(\S+)/);
const KA = fake.value;
process.env.OTP_LOCAL_TOKEN = randomBytes(24).toString("hex");   // the server needs it on every call; ./lib/local_token.mjs sends it
await import("./lib/local_token.mjs");
const app = await start(PY, ["backend/local_server.py", "--port", "0", "--log-level", "warning"], {
  ...noProxy, OTP_LOCAL: "1", OTP_REQUIRE_SIGN_IN: "0", OTP_MARKETPLACE_OPEN: "1", OTP_LOCAL_TOKEN: process.env.OTP_LOCAL_TOKEN, SPLINE_WORKSPACE: workspace, KENTUCKY_AI_URL: KA,
  SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
}, /OTP_LOCAL_PORT=(\d+)/);
const APP = `http://127.0.0.1:${app.value}`;

// The app takes no AI key: nothing it shows may ask for one.
function assertNoKeyAsk(text, where) {
  for (const bad of [/Anthropic/i, /sk-ant/i, /your own key/i, /OpenAI-compatible/i, /Ollama/i, /Cerebras/i, /add (the|your|a) key/i, /AI key(?!s)/i, /API key needed/i]) {
    assert.doesNotMatch(text, bad, `${where} shows ${bad}`);
  }
}

const browser = await chromium.launch();
const shot = (page, name) => page.screenshot({ path: join(SHOTS, `${name}.png`) });
const features = async () => (await (await fetch(`${APP}/api/kentucky/extensions`)).json());
const pane = (page) => page.frameLocator('[data-testid="mk-frame"]');
let failed = null;
try {
  const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`)).ok) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }

  // 1. first run (unchanged: the dialog, the setup sheet's services, no key asked anywhere)
  await page.goto(APP + "/");
  const firstRun = page.getByTestId("first-run");
  await firstRun.waitFor();
  await page.locator(".setup-services").getByText("Plan Indexer: 5¢ a drawing page", { exact: false }).waitFor();
  await page.locator(".setup-services").getByText("Sign in to Kentucky AI to use AI features", { exact: false }).waitFor();
  const services = await page.locator(".setup-services").innerText();
  assert.doesNotMatch(services, /an admin adds|AI & data/);
  assertNoKeyAsk(await page.locator("body").innerText(), "first run / setup");
  await shot(page, "01-first-run");

  // 2. Sign in from the first-run dialog opens Kentucky AI's own sign-in TOP-LEVEL (a new tab in a browser, the system
  //    browser in the desktop shell): never an embedded pane, where the platform's sign-in answered a CSRF 403
  //    (launch blocker 2026-11-21). PKCE, the app's loopback callback.
  //    Sign in stays disabled until the Terms box is ticked (TermsAgreement.jsx).
  assert.equal(await firstRun.getByRole("button", { name: "Sign in", exact: true }).isDisabled(), true, "the box comes first");
  await firstRun.getByTestId("terms-agree").check();
  const [signin] = await Promise.all([ctx.waitForEvent("page"),
    firstRun.getByRole("button", { name: "Sign in", exact: true }).click()]);
  await signin.waitForLoadState();
  assert.match(signin.url(), new RegExp("^" + KA.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "/oauth/authorize/"), "Kentucky AI's sign-in opens top-level");
  const q = new URL(signin.url()).searchParams;
  assert.equal(q.get("client_id"), "opentakeoff"); assert.equal(q.get("code_challenge_method"), "S256");
  assert.equal(q.get("redirect_uri"), `${APP}/auth/callback`);
  await shot(signin, "02-top-level-sign-in");

  // 3. one login: Continue -> /auth/callback -> the app moves on by itself (it watches the account), signed in
  await signin.locator("#continue").click();
  // signed in, the sidebar has one person row (the account's name, the signed-in dot) and no separate account card
  await page.locator('[data-user-menu-button][data-account="signed_in"]').filter({ hasText: "Pat Estimator" }).waitFor({ timeout: 30_000 });
  await page.locator(".ot-workspace-name").filter({ hasText: "Fictional Floors LLC" }).waitFor();
  await signin.close();
  assert.equal(await firstRun.count(), 0, "the first-run card is gone once signed in");
  // the Marketplace pane opens the portal already signed in (a one-time portal login link swapped for the app's token)
  await page.goto(APP + "/marketplace");
  await page.getByTestId("mk-frame").waitFor();
  await pane(page).locator("#who").filter({ hasText: "Signed in as Pat Estimator" }).waitFor({ timeout: 30_000 });
  assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /\/ka\/sso\//, "opened through a one-time portal login link");
  const saw = await (await fetch(`${KA}/__test/portal`)).json();
  assert.ok(saw.calls.some((c) => c.portal_session === "/ka/"), "the app swapped its token for the portal login");
  await shot(page, "03-pane-signed-in-light");

  // 4. add an extension IN the portal: the app asks again and the feature unlocks, no restart
  assert.equal((await features()).plan_indexer, false);
  await pane(page).locator("#add-plan-indexer").click();
  await pane(page).locator("#ext-plan-indexer .state").filter({ hasText: "On" }).waitFor();
  for (let i = 0; i < 40 && !(await features()).plan_indexer; i++) await new Promise((r) => setTimeout(r, 500));
  assert.equal((await features()).plan_indexer, true, "the Plan Indexer unlocked without a restart");
  await shot(page, "04-feature-unlocked-light");

  // 5. every way in lands on the portal: a locked feature (want) as a member who can't add shows the platform's own "Ask <owner>"
  //    note and its page; other pages open signed in; "API keys" in Settings; Open in browser
  await page.goto(APP + "/marketplace?want=plan-indexer&feature=schedules");
  await page.getByTestId("mk-ask-owner").waitFor();
  assert.match(await page.getByTestId("mk-ask-owner").innerText(), /Ask Olive Owner to add this\./);
  assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /\/ka\/extensions\/plan-indexer\/$/);
  await shot(page, "04b-ask-owner");
  await page.goto(APP + "/marketplace?want=models");
  await page.getByTestId("mk-frame").waitFor();
  assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /\/ka\/sso\/.*next=%2Fka%2Fmodels%2F/);
  const [external] = await Promise.all([ctx.waitForEvent("page"), page.getByTestId("mk-external").click()]);
  assert.match(external.url(), /\/ka\/sso\//, "Open in browser opens the portal page"); await external.close();
  await page.goto(APP + "/settings#account-ai");
  await page.getByTestId("account-ai").waitFor();
  await page.getByRole("link", { name: "API keys" }).click();
  await page.getByTestId("mk-frame").waitFor();
  assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /next=%2Fka%2Fapi-keys%2F/);

  // 5b. payments stay in the app: the portal's own billing page, with the 3-D Secure challenge in a frame of that page (a stand-in
  //     bank on another origin), renders and completes inside the pane; nothing opens outside
  const before = ctx.pages().length;
  await page.goto(APP + "/marketplace?next=%2Fka%2Fbilling%2F");
  await page.getByTestId("mk-frame").waitFor();
  const bank = pane(page).frameLocator("#threeds");
  await bank.locator("#challenge").filter({ hasText: "3-D Secure challenge" }).waitFor({ timeout: 30_000 });
  await bank.locator("#complete").click();
  await bank.locator("#result").filter({ hasText: "3-D Secure complete" }).waitFor();
  assert.ok((await (await fetch(`${KA}/__test/portal`)).json()).calls.some((c) => c["3ds_completed"]), "the challenge reached the platform from inside the pane");
  assert.equal(ctx.pages().length, before, "no window opened for the payment");
  await shot(page, "04c-billing-3ds-in-pane");

  // 6. Settings › Account & AI (the first tab): who, the company, Sign out, No key needed, the Assistant's model
  await page.goto(APP + "/settings");
  await page.getByTestId("account-ai").waitFor();
  const who = await page.getByTestId("aa-who").innerText();
  assert.match(who, /Pat Estimator/); assert.match(who, /Fictional Floors LLC/); assert.match(who, /No key needed/);
  await page.getByTestId("aa-current").filter({ hasText: "Kentucky AI" }).waitFor();
  assert.equal(await page.getByRole("link", { name: "Subscription & billing" }).count(), 0);
  assert.match(await page.locator(".st-nav-foot").innerText(), /on this computer/);
  await shot(page, "05-settings-account-ai");
  await page.getByTestId("aa-own-agent").scrollIntoViewIfNeeded();
  // plain language first (one card per assistant); the MCP details sit under Advanced
  assert.match(await page.getByTestId("aa-own-agent").innerText(), /charge nothing[\s\S]*Claude Desktop[\s\S]*ChatGPT[\s\S]*Advanced/);
  for (const hash of ["account-ai", "ai", "account"]) {
    await page.goto(`${APP}/settings#${hash}`);
    await page.waitForLoadState("networkidle");
    assertNoKeyAsk(await page.locator("body").innerText(), `settings#${hash}`);
  }

  // 7. dark: the same pane (the portal gets ?theme=dark; the app follows the system)
  const dark = await browser.newContext({ viewport: { width: 1360, height: 860 }, deviceScaleFactor: 2, colorScheme: "dark" });
  const dp = await dark.newPage();
  await dp.goto(APP + "/marketplace");
  await dp.getByTestId("mk-frame").waitFor();
  assert.match(await dp.getByTestId("mk-frame").getAttribute("src"), /theme%3Ddark|theme=dark/);
  await shot(dp, "06-pane-dark");
  await dark.close();

  // 8. the platform refuses to be framed: a clear button that opens the portal in a new tab, never a blank pane
  await fetch(`${KA}/__test/frames?deny=1`);
  await page.goto(APP + "/marketplace");
  await page.getByTestId("mk-frame-blocked").waitFor();
  assert.match(await page.getByTestId("mk-frame-blocked").innerText(), /can't show the Kentucky AI portal inside OpenTakeoff/);
  const [tab] = await Promise.all([ctx.waitForEvent("page"), page.getByTestId("mk-open-portal").click()]);
  assert.ok(tab.url().startsWith(KA + "/ka/"), tab.url()); await tab.close();
  await shot(page, "07-pane-frame-refused");
  await fetch(`${KA}/__test/frames?deny=0`);

  // 9. sign out, then Olive (not on the beta list) signs in in the pane: the platform's own message, the app stays signed out
  await page.goto(`${APP}/settings#account-ai`);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("button", { name: "Sign in with Kentucky AI" }).first().waitFor();
  await fetch(`${KA}/__test/user?name=olive`);
  const [olive] = await Promise.all([ctx.waitForEvent("page"),
    page.getByRole("button", { name: "Sign in with Kentucky AI" }).first().click()]);   // top-level, as in step 2
  await olive.waitForLoadState();
  await olive.locator("#continue").click();
  await olive.waitForLoadState();
  await shot(olive, "08-top-level-not-allowed");
  await olive.close();
  await page.goto(`${APP}/settings#account-ai`);
  await page.getByText("Your account can't use this app yet.").first().waitFor();

  // 10. the platform can't be reached (or the machine is offline): a message and Retry, free features unaffected
  fake.child.kill();
  await new Promise((r) => setTimeout(r, 800));
  await page.goto(APP + "/marketplace");
  await page.getByTestId("mk-unreachable").waitFor({ timeout: 30_000 });
  assert.match(await page.getByTestId("mk-unreachable").innerText(), /Kentucky AI can't be reached\. Everything free still works\./);
  await page.getByTestId("mk-retry").waitFor();
  assert.equal(await page.getByTestId("mk-frame").count(), 0, "no blank frame");
  assert.ok((await fetch(`${APP}/api/projects`)).ok, "everything free still works");
  await shot(page, "09-pane-unreachable");
  console.log(`ok: first run -> top-level sign-in -> Add -> unlock -> Settings -> light/dark, frame refused, not allowed, unreachable; screenshots in ${SHOTS}`);
} catch (error) {
  failed = error;
  for (const pg of browser.contexts().flatMap((c) => c.pages())) {
    try { await pg.screenshot({ path: join(SHOTS, `failure-${Date.now()}.png`) }); console.error("PAGE", pg.url(), (await pg.locator("body").innerText()).slice(0, 1500)); } catch { /* closed */ }
  }
} finally {
  await browser.close();
  app.child.kill(); fake.child.kill();
  rmSync(workspace, { recursive: true, force: true });
}
if (failed) { console.error(failed); process.exit(1); }
