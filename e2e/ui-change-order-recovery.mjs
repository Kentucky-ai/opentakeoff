// Real change-order controls with local failures; no customer or provider writes.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8019';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(8000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
const panel = page.getByRole('region', { name: 'Change orders', exact: true });
const title = panel.getByLabel('Change order title', { exact: true });
const collection = '**/change-orders';
async function api(method, url, data) { const r = await context.request[method](base + `/api/projects/${pid}` + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function wait(fn) { for (let i = 0; i < 160; i++) { if (await fn()) return; await page.waitForTimeout(50); } throw Error('Saved state was not observed'); }
async function ready() { await page.goto(base + `/projects/${pid}?change-audit=${Date.now()}#purchasing/changes`); /* Purchasing › Change orders */ await panel.waitFor(); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'change-order-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'change-order-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  assert.match((await api('get', '')).name, /^Fictional /);
  await api('post', '/status', { status: 'submitted' });
  const order = await api('post', '/change-orders', { title: 'Fictional base change', lines: [{ description: 'Fictional added trim', qty: 10, unit: 'lf', unit_cost: 2, category: 'material', taxable: false }] });
  const single = `**/change-orders/${order.id}`;
  await run('change-order load failure exposes retry', async () => {
    await page.route(collection, route => route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { detail: 'Fictional change orders unavailable' } }) : route.continue());
    await ready(); await panel.getByText('Fictional change orders unavailable', { exact: true }).waitFor();
    await page.unroute(collection);
    await hit(panel.getByRole('button', { name: 'Retry change orders', exact: true }), 'Retry change-order list');
    await panel.getByLabel('Change order', { exact: true }).selectOption(order.id);
    assert.equal(await title.inputValue(), order.title);
  });
  await run('failed edit retains input and blocks submission until retry', async () => {
    await ready(); await panel.getByLabel('Change order', { exact: true }).selectOption(order.id);
    let release, started = false, submissions = 0; const gate = new Promise(resolve => { release = resolve; });
    await page.route(single, async route => { if (route.request().method() !== 'PATCH') return route.continue(); started = true; await gate; await route.fulfill({ status: 503, json: { detail: 'Fictional change edit failed' } }); });
    await page.route(single + '/status', route => { submissions++; return route.continue(); });
    await title.fill('Fictional retained change title'); await title.press('Tab');
    await wait(() => started);
    try {
      assert(await title.isDisabled(), 'The edit can change while an older save is pending');
      assert(await panel.getByRole('button', { name: 'Submit change order', exact: true }).isDisabled(), 'Submit can race a pending edit');
      coverage.push({ control: 'Pending edit and submission', status: 'disabled' });
    } finally { release(); }
    await panel.getByText('Fictional change edit failed', { exact: true }).waitFor();
    assert.equal(await title.inputValue(), 'Fictional retained change title');
    assert(await panel.getByRole('button', { name: 'Submit change order', exact: true }).isDisabled());
    assert.equal(submissions, 0);
    await page.unroute(single); await page.unroute(single + '/status');
    await hit(panel.getByRole('button', { name: 'Retry change save', exact: true }), 'Retry change-order edit');
    await wait(async () => (await api('get', '/change-orders')).orders.find(x => x.id === order.id).title === 'Fictional retained change title');
    await page.reload(); await panel.getByLabel('Change order', { exact: true }).selectOption(order.id); assert.equal(await title.inputValue(), 'Fictional retained change title');
  });
  await run('failed numeric edit can be explicitly discarded', async () => {
    await ready(); await panel.getByLabel('Change order', { exact: true }).selectOption(order.id);
    await page.route(single, route => route.request().method() === 'PATCH' ? route.fulfill({ status: 422, json: { detail: 'Fictional invalid change quantity' } }) : route.continue());
    const quantity = panel.getByLabel('Change quantity 1', { exact: true }); await quantity.fill('19'); await quantity.press('Tab');
    await panel.getByText('Fictional invalid change quantity', { exact: true }).waitFor(); assert.equal(await quantity.inputValue(), '19');
    await page.unroute(single);
    await hit(panel.getByRole('button', { name: 'Discard unsaved change', exact: true }), 'Discard failed quantity edit');
    await wait(async () => await quantity.inputValue() === '10');
    assert.equal(Number((await api('get', '/change-orders')).orders.find(x => x.id === order.id).totals.direct_cost), 20);
  });
  await run('rapid create and failed list refresh keep one saved order', async () => {
    await ready(); const before = (await api('get', '/change-orders')).orders.length; let creates = 0;
    await page.route(collection, async route => {
      if (route.request().method() !== 'POST') return route.continue();
      creates++; const response = await route.fetch(); assert(response.ok());
      await page.route(collection, r => r.request().method() === 'GET' ? r.fulfill({ status: 503, json: { detail: 'Fictional refresh after create failed' } }) : r.continue());
      await route.fulfill({ response });
    });
    const create = panel.getByRole('button', { name: 'New change order', exact: true });
    await create.evaluate(el => { el.click(); el.click(); }); coverage.push({ control: 'Rapid new change order', status: 'clicked-twice' });
    await panel.getByText('Fictional refresh after create failed', { exact: true }).waitFor();
    assert.equal(creates, 1); assert.equal((await api('get', '/change-orders')).orders.length, before + 1);
    assert.equal(await title.count(), 1, 'The confirmed new order should remain selected');
    await page.unroute(collection);
    await hit(panel.getByRole('button', { name: 'Retry change orders', exact: true }), 'Retry list refresh after creating');
    await wait(async () => !(await create.isDisabled()));
    assert.equal((await api('get', '/change-orders')).orders.length, before + 1);
  });
  await run('change-order PDF failure retries to a real download', async () => {
    await ready(); await panel.getByLabel('Change order', { exact: true }).selectOption(order.id);
    await page.route(single + '/document*', route => route.fulfill({ status: 503, json: { detail: 'Fictional change PDF failed' } }));
    await hit(panel.getByRole('button', { name: 'Change order PDF', exact: true }), 'Build change-order PDF with failure');
    await panel.getByText('Fictional change PDF failed', { exact: true }).waitFor(); await page.unroute(single + '/document*');
    const [file] = await Promise.all([page.waitForEvent('download'), hit(panel.getByRole('button', { name: 'Change order PDF', exact: true }), 'Retry change-order PDF')]);
    const target = path.join(root, 'recovered-change-order.pdf'); await file.saveAs(target); assert.equal(fs.readFileSync(target).subarray(0, 5).toString(), '%PDF-');
  });
  await run('lost create response requires refreshing saved orders before another create', async () => {
    await ready(); const before = (await api('get', '/change-orders')).orders.length;
    await page.route(collection, async route => {
      if (route.request().method() !== 'POST') return route.continue();
      const response = await route.fetch(); assert(response.ok()); await route.abort('failed');
    });
    const create = panel.getByRole('button', { name: 'New change order', exact: true });
    await hit(create, 'Create with dropped response');
    await panel.getByText('Refresh saved change orders before trying again.', { exact: true }).waitFor();
    assert(await create.isDisabled()); coverage.push({ control: 'Unconfirmed create', status: 'disabled-until-refreshed' });
    assert.equal((await api('get', '/change-orders')).orders.length, before + 1);
    await page.unroute(collection);
    await hit(panel.getByRole('button', { name: 'Retry change orders', exact: true }), 'Refresh after dropped create response');
    await wait(async () => !(await create.isDisabled()));
    assert.equal(await panel.getByLabel('Change order', { exact: true }).locator('option').count(), before + 2);
    assert.equal((await api('get', '/change-orders')).orders.length, before + 1);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'change-order-recovery.png'), fullPage: true });
} finally { await browser.close(); }
