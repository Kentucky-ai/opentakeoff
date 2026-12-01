// Local pricing controls: saved money and failure recovery, without providers.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';import { openBidSettings } from './w2-estimate.mjs'; // Bid settings is a drawer from the estimate's More menu
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8019';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(8000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(url) { const r = await context.request.get(base + `/api/projects/${pid}` + url); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function wait(fn) { for (let i = 0; i < 160; i++) { if (await fn()) return; await page.waitForTimeout(50); } throw Error('Expected saved state was not observed'); }
async function ready() { await page.goto(base + `/projects/${pid}?pricing-audit=${Date.now()}#estimate`); await openBidSettings(page); await page.getByRole('heading', { name: 'Pricing controls', exact: true }).waitFor(); /* an empty quote list folds to one line */ await page.locator('details.ew-settings-group', { hasText: 'Subcontract quotes' }).first().evaluate(d => { d.open = true; }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'estimating-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'estimating-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  assert.match((await api('')).name, /^Fictional /);
  await run('pricing book load failure offers retry', async () => {
    await page.route('**/api/library/costbook', route => route.fulfill({ status: 503, json: { detail: 'Fictional pricing library unavailable' } }));
    await page.goto(base + `/projects/${pid}#estimate`); await openBidSettings(page);
    await page.getByText('Fictional pricing library unavailable', { exact: true }).first().waitFor(); await page.unroute('**/api/library/costbook');
    await hit(page.getByRole('button', { name: 'Retry pricing library', exact: true }), 'Retry pricing library');
    await page.getByRole('heading', { name: 'Pricing controls', exact: true }).waitFor();
  });
  await run('pricing edit protects pending input and retains failed currency for retry', async () => {
    await ready(); const currency = page.getByLabel('Project currency', { exact: true });
    const nextCurrency = (await api('/model')).currency === 'CAD' ? 'USD' : 'CAD';
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route(`**/projects/${pid}/edit`, async route => { started = true; await gate; await route.fulfill({ status: 503, json: { detail: 'Fictional pricing edit failed' } }); });
    await currency.fill(nextCurrency); await currency.press('Tab'); await wait(() => started);
    try { assert(await currency.isDisabled(), 'A pending price edit can be overwritten'); coverage.push({ control: 'Pending pricing edit', status: 'disabled' }); }
    finally { release(); }
    await page.getByText('Fictional pricing edit failed', { exact: false }) /* shown as "Not saved: …" */.first().waitFor(); assert.equal(await currency.inputValue(), nextCurrency);
    await page.unroute(`**/projects/${pid}/edit`);
    await hit(page.getByRole('button', { name: 'Retry pricing save', exact: true }), 'Retry currency save');
    await wait(async () => (await api('/model')).currency === nextCurrency); assert.equal((await api('/priced-estimate')).totals.bid_total, 20);
    await page.reload(); await openBidSettings(page); assert.equal(await currency.inputValue(), nextCurrency);
  });
  await run('rapid quote creation saves one quote', async () => {
    await ready(); const before = (await api('/model')).subcontract_quotes?.length || 0; let writes = 0;
    await page.route(`**/projects/${pid}/edit`, async route => { writes++; await new Promise(resolve => setTimeout(resolve, 150)); await route.continue(); });
    await page.getByRole('button', { name: 'Add quote', exact: true }).evaluate(el => { el.click(); el.click(); });
    coverage.push({ control: 'Rapid Add quote', status: 'clicked-twice' });
    await wait(async () => (await api('/model')).subcontract_quotes?.length > before); await page.waitForTimeout(250);
    assert.equal(writes, 1); assert.equal((await api('/model')).subcontract_quotes.length, before + 1);
    await page.unroute(`**/projects/${pid}/edit`);
  });
  await run('failed quote edit can be discarded without changing its price', async () => {
    await ready(); const amount = page.getByLabel('Subcontract amount', { exact: true }).last();
    await page.route(`**/projects/${pid}/edit`, route => route.fulfill({ status: 422, json: { detail: 'Fictional quote validation failure' } }));
    await amount.fill('500'); await amount.press('Tab'); await page.getByText('Fictional quote validation failure', { exact: false }).first().waitFor();
    assert.equal(await amount.inputValue(), '500'); await page.unroute(`**/projects/${pid}/edit`);
    await hit(page.getByRole('button', { name: 'Discard pricing edit', exact: true }), 'Discard failed quote amount');
    await wait(async () => await amount.inputValue() === ''); assert.equal((await api('/priced-estimate')).totals.bid_total, 20);
  });
  await run('lost quote response reuses the same quote on retry', async () => {
    await ready(); const before = (await api('/model')).subcontract_quotes.length; const ids = [];
    await page.route(`**/projects/${pid}/edit`, async route => {
      ids.push(route.request().postDataJSON().id);
      if (ids.length === 1) { const response = await route.fetch(); assert(response.ok()); await route.abort('failed'); }
      else await route.continue();
    });
    await hit(page.getByRole('button', { name: 'Add quote', exact: true }), 'Add quote with dropped response');
    await page.getByRole('button', { name: 'Retry pricing save', exact: true }).waitFor();
    assert.equal((await api('/model')).subcontract_quotes.length, before + 1);
    await hit(page.getByRole('button', { name: 'Retry pricing save', exact: true }), 'Retry saved quote after dropped response');
    await wait(async () => await page.getByRole('button', { name: 'Retry pricing save', exact: true }).count() === 0);
    assert.equal(ids.length, 2); assert.equal(ids[0], ids[1]);
    assert.equal((await api('/model')).subcontract_quotes.length, before + 1); await page.unroute(`**/projects/${pid}/edit`);
  });
  await run('price refresh failure does not turn a saved currency into a failed edit', async () => {
    // "Price it" is now the workbench's Refresh prices button (an add-on-only estimate is not priced on entry);
    // price first, then open Bid settings
    await page.goto(base + `/projects/${pid}?pricing-audit=${Date.now()}#estimate`);
    const priced = page.waitForResponse(r => new URL(r.url()).pathname.endsWith(`/projects/${pid}/priced-estimate`) && r.ok());
    await hit(page.getByRole('button', { name: 'Refresh prices', exact: true }), 'Price estimate'); await priced;
    await openBidSettings(page); await page.getByRole('heading', { name: 'Pricing controls', exact: true }).waitFor();
    let writes = 0;
    await page.route(`**/projects/${pid}/edit`, async route => { writes++; await route.continue(); });
    await page.route(`**/projects/${pid}/priced-estimate*`, route => route.fulfill({ status: 503, json: { detail: 'Fictional saved-price refresh failed' } }));
    const currency = page.getByLabel('Project currency', { exact: true });
    const savedCurrency = (await api('/model')).currency === 'CAD' ? 'USD' : 'CAD';
    await currency.fill(savedCurrency); await currency.press('Tab');
    await page.getByText('Fictional saved-price refresh failed', { exact: false }).waitFor();
    assert.equal((await api('/model')).currency, savedCurrency); assert.equal(writes, 1);
    assert.equal(await page.getByRole('button', { name: 'Retry pricing save', exact: true }).count(), 0);
    await page.unroute(`**/projects/${pid}/priced-estimate*`);
    await hit(page.getByRole('button', { name: 'Refresh saved prices', exact: true }), 'Retry price read after saved edit');
    await wait(async () => await page.getByRole('button', { name: 'Refresh saved prices', exact: true }).count() === 0);
    assert.equal(writes, 1); assert.equal((await api('/priced-estimate')).totals.bid_total, 20);
    await page.unroute(`**/projects/${pid}/edit`);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'estimating-recovery.png'), fullPage: true });
} finally { await browser.close(); }
