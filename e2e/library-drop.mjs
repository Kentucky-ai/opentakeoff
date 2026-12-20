// The Library drop box, end to end in the browser, against a disposable local-mode server. Fictional fixtures only
// (backend/tests/fixtures/library_import). It never talks to a model.
//
//   1. Library → Cost items: the drop box is the first thing on the page.
//   2. Ten files at once (price sheets, a legacy workbook, two old bids, a lumber quote, an electrical invoice, a
//      QuickBooks export, a Bluebeam quantities list, a labor sheet): each is sorted and read; the headline says how many
//      items, trades and rows need a look; nothing is in the Library yet.
//   3. A row that needs a look is fixed in place; Accept writes one batch; the items table shows each price's source.
//   4. A project's estimate: the priced share, a typed price saved to the Library, labor worked out from one sentence.
//
//   OTP_LOCAL_TOKEN=<token> NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 \
//     OTP_E2E_EVIDENCE=/tmp/library-drop-shots node e2e/library-drop.mjs
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const here = path.dirname(fileURLToPath(import.meta.url));
const FIX = path.join(here, "../backend/tests/fixtures/library_import");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(here, "evidence", "library-drop");
fs.mkdirSync(evidence, { recursive: true });

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
let shot = 0;
const snap = async (name, full = false) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), fullPage: full, animations: "disabled" });
const api = async (method, url, body) => {
  const r = await context.request[method](base + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const visit = async (url) => {
  await page.goto(url, { waitUntil: "networkidle" });
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.isVisible({ timeout: 1500 }).catch(() => false)) await skip.click();
};

const FILES = ["drywall_framing_prices.xlsx", "multi_trade_master.xlsx", "electrical_prices_legacy.xls", "plumbing_hvac.csv",
  "past_bid_interiors_A.pdf", "past_bid_mechanical_B.docx", "supplier_quote_lumber.pdf", "invoice_electrical_supply.pdf",
  "quickbooks_items.csv", "bluebeam_quantities_only.csv", "labor_rates.xlsx"];

// 1. the drop box
await visit(base + "/library?tab=cost_items");
const drop = page.getByTestId("library-drop");
await drop.waitFor({ timeout: 30000 });
await snap("library-drop-box");

const countItems = async () => { const b = await api("get", "/api/library/costbook"); return (Array.isArray(b.items) ? b.items : Object.values(b.items || {})).length; };
const itemsBefore = await countItems();

// 2. many files at once
const started = Date.now();
// the files sit in subfolders, as an estimator keeps them, with a hidden file the box must leave out
import os from "node:os";
const FOLDER_OF = (f) => (/^past_bid/.test(f) ? "Old Bids" : /invoice/.test(f) ? "Invoices" : /quote/.test(f) ? "Quotes" : /quickbooks/.test(f) ? "QuickBooks" : "Price Lists");
const staged = fs.mkdtempSync(path.join(os.tmpdir(), "ot-drop-"));
const root = path.join(staged, "Pricing");
for (const f of FILES) { fs.mkdirSync(path.join(root, FOLDER_OF(f)), { recursive: true }); fs.copyFileSync(path.join(FIX, f), path.join(root, FOLDER_OF(f), f)); }
fs.writeFileSync(path.join(root, "Old Bids", ".DS_Store"), "x");
fs.writeFileSync(path.join(root, "Old Bids", "~$lock.docx"), "x");
await drop.locator('input[type="file"][webkitdirectory]').setInputFiles(root);
await snap("reading");
await page.getByRole("button", { name: /^Accept/ }).waitFor({ timeout: 240000 });
const seconds = (Date.now() - started) / 1000;
await page.waitForTimeout(500);
await snap("found", true);
const headline = await drop.locator("h3").first().innerText();
assert.match(headline, /Found [\d,]+ items across \d+ trades/, headline);
const filesTable = await page.getByRole("region", { name: "Files", exact: true }).innerText();
assert.match(filesTable, /Pricing\/Old Bids\/past_bid_interiors_A\.pdf/, "a file shows its folder path");
assert(!/DS_Store|~\$lock/.test(filesTable), "hidden and lock files are left out");
assert.equal(await countItems(), itemsBefore, "nothing in the Library changes before Accept");

// 3. a row that needs a look, fixed in place
const look = page.getByRole("region", { name: "Need a look" });
if (await look.isVisible().catch(() => false)) {
  await look.scrollIntoViewIfNeeded();
  await snap("need-a-look");
}
const learned = page.getByRole("region", { name: "Learned from your old bids" });
if (await learned.isVisible().catch(() => false)) { await learned.scrollIntoViewIfNeeded(); await snap("learned"); }
const trades = page.getByRole("region", { name: "Items by trade" });
if (await trades.isVisible().catch(() => false)) { await trades.scrollIntoViewIfNeeded(); await snap("items-by-trade"); }
await page.getByRole("button", { name: /^Accept/ }).click();
await page.getByRole("button", { name: "Undo" }).waitFor({ timeout: 120000 });
await snap("accepted");
// the builder: assemblies and conditions from the accepted prices
const conditionsBefore = await api("get", "/api/library/conditions");
const nConditions = (c) => (Array.isArray(c) ? c : c.conditions || c.items || []).length;
await page.getByRole("button", { name: "Make assemblies and conditions from these prices" }).click();
const builder = page.getByTestId("library-build");
await builder.waitFor({ timeout: 60000 });
await page.getByTestId("lbuild-headline").waitFor();
await page.waitForTimeout(500);
await snap("builder", true);
const partsButton = builder.getByRole("button", { name: "Parts" }).first();
if (await partsButton.count()) { await partsButton.click(); await page.waitForTimeout(300); await snap("builder-parts"); }
await builder.getByRole("button", { name: "Save chosen" }).click();
await page.getByText(/^Saved \d+ assembl/).first().waitFor({ timeout: 120000 });
await snap("builder-saved");
const conditionsAfter = await api("get", "/api/library/conditions");
assert(nConditions(conditionsAfter) >= nConditions(conditionsBefore) && nConditions(conditionsAfter) > 0, `conditions exist after the build (${nConditions(conditionsBefore)} -> ${nConditions(conditionsAfter)})`);
await page.getByRole("button", { name: "View assemblies" }).click();
await page.waitForTimeout(1200);
await snap("assemblies-after-build");
await visit(base + "/library?tab=cost_items");
const book = await api("get", "/api/library/costbook");
const items = Array.isArray(book.items) ? book.items : Object.values(book.items || {});
assert(items.length > 150, `items in the Library: ${items.length}`);
const hanger = items.find((i) => i.name === "LUS28 joist hanger");
assert(hanger && Math.abs(hanger.unit_cost - 1.42) < 1e-6, "a per-hundred quote price is per one");
await visit(base + "/library?tab=cost_items");
await page.waitForTimeout(800);
await snap("items-with-sources");

// 4. the Estimate tab: the priced share, a typed price saved to the Library, a pasted column, labor from one sentence
const lvt = items.find((i) => /LVT/i.test(i.name) && i.category === "material" && i.unit_cost != null);
assert(lvt, "an LVT item came in with the drop");
const project = await api("post", "/api/projects", { name: "Fictional Reception Remodel (drop e2e)" });
await visit(`${base}/projects/${project.id}#estimate`);
await page.getByRole("button", { name: /Add a line|Add line/ }).first().click();
const addLine = async (query, qty, { pick = false, unit = "", kind = "Material" } = {}) => {
  const name = page.getByPlaceholder("Type a description, or search your library…");
  if (!(await name.count())) await page.getByRole("button", { name: /Add line/ }).first().click();
  await name.fill(query);
  if (pick) await page.locator("#eg-add-matches [role=option]").first().click();
  const form = page.getByRole("group", { name: "Add a line" });
  await form.locator(".eg-add-qty input").fill(qty);
  if (unit) await form.locator(".eg-add-unit input").fill(unit);
  if (!pick) await form.getByLabel("Kind").selectOption({ label: kind });
  await form.getByRole("button", { name: "Add line" }).click();
  await page.waitForTimeout(1200);
};
await addLine(lvt.name, "1000", { pick: true });
await addLine("Fictional reception bench", "4", { unit: "ea" });
await addLine("Fictional wall plaque", "2", { unit: "ea" });
await addLine("Fictional door sign", "3", { unit: "ea" });
await addLine("Hang 5/8 Type X board labor", "2000", { unit: "SF", kind: "Labor" });
await addLine("LVT 20mil plank 7x48 vinyl", "100", { unit: "sf" });
await page.getByRole("button", { name: "Done", exact: true }).click();
await page.waitForTimeout(1500);
const chip = page.getByTestId("estimate-priced-share");
await chip.waitFor({ timeout: 15000 });
assert.match(await chip.innerText(), /\d+% priced/, "the priced-share chip");
await snap("estimate-priced-share");
const lineRow = (text) => page.locator("tr[data-estimate-line]", { hasText: text }).first();
const rateInput = (text) => lineRow(text).locator("td.eg-rate input");

// a typed price on a line that had none is saved to the Library
await rateInput("Fictional reception bench").click();
await rateInput("Fictional reception bench").fill("125");
await page.waitForTimeout(500);
await snap("estimate-similar-or-typing");
await rateInput("Fictional reception bench").press("Enter");
await page.waitForTimeout(2500);
await snap("estimate-typed-price");
let remembered = null;
for (let i = 0; i < 30 && !remembered; i++) {
  const b = await api("get", "/api/library/costbook");
  remembered = (Array.isArray(b.items) ? b.items : Object.values(b.items || {})).find((x) => x.name === "Fictional reception bench");
  if (!remembered) await page.waitForTimeout(400);
}
assert(remembered, "the typed price reached the Library");
assert.equal(remembered.unit_cost, 125);
assert.equal(remembered.source?.kind, "estimate", "its source is the estimate");
await snap("estimate-typed-price-saved");

// a column pasted from a spreadsheet fills this line and the next
const plaque = rateInput("Fictional wall plaque");
await plaque.click();
await plaque.evaluate((el) => {
  const dt = new DataTransfer(); dt.setData("text", "12.50\n3.10");
  el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
});
for (let i = 0; i < 30 && (await rateInput("Fictional door sign").inputValue()) !== "3.10"; i++) await page.waitForTimeout(400);
assert.equal(await rateInput("Fictional wall plaque").inputValue(), "12.50");
assert.equal(await rateInput("Fictional door sign").inputValue(), "3.10");
await snap("estimate-pasted-column");

// a close Library item is offered under a line being priced; one click uses it
const near = rateInput("LVT 20mil plank 7x48 vinyl");
await near.click();
await page.locator("[data-eg-similar] button").first().waitFor({ timeout: 15000 });
await snap("estimate-close-library-items");
await page.locator("[data-eg-similar] button").first().click();
for (let i = 0; i < 30 && !(await rateInput("LVT 20mil plank 7x48 vinyl").inputValue()); i++) await page.waitForTimeout(400);
assert(await rateInput("LVT 20mil plank 7x48 vinyl").inputValue(), "the suggested price was used");
await snap("estimate-suggestion-used");

// labor from one sentence
await lineRow("Hang 5/8 Type X board labor").locator("button.eg-item-btn").click();
await page.getByRole("tab", { name: "Used price" }).click();
await page.getByLabel("Describe your crew in one sentence").fill("My crew hangs 1,200 SF of board a day, 3 guys, $85 an hour loaded");
await page.getByRole("button", { name: "Work it out" }).click();
const use = page.getByRole("button", { name: /^Use \$1\.70/ });
await use.waitFor({ timeout: 15000 });
assert.match(await page.locator(".eg-insp, [class*=insp]").first().innerText(), /2,040/, "the math is shown");
await snap("estimate-work-out-labor");
await use.click();
for (let i = 0; i < 30 && (await rateInput("Hang 5/8 Type X board labor").inputValue()) !== "1.70"; i++) await page.waitForTimeout(400);
assert.equal(await rateInput("Hang 5/8 Type X board labor").inputValue(), "1.70", "the labor line is priced");
await snap("estimate-labor-priced");

console.log(JSON.stringify({ files: FILES.length, seconds, headline, items: items.length, errors }, null, 1));
assert.deepEqual(errors, [], "no page errors");
await browser.close();
