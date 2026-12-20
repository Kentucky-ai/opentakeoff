// Authored geometry via authenticated API; normal UI configures the suite and assembly.
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
import { saveStarterAssembly } from "./w2-library.mjs";
const base = process.env.OTP_E2E_URL;
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant.");
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = []; page.on("pageerror", error => errors.push(error.message));
async function call(method, path, data) {
  const response = await context.request[method](base + path, data ? { data } : {});
  assert.equal(response.status(), 200, `${path}: ${await response.text()}`); return response.json();
}
try {
  await call("post", "/api/login", { name: seats[0].email, password: seats[0].password, accept_terms: true });
  await call("put", "/api/company/suites", { on: ["flooring", "drywall"] });
  // Library → Assemblies → Start from a recipe → Save assembly (was: starter select + Clone button)
  const { template } = await saveStarterAssembly(page, base, "drywall_board_purchase");
  const project = await call("post", "/api/projects", { name: "Owned assisted walls", takeoff_mode: "full",
    work_packages: [{ id: "walls", label: "Drywall walls", trade: "drywall", suite_id: "drywall" }], active_work_package_id: "walls" });
  const uploaded = await context.request.post(`${base}/api/projects/${project.id}/upload`, { multipart: { files: { name: "A101.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(process.env.OTP_E2E_PDF) } } });
  assert.equal(uploaded.status(), 200);
  const record = await call("get", `/api/projects/${project.id}`);
  const hash = record.source_files.find(r => r.name === "A101.pdf").sha256;
  await call("put", `/api/projects/${project.id}/canvas/annotations`, {
    sheets: [{ sheet_id: "A101.pdf", units_per_px: .025, scale_origin: { confirmed: true } }],
    conditions: [{ id: "wall", finish_tag: "A-1", trade: "drywall", work_package_id: "walls", measure_kind: "area", height_ft: 8, params: {}, buildup: [] }],
    shapes: [{ id: "run", sheet_id: "A101.pdf", condition_id: "wall", measure_role: "surface_area", height_ft: 8,
      verts_norm: [[1/6,1/6],[5/6,1/6]], origin: { reviewed: true, source_hash: hash }, computed: { area_sf: 160, perimeter_lf: 20 } }] });
  await page.goto(`${base}/projects/${project.id}/canvas`);
  await page.getByText("Assisted Drywall wall inputs", { exact: true }).click();
  await page.getByLabel("Drywall wall type", { exact: true }).fill("Authored test partition");
  for (const [label, value] of [["Sides", "2"], ["Board layers", "2"], ["Board width (ft)", "4"], ["Board length (ft)", "8"], ["Minimum deducted opening (SF)", "0"], ["Insulation layers (0 for none)", "1"], ["Board waste (%)", "10"]]) {
    await page.getByLabel(`Drywall ${label}`, { exact: true }).fill(value);
  }
  await page.getByRole("button", { name: "Apply wall inputs", exact: true }).click();
  await page.getByLabel("Company assembly", { exact: true }).click(); await page.locator(`[role="option"][data-value="${template.id}"]`).click();
  await page.getByRole("button", { name: "Apply assembly", exact: true }).click();
  await page.waitForTimeout(1200); // Existing annotation debounce.
  const ann = await call("get", `/api/projects/${project.id}/canvas/annotations`);
  assert.equal(ann.conditions[0].drywall.layers, 2);
  assert.equal(ann.conditions[0].buildup[0].waste_pct, .1);
  const drawing = page.locator("[data-presence-stage] canvas").first();
  await page.keyboard.press("v");
  const box = await drawing.boundingBox();
  assert.ok(box);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 6);
  await page.getByText("Drywall openings on this run", { exact: true }).click();
  await page.getByRole("button", { name: "Add opening", exact: true }).click();
  for (const [name, value] of [["Start", "2"], ["Width", "3"], ["Sill", "0"], ["Head", "7"]]) {
    await page.getByLabel(`Opening 1 ${name}`, { exact: true }).fill(value);
  }
  await page.getByRole("button", { name: "Apply openings", exact: true }).click();
  await page.waitForTimeout(1200);
  const opened = await call("get", `/api/projects/${project.id}/canvas/annotations`);
  assert.equal(opened.shapes[0].drywall_openings[0].width_ft, 3);
  const reversed = structuredClone(opened);
  reversed.shapes[0].verts_norm.reverse();
  const refused = await context.request.put(`${base}/api/projects/${project.id}/canvas/annotations`, { data: { ...reversed, base_rev: opened.rev } });
  assert.equal(refused.status(), 409);
  assert.match(await refused.text(), /opening/);
  assert.deepEqual(await call("get", `/api/projects/${project.id}/canvas/annotations`), opened);
  await call("post", `/api/projects/${project.id}/canvas/commit`);
  const model = await call("get", `/api/projects/${project.id}/model`);
  assert.equal(model.scope_items[0].measure.wall_sf, 139);
  assert.equal(model.scope_items[0].measure.wall_measurements[0].installed_board_sf, 556);
  assert.equal(model.estimate_lines[0].qty, 20);
  assert.equal((await call("post", `/api/projects/${project.id}/priced-estimate`)).lines[0].unit_price, null);
  assert.equal((await call("get", `/api/projects/${project.id}/canvas/quantity-check`)).status, "passed");
  if (process.env.OTP_E2E_ESTIMATE_VIEW === "1") {
    const { checkEstimateView } = await import("./estimate-view-checks.mjs");
    await checkEstimateView({ page, call, project, base });
    assert.deepEqual(errors, []);
    console.log("Assisted wall and estimate-view browser checks finished without model calls.");
  } else {
  await page.reload();
  await page.getByLabel("Drywall wall type", { exact: true }).waitFor();
  await page.getByText("Rendering sheet...", { exact: true }).waitFor({ state: "hidden" });
  await page.getByLabel("Drywall wall type", { exact: true }).scrollIntoViewIfNeeded();
  if (process.env.OTP_SCREENSHOT_DIR) {
    fs.mkdirSync(process.env.OTP_SCREENSHOT_DIR, { recursive: true });
    await page.screenshot({ path: process.env.OTP_SCREENSHOT_DIR + "/assisted-drywall.png", fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log("Authenticated suite grant, assisted wall form, company starter application, opening editor, real scope/order arithmetic, unpriced estimate and durable quantity check passed. Geometry was authored through the API; no model calls.");
  }
} finally { await browser.close(); }
