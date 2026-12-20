// Real local APIs/UI, estimator-authored geometry and owned PDF; zero model calls.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chromium } from 'playwright';
import { saveStarterAssembly } from './w2-library.mjs';
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:18048';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw Error('Use a disposable local tenant');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on('pageerror', error => errors.push(error.message));
async function call(method, path, data) {
  const response = await context.request[method](base + path, data ? { data } : {});
  assert.equal(response.status(), 200, `${method} ${path}: ${await response.text()}`);
  return response.json();
}
try {
  await call('post', '/api/login', { name: seats[0].email, password: seats[0].password, accept_terms: true });
  // Library → Assemblies → Start from a recipe → Save assembly (was: starter select + Clone button)
  const { template, recipe } = await saveStarterAssembly(page, base, 'drywall_board_layers');
  assert.equal(template.starter_version, '1');
  assert.equal(template.parameter_definitions.layers.required, true);
  await page.getByText(`${recipe.name} saved`, { exact: true }).waitFor();
  const project = await call('post', '/api/projects', { name: 'Synthetic typed wall', takeoff_mode: 'full',
    work_packages: [{ id: 'walls', label: 'Drywall walls', trade: 'drywall', suite_id: 'drywall' }], active_work_package_id: 'walls' });
  const upload = await context.request.post(`${base}/api/projects/${project.id}/upload`, { multipart: {
    files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(process.env.OTP_E2E_PDF) } } });
  assert.equal(upload.status(), 200, await upload.text());
  const record = await call('get', `/api/projects/${project.id}`);
  const sourceHash = record.source_files.find(row => row.name === 'A101.pdf').sha256;
  const ann = { sheets: [{ sheet_id: 'A101.pdf', units_per_px: .025, scale_origin: { confirmed: true } }],
    conditions: [{ id: 'board', finish_tag: 'A-1', trade: 'drywall', work_package_id: 'walls', measure_kind: 'area', height_ft: 8, params: {}, buildup: [] }],
    shapes: [{ id: 'owned-wall', sheet_id: 'A101.pdf', condition_id: 'board', measure_role: 'surface_area', height_ft: 8,
      verts_norm: [[1/6,1/6],[5/6,1/6]], computed: { area_sf: 160, perimeter_lf: 20 }, origin: { reviewed: true, source_hash: sourceHash } }] };
  await call('put', `/api/projects/${project.id}/canvas/annotations`, ann);
  await page.goto(`${base}/projects/${project.id}/canvas`);
  await page.getByLabel('Company assembly', { exact: true }).click(); await page.locator(`[role="option"][data-value="${template.id}"]`).click();
  await page.getByRole('button', { name: 'Apply assembly', exact: true }).click();
  await page.getByRole('alert').filter({ hasText: 'Enter Sides' }).waitFor();
  await page.getByLabel('Assembly parameter sides', { exact: true }).fill('2');
  await page.getByLabel('Assembly parameter layers', { exact: true }).fill('2');
  await page.getByRole('button', { name: 'Apply assembly', exact: true }).click();
  await page.waitForTimeout(1000); // Existing debounced annotation save.
  const saved = await call('get', `/api/projects/${project.id}/canvas/annotations`);
  const condition = saved.conditions.find(row => row.id === 'board');
  assert.equal(condition.parameter_metadata.layers.origin, 'user');
  assert.deepEqual(condition.params, { sides: 2, layers: 2 });
  await call('post', `/api/projects/${project.id}/canvas/commit`);
  const model = await call('get', `/api/projects/${project.id}/model`);
  assert.equal(model.scope_items[0].measure.wall_sf, 160);
  assert.equal(model.estimate_lines[0].qty, 640);
  const priced = await call('post', `/api/projects/${project.id}/priced-estimate`);
  assert.equal(priced.lines[0].unit_price, null);
  const checked = await call('get', `/api/projects/${project.id}/canvas/quantity-check`);
  assert.equal(checked.status, 'passed');
  assert.equal(checked.shape_checks[0].quantities.area_sf, 160);
  const receipt = await call('get', `/api/projects/${project.id}/verification-artifacts/${checked.artifact_id}`);
  assert.equal(receipt.freshness, 'current');
  assert.equal(receipt.completion_allowed, false);
  if (process.env.OTP_SCREENSHOT_DIR) {
    fs.mkdirSync(process.env.OTP_SCREENSHOT_DIR, { recursive: true });
    await page.screenshot({ path: process.env.OTP_SCREENSHOT_DIR + '/typed-assembly.png', fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log('Authenticated starter clone, required inputs, typed parameters, real scope/pricing and persisted quantity evidence passed; no model calls.');
} finally { await browser.close(); }
