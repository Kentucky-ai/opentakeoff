// The cost library's Items table with the Assistant panel open (the name column is then about 110px wide): every item
// name must show in full, wrapped, never clipped after two lines. Disposable local-mode server (OTP_LOCAL=1); it adds
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
// two fictional items with long names through the import wizard first.
//
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_EVIDENCE=/tmp/shots node e2e/library-narrow-names.mjs
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/library-narrow-names";
fs.mkdirSync(evidence, { recursive: true });
const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "names-")), "long.csv");
fs.writeFileSync(file, 'Item,Description,Unit,Price\nL1,"Pressure-sensitive tile adhesive, 4 gal pail, low VOC, trowel applied",pail,118.00\nL2,"Self-leveling underlayment, 50 lb bag, interior floors under resilient flooring",bag,32.75\nL3,Rubber base 4 in coved,lf,1.40\n');
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const idle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 120000 });
};
try {
  await page.goto(base + "/library", { waitUntil: "networkidle" });
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.isVisible({ timeout: 1500 }).catch(() => false)) await skip.click();
  await page.getByRole("button", { name: "Import price list" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[aria-label="Price list file"]').setInputFiles(file);
  await idle();
  await dialog.getByRole("button", { name: "Check the rows" }).click();
  await idle();
  const coverage = dialog.getByRole("button", { name: "Import without coverage", exact: true }).first();
  if (await coverage.isVisible({ timeout: 1500 }).catch(() => false)) { await coverage.click(); await idle(); }
  const dry = dialog.getByRole("button", { name: "See the dry run" });
  if (await dry.isVisible({ timeout: 1500 }).catch(() => false)) { await dry.click(); await idle(); }
  await dialog.getByRole("button", { name: "Commit import" }).click();
  await idle();
  await page.keyboard.press("Escape");
  await page.goto(base + "/library", { waitUntil: "networkidle" });
  await page.keyboard.press("Control+j");     // the Assistant panel narrows the table
  await page.waitForTimeout(800);
  const names = await page.evaluate(() => [...document.querySelectorAll("textarea.lib-cell-wrap")].map((t) => ({ name: t.value, shown: t.clientHeight, needed: t.scrollHeight, width: t.clientWidth })));
  assert(names.length >= 3, "the items are listed");
  await page.locator(".lib-grid-wrap").screenshot({ path: path.join(evidence, "names-with-assistant-open.png") });
  for (const n of names) assert(n.needed <= n.shown + 1, `"${n.name}" is cut off: ${n.shown}px shown of ${n.needed}px (cell ${n.width}px wide)`);
  assert.deepEqual(errors, [], "no page errors");
  console.log(JSON.stringify({ ok: true, evidence, checked: names.length }));
} finally {
  await browser.close();
}
