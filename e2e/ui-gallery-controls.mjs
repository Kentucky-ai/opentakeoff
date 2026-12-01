// Multi-sheet gallery/preview/stitch controls on a fictional two-page PDF.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8017';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(10000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'gallery-controls-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'gallery-controls-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  const { id: pid } = await api('post', '/projects', { name: 'Fictional gallery controls' });
  const r = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'room-plan-set.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) } } }); assert(r.ok(), await r.text());
  const endpoint = `/projects/${pid}/canvas/annotations`, read = () => api('get', endpoint);
  await api('put', endpoint, { base_rev: 0, units: 'imperial', conditions: [{ id: 'floor', finish_tag: 'CPT-1', flooring_type: 'carpet_tile' }], shapes: [], sheets: [{ sheet_id: 'room-plan-set.pdf', units_per_px: 1 / 18 }, { sheet_id: 'room-plan-set.pdf#2', units_per_px: 1 / 18 }], sheet_tabs: [] });
  const cards = page.locator('[data-sheetkey]'), first = page.locator('[data-sheetkey="room-plan-set.pdf"]'), second = page.locator('[data-sheetkey="room-plan-set.pdf#2"]');
  async function gallery() { if (!(await page.getByLabel('Find a sheet', { exact: true }).isVisible())) await hit(page.getByTitle(/^Plan set — every sheet as a picture/), 'Plan set'); /* the gallery button (was "Sheets (N)") */ await first.waitFor(); await second.waitFor(); }
  async function selectBoth() { await gallery(); await hit(first.getByRole('checkbox', { name: /^Select/ }), 'Select first sheet'); await hit(second.getByRole('checkbox', { name: /^Select/ }), 'Select second sheet'); }
  async function wait(check) { for (let i = 0; i < 120; i++) { const a = await read(); if (check(a)) return a; await page.waitForTimeout(100); } assert.fail('Gallery state did not persist'); }
  // with no tabs saved the canvas opens on the first sheet now (it opened on the gallery); the gallery is one click away
  await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-topbar]').waitFor(); await page.waitForTimeout(1000); await gallery();
  await run('gallery search size preview and cancel leave takeoffs unchanged', async () => {
    await hit(page.getByRole('button', { name: 'Medium', exact: true }), 'Medium previews'); assert.equal(await page.locator('.sheet-preview-grid').getAttribute('data-size'), 'medium');
    await hit(page.getByRole('button', { name: 'Large', exact: true }), 'Large previews');
    await page.getByLabel('Find a sheet', { exact: true }).fill('#2'); assert.equal(await cards.count(), 1); await page.getByLabel('Find a sheet', { exact: true }).fill('');
    await hit(first.getByRole('button', { name: /^Preview / }), 'Preview first sheet');
    const dialog = page.getByRole('dialog', { name: /^Sheet preview:/ }); await dialog.locator('canvas').waitFor({ state: 'visible' });
    await hit(dialog.getByRole('button', { name: 'Actual pixels', exact: true }), 'Actual pixels'); assert(await dialog.locator('.actual-pixels').isVisible());
    await hit(dialog.getByRole('button', { name: 'Fit page', exact: true }), 'Fit preview'); await page.keyboard.press('Escape'); await dialog.waitFor({ state: 'hidden' });
    assert.equal((await read()).shapes.length, 0);
  });
  await run('selection ordering levels tabs and side-by-side persist', async () => {
    await selectBoth(); await hit(page.getByRole('button', { name: 'Assign level…', exact: true }), 'Assign level');
    // the level is typed in the selection bar's own field now (it was a window.prompt)
    await page.getByRole('combobox', { name: 'Level for the selected sheets' }).fill('Level 2'); await hit(page.getByRole('button', { name: 'Set level on 2', exact: true }), 'Set level');
    await wait(a => a.sheet_levels?.['room-plan-set.pdf'] === 'Level 2' && a.sheet_levels?.['room-plan-set.pdf#2'] === 'Level 2');
    await selectBoth(); await hit(page.getByRole('button', { name: 'Open all selected (2)', exact: true }), 'Open selected tabs');
    await wait(a => a.sheet_tabs?.includes('room-plan-set.pdf') && a.sheet_tabs?.includes('room-plan-set.pdf#2'));
    await selectBoth(); await hit(page.getByRole('button', { name: 'Group (max 4): 2 sheets', exact: true }), 'Open side by side');
    await wait(a => a.sheet_group?.length === 2);
    await page.reload(); await page.locator('[data-tool-rail]').waitFor(); assert.equal((await read()).sheet_group.length, 2);
    await hit(page.getByRole('button', { name: 'Ungroup', exact: true }), 'Ungroup'); await wait(a => !a.sheet_group?.length);
  });
  await run('rapid stitch activation creates one persisted working surface', async () => {
    await selectBoth(); const button = page.getByRole('button', { name: 'Stitch', exact: true });
    await button.evaluate(el => { el.click(); el.click(); }); coverage.push({ control: 'Stitch selected sheets', status: 'activated-twice' });
    await wait(a => a.stitches?.length > 0); await page.waitForTimeout(600); const a = await read(); assert.equal(a.stitches.length, 1, 'Repeated stitch activation created duplicate surfaces'); assert.equal(a.stitches[0].members.length, 2);
    assert.deepEqual(a.sheet_group, [a.stitches[0].id]); assert(a.sheet_tabs.includes(a.stitches[0].id));
    await page.reload(); await page.locator('[data-tool-rail]').waitFor(); assert.equal((await read()).stitches.length, 1);
    await hit(page.getByRole('button', { name: 'Align', exact: true }), 'Arm stitch alignment'); await page.keyboard.press('Escape');
    assert.deepEqual((await read()).stitches[0].members, a.stitches[0].members);
  });
  await run('stitch deletion refuses live takeoffs visibly then removes an empty surface', async () => {
    let a = await read(); assert.equal(a.stitches.length, 1);
    await page.getByText(/^(Loading sheets…|Rendering sheet…)$/).waitFor({ state: 'hidden' });
    await hit(page.locator('[data-tool-rail]').getByRole('button', { name: 'Rectangle', exact: true }), 'Rectangle on stitch');
    const b = await page.locator('[data-presence-stage]').boundingBox(); assert(b);
    await page.mouse.click(b.x + b.width * .15, b.y + b.height * .25); await page.mouse.click(b.x + b.width * .25, b.y + b.height * .4);
    await wait(x => x.shapes.length === 1); await gallery();
    await hit(page.getByTitle('Delete this stitch (refused while takeoffs live on it)', { exact: true }), 'Refuse deleting measured stitch');
    await page.getByRole('alert').filter({ hasText: /This stitch carries/ }).waitFor(); assert.equal((await read()).stitches.length, 1);
    a = await read(); await api('put', endpoint, { ...a, base_rev: a.rev, shapes: [] }); await page.reload(); await gallery();
    await hit(page.getByTitle('Delete this stitch (refused while takeoffs live on it)', { exact: true }), 'Delete empty stitch'); await wait(x => (x.stitches?.length ?? 0) === 0);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'gallery-controls.png'), fullPage: true });
} finally { await browser.close(); }
