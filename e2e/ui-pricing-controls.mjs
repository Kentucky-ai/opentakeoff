// Run after ui-template-workflows against its disposable project.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { openBidSettings } from "./w2-estimate.mjs";

const root = process.env.OTP_UI_ROOT;
assert(root);
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8006";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, "template-project-id"), "utf8").trim();
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
const context = await browser.newContext({ storageState: path.join(root, "session.json"), viewport: { width: 1366, height: 768 } });
const page = await context.newPage(), coverage = [], errors = [];
page.setDefaultTimeout(15000);
page.on("pageerror", e => errors.push(e.message));
async function get(route) { const r = await context.request.get(base + "/api" + route); assert(r.ok(), await r.text()); return r.json(); }
async function hit(locator, label) { const control = label || await locator.getAttribute("aria-label") || await locator.innerText(); await locator.click(); coverage.push({ control, status: "clicked" }); }
async function model(check) { for (let i = 0; i < 60; i++) { const m = await get(`/projects/${pid}/model`); if (check(m)) return m; await page.waitForTimeout(100); } assert.fail("Expected saved edit did not arrive"); }
async function run(name, fn) {
  console.log("START", name);
  try { await fn(); coverage.push({ case: name, status: "passed" }); console.log("PASS", name); }
  catch (e) { coverage.push({ case: name, status: "failed", error: e.message }); await page.screenshot({ path: path.join(root, "pricing-failure.png") }); throw e; }
  finally { fs.writeFileSync(path.join(root, "pricing-coverage.json"), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  await page.goto(base + `/projects/${pid}#estimate`);
  await openBidSettings(page); // pricing controls, subcontract quotes and markup order live in Bid settings
  await run("currency and measured-unit edits persist without repricing amounts", async () => {
    const before = await get(`/projects/${pid}/priced-estimate`);
    const currency = page.getByLabel("Project currency", { exact: true });
    await currency.fill("CAD"); await currency.press("Tab"); await model(m => m.currency === "CAD");
    await page.getByLabel("Project measured units", { exact: true }).selectOption("metric"); await model(m => m.units_system === "metric");
    const after = await get(`/projects/${pid}/priced-estimate`);
    assert.equal(after.currency, "CAD"); assert.equal(after.totals.bid_total, before.totals.bid_total);
    await page.reload(); await openBidSettings(page); assert.equal(await currency.inputValue(), "CAD");
    assert.equal(await page.getByLabel("Project measured units", { exact: true }).inputValue(), "metric");
    await currency.fill("USD"); await currency.press("Tab"); await model(m => m.currency === "USD");
    await page.getByLabel("Project measured units", { exact: true }).selectOption("imperial"); await model(m => m.units_system === "imperial");
  });
  await run("subcontract quote comparison counts only the selected vendor", async () => {
    await page.locator("details.ew-settings-group", { hasText: "Subcontract quotes" }).first().evaluate((d) => { d.open = true; });
    const section = page.getByRole("heading", { name: "Subcontract quotes", exact: true }).locator("xpath=ancestor::section");
    async function quote(vendor, amount) {
      await hit(section.getByRole("button", { name: "Add quote", exact: true }));
      let rows = await model(m => m.subcontract_quotes?.length === (vendor === "Fictional vendor A" ? 1 : 2));
      const id = rows.subcontract_quotes.at(-1).id;
      const item = section.getByLabel("Subcontract package", { exact: true }).last();
      await item.fill("Fictional same package"); await item.press("Tab"); await model(m => m.subcontract_quotes.find(q => q.id === id)?.package === "Fictional same package");
      const name = section.getByLabel("Subcontract vendor", { exact: true }).last();
      await name.fill(vendor); await name.press("Tab"); await model(m => m.subcontract_quotes.find(q => q.id === id)?.vendor === vendor);
      const value = section.getByLabel("Subcontract amount", { exact: true }).last();
      await value.fill(String(amount)); await value.press("Tab"); await model(m => m.subcontract_quotes.find(q => q.id === id)?.amount === amount);
      return id;
    }
    const a = await quote("Fictional vendor A", 100), b = await quote("Fictional vendor B", 200);
    const selected = section.getByLabel("Selected", { exact: true });
    await hit(selected.nth(0), "Select first subcontract quote"); await model(m => m.subcontract_quotes.find(q => q.id === a)?.selected);
    let priced = await get(`/projects/${pid}/priced-estimate`); assert.equal(priced.totals.by_category.subcontract, 100); assert.equal(priced.totals.cost, 175);
    await hit(selected.nth(1), "Select second subcontract quote");
    const changed = await model(m => m.subcontract_quotes.find(q => q.id === b)?.selected);
    assert.equal(changed.subcontract_quotes.filter(q => q.selected).length, 1);
    priced = await get(`/projects/${pid}/priced-estimate`); assert.equal(priced.totals.by_category.subcontract, 200); assert.equal(priced.totals.cost, 275);
    await hit(section.getByLabel("Taxable", { exact: true }).nth(1), "Toggle subcontract taxability"); await model(m => m.subcontract_quotes.find(q => q.id === b)?.taxable === false);
    const code = section.getByLabel("Cost code", { exact: true }).nth(1);
    const value = await code.locator("option").nth(1).getAttribute("value"); await code.selectOption(value);
    await model(m => m.subcontract_quotes.find(q => q.id === b)?.cost_code === value);
    await hit(section.getByRole("button", { name: "Remove", exact: true }).last()); await model(m => m.subcontract_quotes.length === 1);
    await hit(section.getByRole("button", { name: "Remove", exact: true })); await model(m => m.subcontract_quotes.length === 0);
    assert.equal((await get(`/projects/${pid}/priced-estimate`)).totals.cost, 75);
  });
  await run("custom markup name, rate, basis, category, reorder and removal persist", async () => {
    await hit(page.getByText("Advanced markup order", { exact: true }));
    if (await page.getByRole("button", { name: "Use standard order", exact: true }).count()) {
      await hit(page.getByRole("button", { name: "Use standard order", exact: true }));
      await model(m => !m.markup_stack?.length);
    }
    await hit(page.getByRole("button", { name: "Customize order", exact: true }));
    await model(m => m.markup_stack?.length > 0);
    await hit(page.getByRole("button", { name: "Add custom markup", exact: true }));
    await model(m => m.markup_stack.some(s => s.name === "Custom markup"));
    // The last step can be rounding: locate the new markup's editable row by its value.
    const row = page.locator('input[aria-label^="Markup name "]').filter({ visible: true });
    let name;
    for (const candidate of await row.all()) if (await candidate.inputValue() === "Custom markup") name = candidate;
    assert(name);
    await name.fill("Fictional allowance"); await name.press("Tab"); await model(m => m.markup_stack.some(s => s.name === "Fictional allowance"));
    const custom = page.getByRole("button", { name: "Move Fictional allowance up", exact: true }).locator("xpath=..");
    const rate = custom.getByLabel(/^Markup rate /); await rate.fill("5"); await rate.press("Tab"); await model(m => m.markup_stack.some(s => s.name === "Fictional allowance" && s.rate_pct === 5));
    await custom.getByLabel(/^Markup basis /).selectOption("cost"); await model(m => m.markup_stack.some(s => s.name === "Fictional allowance" && s.basis === "cost"));
    await hit(custom.getByText("Categories", { exact: true }));
    await hit(custom.getByLabel("material", { exact: true })); await model(m => !m.markup_stack.find(s => s.name === "Fictional allowance").categories.includes("material"));
    const up = custom.getByRole("button", { name: "Move Fictional allowance up", exact: true });
    if (await up.isEnabled()) {
      const before = (await get(`/projects/${pid}/model`)).markup_stack.findIndex(s => s.name === "Fictional allowance");
      await hit(up); await model(m => m.markup_stack.findIndex(s => s.name === "Fictional allowance") === before - 1);
    }
    await hit(custom.getByRole("button", { name: "Remove", exact: true })); await model(m => !m.markup_stack.some(s => s.name === "Fictional allowance"));
    await hit(page.getByRole("button", { name: "Use standard order", exact: true })); await model(m => !m.markup_stack?.length);
  });
  assert.deepEqual(errors, []);
} finally { await browser.close(); }
