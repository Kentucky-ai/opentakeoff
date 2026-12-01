// Accounting preset controls against a fictional local estimate.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8016';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(10000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label || await loc.innerText(), status: 'clicked' }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'export-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'export-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
let original;
try {
  original = await api('get', '/library/accounting-presets/generic');
  const { id } = await api('post', '/projects', { name: 'Fictional accounting recovery' });
  await page.goto(base + '/projects/' + id + '#estimate'); // the empty Estimate offers Apply template…
  await hit(page.getByRole('button', { name: 'Apply template…', exact: true }), 'Apply estimate template');
  await hit(page.getByRole('dialog', { name: 'Apply estimate template' }).getByRole('button', { name: 'Apply to this estimate', exact: true }), 'Apply template to estimate');
  await page.getByRole('dialog', { name: 'Apply estimate template' }).waitFor({ state: 'hidden' });
  await page.goto(base + '/projects/' + id + '#audit');
  // #audit opens Proposal › Track; its Files list keeps the accounting exports under "More formats"
  const box = page.locator('#bid-outputs'), preset = box.getByLabel('Accounting column preset', { exact: true });
  await hit(box.getByText('More formats', { exact: true }), 'More formats');
  const profile = box.getByLabel('Accounting profile', { exact: true });
  await run('loading a preset keeps its selected profile stable', async () => {
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/library/accounting-presets/generic', async route => { started = true; await gate; await route.continue(); });
    await hit(box.getByRole('button', { name: 'Edit column preset', exact: true }), 'Edit column preset');
    for (let i = 0; i < 100 && !started; i++) await page.waitForTimeout(25); assert(started);
    try { assert(await profile.isDisabled(), 'Profile can change while the old preset request is pending'); coverage.push({ control: 'Accounting profile', status: 'disabled-while-loading' }); }
    finally { release(); }
    await preset.waitFor(); await page.unroute('**/library/accounting-presets/generic');
  });
  await run('unsaved preset edits block actions that would discard them', async () => {
    if (!(await preset.isVisible())) await hit(box.getByRole('button', { name: 'Edit column preset', exact: true }), 'Edit column preset');
    const header = preset.getByLabel('Column 1 header', { exact: true }); await header.fill('Fictional unsaved header');
    assert(await box.getByRole('button', { name: 'Budget CSV', exact: true }).isDisabled(), 'Export reloads and discards the unsaved preset');
    assert(await profile.isDisabled()); assert(await preset.getByRole('button', { name: 'Close preset', exact: true }).isDisabled());
    await hit(preset.getByRole('button', { name: 'Discard preset changes', exact: true }), 'Discard preset changes');
    assert.equal(await header.inputValue(), original.columns[0].header);
    assert(!(await profile.isDisabled()));
  });
  await run('preset save failure retains edits and retry changes the exported header', async () => {
    if (!(await preset.isVisible())) await hit(box.getByRole('button', { name: 'Edit column preset', exact: true }), 'Edit column preset');
    const header = preset.getByLabel('Column 1 header', { exact: true }); await header.fill('Fictional budget code');
    await preset.getByLabel('Account mappings', { exact: true }).fill('09=6100');
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/library/accounting-presets/generic', async route => {
      if (route.request().method() !== 'PUT') return route.continue();
      started = true; await gate; await route.fulfill({ status: 503, json: { detail: 'Fictional preset save unavailable' } });
    });
    await hit(preset.getByRole('button', { name: 'Save company preset', exact: true }), 'Save company preset');
    for (let i = 0; i < 100 && !started; i++) await page.waitForTimeout(25); assert(started);
    try { assert(await header.isDisabled(), 'Header can change while its save is pending'); coverage.push({ control: 'Preset fields', status: 'disabled-while-saving' }); }
    finally { release(); }
    await box.getByText('Fictional preset save unavailable', { exact: true }).waitFor();
    assert.equal(await header.inputValue(), 'Fictional budget code');
    await page.unroute('**/library/accounting-presets/generic');
    await hit(preset.getByRole('button', { name: 'Save company preset', exact: true }), 'Retry company preset save');
    await page.getByText('Company preset saved.', { exact: true }).waitFor(); // a toast now
    const saved = await api('get', '/library/accounting-presets/generic');
    assert.equal(saved.columns[0].header, 'Fictional budget code'); assert.equal(saved.account_map['09'], '6100');
    const downloading = page.waitForEvent('download');
    await hit(box.getByRole('button', { name: 'Budget CSV', exact: true }), 'Accounting CSV');
    // accounting files pass the readiness check; this fixture estimate is empty, so it goes out as the Internal draft
    await hit(page.getByRole('button', { name: 'Download internal draft', exact: true }), 'Download internal draft');
    const file = await downloading, filename = path.join(root, 'fictional-accounting.csv'); await file.saveAs(filename);
    assert(fs.readFileSync(filename, 'utf8').split('\n')[0].includes('Fictional budget code'));
    await hit(preset.getByRole('button', { name: 'Close preset', exact: true }), 'Close saved preset');
  });
  await run('preset loading failure has a working retry', async () => {
    if (await preset.isVisible()) await hit(preset.getByRole('button', { name: 'Close preset', exact: true }), 'Close preset');
    await profile.selectOption('quickbooks');
    await page.route('**/library/accounting-presets/quickbooks', route => route.fulfill({ status: 503, json: { detail: 'Fictional preset unavailable' } }));
    await hit(box.getByRole('button', { name: 'Edit column preset', exact: true }), 'Load unavailable preset');
    await box.getByText('Fictional preset unavailable', { exact: true }).waitFor();
    await page.unroute('**/library/accounting-presets/quickbooks');
    await hit(box.getByRole('button', { name: 'Edit column preset', exact: true }), 'Retry preset load');
    await preset.waitFor(); assert((await preset.getByLabel('Column 1 header', { exact: true }).inputValue()).length > 0);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'export-recovery.png'), fullPage: true });
} finally {
  if (original) await api('put', '/library/accounting-presets/generic', original);
  await browser.close();
}
