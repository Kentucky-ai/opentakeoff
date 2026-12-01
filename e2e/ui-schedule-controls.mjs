// Real local schedule actions and persistence; extraction is a fictional fixture.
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
const page = await context.newPage(); page.setDefaultTimeout(8000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'schedule-controls-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'schedule-controls-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  // The finish schedule is a Flooring section of Scope: the project bids a Flooring work package (owner rule 2026-10-31).
  const { id: pid } = await api('post', '/projects', { name: 'Fictional schedule controls', work_packages: [{ id: 'floors', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' }], active_work_package_id: 'floors' });
  execFileSync(process.env.OTP_E2E_PYTHON || 'backend/.venv/bin/python', ['e2e/seed-schedule.py', root, pid]);
  const endpoint = `/projects/${pid}`;
  const row = tag => page.locator('.row').filter({ hasText: tag }).filter({ has: page.locator('[title="source sheet"]') });
  const panel = tag => row(tag).locator('..');
  await run('schedule loading failure offers retry', async () => {
    await page.route('**/cross-reference', r => r.fulfill({ status: 503, json: { detail: 'Fictional schedule unavailable' } }));
    await page.goto(base + endpoint + '#scope'); await page.reload();
    await page.getByText(/Fictional schedule unavailable/).waitFor();
    await page.unroute('**/cross-reference');
    await hit(page.getByRole('button', { name: 'Retry finish schedule', exact: true }), 'Retry finish schedule');
    await row('LVT-UI').waitFor();
  });
  await run('failed schedule adoption keeps rows available and retries', async () => {
    await page.goto(base + endpoint + '#scope'); await page.reload();
    const add = row('LVT-UI').getByTitle('Add as lvt condition', { exact: true }); await add.waitFor();
    await page.route('**/canvas/add-condition', r => r.fulfill({ status: 503, json: { detail: 'Fictional condition save failed' } }));
    await hit(add, 'Add schedule condition');
    await page.getByText(/Fictional condition save failed/).waitFor();
    assert(await row('LVT-UI').isVisible(), 'Failed adoption removed every schedule control');
    assert(!(await api('get', endpoint + '/canvas/annotations')).conditions.some(c => c.finish_tag === 'LVT-UI'));
    await page.unroute('**/canvas/add-condition');
    await hit(add, 'Retry schedule condition');
    const remove = row('LVT-UI').getByTitle('Remove this condition from the takeoff', { exact: true }); await remove.waitFor();
    assert.equal((await api('get', endpoint + '/canvas/annotations')).conditions.filter(c => c.finish_tag === 'LVT-UI').length, 1);
    await hit(remove, 'Remove schedule condition'); await add.waitFor();
    assert(!(await api('get', endpoint + '/canvas/annotations')).conditions.some(c => c.finish_tag === 'LVT-UI'));
  });
  await run('failed schedule correction retains the value and retries', async () => {
    await page.goto(base + endpoint + '#scope'); await page.reload(); await hit(row('LVT-UI'), 'Expand schedule row');
    const field = panel('LVT-UI').getByLabel('Manufacturer', { exact: false });
    await page.route('**/corrections', r => r.fulfill({ status: 503, json: { detail: 'Fictional correction failed' } }));
    await field.fill('Fictional corrected mill'); await field.press('Tab');
    await page.getByText(/Fictional correction failed/).waitFor();
    assert(await field.isVisible(), 'Failed correction hid the edited value'); assert.equal(await field.inputValue(), 'Fictional corrected mill');
    await page.unroute('**/corrections');
    await hit(panel('LVT-UI').getByRole('button', { name: 'Retry Manufacturer', exact: true }), 'Retry Manufacturer correction');
    await panel('LVT-UI').getByText('✓ logged', { exact: true }).waitFor();
    await page.reload(); await hit(row('LVT-UI'), 'Reopen saved schedule row');
    assert.equal(await panel('LVT-UI').getByLabel('Manufacturer', { exact: false }).inputValue(), 'Fictional corrected mill');
  });
  await run('schedule review and trade scope survive reload', async () => {
    await page.goto(base + endpoint + '#scope'); await page.reload(); await hit(row('CPT-UI'), 'Open review controls');
    await hit(panel('CPT-UI').getByRole('button', { name: '✓ Confirm row', exact: true }), 'Confirm schedule row');
    await panel('CPT-UI').getByRole('button', { name: '✓ Confirm row', exact: true }).waitFor({ state: 'hidden' });
    await hit(panel('CPT-UI').getByRole('button', { name: /Not ours/ }), 'Not our scope');
    await page.getByRole('button', { name: /Other trades \(1\)/ }).waitFor();
    await page.reload(); await hit(page.getByRole('button', { name: /Other trades \(1\)/ }), 'Show other trades');
    await hit(row('CPT-UI'), 'Open other-trade row');
    await hit(panel('CPT-UI').getByRole('button', { name: /This is ours/ }), 'Restore our scope');
    await page.getByRole('button', { name: /Other trades \(1\)/ }).waitFor({ state: 'hidden' });
    const saved = await api('get', endpoint + '/cross-reference');
    const finish = saved.tags.find(t => t.tag === 'CPT-UI'); assert.equal(finish.status, 'scheduled_not_scoped'); assert.equal(finish.schedule.needs_review, false);
  });
  assert.deepEqual(errors, []);
  await page.screenshot({ path: path.join(root, 'schedule-controls.png'), fullPage: true });
} finally { await browser.close(); }
