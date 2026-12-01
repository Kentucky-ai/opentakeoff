import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const directory = process.env.OTP_E2E_FIXTURE_DIR || "/tmp/stage6-browser/fixtures";
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/stage6-browser/evidence";
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
try {
  await page.goto(base);
  await page.getByLabel("Work email").fill(seats[0].email);
  await page.getByLabel("Password", { exact: true }).fill(seats[0].password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("link", { name: "Library", exact: true }).waitFor();
  // Library → Items is now an inline, keyboard-editable grid (the reviewed CostbookGrid dialog opens from the import
  // dry run and the rates lists). Mobile keyboard edit cancellation: type a price, Escape restores it, nothing staged.
  await page.goto(base + "/library?tab=cost_items");
  await page.getByLabel("Search items", { exact: true }).fill("Fictional item 0000");
  const cell = page.getByRole("textbox", { name: "Material for Fictional item 0000", exact: true });
  await cell.click();
  await cell.fill("123.0001");
  await page.getByText("1 unsaved change", { exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await page.getByText(/unsaved change/).waitFor({ state: "hidden" });
  assert.equal(await page.locator("tr[data-staged]").count(), 0);
  assert.notEqual(await cell.inputValue(), "123.0001");
  const bounds = await page.locator(".lib-grid-wrap").boundingBox();
  assert(bounds.width <= 390 && bounds.x >= 0, JSON.stringify(bounds));
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "mobile page scrolls sideways");
  await page.screenshot({ path: path.join(evidence, "mobile-grid-final.png"), animations: "disabled" });
  assert.equal((await (await context.request.get(base + "/api/library/costbook")).json()).items.find(i => i.name === "Fictional item 0000").unit_cost, 5);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + "/library?tab=labor_crews");
  // Labor classes → Import opens the import wizard: Source (worksheet, header row) → Columns → Check → Dry run
  await page.getByRole("region", { name: "Labor classes", exact: true }).getByRole("button", { name: "Import", exact: true }).click();
  const preview = page.getByRole("dialog", { name: "Import your labor rates", exact: true });
  await preview.getByLabel("Price list file", { exact: true }).setInputFiles(path.join(directory, "wages.ods"));
  // the file's first worksheet (a cover) has no rows; the Source step stays open to pick the worksheet and header row
  await preview.getByRole("alert").filter({ hasText: "import contains no data rows" }).waitFor();
  await preview.locator("label.ciw-field", { hasText: "Worksheet" }).locator("select").selectOption("Wages");
  await preview.locator("label.ciw-field", { hasText: "Header row" }).locator("input").fill("2");
  await preview.getByRole("button", { name: "Read the columns", exact: true }).click();
  await preview.getByRole("button", { name: "Check the rows", exact: true }).click();
  await preview.getByText("$27.00", { exact: true }).waitFor();
  const gridDialog = page.getByRole("dialog", { name: "Edit costbook table", exact: true });
  async function correct() {
    await preview.getByRole("button", { name: "Edit these rows in a table", exact: true }).click();
    await gridDialog.waitFor();
    const grid = gridDialog.getByRole("grid", { name: "Costbook draft cells" });
    const index = await grid.getByRole("columnheader", { name: "Base wage / hour", exact: true }).getAttribute("aria-colindex");
    await grid.getByRole("row").filter({ hasText: "Fictional installer" }).locator(`[role="gridcell"][aria-colindex="${index}"]`).click();
    await page.keyboard.press("Enter");
    await gridDialog.getByRole("textbox", { name: "Base wage / hour for Fictional installer" }).fill("21.25");
    await page.keyboard.press("Enter");
    await gridDialog.getByRole("button", { name: "Review changes", exact: true }).focus();
    await page.keyboard.press("Enter");
    await gridDialog.getByText("28.5625", { exact: true }).waitFor();
  }
  await correct();
  assert.equal((await (await context.request.get(base + "/api/library/costbook")).json()).labor_classes.length, 0);
  await gridDialog.getByRole("button", { name: "Back to import", exact: true }).click();
  await preview.getByText("$27.00", { exact: true }).waitFor();
  await correct();
  await page.screenshot({ path: path.join(evidence, "ods-grid-loaded-rate.png"), animations: "disabled" });
  await gridDialog.getByRole("button", { name: "Apply reviewed changes", exact: true }).focus();
  await page.keyboard.press("Enter");
  await gridDialog.waitFor({ state: "hidden" });
  const book = await (await context.request.get(base + "/api/library/costbook")).json();
  assert.equal(book.labor_classes[0].loaded_rate, 28.5625);
  assert.deepEqual(errors, []);
  console.log("ODS/grid integration passed: mobile keyboard edit cancellation (inline Items grid), source review cancellation preserves original, server loaded-rate preview, keyboard review/apply and persisted wage.");
} finally { await context.close(); await browser.close(); }
