// Old OpenTakeoff work opens here with nothing lost, through the real UI (backend/oss_import.py).
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 node e2e/import-old-projects.mjs
// 1. A job archive (.otk) dropped on the Projects page goes through the guided import: it is read and shown first, with the
//    open-source estimate total to the cent, and the project that lands carries the estimate, approvals and RFI (the
//    older direct endpoint dropped all three without a word).
// 2. A browser backup (.otkx) with two projects lands both, and each opens on the canvas with its shapes.
// Expected totals are the open-source app's own (backend/tests/fixtures/oss_import/expected.json).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const fx = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'backend', 'tests', 'fixtures', 'oss_import');
const evidence = process.env.OTP_E2E_EVIDENCE; if (evidence) fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
const page = await context.newPage();
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
const shot = (name) => evidence && page.screenshot({ path: path.join(evidence, name + '.png') });
const get = async (p) => (await context.request.get(base + p)).json();
try {
  // a fresh workspace shows the first-run "sign in" welcome until it is answered: answer it as a person who just wants to work
  const skip = await context.request.post(base + '/api/account/skip'); assert.ok(skip.ok(), 'first-run welcome answered');
  const open = (url) => page.goto(url);
  await open(base + '/projects');

  // 1. an .otk dropped on the page
  const dataTransfer = await page.evaluateHandle(async (bytes) => {
    const dt = new DataTransfer(); dt.items.add(new File([new Uint8Array(bytes)], 'northside-office.otk')); return dt;
  }, [...fs.readFileSync(path.join(fx, 'northside-office.otk'))]);
  await page.locator('.pf').first().dispatchEvent('drop', { dataTransfer });
  const dialog = page.locator('[data-import-projects]');
  await dialog.waitFor({ timeout: 15000 });
  await dialog.getByText('Estimate total, as OpenTakeoff priced it: $12,761.67').waitFor({ timeout: 15000 });
  await shot('1-otk-preview');
  await dialog.getByRole('button', { name: /^Import 1 project/ }).click();
  await dialog.getByText(/estimate \$12,761\.67/).waitFor({ timeout: 30000 });
  await shot('1-otk-done');
  const [northside] = (await get('/api/projects')).filter((p) => p.name === 'Northside Office Fit-out');
  assert.ok(northside, 'the imported project is listed');
  const ann = await get(`/api/projects/${northside.id}/canvas/annotations`);
  assert.equal(ann.shapes.length, 17, 'every shape, the derived column-wrap edge included');
  assert.equal((ann.approvals || []).length, 2, 'approvals come with it');
  const priced = await get(`/api/projects/${northside.id}/priced-estimate`);
  assert.equal(priced.totals.bid_total, 12761.67, 'the estimate total, to the cent');

  // 2. the browser backup, both projects
  await open(base + '/projects');
  await page.getByRole('button', { name: 'More actions' }).click();
  await page.locator('[data-open-import]').first().click();
  await page.locator('input[type=file][accept*="otkx"]').setInputFiles(path.join(fx, 'browser-backup.otkx'));
  await dialog.getByText('It holds 2 projects').waitFor({ timeout: 20000 });
  await dialog.getByText('$3,240.31').first().waitFor();
  await shot('2-otkx-preview');
  await dialog.getByRole('button', { name: /^Import 2 projects/ }).click();
  await dialog.getByText(/St\. Cloud VA Bldg 28 RRTP — 1 plan/).waitFor({ timeout: 40000 });
  await shot('2-otkx-done');
  const va = (await get('/api/projects')).find((p) => p.name === 'St. Cloud VA Bldg 28 RRTP');
  assert.equal((await get(`/api/projects/${va.id}/priced-estimate`)).totals.bid_total, 3240.31);
  await open(`${base}/projects/${va.id}/canvas`);
  await page.locator('.cv-status').getByText(/11 shapes on this sheet/).waitFor({ timeout: 60000 });
  await shot('2-otkx-canvas');
  // 3. the same backup again: the preview says what it already made, and starts with those projects skipped
  await open(base + '/projects');
  await page.getByRole('button', { name: 'More actions' }).click();
  await page.locator('[data-open-import]').first().click();
  await page.locator('input[type=file][accept*="otkx"]').setInputFiles(path.join(fx, 'browser-backup.otkx'));
  await dialog.locator('[data-already-imported]').first().waitFor({ timeout: 20000 });
  assert.equal(await dialog.locator('[data-already-imported]').count(), 2, 'both projects are recognised');
  await dialog.getByText(/Already imported as Northside Office Fit-out/).waitFor();
  assert.equal(await dialog.locator('[data-import-project] input[type=checkbox]:checked').count(), 0, 'skipped by default');
  await shot('3-already-imported');
  await dialog.locator('[data-import-project] input[type=checkbox]').first().check();       // "Import anyway"
  await dialog.getByText(/imported again as a new project/).waitFor();
  // 4. the libraries that came with the .otkx in step 2: materials -> cost library (at their price), assemblies -> assembly
  //    library, defaults only when ticked. Importing the profile again adds nothing and overwrites nothing.
  const items = async () => Object.values((await get('/api/library/costbook')).items || {});
  const dlg = page.locator('[data-import-projects]');
  assert.ok((await items()).some((i) => i.name === 'Carpet tile adhesive' && i.unit_cost === 42), 'a material is in the cost library at its price');
  const asm = (await get('/api/library/templates/assembly')).templates || (await get('/api/library/templates/assembly'));
  assert.ok(JSON.stringify(asm).includes('CPT-1 standard install'), 'an assembly is in the assembly library');
  assert.notEqual((await get('/api/settings')).default_overhead_pct, 10, 'defaults were not applied by default');
  await open(base + '/projects');
  await page.getByRole('button', { name: 'More actions' }).click();
  await page.locator('[data-open-import]').first().click();
  await page.locator('input[type=file][accept*="otkx"]').setInputFiles(path.join(fx, 'estimator.otprofile'));
  await dlg.locator('[data-library-plan]').waitFor({ timeout: 20000 });
  await dlg.getByText(/nothing new to add/).first().waitFor();
  await dlg.getByText(/Already in your cost library/).waitFor();
  await dlg.getByText(/Stamps: Plank \/ tile direction/).waitFor();
  await dlg.getByText('Bluegrass Flooring LLC').first().waitFor();
  const defaultsBox = dlg.locator('label', { hasText: 'Estimating defaults' }).locator('input[type=checkbox]');
  assert.equal(await defaultsBox.isChecked(), false, 'defaults are unticked by default');
  await shot('4-profile-preview');
  await defaultsBox.check();
  await dlg.getByRole('button', { name: /^Import library/ }).click();
  await dlg.getByText(/Kept for review, by name — stamps/).waitFor({ timeout: 30000 });
  await shot('4-profile-done');
  assert.equal((await get('/api/settings')).default_overhead_pct, 10, 'defaults applied when ticked');
  assert.equal((await items()).filter((i) => i.name === 'Carpet tile adhesive').length, 1, 'no duplicate material');
  assert.deepEqual(errors, [], 'no page errors');
  console.log('OK: .otk drop is guided, a second import of the same file is recognised, estimates carried to the cent ($12,761.67, $3,240.31), canvas opens with its shapes');
} finally {
  await browser.close();
}
