// Local settings error recovery and delayed-save checks. Never uses a provider.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const root = process.env.OTP_UI_ROOT;
assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8015';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage();
page.setDefaultTimeout(8000);
const coverage = [], errors = [];
page.on('pageerror', e => errors.push(e.message));
async function hit(locator, label) {
  await locator.click();
  coverage.push({ control: label, status: 'clicked' });
}
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'settings-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'settings-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  // Company settings are the setup sheets (pages/Setup/CompanySheet.jsx): a failed load shows its reason with Retry in
  // the Company region; the name is #g1-name and the sheet's footer has Save / Discard (parts.jsx SheetFoot).
  const companyRegion = () => page.getByRole('region', { name: 'Company', exact: true }).last();
  const saveBtn = () => page.locator('.setup-foot-go').getByRole('button', { name: 'Save', exact: true });
  const savedHint = () => page.waitForFunction(() => !/Unsaved|Saving/.test(document.querySelector('.setup-foot-hint')?.textContent || '') && !document.querySelector('.setup-foot-go button.ot-btn-primary:not([disabled])'));
  await run('company load failure is visible and retry restores fields', async () => {
    await page.route('**/api/settings', route => route.request().method() === 'GET'
      ? route.fulfill({ status: 503, json: { detail: 'Fictional company settings unavailable' } }) : route.continue());
    await page.goto(base + '/settings#company');
    await page.getByRole('alert').filter({ hasText: 'Fictional company settings unavailable' }).waitFor();
    await page.unroute('**/api/settings');
    await hit(companyRegion().getByRole('alert').getByRole('button', { name: 'Retry', exact: true }), 'Retry company settings');
    await page.locator('#g1-name').waitFor();
    assert.equal(await page.getByRole('alert').filter({ hasText: 'Fictional company settings unavailable' }).count(), 0);
  });
  // A save in flight never drops typing (pages/Setup/parts.jsx useSheetDraft + lib/sheetDraft.js): the field stays
  // editable, and what was typed after Save stays in the draft, "Unsaved changes", whether the save fails or succeeds.
  const hint = () => page.locator('.setup-foot-hint');
  async function heldSave(fail) {
    let release, started = false;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/api/settings', async route => {
      if (route.request().method() !== 'POST') return route.continue();
      started = true; await gate;
      if (fail) await route.fulfill({ status: 503, json: { detail: 'Fictional company save failed' } }); else await route.continue();
    });
    await hit(saveBtn(), fail ? 'Save (fails)' : 'Save (held)');
    for (let i = 0; i < 100 && !started; i++) await page.waitForTimeout(25);
    assert(started);
    return release;
  }
  await run('company save protects fields and preserves a failed draft for retry', async () => {
    await page.goto(base + '/settings#company');
    const name = page.locator('#g1-name');
    await name.waitFor();
    const previous = await name.inputValue(), first = 'Fictional save recovery', later = 'Fictional save recovery, typed during the save';
    await name.fill(first);
    let release = await heldSave(true);
    try {
      await name.fill(later);   // typing while the save is out
      await page.screenshot({ path: path.join(root, 'settings-recovery-saving.png') });
      coverage.push({ control: 'Company name', status: 'typed-while-saving' });
    } finally { release(); }
    await page.getByText('Fictional company save failed').first().waitFor();
    assert.equal(await name.inputValue(), later, 'A failed save replaced what was typed');
    await page.unroute('**/api/settings');
    // a successful save with typing during it: the newer text stays, still unsaved
    release = await heldSave(false);
    const sentValue = await name.inputValue();
    await name.fill(`${later} again`);
    const answered = page.waitForResponse(r => new URL(r.url()).pathname === '/api/settings' && r.request().method() === 'POST');
    release(); await answered; await page.unroute('**/api/settings');
    await hint().filter({ hasText: 'Unsaved changes' }).waitFor();
    assert.equal(await name.inputValue(), `${later} again`, 'A successful save replaced text typed after Save');
    for (let i = 0; i < 100 && (await (await context.request.get(base + '/api/settings')).json()).company_name !== sentValue; i++) await page.waitForTimeout(50);
    assert.equal((await (await context.request.get(base + '/api/settings')).json()).company_name, sentValue);
    await page.reload(); await name.waitFor(); assert.equal(await name.inputValue(), `${later} again`, 'the unsaved draft survives a reload');
    await hit(page.locator('.setup-foot-go').getByRole('button', { name: 'Discard', exact: true }), 'Discard');
    assert.equal(await name.inputValue(), sentValue);
    await name.fill(previous);
    await hit(saveBtn(), 'Restore fictional company name');
    await savedHint();
    assert.equal((await (await context.request.get(base + '/api/settings')).json()).company_name, previous);
  });
  await run('suite load failure exposes retry and toggles still persist', async () => {
    // Trade tools (More settings) list the suites of the trades the company bids: bid Flooring for this check
    const before = (await (await context.request.get(base + '/api/settings')).json()).trades_in_scope || [];
    const setTrades = async (t) => { const r = await context.request.post(base + '/api/settings', { data: { trades_in_scope: t } }); assert(r.ok(), await r.text()); };
    if (!before.includes('flooring')) await setTrades([...before, 'flooring']);
    try {
      await page.route('**/api/company/suites', route => route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { detail: 'Fictional suites unavailable' } }) : route.continue());
      await page.goto(base + '/settings?section=more#company');
      await page.getByRole('alert').filter({ hasText: 'Fictional suites unavailable' }).waitFor();
      await page.unroute('**/api/company/suites');
      await hit(page.getByRole('button', { name: 'Retry trade tools', exact: true }), 'Retry trade tools');
      const toggle = page.getByRole('switch', { name: /^Flooring/ }); await toggle.waitFor(); const initial = await toggle.isChecked();
      const settled = (expected) => page.waitForFunction(expected => { const t = [...document.querySelectorAll('[role=switch]')].find(x => /^Flooring/.test(x.closest('label')?.textContent || '')); return t && t.checked === expected && !t.disabled; }, expected);
      await hit(toggle, 'Flooring suite'); await settled(!initial);
      await page.reload(); await toggle.waitFor(); assert.equal(await toggle.isChecked(), !initial);
      await hit(toggle, 'Restore Flooring suite'); await settled(initial);
    } finally { if (!before.includes('flooring')) await setTrades(before); }
  });
  // In-app AI runs on Kentucky AI through the Kentucky AI account (Settings › Account & AI); there is no key of your own
  // to add, so no key field may appear in any state.
  const profile = { name: 'Fictional Member', email: 'member@example.invalid', company: 'Fictional Flooring', role: 'Estimator', can_add_paid: false, owner_name: 'Fictional Owner' };
  await run('Kentucky AI unreachable keeps the last known account instead of reading as signed out', async () => {
    await page.route('**/api/account*', route => route.fulfill({ json: { available: true, state: 'offline', profile, first_run: false, message: '' } }));
    await page.goto(base + '/settings#account-ai'); await page.reload();
    await page.getByText("Kentucky AI can't be reached right now.", { exact: false }).waitFor();
    assert.match(await page.getByTestId('aa-who').innerText(), /Fictional Member[\s\S]*Fictional Flooring/);
    assert.equal(await page.locator('#ai-key').count(), 0);
    await page.unroute('**/api/account*');
  });
  await run('a member who may use but not add paid features sees Add greyed out', async () => {
    await page.route('**/api/account*', route => route.fulfill({ json: { available: true, state: 'signed_in', profile, first_run: false, message: '' } }));
    await page.route('**/api/ka/account', route => route.fulfill({ json: { signed_in: true,
      account: { email: profile.email, name: profile.name, company: profile.company, company_id: 'fictional-co', can_add_features: false, owner_name: profile.owner_name, source: 'account' },
      features: { plan_indexer: true, hosted_models: false, mail_ingestion: false, teams: false }, error: null,
      can_add_features: false, teams: null, sign_in_url: '/marketplace', add_urls: {} } }));
    await page.goto(base + '/library'); await page.reload(); await page.waitForLoadState('networkidle');
    await page.evaluate(() => window.dispatchEvent(new Event('spline:ask-open')));
    const off = page.locator('.as-nokey .pf-add-off');
    await off.waitFor();
    assert.equal(await off.getAttribute('title'), 'Ask your company owner to add this');
    assert(await off.getByRole('button').isDisabled());
    await page.evaluate(() => window.dispatchEvent(new Event('spline:ask-close')));
    await page.unroute('**/api/ka/account'); await page.unroute('**/api/account*');
  });
  assert.deepEqual(errors, []);
  await page.screenshot({ path: path.join(root, 'settings-recovery.png'), fullPage: true });
} finally { await browser.close(); }
