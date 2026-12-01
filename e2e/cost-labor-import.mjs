// Cost and labor import, end to end in the browser, against a disposable local-mode server (OTP_LOCAL=1, one seat, no
// sign-in). Fictional fixtures only (backend/tests/fixtures/cost_imports). It never talks to a model.
//
//   1. Library → Import price list → the supplier's messy CSV: header row detected under the preamble, columns matched,
//      subtotal / total / footer rows listed as left out, committed as a batch; every price lands in the cost library.
//   2. The installer's labor workbook: switch to the "Unit prices" sheet (its own header row is detected), import the
//      labor $/unit tasks as labor items.
//   3. A new project's estimate: add the LVT plank and its install labor from the library at 1,000 SF; the grid's
//      Material, Labor and Bid total match the imported prices to the cent.
//   4. The Assistant's composer: a pasted quote becomes a company file the intake reads line by line.
//
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_EVIDENCE=/tmp/cost-import-shots node e2e/cost-labor-import.mjs
//
// Screenshots go to OTP_E2E_EVIDENCE. Exits non-zero on the first failed check.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const here = path.dirname(fileURLToPath(import.meta.url));
const FIX = path.join(here, "../backend/tests/fixtures/cost_imports");
const expected = JSON.parse(fs.readFileSync(path.join(FIX, "expected.json"), "utf8"));
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(here, "evidence", "cost-labor-import");
fs.mkdirSync(evidence, { recursive: true });

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
let shot = 0;
const snap = async (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });
const api = async (method, url, body) => {
  const r = await context.request[method](base + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
// the first-run welcome asks once whether to sign in; a person without an account continues without one
const visit = async (url, options) => {
  await page.goto(url, options);
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.isVisible({ timeout: 1500 }).catch(() => false)) await skip.click();
};
const book = () => api("get", "/api/library/costbook");
const idle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 120000 });
};
const money = (v) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const cents = (text) => Math.round(Number(String(text).replace(/[^0-9.-]/g, "")) * 100);

async function importFile({ section = "Items", file, sheet, expectHeader }) {
  await visit(base + "/library", { waitUntil: "networkidle" });
  if (section !== "Items") await page.locator("a,button").filter({ hasText: new RegExp(`^\\s*\\d*\\s*${section}\\s*$`) }).first().click();
  const open = section === "Labor" ? page.getByRole("button", { name: "Import", exact: true }).first() : page.getByRole("button", { name: "Import price list" }).first();
  await open.click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[aria-label="Price list file"]').setInputFiles(path.join(FIX, file));
  await idle();
  if (sheet) {
    await dialog.getByRole("button", { name: /Source/ }).click();
    await dialog.locator(".ciw-source-opts select").selectOption(sheet);
    await idle();
    if (expectHeader) assert.equal(await dialog.locator(".ciw-source-opts input[type=number]").inputValue(), String(expectHeader), `${sheet}: detected header row`);
    await snap(`${path.parse(file).name}-${sheet.replace(/\W+/g, "-")}-source`);
    await dialog.locator(".ciw-foot .ot-btn-primary").click();
    await idle();
  }
  await dialog.locator('.ciw-step[aria-current="step"]', { hasText: "Columns" }).waitFor();
  await snap(`${path.parse(file).name}-columns`);
  return dialog;
}

