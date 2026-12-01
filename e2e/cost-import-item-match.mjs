// The item_match picker through the real UI (Chromium), against a disposable local-mode server (OTP_LOCAL=1).
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
// A library of three "house" items, then a supplier quote whose first three rows are worded differently from them: the
// wizard must ASK ("Rows that may already be in your library") and wait. The person answers one row of each kind:
// use the library item (its price updates, the file's wording becomes an alias), add as a new item, skip. Then the same
// quote is imported again: the used row is remembered (no question), the added one now matches exactly, and only the
// skipped row asks again. Prices are checked in the library to the cent. Fictional data only.
//
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_EVIDENCE=/tmp/shots node e2e/cost-import-item-match.mjs
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/cost-import-item-match";
fs.mkdirSync(evidence, { recursive: true });
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "item-match-"));
const house = path.join(tmp, "house.csv");
const quote = path.join(tmp, "quote.csv");
fs.writeFileSync(house, "Item,Description,Unit,Price\nH1,LVT plank 7x48 20 mil,sf,3.10\nH2,Rubber base 4 in coved,lf,1.40\nH3,Porcelain tile 12x24,sf,4.00\n");
fs.writeFileSync(quote, 'Item,Description,Unit,Price\nQ1,"LVT plank 7x48, 20 mil wear",sf,3.25\nQ2,Rubber base 4in coved,lf,1.62\nQ3,Porcelain tile 12x24 polished,sf,4.85\nQ4,Brand new thing,ea,9.00\n');

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
let shot = 0;
const snap = (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });
const idle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 120000 });
};
const items = async () => Object.values((await (await context.request.get(base + "/api/library/costbook")).json()).items);
const byName = async (name) => (await items()).find((i) => i.name === name);

async function startImport(file) {
  await page.goto(base + "/library", { waitUntil: "networkidle" });
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.isVisible({ timeout: 1500 }).catch(() => false)) await skip.click();
  await page.getByRole("button", { name: "Import price list" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[aria-label="Price list file"]').setInputFiles(file);
  await idle();
  await dialog.getByRole("button", { name: "Check the rows" }).click();
  await idle();
  return dialog;
}
// answer one row of the picker from its dropdown, by the start of the option's text
async function answer(dialog, code, optionStart) {
  const select = dialog.locator("tr", { hasText: code }).locator("select").first();
  const label = await select.locator("option").evaluateAll((os, start) => os.find((o) => o.textContent.trim().startsWith(start))?.textContent.trim(), optionStart);
  assert(label, `${code}: an option starting "${optionStart}"`);
  await select.selectOption({ label });
  await idle();
}
const text = async (dialog) => (await dialog.innerText()).replace(/\s+/g, " ");

try {
  let dialog = await startImport(house);
  await dialog.getByRole("button", { name: "Commit import" }).click();
  await idle();
  await page.keyboard.press("Escape");
  assert.equal((await byName("LVT plank 7x48 20 mil")).unit_cost, 3.1);

  // ── the quote: three rows that may already be library items ──
  dialog = await startImport(quote);
  let shown = await text(dialog);
  assert(shown.includes("Rows that may already be in your library") && shown.includes("3 rows"), "the picker asks about 3 rows");
  assert(shown.includes("No item has this exact name"), "it says why it is asking");
  for (const close of ["LVT plank 7x48 20 mil", "Rubber base 4 in coved", "Porcelain tile 12x24"]) assert(shown.includes(close), `offers ${close}`);
  assert(await dialog.getByRole("button", { name: "See the dry run" }).isDisabled(), "nothing moves until every row is answered");
  await snap("picker-asks");
  await answer(dialog, "Q1", "Use LVT plank 7x48 20 mil");
  await answer(dialog, "Q2", "Add as new item");
  await answer(dialog, "Q3", "Skip");
  await snap("picker-answered");
  await dialog.getByRole("button", { name: "See the dry run" }).click();
  await idle();
  shown = await text(dialog);
  assert(shown.includes("$3.25"), "the used item shows the file's price");
  assert(shown.includes("Rubber base 4in coved") && shown.includes("$1.62"), "the added row is a new item at its price");
  assert(shown.includes("Brand new thing") && shown.includes("$9.00"), "the row with no candidate is simply new");
  assert(!shown.includes("Porcelain tile 12x24 polished"), "the skipped row is not imported");
  await snap("dry-run");
  await dialog.getByRole("button", { name: "Commit import" }).click();
  await idle();
  await page.keyboard.press("Escape");

  const lvt = await byName("LVT plank 7x48 20 mil");
  assert.equal(lvt.unit_cost, 3.25, "used: the library item takes the quote's price");
  assert((lvt.aliases || []).includes("LVT plank 7x48, 20 mil wear"), "used: the quote's wording is remembered as an alias");
  assert.equal((await byName("Rubber base 4in coved")).unit_cost, 1.62, "created: its own item");
  assert.equal((await byName("Rubber base 4 in coved")).unit_cost, 1.4, "created: the house item is untouched");
  assert.equal((await byName("Porcelain tile 12x24")).unit_cost, 4, "skipped: the house item is untouched");
  assert.equal(await byName("Porcelain tile 12x24 polished"), undefined, "skipped: nothing added");
  assert.equal((await items()).length, 5, "3 house + 1 created + 1 new");

  // ── the same quote again: the answers are remembered ──
  dialog = await startImport(quote);
  shown = await text(dialog);
  assert(shown.includes("Rows that may already be in your library") && shown.includes("1 row"), "only the skipped row asks again");
  assert(!shown.includes("Q1 LVT plank 7x48, 20 mil wear"), "the used row is not asked again");
  assert(!shown.includes("Q2 Rubber base 4in coved"), "the added row now matches exactly");
  await snap("reimport-asks-only-the-skipped-row");
  await answer(dialog, "Q3", "Skip");
  await dialog.getByRole("button", { name: "See the dry run" }).click();
  await idle();
  shown = await text(dialog);
  assert(/Unchanged\s*3/i.test(shown) && /New\s*0/i.test(shown), "the three imported rows are unchanged, nothing is new");
  await snap("reimport-dry-run");
  await page.keyboard.press("Escape");
  assert.deepEqual(errors, [], "no page errors");
  console.log(JSON.stringify({ ok: true, evidence }));
} finally {
  await browser.close();
}
