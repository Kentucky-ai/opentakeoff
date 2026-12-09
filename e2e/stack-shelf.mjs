// The Marketplace tab's Stack Shelf, end to end against the fake Kentucky AI platform (backend/tests/fake_ka_platform.py with its
// stacks catalogue on) and a disposable local server: the offer for an owner, one-click add with a card on file, the card step
// when there is none (it finishes the add by itself once the card is saved), the "Using" band, a member who may not add, and a
// platform that does not serve the catalogue (the built-in Balanced stack). Every account, company and token is fictional.
// Screenshots land in docs/marketplace-upgrade/screenshots/shelf/ (OTP_SHOTS overrides).
//
//   NODE_PATH=$(npm root -g) node e2e/stack-shelf.mjs        (the built frontend: npm --prefix frontend run build; OTP_PYTHON for python)
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createHmac, randomBytes } from "node:crypto";
import assert from "node:assert/strict";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SHOTS = process.env.OTP_SHOTS || join(ROOT, "docs", "marketplace-upgrade", "screenshots", "shelf");
const PY = process.env.OTP_PYTHON || "python3";
const require = createRequire(import.meta.url);
const { chromium } = process.env.OTP_PLAYWRIGHT_MODULE ? await import(process.env.OTP_PLAYWRIGHT_MODULE) : require("playwright");
mkdirSync(SHOTS, { recursive: true });

