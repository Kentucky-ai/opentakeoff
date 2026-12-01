// the local app pointed at the LIVE platform (app.kentucky-ai.com), signed out: first run, the Marketplace's prices and the
// sign-in hand-off to the live platform's OAuth page. No account is created and nothing is submitted.
import { step, SHOTS } from "./lib.mjs";
import { readFileSync } from "node:fs";
const S = process.env.OTP_E2E_STATE || process.cwd();
const TOKEN = readFileSync(`${S}/local_token`, "utf8").trim();
const APP = "http://127.0.0.1:8767";
const { chromium } = await import("/opt/node-tools/node_modules/playwright/index.mjs");
const ctx = await chromium.launchPersistentContext(`${S}/profile-live`, { viewport: { width: 1440, height: 900 }, extraHTTPHeaders: { "X-OTP-Local-Token": TOKEN } });
const page = ctx.pages()[0] || await ctx.newPage();
await page.goto(`${APP}/api/local/session?token=${TOKEN}`);
await page.goto(APP + "/");
const fr = page.getByTestId("first-run"); await fr.waitFor({ timeout: 60000 });
await page.screenshot({ path: `${SHOTS}/p3-01-first-run-live.png` });
const [signin] = await Promise.all([ctx.waitForEvent("page"), fr.getByRole("button", { name: "Sign in with Kentucky AI" }).click()]);
await signin.waitForLoadState().catch(() => {});
await signin.waitForTimeout(3000);
step("sign-in opened: " + signin.url().replace(/(code_challenge|state)=[^&]+/g, "$1=…").slice(0, 220));
step("page title: " + await signin.title());
await signin.screenshot({ path: `${SHOTS}/p3-02-live-sign-in.png` });
await signin.close();
// create an account: the platform's own sign-up (prompt=create) — opened, not submitted
const [create] = await Promise.all([ctx.waitForEvent("page"), fr.getByRole("button", { name: "Create an account" }).click()]);
await create.waitForLoadState().catch(() => {}); await create.waitForTimeout(3000);
step("create account opened: " + create.url().slice(0, 120) + " | " + await create.title());
await create.screenshot({ path: `${SHOTS}/p3-03-live-create-account.png` });
await create.close();
await page.goto(APP + "/marketplace"); await page.waitForTimeout(4000);
await page.screenshot({ path: `${SHOTS}/p3-04-marketplace-signed-out-live.png` });
step("marketplace text: " + (await page.locator("main").innerText().catch(() => "")).replace(/\s+/g, " ").slice(0, 300));
await ctx.close();
