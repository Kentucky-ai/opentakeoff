// Existing UI + real API, synthetic local tenant only. No model/provider calls.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const folder = process.env.OTP_E2E_FIXTURE_DIR;
assert(folder && process.env.OTP_E2E_SEATS_FILE);
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const evidence = process.env.OTP_E2E_EVIDENCE || folder;
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
async function login(page, seat, target = base) {
  await page.goto(target);
  await page.getByLabel("Work email").fill(seat.email);
  await page.getByLabel("Password", { exact: true }).fill(seat.password);
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("link", { name: "Library", exact: true }).waitFor();
}
const book = async () => {
  const response = await context.request.get(base + "/api/library/costbook");
  assert(response.ok(), await response.text());
  return response.json();
};
const upload = name => ({ name, mimeType: "application/octet-stream", buffer: fs.readFileSync(path.join(folder, name)) });
try {
  await login(page, seats[0]);
  assert((await book()).import_formats.includes(".ods"));
  const before = (await book()).revision;
  const bad = await context.request.post(base + "/api/library/costbook/import/preview", {
    multipart: { kind: "items", file: upload("formula.ods") }
  });
  assert.equal(bad.status(), 422);
  assert.equal((await book()).revision, before);

  // The Library's import is now a wizard (Source → Columns → Check → Dry run → Done). Choosing a file reads its first
  // worksheet; this one's cover sheet has no rows, so the Source step stays open for the worksheet and header row.
  async function openWizard(tab, list, file, kind) {
    await page.goto(base + `/library?tab=${tab}`);
    const scope = list ? page.getByRole("region", { name: list, exact: true }) : page.locator(".lib-items");
    // an empty price book offers "Import your price list" in its empty state, a filled one "Import price list"
    await scope.getByRole("button", { name: list ? /^Import$/ : /^Import (your )?price list$/ }).first().click();
    const wizard = page.getByRole("dialog", { name: `Import your ${kind}`, exact: true });
    await wizard.getByLabel("Price list file", { exact: true }).setInputFiles(path.join(folder, file));
    return wizard;
  }
  async function wagesToDryRun() {
    const wizard = await openWizard("labor_crews", "Labor classes", "wages.ods", "labor rates");
    await wizard.getByRole("alert").filter({ hasText: "import contains no data rows" }).waitFor();
    await wizard.locator("label.ciw-field", { hasText: "Worksheet" }).locator("select").selectOption("Wages");
    await wizard.locator("label.ciw-field", { hasText: "Header row" }).locator("input").fill("2");
    await wizard.getByRole("button", { name: "Read the columns", exact: true }).click();
    await wizard.getByRole("button", { name: "Check the rows", exact: true }).click();
    return wizard;
  }
  const dialog = await wagesToDryRun();
  await dialog.getByRole("button", { name: "Commit import", exact: true }).waitFor();
  // the dry run must show the loaded hourly rate the server previews (20 × 1.25 + 2), not only the base wage
  await dialog.getByText("$27.00", { exact: true }).waitFor();
  assert.equal((await book()).labor_classes.length, 0);
  // a correction before commit: the dry run's reviewed table (the old per-row editor is gone)
  await dialog.getByRole("button", { name: "Edit these rows in a table", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "Edit costbook table", exact: true });
  const grid = editor.getByRole("grid", { name: "Costbook draft cells" });
  const wageCol = await grid.getByRole("columnheader", { name: "Base wage / hour", exact: true }).getAttribute("aria-colindex");
  await grid.getByRole("row").filter({ hasText: "Fictional installer" }).locator(`[role="gridcell"][aria-colindex="${wageCol}"]`).click();
  await page.keyboard.press("Enter");
  await editor.getByRole("textbox", { name: "Base wage / hour for Fictional installer" }).fill("21");
  await page.keyboard.press("Enter");
  await editor.getByRole("button", { name: "Review changes", exact: true }).click();
  await editor.getByText("28.25", { exact: true }).waitFor();
  await page.screenshot({ path: path.join(evidence, "ods-reviewed-correction.png"), animations: "disabled" });
  assert.equal((await book()).labor_classes.length, 0);
  await editor.getByRole("button", { name: "Apply reviewed changes", exact: true }).click();
  await editor.waitFor({ state: "hidden" });
  assert.equal((await book()).labor_classes[0].loaded_rate, 28.25);

  const items = await openWizard("cost_items", "", "costs.xlsm", "price list");
  const commit = items.getByRole("button", { name: "Commit import", exact: true });
  async function checkRows() {
    await items.getByRole("button", { name: "Check the rows", exact: true }).click();
    // the $0 fastener is flagged as a placeholder price; this fixture's 0 is the stated price (the idempotent replay
    // below re-reads the same file unchanged), so the estimator confirms it
    const dryRun = items.getByRole("button", { name: "See the dry run", exact: true });
    await Promise.race([commit.waitFor(), dryRun.waitFor()]);
    if (await dryRun.isVisible()) {
      const keep = items.getByRole("button", { name: "They are real prices", exact: true });
      if ((await keep.getAttribute("aria-pressed")) !== "true") await keep.click();
      await dryRun.click();
    }
    await commit.waitFor();
  }
  await checkRows();
  await items.getByText(/00120/).first().waitFor();
  const concurrent = await context.request.put(base + "/api/library/costbook/items/concurrent", {
    data: { name: "Fictional concurrent edit", unit_cost: 1 }
  });
  assert(concurrent.ok());
  await commit.click();
  await items.getByText("costbook changed; preview the import again", { exact: false }).waitFor();
  assert.equal((await book()).items.length, 1, "stale preview cannot partially apply");
  await page.screenshot({ path: path.join(evidence, "xlsm-stale-preview.png"), animations: "disabled" });
  // preview again: back to Columns and check the rows against the current library
  await items.getByRole("button", { name: /Columns/ }).click();
  await checkRows();
  await commit.click();
  await items.locator(".ciw-foot").getByRole("button", { name: "Done", exact: true }).click();
  await items.waitFor({ state: "hidden" });
  const saved = await book();
  assert.equal(saved.items.length, 4);
  assert.equal(saved.items.find(x => x.name === "Fictional panel").code, "00120");
  assert.equal(saved.items.find(x => x.name === "Fictional trim").unit_cost, .125);

  // Same imported data and repeated HTTP receipt do not duplicate records.
  // (with the same placeholder-price choice the estimator made in the wizard; commit refuses an unresolved group)
  const repeated = await context.request.post(base + "/api/library/costbook/import/preview", { multipart: { kind: "items", file: upload("costs.xlsm"),
    resolutions: JSON.stringify({ placeholder: { action: "keep" } }) } });
  assert(repeated.ok(), await repeated.text());
  const preview = await repeated.json();
  assert.equal(preview.unchanged, 3);
  const first = await context.request.post(base + "/api/library/costbook/import/commit", { data: { preview_id: preview.preview_id } });
  const retry = await context.request.post(base + "/api/library/costbook/import/commit", { data: { preview_id: preview.preview_id } });
  assert(first.ok() && retry.ok());
  assert.equal((await retry.json()).applied, false);
  assert.equal((await book()).items.length, 4);
  await page.setViewportSize({ width: 390, height: 844 });
  const mobile = await wagesToDryRun();
  await mobile.getByRole("button", { name: "Commit import", exact: true }).waitFor();
  const bounds = await mobile.boundingBox();
  assert(bounds.x >= 0 && bounds.x + bounds.width <= 390 && bounds.height <= 844, JSON.stringify(bounds));
  await page.screenshot({ path: path.join(evidence, "ods-mobile-preview.png"), animations: "disabled" });
  await mobile.getByRole("button", { name: "Close import", exact: true }).click();
  await page.getByRole("button", { name: "Leave", exact: true }).click();
  await mobile.waitFor({ state: "hidden" });
  assert.equal((await book()).labor_classes[0].base_wage, 21);
  const stranger = await browser.newContext();
  const denied = await stranger.request.post(base + "/api/library/costbook/import/options", { multipart: { file: upload("costs.xlsm") } });
  assert.equal(denied.status(), 401);
  await stranger.close();
  if (process.env.OTP_E2E_OFF_URL) {
    const off = process.env.OTP_E2E_OFF_URL;
    assert(["localhost", "127.0.0.1"].includes(new URL(off).hostname));
    const control = await browser.newContext();
    const offPage = await control.newPage();
    await login(offPage, seats[0], off);
    const controlBook = await (await control.request.get(off + "/api/library/costbook")).json();
    assert(!controlBook.import_formats.includes(".ods"));
    assert.equal(controlBook.items.length, 4);
    const refused = await control.request.post(off + "/api/library/costbook/import/preview", { multipart: { kind: "items", file: upload("costs.xlsm") } });
    assert.equal(refused.status(), 422);
    await control.close();
  }
  assert.deepEqual(errors, []);
  console.log("Legacy imports passed: real ODS/XLSM readers, correction/commit, precision, stale refusal, idempotent replay, formula rejection and anonymous denial.");
} catch (error) {
  await page.screenshot({ path: path.join(evidence, "legacy-failure.png"), animations: "disabled" });
  throw error;
} finally {
  await browser.close();
}
