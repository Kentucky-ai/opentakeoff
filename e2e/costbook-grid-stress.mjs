// Real app/tenant stress. Timing includes Playwright input + two frames, not a field-study SLA.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "playwright";
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output = process.env.OTP_STRESS_OUTPUT || "/tmp/stage6-stress.json";
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
try {
  await page.goto(base);
  await page.getByLabel("Work email").fill(seats[0].email); await page.getByLabel("Password", { exact: true }).fill(seats[0].password);
  await page.getByRole("checkbox").check(); await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("link", { name: "Library", exact: true }).waitFor();
  const before = await (await context.request.get(base + "/api/library/costbook")).json();
  assert.equal(before.items.length, 10000);
  // Library → Items is the inline, paged sheet (50 rows a page; cells edit in place and stage until reviewed). The
  // react-data-grid dialog no longer opens for items, so there is no separate "open the grid" step: openGridMs is null.
  const start = performance.now();
  await page.goto(base + "/library?tab=cost_items");
  const table = page.getByRole("table", { name: "Items" });
  await table.getByRole("textbox", { name: "Material for Fictional item 0000", exact: true }).waitFor();
  assert.equal(await table.locator("tbody tr").count(), 50, "the 10,000-row library list stays paged");
  const libraryReadyMs = performance.now() - start;
  const edits = [];
  const cell = table.getByRole("textbox", { name: "Material for Fictional item 0000", exact: true });
  for (let i = 0; i < 20; i++) {
    const start = performance.now();
    await cell.click();
    await cell.fill(`7.${String(i).padStart(2, "0")}`);
    await page.keyboard.press("Enter");
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    edits.push(performance.now() - start);
  }
  await page.getByText("1 unsaved change", { exact: true }).waitFor();
  assert(await table.locator("tbody tr").count() < 100);
  const session = await context.newCDPSession(page); await session.send("Performance.enable");
  const performanceMetrics = await session.send("Performance.getMetrics");
  const nodes = await session.send("Memory.getDOMCounters");
  // leave without saving: Discard the staged cell
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByRole("button", { name: "Discard", exact: true }).last().click();
  await page.getByText(/unsaved change/).waitFor({ state: "hidden" });
  const openGridMs = null;
  const after = await (await context.request.get(base + "/api/library/costbook")).json();
  assert.equal(after.revision, before.revision, "uncommitted stress edits did not save");
  assert.deepEqual(errors, []);
  const sorted = [...edits].sort((a, b) => a - b);
  const result = { rows: 10000, synthetic: true, libraryReadyMs, openGridMs, editCycleP50Ms: sorted[9], editCycleP95Ms: sorted[18], edits,
    jsHeapBytes: performanceMetrics.metrics.find(m => m.name === "JSHeapUsedSize").value, totalAppDomNodes: nodes.nodes,
    method: "Local real app, one load; 20 full automated inline-cell edit cycles (click, type, Enter) including Playwright + two frames; no grid dialog to open for items (openGridMs null); memory is sampled, not a peak or production SLA" };
  fs.writeFileSync(output, JSON.stringify(result, null, 2) + "\n"); console.log(JSON.stringify(result));
} finally { await context.close(); await browser.close(); }
