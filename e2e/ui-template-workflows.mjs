// Disposable local tenant only. Exercise template inputs and inspect actual exports.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chromium } from "playwright";
import { openBidSettings } from "./w2-estimate.mjs";

const root = process.env.OTP_UI_ROOT;
assert(root, "Set OTP_UI_ROOT to a disposable bootstrap directory");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8006";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
let pid = fs.readFileSync(path.join(root, fs.existsSync(path.join(root, "template-project-id")) ? "template-project-id" : "project-id"), "utf8").trim();
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
const context = await browser.newContext({ storageState: path.join(root, "session.json"), viewport: { width: 1366, height: 768 } });
const page = await context.newPage();
page.setDefaultTimeout(15000);
const coverage = [], errors = [];
page.on("pageerror", e => errors.push(e.message));
page.on("dialog", dialog => dialog.accept());
async function get(route) {
  const r = await context.request.get(base + "/api" + route);
  assert(r.ok(), await r.text());
  return r.json();
}
async function hit(locator, label) {
  const control = label || await locator.getAttribute("aria-label") || await locator.innerText();
  await locator.click(); coverage.push({ control, status: "clicked" }); console.log("CLICK", control);
}
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log("START", name);
  try { await fn(); coverage.push({ case: name, status: "passed" }); console.log("PASS", name); }
  catch (e) { coverage.push({ case: name, status: "failed", error: e.message }); await page.screenshot({ path: path.join(root, "template-failure.png") }); throw e; }
  finally { fs.writeFileSync(path.join(root, "template-coverage.json"), JSON.stringify({ coverage, errors }, null, 2)); }
}
async function waitModel(check) {
  // a fresh project has no model until the applied template creates it: keep polling through the 404
  for (let i = 0; i < 60; i++) { const r = await context.request.get(base + `/api/projects/${pid}/model`); const m = r.ok() ? await r.json() : null; if (m && check(m)) return m; await page.waitForTimeout(100); }
  assert.fail("Saved model did not reach the expected state");
}
let templateId, sheetId;
try {
  if (!process.env.OTP_UI_CASE) {
    const created = await context.request.post(base + "/api/projects", { data: { name: "Fictional template workflow" } });
    assert(created.ok(), await created.text());
    pid = (await created.json()).id;
    fs.writeFileSync(path.join(root, "template-project-id"), pid);
  }
  await run("estimate template validation, preview, cancel, apply and idempotent repeat", async () => {
    await page.goto(base + "/library?tab=estimate");
    await hit(page.getByRole("button", { name: "+ New from the standard", exact: true }));
    await page.getByLabel("Name", { exact: true }).fill("Fictional workflow template");
    assert.equal(await page.getByLabel("Material margin %", { exact: true }).inputValue(), "", "Inherited rates must not display a misleading zero");
    for (const label of ["Labor margin %", "Material margin %", "Overhead %", "Contingency %", "Bond %", "Sales tax %", "Materials handling %"])
      await page.getByLabel(label, { exact: true }).fill(label === "Labor margin %" ? "20" : "0");
    await page.getByLabel(/Round bid up to/).selectOption("10");
    await hit(page.getByRole("button", { name: "+ section", exact: true }));
    await hit(page.getByTitle("Remove section").last());
    await hit(page.getByRole("button", { name: "+ default line", exact: true }));
    const row = page.locator(".tpl-table").last().locator("tbody tr").last();
    await row.locator("input").nth(0).fill("Fictional supervision");
    await row.locator("select").nth(0).selectOption("Labor");
    await row.locator("input").nth(2).fill("ceil(");
    await row.locator("input").nth(3).fill("25");
    await hit(page.getByRole("button", { name: "Save", exact: true }));
    await page.getByText(/can.t read the quantity formula/i).first().waitFor();
    assert.equal(await row.locator("input").nth(2).inputValue(), "ceil(", "Invalid formula stays editable");
    await row.locator("input").nth(2).fill("3");
    const [savedTemplate] = await Promise.all([
      page.waitForResponse(r => r.request().method() === "PUT" && r.url().includes("/library/templates/estimate/") && r.ok()),
      hit(page.getByRole("button", { name: "Save", exact: true })),
    ]);
    await page.getByRole("button", { name: "Saved", exact: true }).waitFor();
    templateId = new URL(savedTemplate.url()).pathname.split("/").at(-1);
    await page.goto(base + `/projects/${pid}#estimate`);
    await page.locator('select[name="library-estimate"]').selectOption(templateId);
    const before = await context.request.get(base + `/api/projects/${pid}/model`);
    const beforeAddons = before.ok() ? (await before.json()).addons : null;
    await hit(page.getByRole("button", { name: "Apply template…", exact: true }));
    let dialog = page.getByRole("dialog", { name: "Apply estimate template", exact: true });
    await dialog.getByText("Fictional supervision", { exact: false }).waitFor();
    await hit(dialog.getByRole("button", { name: "Cancel", exact: true }));
    const cancelled = await context.request.get(base + `/api/projects/${pid}/model`);
    assert.equal(cancelled.status(), before.status());
    if (cancelled.ok()) assert.deepEqual((await cancelled.json()).addons, beforeAddons);
    await hit(page.getByRole("button", { name: "Apply template…", exact: true }));
    await hit(dialog.getByRole("button", { name: "Apply to this estimate", exact: true }));
    const model = await waitModel(m => m.addons?.some(a => a.name === "Fictional supervision"));
    assert.equal(model.labor_margin_pct, 20);
    const addon = model.addons.find(a => a.name === "Fictional supervision");
    assert.equal(addon.qty, 3); assert.equal(addon.unit_cost, 25);
    const priced = await get(`/projects/${pid}/priced-estimate`);
    assert.equal(priced.totals.cost, 75);
    assert.equal(priced.totals.material_margin_pct, 0);
    assert.equal(priced.totals.tax_rate_pct, 0);
    assert.equal(priced.totals.freight_rate_pct, 0);
    assert.equal(priced.totals.bid_total, 100, "75 / (1 - 20%) rounded up to 10");
    await openBidSettings(page); // the estimate has a line now: the template controls are in Bid settings
    await hit(page.getByRole("button", { name: "Apply template…", exact: true }));
    await dialog.getByText(/nothing to change/).waitFor();
    assert(await dialog.getByRole("button", { name: "Apply to this estimate", exact: true }).isDisabled());
    await hit(dialog.getByRole("button", { name: "Cancel", exact: true }));
  });
  await run("markup preview failure is recoverable without a browser error", async () => {
    await page.goto(base + `/projects/${pid}#estimate`);
    let requested = false;
    await page.route("**/priced-estimate", async route => {
      requested = true;
      await route.fulfill({ status: 503, json: { detail: "Fictional pricing service unavailable" } });
    });
    await openBidSettings(page);
    await hit(page.getByText("Advanced markup order", { exact: true }));
    await hit(page.getByRole("button", { name: "Customize order", exact: true }));
    await page.waitForTimeout(500);
    assert(requested);
    assert.deepEqual(errors, [], "Pricing failure must be handled in the page");
    await page.getByText("Fictional pricing service unavailable", { exact: true }).waitFor();
    await page.unroute("**/priced-estimate");
    await hit(page.getByRole("button", { name: "Customize order", exact: true }));
    await page.getByRole("button", { name: "Use standard order", exact: true }).waitFor();
    await waitModel(m => m.markup_stack?.length > 0);
    await hit(page.getByRole("button", { name: "Use standard order", exact: true }));
    await waitModel(m => !m.markup_stack?.length);
  });
  await run("bid-sheet worksheet selection ignores late responses", async () => {
    const file = path.join(root, "Fictional bid layout.xlsx");
    const made = spawnSync(process.env.OTP_E2E_PYTHON || "backend/.venv/bin/python", ["-c", "from openpyxl import Workbook; import sys; w=Workbook(); a=w.active; a.title='Bid'; a['A1']='Fictional bid'; a.append(['Description','Quantity','Unit','Amount']); a['D12']='=SUM(D3:D10)'; s=w.create_sheet('Summary'); s['A1']='Fictional summary'; w.save(sys.argv[1])", file], { encoding: "utf8" });
    assert.equal(made.status, 0, made.stderr);
    await page.goto(base + "/library?tab=bidsheets");
    await page.locator('input[type="file"]').setInputFiles(file);
    await page.getByLabel(/^Worksheet/).waitFor();
    sheetId = new URL(page.url()).searchParams.get("map");
    let release, seen;
    const gate = new Promise(resolve => { release = resolve; });
    const requested = new Promise(resolve => { seen = resolve; });
    await page.route("**/preview?sheet=Summary", async route => { seen(); await gate; await route.continue(); });
    await page.getByLabel(/^Worksheet/).selectOption("Summary");
    await requested;
    assert(await page.getByRole("button", { name: "Save mapping", exact: true }).isDisabled());
    await page.getByLabel(/^Worksheet/).selectOption("Bid");
    await page.getByTitle("A1 · Fictional bid", { exact: true }).waitFor();
    release();
    await page.waitForResponse(r => r.url().endsWith("/preview?sheet=Summary"));
    await page.waitForTimeout(100);
    assert.equal(await page.getByLabel(/^Worksheet/).inputValue(), "Bid", "An older worksheet request must not replace the latest selection");
    assert(await page.getByTitle("A1 · Fictional bid", { exact: true }).isVisible());
    await page.unroute("**/preview?sheet=Summary");
    await page.route("**/preview?sheet=Summary", route => route.fulfill({ status: 503, json: { detail: "Fictional worksheet load failure" } }));
    await page.getByLabel(/^Worksheet/).selectOption("Summary");
    await page.getByText("Fictional worksheet load failure", { exact: true }).waitFor();
    assert.equal(await page.getByLabel(/^Worksheet/).inputValue(), "Bid");
    assert(await page.getByTitle("A1 · Fictional bid", { exact: true }).isVisible());
    await page.unroute("**/preview?sheet=Summary");
    await page.getByLabel(/^Worksheet/).selectOption("Summary");
    await page.getByTitle("A1 · Fictional summary", { exact: true }).waitFor();
    await page.getByLabel(/^Worksheet/).selectOption("Bid");
    await page.getByTitle("A1 · Fictional bid", { exact: true }).waitFor();
  });
  await run("mapped company workbook saves, selects and exports filled cells", async () => {
    await hit(page.getByRole("button", { name: /Description.*\*/ }));
    await hit(page.getByTitle("A2 · Description", { exact: true }), "Map description column A");
    await page.getByLabel("First row", { exact: true }).fill("3");
    await page.getByLabel("Last row", { exact: true }).fill("10");
    await hit(page.locator('.map-field').filter({ has: page.locator('span', { hasText: /^Quantity$/ }) }), "Quantity mapping");
    await hit(page.getByTitle("B2 · Quantity", { exact: true }), "Map quantity column B");
    await hit(page.locator('.map-field').filter({ has: page.locator('span', { hasText: /^Unit$/ }) }), "Unit mapping");
    await hit(page.getByTitle("C2 · Unit", { exact: true }), "Map unit column C");
    await hit(page.locator('.map-field').filter({ has: page.locator('span', { hasText: /^Line total$/ }) }), "Total mapping");
    await hit(page.getByTitle("D2 · Amount", { exact: true }), "Map total column D");
    await page.getByLabel("Insert section header rows", { exact: false }).uncheck();
    await hit(page.getByRole("button", { name: "Save mapping", exact: true }));
    await page.getByRole("button", { name: "Edit mapping", exact: true }).first().waitFor();
    const saved = await get(`/library/bidsheets/${sheetId}`);
    assert.equal(saved.mapping.sheet, "Bid"); assert.equal(saved.mapping.lines.columns.description, "A");
    // the bid sheet export lives on Bid & proposal (one home for the proposal and bid sheet)
    await page.goto(base + `/projects/${pid}#bid`);
    await page.locator('select[name="library-bidsheet"]').selectOption(sheetId);
    // Proposal › Track › Files: the bid sheet's XLSX; with open items the readiness check offers the Internal draft
    await hit(page.getByRole("tab", { name: "Track", exact: true }));
    const downloading = page.waitForEvent("download");
    await hit(page.locator("#bid-outputs li").filter({ hasText: /^Bid sheet/ }).getByRole("button", { name: "XLSX", exact: true }), "Bid sheet XLSX");
    const draft = page.getByRole("button", { name: "Download internal draft", exact: true });
    await Promise.race([downloading, draft.waitFor()]);
    if (await draft.isVisible()) await hit(draft);
    const download = await downloading;
    const output = path.join(root, "filled-company-bid.xlsx"); await download.saveAs(output);
    const inspected = spawnSync(process.env.OTP_E2E_PYTHON || "backend/.venv/bin/python", ["-c", "from openpyxl import load_workbook; import sys,json; w=load_workbook(sys.argv[1]); s=w['Bid']; print(json.dumps({'rows':list(s.iter_rows(min_row=3,max_row=10,max_col=4,values_only=True)),'formula':s['D12'].value}))", output], { encoding: "utf8" });
    assert.equal(inspected.status, 0, inspected.stderr);
    const book = JSON.parse(inspected.stdout);
    const line = book.rows.find(r => r[0] === "Fictional supervision");
    assert(line, JSON.stringify(book)); assert.equal(line[1], 3); assert.equal(line[3], 75);
    assert.equal(book.formula, "=SUM(D3:D10)");
    await page.screenshot({ path: path.join(root, "template-workflow.png") });
  });
  assert.deepEqual(errors, []);
} finally { await browser.close(); }
