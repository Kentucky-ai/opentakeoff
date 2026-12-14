// Real PDF room schedules, cell citations, room mappings and bounded plan reads.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8016';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
// reading a schedule needs the Plan Indexer; the local tenant has no Kentucky AI key, so the view is stubbed on
await context.route('**/api/kentucky/extensions', r => r.fulfill({ json: { loaded: true, connected: true, plan_indexer: true, extensions: ['plan-indexer'], add_plan_indexer_url: '' } }));
// room schedules are a flooring tool: the projects carry a Flooring work package (owner rule 2026-10-31)
const FLOORS = { work_packages: [{ id: 'floors', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' }], active_work_package_id: 'floors' };
const page = await context.newPage(); page.setDefaultTimeout(12000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'room-schedule-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'room-schedule-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
const panel = page.locator('[data-room-finish]');
async function ready() {
  await page.locator('[data-presence-stage] > canvas').first().waitFor();
  await page.getByText(/^(Loading sheets…|Rendering sheet…)$/).waitFor({ state: 'hidden' });
}
async function fixture(filename, file) {
  const { id } = await api('post', '/projects', { name: 'Fictional room schedule controls', ...FLOORS });
  execFileSync(process.env.OTP_E2E_PYTHON || 'backend/.venv/bin/python', ['e2e/seed-room-schedule.py', root, id]);
  const r = await context.request.post(base + `/api/projects/${id}/upload`, { multipart: { files: { name: filename, mimeType: 'application/pdf', buffer: fs.readFileSync(file) } } }); assert(r.ok(), await r.text());
  await api('put', `/projects/${id}/canvas/annotations`, { base_rev: 0, conditions: [{ id: 'existing', finish_tag: 'CPT-1', flooring_type: 'carpet_tile', work_package_id: 'floors' }], shapes: [], sheets: [{ sheet_id: filename, units_per_px: 1 / 18 }], sheet_tabs: [filename] });
  await page.goto(base + `/projects/${id}/canvas`); await page.locator('[data-tool-rail]').waitFor(); await ready();
  return id;
}
async function boxSchedule() {
  await ready();
  // Import from schedule is the "From schedule" tile in the More tools tray (it was in the ⋯ menu)
  await hit(page.getByRole('button', { name: 'More tools' }).first(), 'More tools');
  await hit(page.locator('#cv-tool-tray').getByRole('button', { name: 'Import a schedule', exact: true }), 'Import room schedule');
  await page.locator('#cv-tool-tray').waitFor({ state: 'detached' });
  // the docks open a beat after load and move the canvas; box only once its layout has settled
  for (let last = '', i = 0; i < 20; i++) { const now = JSON.stringify(await page.locator('[data-presence-stage] > canvas').first().boundingBox()); if (now === last) break; last = now; await page.waitForTimeout(400); }
  const b = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); assert(b);
  // the docked panels cover the canvas's right side; [data-draw-area] is the visible drawing area
  const area = await page.locator('[data-draw-area]').first().boundingBox();
  await page.mouse.click(b.x + b.width * .015, Math.max(b.y, area.y + 4) + b.height * .015);
  await page.mouse.click(Math.min(b.x + b.width * .985, area.x + area.width - 12), Math.min(b.y + b.height * .985, area.y + area.height - 12));
}
// the first box on a freshly opened sheet is sometimes not taken (about 1 run in 5 here: the tool stays armed with no
// corner set); a person boxes again, and so does this, once, saying so
async function openSchedule() {
  await boxSchedule();
  try { await panel.waitFor({ timeout: 8000 }); }
  catch { await page.screenshot({ path: path.join(root, 'room-schedule-retry.png') }); console.log('RETRY the schedule box was not taken; boxing again'); coverage.push({ control: 'Import room schedule', status: 'boxed again' }); await page.keyboard.press('Escape'); await boxSchedule(); await panel.waitFor(); }
}
try {
  await run('room schedule tabs show citations and retain reviewed room mappings', async () => {
    const id = await fixture('room-finish-schedule.pdf', new URL('../scripts/fixtures/room-finish-schedule.pdf', import.meta.url));
    await openSchedule();
    await hit(panel.getByRole('button', { name: 'Rooms', exact: true }), 'Rooms');
    assert.equal(await panel.locator('[data-rf-room]').count(), 5);
    await hit(panel.locator('[data-rf-room="101"]'), 'Show room 101 source cell');
    await page.locator('[data-rf-cell]').waitFor();
    await hit(panel.getByRole('button', { name: /^Check vs parse/ }), 'Check against parsed rooms');
    await hit(panel.locator('[data-rf-diff="103:floor"]'), 'Show differing floor source cell');
    await page.locator('[data-rf-cell]').waitFor();
    await hit(panel.getByRole('button', { name: /^Finishes/ }), 'Finishes');
    assert(await panel.locator('[data-rf-tag="CPT-1"] input').isDisabled());
    assert(!(await panel.locator('[data-rf-tag="ACT-1"] input').isChecked()));
    for (const checkbox of await panel.locator('input[type=checkbox]').all()) if (!(await checkbox.isDisabled()) && await checkbox.isChecked()) await checkbox.uncheck();
    await hit(panel.getByRole('button', { name: 'Use rooms from schedule', exact: true }), 'Use rooms without new conditions');
    await panel.waitFor({ state: 'hidden' });
    let a;
    for (let i = 0; i < 100; i++) { a = await api('get', `/projects/${id}/canvas/annotations`); if (a.conditions[0]?.schedule_rooms?.length) break; await page.waitForTimeout(100); }
    assert.equal(a.conditions.length, 1); assert(a.conditions[0].schedule_rooms.some(r => r.number === '101'));
    await openSchedule(); await hit(panel.getByRole('button', { name: /^Finishes/ }), 'Review finishes again');
    await hit(panel.locator('[data-rf-create]'), 'Create selected room finishes');
    await panel.waitFor({ state: 'hidden' });
    for (let i = 0; i < 100; i++) { a = await api('get', `/projects/${id}/canvas/annotations`); if (a.conditions.length > 1) break; await page.waitForTimeout(100); }
    assert.equal(a.conditions.filter(c => c.finish_tag === 'CPT-1').length, 1);
    assert(a.conditions.some(c => c.finish_tag === 'RB-1' && c.flooring_type === 'base'));
    assert(!a.conditions.some(c => c.finish_tag === 'ACT-1'));
    await page.reload(); await page.locator('[data-tool-rail]').waitFor();
    assert((await api('get', `/projects/${id}/canvas/annotations`)).conditions.find(c => c.finish_tag === 'CPT-1').schedule_rooms.length > 0);
  });
  await run('long plan read continues once and includes page 42', async () => {
    const { id } = await api('post', '/projects', { name: 'Fictional long room schedule', ...FLOORS });
    execFileSync(process.env.OTP_E2E_PYTHON || 'backend/.venv/bin/python', ['e2e/seed-room-schedule.py', root, id]);
    const r = await context.request.post(base + `/api/projects/${id}/upload`, { multipart: { files: { name: 'room-long-set.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, 'room-long-set.pdf')) } } }); assert(r.ok(), await r.text());
    await api('put', `/projects/${id}/canvas/annotations`, { base_rev: 0, conditions: [{ id: 'existing', finish_tag: 'CPT-1', flooring_type: 'carpet_tile', work_package_id: 'floors' }], shapes: [], sheets: [{ sheet_id: 'room-long-set.pdf', units_per_px: 1 / 18 }], sheet_tabs: ['room-long-set.pdf'] });
    await page.goto(base + `/projects/${id}/canvas`); await page.locator('[data-tool-rail]').waitFor(); await ready(); await openSchedule();
    await hit(panel.getByRole('button', { name: /^Plan/ }), 'Plan reconciliation');
    await panel.locator('[data-rf-partial]').waitFor({ timeout: 30000 });
    await panel.getByRole('button', { name: 'Continue', exact: true }).dblclick(); coverage.push({ control: 'Continue plan read', status: 'double-clicked' });
    // Every expected room lives on page 42, immediately beyond the first chunk.
    await panel.locator('[data-rf-plan-room="101"]').waitFor({ timeout: 30000 });
    assert.equal(await panel.locator('[data-rf-plan-room]').count(), 5);
    await hit(panel.locator('[data-rf-plan-room="120"]'), 'Show unmatched room source');
    await page.locator('[data-rf-cell]').waitFor();
    assert.equal((await api('get', `/projects/${id}/canvas/annotations`)).shapes.length, 0);
    await hit(panel.getByRole('button', { name: 'Close', exact: true }).last(), 'Close room schedule');
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'room-schedule.png'), fullPage: true });
} finally { await browser.close(); }