try {
  // ── 1. the supplier's CSV ──────────────────────────────────────────────────────────────────────────────────────────
  let dialog = await importFile({ file: "supplier_pricelist_messy.csv" });
  for (const [field, column] of [["Name / description", "Item Desc."], ["Code / SKU", "Item No."], ["Unit", "U/M"], ["Unit price (one price)", "Net Price ($)"]]) {
    assert.equal(await dialog.getByLabel(`Column for ${field}`, { exact: true }).inputValue(), column, `${field} matched`);
  }
  await dialog.getByRole("button", { name: "Check the rows" }).click();
  await idle();
  const leftOut = dialog.getByRole("region", { name: "Rows left out" });
  await leftOut.waitFor();
  for (const text of ["Subtotal Carpet Tile", "GRAND TOTAL", "All prices FOB warehouse."]) await leftOut.getByText(text, { exact: false }).first().waitFor();
  await snap("csv-check-left-out");
  await dialog.getByRole("button", { name: "See the dry run" }).click();
  await snap("csv-dry-run");
  await dialog.getByRole("button", { name: "Commit import" }).click();
  await idle();
  await dialog.locator('.ciw-step[aria-current="step"]', { hasText: "Done" }).waitFor();
  await snap("csv-done");
  await page.keyboard.press("Escape");
  const flooring = expected.materials.filter((m) => m.code.startsWith("NG-"));
  let items = (await book()).items;
  for (const m of flooring) {
    const item = items.find((i) => i.code === m.code);
    assert(item, `${m.code} in the library`);
    assert.deepEqual([item.name, item.unit, item.unit_cost], [m.name, m.unit, m.unit_cost], m.code);
  }
  assert.equal(items.length, flooring.length, "no subtotal, total or note row became an item");
  await visit(base + "/library", { waitUntil: "networkidle" });
  await page.getByText("LVT plank 7x48, 20 mil wear").first().waitFor();
  await snap("library-items-after-import");

  // ── 2. labor $/unit from the installer's workbook ──────────────────────────────────────────────────────────────────
  dialog = await importFile({ file: "installer_labor_rates.xlsx", sheet: "Unit prices", expectHeader: 3 });
  assert.equal(await dialog.getByLabel("Column for Labor price", { exact: true }).inputValue(), "Labor $/Unit");
  assert.equal(await dialog.getByLabel("Column for Unit", { exact: true }).inputValue(), "Per");
  await dialog.getByRole("button", { name: "Check the rows" }).click();
  await idle();
  if (await dialog.getByRole("button", { name: "See the dry run" }).isVisible()) await dialog.getByRole("button", { name: "See the dry run" }).click();
  await snap("labor-units-dry-run");
  await dialog.getByRole("button", { name: "Commit import" }).click();
  await idle();
  await page.keyboard.press("Escape");
  items = (await book()).items;
  for (const l of expected.labor_unit) {
    const item = items.find((i) => i.name === l.name && i.category === "labor");
    assert(item, `${l.name} labor item`);
    assert.deepEqual([item.unit, item.unit_cost], [l.unit, l.unit_cost], l.name);
  }

  // ── 3. use them in an estimate ─────────────────────────────────────────────────────────────────────────────────────
  const project = await api("post", "/api/projects", { name: "Fictional Clinic Remodel (import e2e)" });
  await visit(`${base}/projects/${project.id}#estimate`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Add a line|Add line/ }).first().click();
  const lines = [["LVT plank 7x48", "1000"], ["Install LVT plank", "1000"], ["Rubber base 4", "400"]];
  for (const [query, qty] of lines) {
    const name = page.getByPlaceholder("Type a description, or search your library…");
    if (!(await name.count())) await page.getByRole("button", { name: /Add line/ }).first().click();
    await name.fill(query);
    await page.locator("#eg-add-matches [role=option]").first().click();
    await page.locator(".eg-add-qty input").fill(qty);
    await page.getByRole("group", { name: "Add a line" }).getByRole("button", { name: "Add line" }).click();
    await page.waitForTimeout(1200);
  }
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await page.waitForTimeout(1500);
  const lvt = expected.materials.find((m) => m.code === "NG-LVT-0748").unit_cost;
  const base4 = expected.materials.find((m) => m.code === "NG-RB-4").unit_cost;
  const install = expected.labor_unit.find((l) => l.name.startsWith("Install LVT")).unit_cost;
  const material = 1000 * lvt + 400 * base4, labor = 1000 * install;
  const tile = async (label) => (await page.locator(".eg-totals dt", { hasText: new RegExp(`^${label}$`) }).locator("xpath=following-sibling::dd").first().innerText()).split("\n")[0];
  for (let i = 0; i < 40 && cents(await tile("Material")) !== Math.round(material * 100); i++) await page.waitForTimeout(250);
  await snap("estimate-with-imported-lines");
  assert.equal(cents(await tile("Material")), Math.round(material * 100), `Material ${money(material)}`);
  assert.equal(cents(await tile("Labor")), Math.round(labor * 100), `Labor ${money(labor)}`);
  const other = cents(await tile("Other")), markups = cents(await tile("Markups")), total = cents(await tile("Bid total"));
  assert.equal(total, Math.round(material * 100) + Math.round(labor * 100) + other + markups, "bid total = material + labor + other + markups");

  // ── 4. the Assistant: a pasted quote becomes a company file ────────────────────────────────────────────────────────
  // The composer is enabled only with the company's AI key; this check never sets one (no model is called either way).
  await visit(base + "/library", { waitUntil: "networkidle" });
  await page.keyboard.press("Control+j");
  const composer = page.getByLabel("Message the assistant");
  await composer.waitFor();
  let assistant = "skipped: the composer needs the company's AI key";
  if (await composer.isEnabled()) {
    await composer.focus();
    const pasted = fs.readFileSync(path.join(FIX, "tile_quote_pasted.txt"), "utf8");
    await page.evaluate((text) => {
      const data = new DataTransfer();
      data.setData("text/plain", text);
      document.activeElement.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true }));
    }, pasted);
    await page.getByText("Pasted price list.txt").first().waitFor();
    await page.getByText("ready", { exact: true }).first().waitFor({ timeout: 30000 });
    await snap("assistant-pasted-price-list");
    assert.equal(await composer.inputValue(), "", "the pasted list is a company file, not message text");
    assistant = "pasted price list attached as a company file";
  }

  assert.deepEqual(errors, [], "no page errors");
  console.log(JSON.stringify({ ok: true, evidence, material: money(material), labor: money(labor), bid_total: money(total / 100), assistant }));
} finally {
  await browser.close();
}
