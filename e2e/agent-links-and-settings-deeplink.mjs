// Two things a person meets from their own AI agent's links, in a real browser against a disposable local app:
//  1. the first-run welcome does not cover an approval page (/approvals/...); it appears on the next ordinary page;
//  2. /settings#aa-agent (named in the MCP messages) opens Account & AI and scrolls to "Connect your own AI agent".
// Run: OTP_PYTHON=<python with backend deps> node e2e/agent-links-and-settings-deeplink.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { startLocalApp } from "../mcp/test/harness.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const app = await startLocalApp();
let browser;
try {
  const pid = (await app.person("POST", "/api/projects", { name: "Deep link" })).id;
  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
  const welcome = page.getByTestId("first-run");

  await page.goto(`${app.url}/approvals/${pid}/approval_example`);
  await page.getByTestId("agent-approval").waitFor();
  await page.waitForTimeout(2500);                                   // long enough for the account state to load
  assert.equal(await welcome.count(), 0, "no welcome over an approval page");
  await page.getByRole("link", { name: "Open the project" }).click();   // the next ordinary page
  await welcome.waitFor();
  await page.getByRole("button", { name: "Continue without an account" }).click();
  await welcome.waitFor({ state: "detached" });

  await page.goto(`${app.url}/settings#aa-agent`);
  await page.getByRole("heading", { name: "Connect your own AI agent" }).waitFor();
  assert.equal(await page.locator('[aria-current="page"], [aria-selected="true"]').filter({ hasText: "Account & AI" }).count() > 0, true, "the Account & AI tab is the open one");
  await page.waitForTimeout(800);
  const box = await page.locator("#aa-agent").boundingBox();
  assert.ok(box && box.y >= -5 && box.y < 400, `the section is scrolled into view (top at ${box?.y})`);
  console.log("agent-links-and-settings-deeplink: ok");
} finally {
  await browser?.close(); await app.stop();
}
