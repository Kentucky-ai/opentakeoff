// Actual browser/API import checks against a disposable, fictional local tenant.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local tenant only");
// OTP_E2E_WAGE_FILE: a fictional wage workbook with a cover sheet and a "Wages" sheet whose header is row 2
// (scripts/premium_stages/legacy_browser_fixtures.py writes one as wages.ods).
assert(process.env.OTP_E2E_SEATS_FILE && process.env.OTP_E2E_WAGE_FILE, "Set synthetic seat and workbook fixture paths");
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE))[0];
const evidence = process.env.OTP_E2E_EVIDENCE || path.dirname(process.env.OTP_E2E_SEATS_FILE);
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage(), errors = [];
page.on("pageerror", e => errors.push(e.message));
const book = async () => { const response = await context.request.get(base + "/api/library/costbook"); assert(response.ok(), await response.text()); return response.json(); };
// The Library's import is a wizard now (Source → Columns → Check → Dry run → Done) in one dialog per list.
let dialog = page.getByRole("dialog", { name: /^Import your / });
const commit = () => dialog.getByRole("button", { name: "Commit import", exact: true });
async function openImport(list, file, kindWords) {
  const scope = list ? page.getByRole("region", { name: list, exact: true }) : page.locator(".lib-items");
  await scope.getByRole("button", { name: list ? "Import" : "Import price list", exact: true }).click();
  dialog = page.getByRole("dialog", { name: `Import your ${kindWords}`, exact: true });
  await dialog.getByLabel("Price list file", { exact: true }).setInputFiles(file);
}
const sourceField = name => dialog.locator("label.ciw-field", { hasText: name }).locator("select, input");
async function toDryRun() {
  await dialog.getByRole("button", { name: "Check the rows", exact: true }).click();
  // a Check step opens when rows were flagged (a gallon priced without coverage); every group here already has its
  // default choice, so the estimator goes on to the dry run
  const dryRun = dialog.getByRole("button", { name: "See the dry run", exact: true });
  await Promise.race([commit().waitFor(), dryRun.waitFor()]);
  if (await dryRun.isVisible()) await dryRun.click();
  await commit().waitFor();
}
async function commitAndClose() {
  await commit().click();
  await dialog.locator(".ciw-foot").getByRole("button", { name: "Done", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
}
async function gridEdit(name, column, value) {
  await dialog.getByRole("button", { name: "Edit these rows in a table", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "Edit costbook table", exact: true });
  const grid = editor.getByRole("grid", { name: "Costbook draft cells" });
  const col = async label => grid.getByRole("columnheader", { name: label, exact: true }).getAttribute("aria-colindex");
  const cell = async label => grid.getByRole("row").filter({ hasText: name }).locator(`[role="gridcell"][aria-colindex="${await col(label)}"]`);
  // percent rates: the workbook's 25 % burden cell is read as 25, not 0.25
  assert.equal((await (await cell("Burden %")).innerText()).trim(), "25");
  await (await cell(column)).click();
  await page.keyboard.press("Enter");
  await editor.getByRole("textbox", { name: `${column} for ${name}` }).fill(value);
  await page.keyboard.press("Enter");
  await editor.getByRole("button", { name: "Review changes", exact: true }).click();
  return editor;
}
try {
  await page.goto(base);
  await page.getByLabel("Work email").fill(seat.email);
  await page.getByLabel("Password", { exact: true }).fill(seat.password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("link", { name: "Library", exact: true }).waitFor();
  await page.goto(base + "/library?tab=labor_crews");
  await page.keyboard.press("Escape");
  await openImport("Labor classes", process.env.OTP_E2E_WAGE_FILE, "labor rates");
  // The cover sheet is not a rate table. Worksheet discovery still works and
  // exposes a recoverable selection instead of losing the uploaded workbook.
  await dialog.getByRole("alert").filter({ hasText: "import contains no data rows" }).waitFor();
  await sourceField("Worksheet").selectOption("Wages");
  await sourceField("Header row").fill("2");
  await dialog.getByRole("button", { name: "Read the columns", exact: true }).click();
  await toDryRun();
  assert.equal((await book()).labor_classes.length, 0, "preview must not create a rate");
  assert(await commit().isEnabled());
  // the dry run must show the loaded hourly rate the server previews (20 × 1.25 + 2)
  await dialog.getByText("$27.00", { exact: true }).waitFor();
  // a changed source goes back through Read the columns: no commit is offered from the Source step
  await dialog.getByRole("button", { name: /Source/ }).click();
  await sourceField("Header row").fill("1");
  assert.equal(await commit().count(), 0, "changed source requires a fresh preview");
  await sourceField("Header row").fill("2");
  await dialog.getByRole("button", { name: "Read the columns", exact: true }).click();
  await toDryRun();
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "wage-worksheet-preview.png") });
  const correction = await gridEdit("Fictional installer", "Base wage / hour", "21");
  await correction.getByText("28.25", { exact: true }).waitFor();
  assert.equal((await book()).labor_classes.length, 0, "editing a preview must not write a live wage");
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "wage-correction-preview.png") });
  await correction.getByRole("button", { name: "Apply reviewed changes", exact: true }).click();
  await correction.waitFor({ state: "hidden" });
  await dialog.locator(".ciw-foot").getByRole("button", { name: "Done", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  assert.equal((await book()).labor_classes[0].loaded_rate, 28.25);

  await openImport("Labor classes", { name: "wages.tsv", mimeType: "text/tab-separated-values", buffer: Buffer.from("Name\tBase wage\nFictional installer\t24\n") }, "labor rates");
  await toDryRun();
  assert.equal((await book()).labor_classes[0].base_wage, 21);
  await commitAndClose();
  const updated = (await book()).labor_classes[0];
  assert.equal(updated.loaded_rate, 32); assert.equal(updated.burden_pct, 25); assert.equal(updated.fringe, 2);
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "wage-library-updated.png") });

  await page.goto(base + "/library?tab=cost_items");
  await openImport("", { name: "ambiguous.csv", mimeType: "text/csv", buffer: Buffer.from("Name,Unit,Price,Cost\nFictional coating,gal,5,50\n") }, "price list");
  const unitPrice = dialog.getByLabel("Column for Unit price (one price)", { exact: true });
  await unitPrice.waitFor();
  // competing price columns must never auto-select a rate
  for (const field of ["Unit price (one price)", "Material price", "Labor price"])
    if (await dialog.getByLabel(`Column for ${field}`, { exact: true }).count())
      assert.equal(await dialog.getByLabel(`Column for ${field}`, { exact: true }).inputValue(), "", `${field} was auto-selected`);
  await unitPrice.selectOption("Price");
  await dialog.getByText("Not imported: Cost.", { exact: false }).waitFor();
  await toDryRun();
  await commitAndClose();
  assert.equal((await book()).items[0].unit_cost, 5);

  await openImport("", { name: "rates.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify([{ name: "Fictional coating", unit_cost: 6 }])) }, "price list");
  await toDryRun();
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "json-rate-preview.png") });
  await commitAndClose();
  assert.equal((await book()).items.length, 1); assert.equal((await book()).items[0].unit_cost, 6); assert.equal((await book()).items[0].unit, "gal");
  // committed imports remain editable in the Library: the Items grid's cell, reviewed and saved
  const cell = page.getByRole("textbox", { name: "Material for Fictional coating", exact: true });
  await cell.click(); // focus first: the focused cell shows its raw number in place of the formatted price
  await cell.fill("7");
  await page.getByRole("button", { name: "Review changes", exact: true }).click();
  await page.getByRole("button", { name: "Save 1 item", exact: true }).click();
  await page.getByText(/unsaved change/).waitFor({ state: "hidden" });
  assert.equal((await book()).items[0].unit_cost, 7, "committed imports remain editable in the Library");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + "/library?tab=labor_crews");
  await openImport("Labor classes", { name: "mobile-wages.csv", mimeType: "text/csv", buffer: Buffer.from("Name,Base wage\nFictional installer,25\n") }, "labor rates");
  await toDryRun();
  const bounds = await dialog.boundingBox();
  assert(bounds.x >= 0 && bounds.x + bounds.width <= 390, "preview must fit a narrow viewport");
  assert(bounds.height <= 844, "preview actions must stay within the viewport");
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "mobile-import-preview.png") });
  await dialog.getByRole("button", { name: "Close import", exact: true }).click();
  await page.getByRole("button", { name: "Leave", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  assert.equal((await book()).labor_classes[0].base_wage, 24, "cancelled mobile preview must not alter saved wages");
  assert.deepEqual(errors, []);
  console.log("Estimating imports: worksheet recovery, percent rates, reviewed corrections before commit, TSV wage patch, ambiguous columns, JSON updates and Library edits passed");
} catch (error) {
  await page.screenshot({ animations: "disabled", path: path.join(evidence, "import-failure.png") });
  console.error((await page.locator("body").innerText()).slice(-2500));
  throw error;
} finally {
  await browser.close();
}
