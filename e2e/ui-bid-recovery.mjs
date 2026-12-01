// Local fictional tenant: frozen-bid recovery, receipts and duplicate protection.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { openBidSettings } from './w2-estimate.mjs'; // the frozen-bid ledger is in Bid settings
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8018';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(7000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
const ledger = page.getByRole('region', { name: 'Frozen bid', exact: true });
const reason = ledger.getByPlaceholder('Describe the reviewed estimate change');
const save = () => ledger.getByRole('button', { name: /^Save Bid #/ });
async function api(method, url, data) { const r = await context.request[method](base + `/api/projects/${pid}` + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function ready() { await page.goto(base + `/projects/${pid}#estimate`); await openBidSettings(page); await ledger.getByRole('button', { name: 'Reprice…', exact: true }).waitFor(); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'bid-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'bid-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  assert.match((await api('get', '')).name, /^Fictional /);
  await api('post', '/status', { status: 'submitted' });
  assert.equal((await api('get', '/priced-estimate')).totals.bid_total, 20, 'Seed with e2e/seed-bid.py: 10 SF at a fictional unit price of 2');
  await run('frozen bid load failure offers an explicit retry', async () => {
    await page.route('**/priced-estimate*', route => route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { detail: 'Fictional bid load unavailable' } }) : route.continue());
    await page.goto(base + `/projects/${pid}#estimate`); await openBidSettings(page);
    await ledger.getByText('Fictional bid load unavailable', { exact: true }).waitFor();
    await page.unroute('**/priced-estimate*');
    await hit(ledger.getByRole('button', { name: 'Retry bid', exact: true }), 'Retry frozen bid load');
    await ledger.getByRole('button', { name: 'Reprice…', exact: true }).waitFor();
    assert.match(await ledger.innerText(), /Bid #\d+/);
  });
  await run('failed reprice protects the reason and retries once', async () => {
    await ready(); const before = await api('get', '/priced-estimate');
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Open reprice');
    assert(await save().isDisabled()); coverage.push({ control: 'Empty reprice reason', status: 'disabled' });
    await reason.fill('Fictional reviewed supplier change');
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/bid-freeze/reprice', async route => { started = true; await gate; await route.fulfill({ status: 503, json: { detail: 'Fictional reprice unavailable' } }); });
    await hit(save(), 'Save reprice with interrupted service');
    for (let i = 0; i < 100 && !started; i++) await page.waitForTimeout(25); assert(started);
    try { assert(await reason.isDisabled(), 'Reason remains editable while its previous value is saving'); coverage.push({ control: 'Reprice reason', status: 'disabled-while-saving' }); }
    finally { release(); }
    await ledger.getByText('Fictional reprice unavailable', { exact: true }).waitFor();
    assert.equal(await reason.inputValue(), 'Fictional reviewed supplier change');
    assert.equal((await api('get', '/priced-estimate')).freeze.number, before.freeze.number);
    await page.unroute('**/bid-freeze/reprice');
    await hit(save(), 'Retry failed reprice');
    await reason.waitFor({ state: 'hidden' });
    const after = await api('get', '/priced-estimate'); assert.equal(after.freeze.number, before.freeze.number + 1);
    assert.equal(after.freeze.reason, 'Fictional reviewed supplier change'); assert(after.freeze.verified);
  });
  await run('successful reprice survives a failed follow-up read', async () => {
    await ready(); const before = await api('get', '/priced-estimate');
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Open reprice before read failure');
    await reason.fill('Fictional confirmed bid receipt'); let writes = 0;
    await page.route('**/bid-freeze/reprice', async route => {
      writes++; const response = await route.fetch(); assert(response.ok());
      await page.route('**/priced-estimate*', r => r.fulfill({ status: 503, json: { detail: 'Fictional follow-up read failed' } }));
      await route.fulfill({ response });
    });
    await hit(save(), 'Save reprice with read unavailable');
    await reason.waitFor({ state: 'hidden' });
    await ledger.getByText(new RegExp(`Bid #${before.freeze.number + 1}\\b`)).waitFor();
    assert.equal(writes, 1); const after = await api('get', '/priced-estimate');
    assert.equal(after.freeze.number, before.freeze.number + 1); assert.equal(after.freeze.reason, 'Fictional confirmed bid receipt');
    assert(after.freeze.verified); assert.equal(after.totals.bid_total, before.totals.bid_total);
    await ledger.getByText('Fictional follow-up read failed', { exact: true }).waitFor();
    await page.unroute('**/priced-estimate*'); await page.unroute('**/bid-freeze/reprice');
    await hit(ledger.getByRole('button', { name: 'Retry bid', exact: true }), 'Refresh after saved receipt');
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Reopen confirmed bid');
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Close reprice without changes');
    await ready(); assert.match(await ledger.innerText(), new RegExp(`Bid #${after.freeze.number}\\b`));
  });
  await run('rapid submit creates one verified bid and live frozen views remain usable', async () => {
    await ready(); const before = await api('get', '/priced-estimate'); let writes = 0;
    await page.route('**/bid-freeze/reprice', async route => { writes++; await new Promise(resolve => setTimeout(resolve, 200)); await route.continue(); });
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Open reprice for rapid submit');
    await reason.fill('Fictional double-click protection');
    await save().evaluate(el => { el.form.requestSubmit(); el.form.requestSubmit(); });
    coverage.push({ control: 'Reprice rapid submit', status: 'submitted-twice' });
    await reason.waitFor({ state: 'hidden' }); await page.waitForTimeout(350);
    assert.equal(writes, 1, 'Rapid submit created multiple bid writes');
    const after = await api('get', '/priced-estimate'); assert.equal(after.freeze.number, before.freeze.number + 1); assert(after.freeze.verified);
    await page.unroute('**/bid-freeze/reprice');
    await hit(ledger.getByRole('button', { name: 'View live', exact: true }), 'View live estimate');
    await hit(ledger.getByRole('button', { name: 'View frozen', exact: true }), 'View frozen estimate');
    assert.equal((await api('get', '/priced-estimate')).freeze.seal, after.freeze.seal);
  });
  await run('lost mutation response cannot duplicate a saved bid on retry', async () => {
    await ready(); const before = await api('get', '/priced-estimate'); let writes = 0;
    await hit(ledger.getByRole('button', { name: 'Reprice…', exact: true }), 'Open reprice before lost response');
    await reason.fill('Fictional lost-response recovery');
    await page.route('**/bid-freeze/reprice', async route => {
      writes++;
      if (writes === 1) { const response = await route.fetch(); assert(response.ok()); await route.abort('failed'); }
      else await route.continue();
    });
    await hit(save(), 'Save bid with response dropped');
    await ledger.getByRole('alert').first().waitFor();
    assert.equal((await api('get', '/priced-estimate')).freeze.number, before.freeze.number + 1);
    await hit(save(), 'Retry after lost bid response');
    for (let i = 0; i < 100 && writes < 2; i++) await page.waitForTimeout(25); assert.equal(writes, 2);
    await ledger.getByText('Saved bid changed. Reload the bid before repricing.', { exact: true }).waitFor();
    assert.equal((await api('get', '/priced-estimate')).freeze.number, before.freeze.number + 1);
    await page.unroute('**/bid-freeze/reprice');
    await hit(ledger.getByRole('button', { name: 'Retry bid', exact: true }), 'Reload saved bid after lost response');
    await ledger.getByText(new RegExp(`Bid #${before.freeze.number + 1}\\b`)).waitFor();
    assert((await api('get', '/priced-estimate')).freeze.verified);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'bid-recovery.png'), fullPage: true });
} finally { await browser.close(); }