function start(args, env, marker) {
  const child = spawn(PY, args, { cwd: ROOT, env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  return new Promise((ok, fail) => {
    const timer = setTimeout(() => fail(new Error(`${args.join(" ")} did not start:\n${log.slice(-1500)}`)), 90_000);
    const read = (b) => { log += b.toString(); const m = log.match(marker); if (m) { clearTimeout(timer); ok({ child, value: m[1] }); } };
    child.stdout.on("data", read); child.stderr.on("data", read);
    child.on("exit", (code) => { clearTimeout(timer); fail(new Error(`exited ${code}:\n${log.slice(-1500)}`)); });
  });
}

const noProxy = { NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" };
const TOKEN = randomBytes(24).toString("hex");
const HANDOFF_KEY = randomBytes(32).toString("hex");
const fake = await start(["backend/tests/fake_ka_platform.py", "--port", "0", "--portal-session"], noProxy, /FAKE_KA=(\S+)/);
const KA = fake.value;
const app = await start(["backend/local_server.py", "--port", "0", "--log-level", "warning"], {
  ...noProxy, OTP_LOCAL: "1", OTP_DESKTOP: "0", OTP_REQUIRE_SIGN_IN: "0", OTP_MARKETPLACE_OPEN: "1", OTP_LOCAL_TOKEN: TOKEN,
  OTP_LOCAL_HANDOFF_KEY: HANDOFF_KEY, SPLINE_WORKSPACE: mkdtempSync(join(tmpdir(), "otp-shelf-")),
  KENTUCKY_AI_URL: KA, SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(16).toString("hex"),
}, /OTP_LOCAL_PORT=(\d+)/);
const APP = `http://127.0.0.1:${app.value}`;
function browserUrl() {
  const issuedAt = Math.floor(Date.now() / 1000);
  const nonce = randomBytes(16).toString("hex");
  const signature = createHmac("sha256", Buffer.from(HANDOFF_KEY, "hex"))
    .update(`otp-local-handoff-v1|${app.value}|${issuedAt}|${nonce}`).digest("hex");
  return `${APP}/api/local/session?code=1.${issuedAt}.${nonce}.${signature}&next=%2F`;
}
for (let i = 0; i < 60; i++) { try { if ((await fetch(`${APP}/api/account`, { headers: { "X-OTP-Local-Token": TOKEN } })).status < 500) break; } catch { /* booting */ } await new Promise((r) => setTimeout(r, 500)); }
const ka = (q) => fetch(`${KA}/__test/${q}`).then((r) => r.json());

const browser = await chromium.launch();
let failed = null;
try {
  async function session(user, opts = {}) {
    await ka(`user?name=${user}&allow=1`);
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...opts });
    const page = await ctx.newPage();
    await page.goto(browserUrl());
    await page.request.post(`${APP}/api/account/signout`).catch(() => {});
    await page.goto(`${APP}/`);
    const trigger = (await page.getByTestId("first-run").count()) ? page.getByTestId("first-run").getByRole("button").first() : page.getByTestId("account-chip");
    const [pop] = await Promise.all([ctx.waitForEvent("page"), trigger.click()]);
    await pop.waitForLoadState(); await pop.locator("#continue").click();
    await page.locator('[data-user-menu-button][data-account="signed_in"]').waitFor({ timeout: 30_000 });
    await pop.close().catch(() => {});
    return { ctx, page };
  }
  const shelf = async (page) => { await page.goto(`${APP}/marketplace`); await page.getByTestId("stack-shelf").waitFor({ timeout: 20_000 }); };
  {
    // 0. a platform that does not serve the catalogue: the built-in Balanced stack, never an empty or broken band
    await ka("stacks?on=0&card=1&reset=1");
    let { ctx, page } = await session("olive");
    await shelf(page);
    assert.equal(await page.locator('[data-testid^="stack-"][data-featured="true"]').count(), 1);
    assert.equal(await page.locator("article.sshelf-card").count(), 1, "only the built-in stack");
    await ctx.close();

    // 1. the catalogue: Balanced leads, US-hosted and Most capable beside it, the Indexer's prices stated
    await ka("stacks?on=1&card=1&reset=1");
    ({ ctx, page } = await session("olive"));
    await shelf(page);
    const names = await page.locator(".sshelf-card h3").allInnerTexts();
    assert.deepEqual(names, ["Balanced", "US-hosted", "Most capable"]);
    assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /shelf=off/);
    assert.doesNotMatch(await page.getByTestId("stack-shelf").innerText(), /Most accurate/);
    const text = await page.getByTestId("stack-shelf").innerText();
    assert.match(text, /5¢ a drawing page, 3¢ a spec page, \$2 minimum per upload once at least one page is indexed/);
    assert.match(text, /\$4\.36/);
    await page.screenshot({ path: join(SHOTS, "1-offer-light.png") });

    // 2. no card: Add opens the card step; saving the card on the platform finishes the add by itself
    await ka("stacks?card=0");
    await page.reload(); await page.getByTestId("stack-shelf").waitFor();
    await page.getByTestId("stack-add-balanced").click();
    await page.getByTestId("stack-card-step").waitFor();
    assert.deepEqual((await ka("stacks?")).adds, [], "nothing is added before the card");
    await page.screenshot({ path: join(SHOTS, "3-card-step.png") });
    await page.getByTestId("stack-open-billing").click();
    await page.getByTestId("mk-frame").waitFor();
    assert.match(await page.getByTestId("mk-frame").getAttribute("src"), /shelf=off/, "the platform's own shelf stays out of the pane: one shelf, the app's");
    await ka("stacks?card=1");
    await page.getByTestId("stack-using").waitFor({ timeout: 20_000 });
    assert.deepEqual((await ka("stacks?")).adds, ["balanced"]);
    await page.screenshot({ path: join(SHOTS, "4-using-just-added.png") });
    assert.match(await page.getByTestId("stack-using").innerText(), /Balanced is on/);
    assert.match(await page.getByTestId("stack-using").innerText(), /Schedules/);

    // 3. dismissed, it stays away on the next visit; "Other stacks" opens the rest
    await page.getByRole("button", { name: "Other stacks" }).click();
    await page.getByTestId("stack-us-only").waitFor();
    assert.equal(await page.getByTestId("stack-balanced").getAttribute("data-active"), "true");
    await page.screenshot({ path: join(SHOTS, "5-using-other-stacks.png") });
    await page.getByRole("button", { name: "Hide other stacks" }).click();
    await page.getByRole("button", { name: "Dismiss" }).click();
    await page.reload(); await page.getByTestId("mk-pane").waitFor();
    await page.waitForTimeout(1500);
    assert.equal(await page.getByTestId("stack-shelf").count(), 0, "dismissed: gone");
    await ctx.close();

    // 4. a member who may not add: the buttons are disabled and say who to ask
    await ka("stacks?card=1&reset=1");
    ({ ctx, page } = await session("pat"));
    await shelf(page);
    assert.equal(await page.getByTestId("stack-add-balanced").isDisabled(), true);
    assert.match(await page.getByTestId("stack-shelf").innerText(), /Ask your company owner to add this/);
    await page.screenshot({ path: join(SHOTS, "6-member-cannot-add.png") });
    await ctx.close();

    // 5. signed out: no shelf (the pane carries the sign-in)
    await ka("stacks?reset=1");
    ({ ctx, page } = await session("olive"));
    await page.request.post(`${APP}/api/account/signout`);
    await page.goto(`${APP}/marketplace`); await page.waitForTimeout(2500);
    assert.equal(await page.getByTestId("stack-shelf").count(), 0);
    await ctx.close();
  }
  console.log("stack shelf e2e: all passed");
} catch (e) { failed = e; console.error(e); }
await browser.close();
fake.child.kill(); app.child.kill();
process.exit(failed ? 1 : 0);
