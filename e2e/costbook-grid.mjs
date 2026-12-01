// Real backend + compiled frontend. Requires the documented disposable 2000-row tenant.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
// OTP_E2E_OFF_URL: an optional second server on the same workspace with OTP_PREMIUM_COSTBOOK_GRID=0 (rollback control)
const off = process.env.OTP_E2E_OFF_URL || "";
for (const url of [base, off].filter(Boolean)) assert(["127.0.0.1", "localhost"].includes(new URL(url).hostname));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/stage6-browser/evidence";
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
async function login(targetPage, seat, host = base) {
  await targetPage.goto(host);
  await targetPage.getByLabel("Work email").fill(seat.email);
  await targetPage.getByLabel("Password", { exact: true }).fill(seat.password);
  await targetPage.getByRole("checkbox").check();
  await targetPage.getByRole("button", { name: "Sign in", exact: true }).click();
  await targetPage.getByRole("link", { name: "Library", exact: true }).waitFor();
}
const book = async () => { const response = await context.request.get(base + "/api/library/costbook"); assert(response.ok()); return response.json(); };
// Library → Items is the redesign-v2 inline sheet (components/library/ItemsSection.jsx): typing in a cell stages it,
// "Review changes" opens the reviewed diff (costbook grid preview) and "Save N items" commits it (grid commit, one
// batch with Undo). Paging is "Show N more"; many rows change through the selection's bulk bar; many new rows come in
// through the import wizard. The react-data-grid table survives for the other rate lists and the import dry run.
const cell = name => page.getByRole("textbox", { name: `Material for ${name}`, exact: true });
const search = () => page.getByLabel("Search items", { exact: true });
const reviewSheet = page.getByRole("dialog", { name: "Review changes", exact: true });
const unsaved = page.getByText(/^\d+ unsaved changes?$/);
async function edit(name, value) {
  const input = cell(name);
  await input.click(); // focused, the cell shows its raw number
  await input.fill(value);
  await input.press("Enter");
}
async function find(text) { await search().fill(text); await page.getByText(/ shown$/).first().waitFor().catch(() => {}); }
try {
  await login(page, seats[0]);
  await page.goto(base + "/library?tab=cost_items");
  assert.equal((await book()).items.length, 2000);
  // paging: a bounded first page, then Show N more
  await page.getByText("Fictional item 0000", { exact: false }).first().waitFor();
  assert.equal(await page.getByText("Fictional item 0060", { exact: true }).count(), 0);
  await page.getByRole("button", { name: /^Show \d+ more$/ }).click();
  await page.getByRole("textbox", { name: "Material for Fictional item 0060", exact: true }).waitFor();
  // keyboard edit: staged only, then re-edited under a search (stable ids), reviewed before saving
  await edit("Fictional item 0000", "12.5001");
  await unsaved.waitFor();
  assert.equal((await book()).items.find(row => row.id === "item0000").unit_cost, 5);
  await find("Fictional item 0000");
  await edit("Fictional item 0000", "12.5002");
  await page.getByRole("button", { name: "Review changes", exact: true }).click();
  await reviewSheet.getByText("12.50", { exact: false }).first().waitFor();
  const saveOne = reviewSheet.getByRole("button", { name: "Save 1 item", exact: true });
  await saveOne.waitFor();
  await page.screenshot({ path: path.join(evidence, "review-before-apply.png"), animations: "disabled" });
  // a lost commit response: the server saved it; the retry returns the same receipt
  let firstReceipt;
  await page.route("**/api/library/costbook/grid/commit", async route => {
    const result = await route.fetch(); firstReceipt = (await result.json()).receipt; await route.abort();
  });
  await saveOne.click();
  await reviewSheet.getByRole("alert").filter({ hasText: /The result is not confirmed/ }).waitFor();
  assert(firstReceipt, "the commit reached the server");
  assert.equal((await book()).items.find(row => row.id === "item0000").unit_cost, 12.5002);
  await page.unroute("**/api/library/costbook/grid/commit");
  const retry = reviewSheet.getByRole("button", { name: "Retry save", exact: true });
  assert(await retry.isEnabled(), "after a lost commit response the review offers the retry");
  const retried = page.waitForResponse(response => response.url().endsWith("/grid/commit") && response.request().method() === "POST");
  await retry.click();
  const replay = await (await retried).json();
  assert.deepEqual(replay.receipt, firstReceipt); assert.equal(replay.applied, false, "the retry replays, it does not apply twice");
  await reviewSheet.waitFor({ state: "hidden" });
  assert.equal((await book()).items.find(row => row.id === "item0000").unit_cost, 12.5002);

  // 300 rows at once: select them (6 pages of 50) and change their price through the bulk bar's reviewed preview
  await find("");
  for (let i = 0; i < 5; i++) await page.getByRole("button", { name: /^Show \d+ more$/ }).click();
  await page.getByRole("textbox", { name: "Material for Fictional item 0299", exact: true }).waitFor();
  await page.getByLabel("Select all shown items", { exact: true }).check();
  await page.getByText("300 selected", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Change price…", exact: true }).click();
  const bulk = page.getByRole("dialog", { name: "Change the price of 300 items", exact: true });
  await bulk.getByLabel("Percentage change", { exact: true }).fill("50"); // 5 → 7.50 (bulk changes round to the cent)
  await bulk.getByRole("button", { name: "Preview", exact: true }).click();
  await bulk.getByRole("button", { name: /^Apply to \d+$/ }).waitFor();
  assert.equal((await book()).items.filter(row => row.unit_cost === 7.5).length, 0, "the preview changes nothing");
  await bulk.getByRole("button", { name: /^Apply to \d+$/ }).click();
  await bulk.waitFor({ state: "hidden" });
  assert.equal((await book()).items.filter(row => row.unit_cost === 7.5).length, 299, "item0000 had its own 12.5002 price, the other 299 move from 5 to 7.50");
  await page.getByRole("button", { name: "Clear the selection" }).click();

  // invalid cells never reach the server: they are flagged in place and refused at review; Discard restores them
  const before = (await book()).revision;
  for (const n of ["0280", "0281", "0299"]) { await find(`Fictional item ${n}`); await edit(`Fictional item ${n}`, "-1"); }
  await find("Fictional item 0299");
  await page.locator('[aria-invalid="true"]').first().waitFor();
  await page.getByRole("button", { name: "Review changes", exact: true }).click();
  await page.getByText(/cells? need fixing first/).waitFor();
  assert.equal(await reviewSheet.count(), 0);
  assert.equal((await book()).revision, before);
  await page.screenshot({ path: path.join(evidence, "offscreen-errors.png"), animations: "disabled" });
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await page.getByRole("button", { name: "Discard", exact: true }).last().click(); // confirm
  await unsaved.waitFor({ state: "hidden" });
  // stale draft: someone else changes the library before review; the review refuses and keeps the draft
  await find("Fictional item 0001");
  await edit("Fictional item 0001", "10");
  const changed = await context.request.put(base + "/api/library/costbook/items/item1999", { data: { name: "Fictional competing change", unit_cost: 11 } });
  assert(changed.ok());
  await page.getByRole("button", { name: "Review changes", exact: true }).click();
  await reviewSheet.getByText(/costbook changed/).waitFor();
  assert.equal((await book()).items.find(row => row.id === "item0001").unit_cost, 7.5);
  await page.screenshot({ path: path.join(evidence, "stale-draft.png"), animations: "disabled" });
  await reviewSheet.getByRole("button", { name: "Keep editing", exact: true }).click();
  assert.match(await cell("Fictional item 0001").inputValue(), /^\$?10(\.00)?$/, "the draft is kept"); await unsaved.waitFor();

  // 100 new rows: the import wizard's reviewed dry run (the inline sheet adds one item at a time)
  await page.goto(base + "/library?tab=cost_items");
  await page.getByRole("button", { name: "Leave", exact: true }).click().catch(() => {});
  await page.locator(".lib-items").getByRole("button", { name: "Import price list", exact: true }).click();
  const wizard = page.getByRole("dialog", { name: "Import your price list", exact: true });
  await wizard.getByLabel("Price list file", { exact: true }).setInputFiles({ name: "new-rows.csv", mimeType: "text/csv",
    buffer: Buffer.from("Name,Code,Unit,Price\n" + Array.from({ length: 100 }, (_, i) => `Fictional new ${i},N${i},sf,0.125`).join("\n") + "\n") });
  await wizard.getByRole("button", { name: "Check the rows", exact: true }).click();
  const dryRun = wizard.getByRole("button", { name: "See the dry run", exact: true }), commit = wizard.getByRole("button", { name: "Commit import", exact: true });
  await Promise.race([commit.waitFor(), dryRun.waitFor()]);
  if (await dryRun.isVisible()) await dryRun.click();
  await commit.click();
  await wizard.locator(".ciw-foot").getByRole("button", { name: "Done", exact: true }).click();
  assert.equal((await book()).items.filter(row => row.name.startsWith("Fictional new")).length, 100);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + "/library?tab=cost_items");
  const bounds = await page.locator(".lib-grid-wrap").boundingBox();
  assert(bounds.x >= 0 && bounds.width <= 390);
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.screenshot({ path: path.join(evidence, "mobile-grid.png"), animations: "disabled" });
  await page.setViewportSize({ width: 1440, height: 1000 });

  const viewerContext = await browser.newContext();
  const viewer = await viewerContext.newPage();
  await login(viewer, seats[1]); await viewer.goto(base + "/library?tab=cost_items");
  await viewer.getByRole("heading", { name: /Items$/ }).waitFor();
  await viewer.getByRole("table", { name: "Items" }).locator("tbody tr").first().waitFor();
  assert.equal(await viewer.getByRole("textbox", { name: /^Material for / }).count(), 0, "a read-only seat has no editable cells");
  const forbidden = await viewerContext.request.post(base + "/api/library/costbook/grid/preview", { data: { kind: "items", revision: (await book()).revision, changes: [{ id: "item0000", fields: { unit_cost: "999" } }] } });
  assert.equal(forbidden.status(), 403);
  await viewerContext.close();

  if (off) {
    await page.goto(off + "/library?tab=cost_items");
    await page.getByRole("heading", { name: /Items$/ }).waitFor();
    assert.equal(await page.evaluate(() => performance.getEntriesByType('resource').filter(entry => /\/CostbookGrid-[^/]+\.js/.test(entry.name)).length), 0);
    const disabled = await context.request.post(off + "/api/library/costbook/grid/preview", { data: { kind: "items", revision: (await book()).revision, changes: [{ id: "item0000", fields: { unit_cost: "999" } }] } });
    assert.equal(disabled.status(), 404);
  } else console.log("NOTE: OTP_E2E_OFF_URL unset; the grid-OFF rollback control was not run.");
  assert.deepEqual(errors, []);
  console.log("Grid passed: inline keyboard editing, paging, stable filtered IDs, reviewed diff, lost-response retry, 300-row bulk change, invalid cells refused, stale conflict keeps the draft, 100 new rows via import, mobile, read-only seat" + (off ? " and flag OFF." : "."));
} catch (error) {
  await page.screenshot({ path: path.join(evidence, "grid-failure.png"), animations: "disabled" }).catch(() => {});
  throw error;
} finally { await context.close(); await browser.close(); }
