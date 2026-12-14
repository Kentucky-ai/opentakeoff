// Real PDF text extraction and on-screen schedule approval, without AI calls.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8015';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
// importing from a schedule needs the Plan Indexer; the local tenant has no Kentucky AI key, so the view is stubbed on
await context.route('**/api/kentucky/extensions', r => r.fulfill({ json: { loaded: true, connected: true, plan_indexer: true, extensions: ['plan-indexer'], add_plan_indexer_url: '' } }));
const page = await context.newPage(); page.setDefaultTimeout(10000);
const coverage = [], errors = [], aiCalls = [];
page.on('pageerror', e => errors.push(e.message));
page.on('request', r => { if (r.method() === 'POST' && /\/schedule-scan|\/parse|\/ai\//.test(r.url())) aiCalls.push(r.url()); });
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'schedule-import-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'schedule-import-coverage.json'), JSON.stringify({ coverage, errors, aiCalls }, null, 2)); }
}
try {
  const { id: pid } = await api('post', '/projects', { name: 'Fictional PDF schedule import', work_packages: [{ id: 'floors', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' }], active_work_package_id: 'floors' });
  execFileSync(process.env.OTP_E2E_PYTHON || 'backend/.venv/bin/python', ['e2e/seed-schedule.py', root, pid]);
  const upload = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'finish-schedule.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, 'finish-schedule.pdf')) } } });
  assert(upload.ok(), await upload.text());
  const endpoint = `/projects/${pid}/canvas/annotations`;
  await api('put', endpoint, { base_rev: 0, conditions: [{ id: 'existing', finish_tag: 'LVT-1', flooring_type: 'lvt', work_package_id: 'floors' }], shapes: [], sheets: [{ sheet_id: 'finish-schedule.pdf', units_per_px: 1 / 18 }], sheet_tabs: ['finish-schedule.pdf'] });
  const read = () => api('get', endpoint);
  const dialog = page.getByText(/^Import from schedule —/).locator('..').locator('..');
  async function openImport() {
    await hit(page.getByRole('button', { name: 'More tools' }).first(), 'More tools');
    await hit(page.locator('#cv-tool-tray').getByRole('button', { name: 'Import a schedule', exact: true }), 'Import from schedule');
    // the docks open a beat after load and move the canvas; box only once its layout has settled
    for (let last = '', i = 0; i < 20; i++) { const now = JSON.stringify(await page.locator('[data-presence-stage] > canvas').first().boundingBox()) + await page.evaluate(() => document.elementFromPoint(innerWidth * .6, innerHeight * .5)?.tagName); if (now === last) break; last = now; await page.waitForTimeout(400); }
    const b = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); assert(b);
    // the docked panels cover the canvas's right side; [data-draw-area] is the visible drawing area, so the box's far
    // corner stays inside it
    const area = await page.locator('[data-draw-area]').first().boundingBox();
    const right = Math.min(b.x + b.width * .98, area.x + area.width - 12);
    await page.mouse.click(b.x + b.width * .02, b.y + b.height * .18);
    await page.mouse.click(right, b.y + b.height * .95);   // below the floating dock buttons, still on the sheet
    await dialog.waitFor();
  }
  await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor(); await page.waitForTimeout(1000);
  await run('vector schedule preview permits correction selection and cancel', async () => {
    await openImport();
    await dialog.getByRole('button', { name: 'Create 2 conditions', exact: true }).waitFor();
    const inUse = dialog.getByRole('button', { name: 'LVT-1', exact: true }).locator('..');
    assert(await inUse.getByRole('checkbox').isDisabled());
    const ceiling = dialog.getByRole('button', { name: 'ACT-1', exact: true }).locator('..');
    assert(!(await ceiling.getByRole('checkbox').isChecked()));
    await hit(dialog.getByRole('button', { name: 'CPT-1', exact: true }), 'Edit imported finish code');
    await dialog.locator('input[type=text], input:not([type])').fill('cpt_2');
    await dialog.locator('input[type=text], input:not([type])').press('Escape');
    await dialog.getByRole('button', { name: 'CPT-1', exact: true }).waitFor();
    await hit(dialog.getByRole('button', { name: 'Cancel', exact: true }), 'Cancel import');
    assert.equal((await read()).conditions.length, 1);
  });
  await run('vector schedule create persists edited tags and repeat import prevents duplicates', async () => {
    await openImport();
    await hit(dialog.getByRole('button', { name: 'CPT-1', exact: true }), 'Correct finish code');
    const edit = dialog.locator('input[type=text], input:not([type])'); await edit.fill(' cpt_2 '); await edit.press('Enter');
    await hit(dialog.getByRole('button', { name: 'Create 2 conditions', exact: true }), 'Create reviewed conditions');
    await dialog.waitFor({ state: 'hidden' });
    let saved;
    for (let i = 0; i < 100; i++) { saved = await read(); if (saved.conditions.length === 3) break; await page.waitForTimeout(100); }
    assert.equal(saved.conditions.length, 3);
    assert(saved.conditions.some(c => c.finish_tag === 'CPT_2' && c.flooring_type === 'carpet_tile' && c.spec?.manufacturer === 'Fictional mill'));
    assert(saved.conditions.some(c => c.finish_tag === 'RB-1' && c.flooring_type === 'base'));
    assert(!saved.conditions.some(c => c.finish_tag === 'ACT-1'));
    await page.reload(); await page.locator('[data-tool-rail]').waitFor(); await page.waitForTimeout(1000); await openImport();
    // The manually corrected CPT-2 is a different identity; correct its repeat too.
    await hit(dialog.getByRole('button', { name: 'CPT-1', exact: true }), 'Match corrected code on repeat');
    const repeated = dialog.locator('input[type=text], input:not([type])'); await repeated.fill('CPT-2'); await repeated.press('Enter');
    assert(await dialog.getByRole('button', { name: 'Create 0 conditions', exact: true }).isDisabled());
    await hit(dialog.getByRole('button', { name: 'Close', exact: true }), 'Close repeat import');
    assert.equal((await read()).conditions.length, 3); assert.deepEqual(aiCalls, []);
  });
  await run('imported base measures and commits linear feet', async () => {
    await hit(page.locator('.cv-cond-row').filter({ hasText: 'RB-1' }).getByRole('button').first(), 'Select imported base');
    await hit(page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true }), 'Linear takeoff for imported base');
    const b = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); assert(b);
    await page.mouse.click(b.x + b.width * .1, b.y + b.height * .88);
    await page.mouse.click(b.x + b.width * .3, b.y + b.height * .88);
    await page.keyboard.press('Enter');
    let annotations;
    for (let i = 0; i < 100; i++) { annotations = await read(); if (annotations.shapes.length === 1) break; await page.waitForTimeout(100); }
    const expected = .2 * 740 * 2 / 18; // 20% of the 740pt sheet, rendered at 2 px/pt.
    assert(Math.abs(annotations.shapes[0].computed.perimeter_lf - expected) < .05);
    let baseItem;
    for (let i = 0; i < 200; i++) {
      const model = await api('get', `/projects/${pid}/model`);
      baseItem = model.scope_items.find(item => item.finish_tag === 'RB-1');
      if (baseItem?.measure?.perimeter_lf > 0) break;
      await page.waitForTimeout(150);
    }
    assert.equal(baseItem.flooring_type, 'base');
    assert(Math.abs(baseItem.measure.perimeter_lf - expected) < .05);
    assert.equal(baseItem.measure.area_sf, null); // A linear base has no area quantity.
  });
  assert.deepEqual(errors, []);
  await page.screenshot({ path: path.join(root, 'schedule-import.png'), fullPage: true });
} finally { await browser.close(); }
