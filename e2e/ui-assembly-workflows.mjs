// Company rates and assemblies in a disposable local tenant; no provider calls.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { chromium } from "playwright";

const root = process.env.OTP_UI_ROOT;
assert(root);
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8008";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
let pid = fs.readFileSync(path.join(root, "project-id"), "utf8").trim();
const suffix = Date.now();
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", args: ["--no-sandbox"] });
const context = await browser.newContext({ storageState: path.join(root, "session.json"), viewport: { width: 1440, height: 1000 } });
const page = await context.newPage(), coverage = [], errors = [];
page.setDefaultTimeout(15000);
page.on("pageerror", e => errors.push(e.message));
page.on("dialog", d => d.accept());
async function get(route) { const r = await context.request.get(base + "/api" + route); assert(r.ok(), await r.text()); return r.json(); }
async function hit(locator, label) { const control = label || await locator.getAttribute("aria-label") || await locator.innerText(); await locator.click(); coverage.push({ control, status: "clicked" }); }
async function wait(check) { for (let i = 0; i < 300; i++) { const value = await check(); if (value) return value; await page.waitForTimeout(100); } assert.fail("Expected saved effect did not arrive"); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log("START", name);
  try { await fn(); coverage.push({ case: name, status: "passed" }); console.log("PASS", name); }
  catch (e) { coverage.push({ case: name, status: "failed", error: e.message }); await page.screenshot({ path: path.join(root, "assembly-failure.png") }); throw e; }
  finally { fs.writeFileSync(path.join(root, "assembly-coverage.json"), JSON.stringify({ coverage, errors }, null, 2)); }
}
const costs = () => get("/library/costbook");
const named = label => `${label} ${suffix}`;
let assemblyId, paintId, productivityId;
async function fill(label, value, scope = page) { const input = scope.getByLabel(label, { exact: true }); await input.fill(String(value)); await input.press("Tab"); }
async function saveEntry(editor) { await hit(editor.getByRole("button", { name: "Add entry", exact: true })); await editor.waitFor({ state: "hidden" }); }
try {
  // Library → Items: "Add item" opens the item inspector ("Add an item"); its submit button is "Add item".
  async function openNewItem(name, price) {
    await page.goto(base + "/library?tab=cost_items");
    await hit(page.locator(".lib-items").getByRole("button", { name: "Add item", exact: true }).first());
    const editor = page.getByRole("dialog", { name: "Add an item", exact: true });
    await editor.getByLabel("Name", { exact: true }).fill(name);
    await editor.getByLabel(/^Material \//).fill(String(price));
    return editor;
  }
  await run("duplicate Add entry clicks create only one cost item", async () => {
    const name = `Fictional single-save item ${suffix}`;
    const editor = await openNewItem(name, 10);
    let release, arrived;
    const gate = new Promise(resolve => release = resolve), sent = new Promise(resolve => arrived = resolve);
    await page.route("**/api/library/costbook/items/*", async route => { arrived(); await gate; await route.continue(); });
    const add = editor.getByRole("button", { name: "Add item", exact: true });
    await hit(add); await sent;
    const saving = editor.getByRole("button", { name: "Saving…", exact: true });
    if (await add.count() && !await add.isDisabled()) await hit(add, "Repeated Add item while saving");
    else { assert(await saving.isDisabled()); coverage.push({ control: "Repeated Add item", status: "disabled-while-saving" }); }
    release(); await editor.waitFor({ state: "hidden" });
    await page.unroute("**/api/library/costbook/items/*");
    await page.waitForTimeout(300);
    const found = (await costs()).items.filter(row => row.name === name);
    assert.equal(found.length, 1, "Repeated clicks must not mint duplicate company prices");
  });
  await run("retrying a lost create response reuses the same cost item", async () => {
    const name = `Fictional retried item ${suffix}`;
    const editor = await openNewItem(name, 12);
    let once = true;
    await page.route("**/api/library/costbook/items/*", async route => {
      if (!once) return route.continue();
      once = false; const saved = await route.fetch(); assert(saved.ok());
      await route.fulfill({ status: 503, json: { detail: "Fictional lost save response" } });
    });
    await hit(editor.getByRole("button", { name: "Add item", exact: true }));
    await editor.getByText("Fictional lost save response", { exact: true }).waitFor();
    assert.equal(await editor.getByLabel("Name", { exact: true }).inputValue(), name);
    await hit(editor.getByRole("button", { name: "Add item", exact: true }));
    await editor.waitFor({ state: "hidden" }); await page.unroute("**/api/library/costbook/items/*");
    assert.equal((await costs()).items.filter(row => row.name === name).length, 1);
  });
  // Library rate lists (CostbookPanel): Labor shows Labor classes, Crews and Productivity as three lists, each with its
  // own Add button; a row opens its inspector (titled "Add a …" or the row's name) with an explicit Save.
  const rateForm = (title) => page.getByRole("dialog", { name: title, exact: true });
  async function addRate(list, button, title, fields) {
    const scope = list ? page.getByRole("region", { name: list, exact: true }) : page.locator(".lib-rates");
    await hit(scope.getByRole("button", { name: button, exact: true }).first());
    const editor = rateForm(title);
    for (const [label, value] of fields) await editor.getByLabel(label, { exact: true }).fill(String(value));
    return editor;
  }
  async function submit(editor, label) { await hit(editor.getByRole("button", { name: label, exact: true })); await editor.waitFor({ state: "hidden" }); }
  await run("labor, equipment, crew and productivity editors preserve calculated rates", async () => {
    await page.goto(base + "/library?tab=labor_crews");
    let editor = await addRate("Labor classes", "Add labor class", "Add a labor class",
      [["Name / description", named("Fictional installer")], ["Base wage / hour", 20], ["Burden %", 25], ["Fringe / hour", 2], ["Overtime multiplier", 1]]);
    await editor.getByText("$27.00 / hr", { exact: false }).waitFor(); // the loaded rate, live
    await submit(editor, "Add labor class");
    let book = await costs(); const labor = book.labor_classes.find(r => r.name === named("Fictional installer")); assert.equal(labor.loaded_rate, 27);
    await page.goto(base + "/library?tab=equipment");
    editor = await addRate("", "Add equipment rate", "Add an equipment rate", [["Name / description", named("Fictional lift")], ["Rate", 80]]);
    await editor.locator("label.lib-f", { has: page.locator("span", { hasText: /^Rate period$/ }) }).locator("select").selectOption("day");
    assert.equal(await editor.getByLabel("Hours per period", { exact: true }).inputValue(), "8");
    await submit(editor, "Add equipment rate");
    book = await costs(); const equipment = book.equipment.find(r => r.name === named("Fictional lift"));
    await page.goto(base + "/library?tab=labor_crews");
    editor = await addRate("Crews", "Add crew", "Add a crew", [["Name / description", named("Fictional two-person crew")]]);
    await hit(editor.getByRole("button", { name: "Add a member", exact: true }));
    await editor.getByLabel("Member 1", { exact: true }).selectOption(labor.id); await editor.getByLabel("Member 1 count", { exact: true }).fill("2");
    await hit(editor.getByRole("button", { name: "Add equipment", exact: true }));
    await editor.getByLabel("Equipment 1", { exact: true }).selectOption(equipment.id);
    await submit(editor, "Add crew");
    book = await costs(); const crew = book.crews.find(r => r.name === named("Fictional two-person crew")); assert.equal(crew.hourly_rate, 64, "2 × (20 × 1.25 + 2) + 80 / 8");
    editor = await addRate("Productivity", "Add productivity rate", "Add a productivity rate", []);
    assert.equal(await editor.getByLabel("Unit", { exact: true }).inputValue(), "", "Production units must not default to each for area or length labor");
    await editor.getByLabel("Name / description", { exact: true }).fill(named("Fictional coating rate"));
    await editor.getByLabel("Labor line", { exact: true }).fill(named("Fictional coating labor"));
    await editor.locator("label.lib-f", { has: page.locator("span", { hasText: /^Crew$/ }) }).locator("select").selectOption(crew.id); await editor.getByLabel("Units per crew-hour", { exact: true }).fill("20");
    await submit(editor, "Add productivity rate");
    book = await costs(); productivityId = book.productivity.find(r => r.name === named("Fictional coating rate")).id;
    editor = await openNewItem(named("Fictional coating"), 10);
    await editor.getByLabel("Unit", { exact: true }).fill("gal");
    await hit(editor.getByRole("button", { name: "Add item", exact: true })); await editor.waitFor({ state: "hidden" });
    paintId = (await costs()).items.find(r => r.name === named("Fictional coating")).id;
    fs.writeFileSync(path.join(root, "assembly-fixture.json"), JSON.stringify({ paintId, productivityId, suffix }));
  });
  await run("editing crew rates propagates and referenced-rate deletion is refused", async () => {
    await page.goto(base + "/library?tab=labor_crews");
    const crewRate = async () => (await costs()).crews.find(r => r.name === named("Fictional two-person crew"))?.hourly_rate;
    async function editRate(list, name) {
      await hit(page.getByRole("region", { name: list, exact: true }).getByRole("button", { name: `Edit ${name}`, exact: true }));
      return rateForm(name);
    }
    let editor = await editRate("Labor classes", named("Fictional installer"));
    await editor.getByLabel("Base wage / hour", { exact: true }).fill("30"); await submit(editor, "Save");
    await wait(async () => await crewRate() === 89);
    editor = await editRate("Labor classes", named("Fictional installer"));
    await editor.getByLabel("Base wage / hour", { exact: true }).fill("20"); await submit(editor, "Save");
    await wait(async () => await crewRate() === 64);
    editor = await editRate("Labor classes", named("Fictional installer"));
    await hit(editor.getByRole("button", { name: "Delete", exact: true }));
    await hit(page.getByRole("button", { name: "Delete", exact: true }).last()); // confirm
    await editor.getByRole("alert").filter({ hasText: /referenc|used by|crew/i }).waitFor();
    assert((await costs()).labor_classes.some(r => r.name === named("Fictional installer")));
    await hit(editor.getByRole("button", { name: "Cancel", exact: true })); await editor.waitFor({ state: "hidden" });
    editor = await editRate("Crews", named("Fictional two-person crew"));
    await hit(editor.getByRole("button", { name: "Remove equipment 1", exact: true }));
    await submit(editor, "Save");
    await wait(async () => await crewRate() === 54);
    editor = await editRate("Crews", named("Fictional two-person crew"));
    await hit(editor.getByRole("button", { name: "Add equipment", exact: true }));
    const equipment = (await costs()).equipment.find(r => r.name === named("Fictional lift"));
    await editor.getByLabel("Equipment 1", { exact: true }).selectOption(equipment.id);
    await submit(editor, "Save");
    await wait(async () => await crewRate() === 64);
  });
  // Library › Assemblies (AssemblyLibraryPanel): "New assembly" opens an unsaved draft; Inputs are typed parameters,
  // components pick their quantity form (Custom formula) and their price (item or productivity rate); Save assembly.
  const part = (n) => page.getByRole("group", { name: `Component ${n}`, exact: true });
  const field = (scope, label) => scope.locator("label.lib-f").filter({ has: page.locator("span", { hasText: new RegExp(`^${label}$`) }) }).locator("input, select").first();
  await run("assembly component formulas, parameters and pending-save edits", async () => {
    if (!paintId) ({ paintId, productivityId } = JSON.parse(fs.readFileSync(path.join(root, "assembly-fixture.json"))));
    await page.goto(base + "/library?tab=assembly");
    await hit(page.locator(".lib-asm").getByRole("button", { name: "New assembly", exact: true }).first());
    await page.getByText(/nothing is saved until you save it/).first().waitFor();
    const editorHead = page.locator(".lib-asm-head");
    await field(editorHead, "Name").fill(named("Fictional wall coating")); await field(editorHead, "Trade").fill("paint");
    assert.equal(await page.getByRole("button", { name: "Export template", exact: true }).count(), 0, "an unsaved draft cannot be exported");
    assert.equal(await page.getByRole("button", { name: "Duplicate", exact: true }).count(), 0, "an unsaved draft cannot be duplicated");
    await field(editorHead, "Measured as").selectOption("linear");
    await hit(page.getByRole("button", { name: "Add an input", exact: true }));
    const inputName = page.getByLabel("Name of input input_1", { exact: true }); await inputName.fill("height_ft"); await inputName.press("Tab");
    await page.getByLabel("Unit of height_ft", { exact: true }).selectOption("ft"); // a height is a length: typed inputs carry units
    await page.getByLabel("Default height_ft", { exact: true }).fill("8");
    const one = part(1);
    await field(one, "Priced from").selectOption(paintId);
    await field(one, "Quantity").selectOption("custom");
    await field(one, "Formula").fill("perimeter_lf *");
    await one.locator("label.lib-f", { hasText: /covers$/ }).locator("input").fill("100");
    const save = page.getByRole("button", { name: "Save assembly", exact: true });
    // the server reads the formula: an unreadable one is refused on save, and the draft stays as typed
    await hit(save); await page.locator(".lib-asm-editor").getByRole("alert").waitFor();
    assert.equal((await get("/library/templates/assembly")).templates.filter(r => r.name === named("Fictional wall coating")).length, 0);
    assert.equal(await field(one, "Formula").inputValue(), "perimeter_lf *", "the unreadable formula stays editable");
    await field(one, "Formula").fill("perimeter_lf * height_ft");
    await hit(page.getByRole("button", { name: "Add a component", exact: true }));
    const two = part(2);
    await field(two, "Component").fill(named("Fictional coating labor")); await field(two, "Unit").fill("sf");
    await field(two, "Cost type").selectOption("labor");
    await field(two, "Quantity").selectOption("custom"); await field(two, "Formula").fill("perimeter_lf * height_ft");
    await field(two, "Or a productivity rate").selectOption(productivityId);
    let release, arrived;
    const gate = new Promise(resolve => release = resolve), sent = new Promise(resolve => arrived = resolve);
    await page.route("**/api/library/templates/assembly", async route => { if (route.request().method() !== "POST") return route.continue(); arrived(); await gate; await route.continue(); });
    const created = page.waitForResponse(r => r.request().method() === "POST" && new URL(r.url()).pathname === "/api/library/templates/assembly");
    await hit(save); await sent;
    const name = field(editorHead, "Name");
    const editable = await name.isEditable();
    if (editable) await name.fill(named("Fictional newer draft"));
    else coverage.push({ control: "Assembly fields", status: "disabled-while-saving" });
    release(); assemblyId = (await (await created).json()).id;
    await page.getByText(/ saved$/).first().waitFor();
    assert.equal(await name.inputValue(), named(editable ? "Fictional newer draft" : "Fictional wall coating"), "A save response cannot erase an edit accepted while saving");
    await page.unroute("**/api/library/templates/assembly");
    const savedRow = (await get("/library/templates/assembly")).templates.find(r => r.id === assemblyId);
    assert.deepEqual(savedRow.params, { height_ft: 8 });
    assert.equal(savedRow.components[0].qty_formula, "perimeter_lf * height_ft"); assert.equal(savedRow.components[1].productivity_ref, productivityId);
    fs.writeFileSync(path.join(root, "assembly-id"), assemblyId);
  });
  await run("assembly export and import preserve components and cost references", async () => {
    if (!assemblyId) assemblyId = fs.readFileSync(path.join(root, "assembly-id"), "utf8").trim();
    await page.goto(base + `/library?tab=assembly&id=${assemblyId}`);
    const current = () => new URL(page.url()).searchParams.get("id");
    const [download] = await Promise.all([page.waitForEvent("download"), hit(page.getByRole("button", { name: "Export template", exact: true }))]);
    const file = path.join(root, "fictional-assembly.json"); await download.saveAs(file);
    const exported = JSON.parse(fs.readFileSync(file, "utf8"));
    assert(fs.statSync(file).size > 100);
    await page.getByLabel("Import assembly template", { exact: true }).setInputFiles(file);
    const modal = page.getByRole("dialog", { name: "Import template", exact: true }); await modal.waitFor();
    await hit(modal.getByRole("button", { name: "Cancel", exact: true }));
    await page.getByLabel("Import assembly template", { exact: true }).setInputFiles(file);
    await hit(modal.getByRole("button", { name: "Import as a new template", exact: true })); await modal.waitFor({ state: "hidden" });
    await wait(async () => current() && current() !== assemblyId);
    const importedId = current(); assert.notEqual(importedId, assemblyId);
    const rows = (await get("/library/templates/assembly")).templates;
    const original = rows.find(r => r.id === assemblyId), imported = rows.find(r => r.id === importedId);
    assert.deepEqual(imported.components, original.components); assert.deepEqual(imported.params, original.params);
    await hit(page.getByRole("button", { name: "Duplicate", exact: true })); // an unsaved "(copy)" draft
    await hit(page.getByRole("button", { name: "Save assembly", exact: true }));
    await wait(async () => (await get("/library/templates/assembly")).templates.length === rows.length + 1);
    await wait(async () => current() && current() !== importedId);
    const copyId = current(); assert.notEqual(copyId, importedId);
    await hit(page.getByRole("button", { name: "Delete", exact: true }));
    await hit(page.getByRole("button", { name: "Delete", exact: true }).last()); // confirm
    await wait(async () => !(await get("/library/templates/assembly")).templates.some(r => r.id === copyId));
    assert(exported);
  });
  await run("apply a formula assembly to a drawn linear takeoff and change its height", async () => {
    if (!assemblyId) assemblyId = fs.readFileSync(path.join(root, "assembly-id"), "utf8").trim();
    const created = await context.request.post(base + "/api/projects", { data: { name: "Fictional assembly takeoff" } }); assert(created.ok()); pid = (await created.json()).id;
    fs.writeFileSync(path.join(root, "assembly-project-id"), pid);
    const uploaded = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: "room-plan-set.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(new URL("../scripts/fixtures/room-plan-set.pdf", import.meta.url)) } } }); assert(uploaded.ok());
    const seeded = await context.request.put(base + `/api/projects/${pid}/canvas/annotations`, { data: { base_rev: 0, units: "imperial", conditions: [{ id: "fixture-coating", finish_tag: "P-1", color: "#558866", fill: "#558866", hatch: "solid", multiplier: 1 }], shapes: [], sheets: [{ sheet_id: "room-plan-set.pdf", units_per_px: 1 / 18 }], sheet_tabs: ["room-plan-set.pdf"] } }); assert(seeded.ok(), await seeded.text());
    await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
    await page.getByLabel("Company assembly", { exact: true }).click(); await page.locator(`[role="option"][data-value="${assemblyId}"]`).click();
    await hit(page.getByRole("button", { name: "Apply assembly", exact: true }));
    await wait(async () => (await get(`/projects/${pid}/canvas/annotations`)).conditions.some(c => c.assembly_id === assemblyId));
    const rail = page.locator('[data-tool-rail]'); await hit(rail.getByRole("button", { name: "Linear", exact: true }));
    const box = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); assert(box);
    for (const x of [100, 460]) await page.mouse.click(box.x + box.width * x / 900, box.y + box.height * 350 / 600);
    await page.keyboard.press("Enter");
    const annotation = await wait(async () => { const a = await get(`/projects/${pid}/canvas/annotations`); return a.shapes.some(s => s.measure_role === "linear") && a; });
    const length = annotation.shapes.filter(s => s.measure_role === "linear").reduce((sum, shape) => sum + shape.computed.perimeter_lf, 0); assert(length > 0);
    async function checkHeight(height) {
      const m = await wait(async () => { const response = await context.request.get(base + `/api/projects/${pid}/model`); if (!response.ok()) return false; const value = await response.json(); return value.estimate_lines?.some(l => l.productivity_ref && Math.abs(l.qty - length * height) < .02) && value; });
      const material = m.estimate_lines.find(l => l.cost_item_ref), labor = m.estimate_lines.find(l => l.productivity_ref);
      assert(Math.abs(material.base_qty - length * height) < .02); assert.equal(material.qty, Math.ceil(length * height / 100));
      const priced = await get(`/projects/${pid}/priced-estimate`);
      const materialCost = priced.lines.find(l => l.id === material.id), laborCost = priced.lines.find(l => l.id === labor.id);
      assert.equal(materialCost.extended, material.qty * 10);
      assert(Math.abs(laborCost.hours - length * height / 20) < .02);
      assert(Math.abs(laborCost.extended - Math.round(length * height / 20 * 64 * 100) / 100) < .02);
    }
    await checkHeight(8);
    await fill("Condition parameter height_ft", 10); await checkHeight(10);
    const before = (await get(`/projects/${pid}/canvas/annotations`)).conditions.find(c => c.assembly_id === assemblyId);
    await fill("Condition parameter height_ft", -1); await page.getByRole("alert").filter({ hasText: "Enter a non-negative parameter value." }).waitFor();
    assert.equal((await get(`/projects/${pid}/canvas/annotations`)).conditions.find(c => c.id === before.id).params.height_ft, 10);
    await fill("Condition parameter height_ft", 10);
    await page.screenshot({ path: path.join(root, "assembly-takeoff.png") });
  });
  await run("estimator library access stays read-only", async () => {
    if (!assemblyId) assemblyId = fs.readFileSync(path.join(root, "assembly-id"), "utf8").trim();
    const limited = await browser.newContext({ viewport: { width: 1366, height: 768 } });
    try {
      const seat = JSON.parse(fs.readFileSync(path.join(root, "seats.json")))[1];
      const login = await limited.request.post(base + "/api/login", { data: { name: seat.email, password: seat.password, accept_terms: true } }); assert(login.ok());
      const reader = await limited.newPage(); reader.on("pageerror", e => errors.push(e.message));
      await reader.goto(base + `/library?tab=assembly&id=${assemblyId}`);
      await reader.locator(".lib-asm-head").waitFor();
      assert.equal(await reader.getByRole("button", { name: "New assembly", exact: true }).count(), 0);
      assert(await reader.locator(".lib-asm-head").locator("input").first().isDisabled(), "assembly fields are read-only");
      assert.equal(await reader.getByRole("button", { name: "Duplicate", exact: true }).count(), 0);
      assert.equal(await reader.getByRole("button", { name: /^Save/ }).count(), 0);
      assert.equal(await reader.getByLabel("Import assembly template", { exact: true }).count(), 0);
      await reader.goto(base + "/library?tab=cost_items"); await reader.getByRole("table", { name: "Items" }).locator("tbody tr").first().waitFor();
      assert.equal(await reader.locator(".lib-items").getByRole("button", { name: "Add item", exact: true }).count(), 0);
      assert.equal(await reader.getByRole("textbox", { name: /^Material for / }).count(), 0, "no editable price cells");
      coverage.push({ control: "Estimator library mutation controls", status: "disabled-or-hidden-as-designed" });
    } finally { await limited.close(); }
  });
  assert.deepEqual(errors, []);
} finally { await browser.close(); }
