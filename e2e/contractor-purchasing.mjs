// Prepared fictional real-plan walkthrough only. No models, email, orders or bid submission.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || '../frontend/node_modules/@playwright/test/index.mjs');
const cfg = JSON.parse(fs.readFileSync(process.env.OTP_CONTRACTOR_CONFIG, 'utf8'));
assert(['localhost', '127.0.0.1'].includes(new URL(cfg.base).hostname));
const id = process.env.OTP_CONTRACTOR_PROJECT;
assert(id, 'An isolated prepared AUDIT project is required');
const out = process.env.OTP_CONTRACTOR_EVIDENCE || '/tmp/contractor-purchasing';
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1600, height: 1100 } });
await context.addCookies([{ name: 'spline_session', value: cfg.cookie, url: cfg.base }]);
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [];
page.on('pageerror', e => errors.push(e.message));
const api = async endpoint => { const r = await context.request.get(`${cfg.base}/api/projects/${id}${endpoint}`); assert(r.ok(), `${endpoint}: ${r.status()}`); return r.json(); };
const modelLine = (m, item) => m.estimate_lines.find(l => l.item === item);
const waitLine = async (item, unit) => {
  const end = Date.now() + 45000;
  while (Date.now() < end) {
    const m = await api('/model');
    if (modelLine(m, item)?.unit === unit && modelLine(m, item)?.purchase_calculation) return m;
    await new Promise(r => setTimeout(r, 400));
  }
  throw Error(`Purchase setup did not reach the estimate: ${item} / ${unit}`);
};
const openLvt = async () => {
  await page.goto(`${cfg.base}/projects/${id}/canvas`);
  await page.getByText('11 shapes on this sheet', {exact:true}).waitFor();
  const materials = page.getByRole('button', { name: 'Materials for LVT-TEST', exact: true });
  const tag = page.getByText('LVT-TEST', {exact:true}).first();
  if (!await tag.isVisible()) await page.getByRole('button', {name: /^Conditions/}).click();
  await tag.click();
  const setup = page.getByRole('button', { name: 'Set product & purchase quantity', exact: true });
  if (!await setup.isVisible()) {
    if (await materials.isVisible()) await materials.click();
    else await page.getByRole('button', {name: /^Supporting materials/}).click();
  }
  await setup.click();
  return page.getByRole('dialog');
};
try {
  assert((await api('')).name.startsWith('AUDIT'));
  const ann = await api('/canvas/annotations');
  assert(ann.conditions.some(c => c.finish_tag === 'BL-TEST' && c.flooring_type === 'carpet'));
  assert(ann.conditions.some(c => c.finish_tag === 'TZ-1' && c.flooring_type === 'terrazzo'));
  let d = await openLvt();
  await page.setViewportSize({ width: 390, height: 844 });
  const box = await d.boundingBox();
  assert(box.x >= 0 && box.x + box.width <= 390 && box.y >= 0 && box.y + box.height <= 844);
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('dialog').count(), 0);
  await page.setViewportSize({ width: 1600, height: 1100 });
  await page.getByRole('button', { name: 'Set product & purchase quantity', exact: true }).click();
  d = page.getByRole('dialog');
  await d.getByLabel('Purchase unit', { exact: true }).fill('sf');
  await d.getByLabel('Calculate from').selectOption('measure');
  await d.getByRole('button', { name: 'Apply purchase setup' }).click();
  await waitLine('TEST LVT plank', 'sf');
  const changed = (await api('/priced-estimate')).lines.find(l => l.item === 'TEST LVT plank');
  assert.equal(changed.unit_price, null, 'A carton quote cannot become a square-foot price');
  assert.equal(changed.matched_by, 'override_unit_mismatch');
  await page.goto(`${cfg.base}/projects/${id}#estimate`);
  await page.getByRole('button', { name: 'Open TEST LVT plank in the inspector', exact: true }).click();
  await page.getByText('Your price is per carton; this order is in sf.', { exact: false }).waitFor();
  await page.screenshot({ path: path.join(out, 'unit-change-blocked.png') });
  d = await openLvt();
  await d.getByLabel('Purchase unit', { exact: true }).fill('carton');
  await d.getByLabel('Calculate from').selectOption('coverage');
  await d.getByLabel('SF per purchase unit').fill('24');
  await d.getByLabel('Coats / applications').fill('1');
  await d.getByRole('button', { name: 'Apply purchase setup' }).click();
  const m = await waitLine('TEST LVT plank', 'carton');
  const expected = [
    ['TEST LVT plank', 20, 'carton'], ['TEST LVT adhesive', 2, 'gal'],
    ['TEST porcelain tile 12x24', 39, 'carton'], ['TEST porcelain mortar', 12, 'bag'], ['TEST porcelain grout', 3, 'bag'],
    ['TEST epoxy terrazzo complete kit', 40, 'kit'], ['TEST divider strip', 30, 'lf'], ['TEST terrazzo sealer', 5, 'gal'],
    ['TEST 12-foot broadloom', 75.44, 'sy'], ['Broadloom Carpet Labor', 60.43, 'sy'], ['TEST broadloom cushion', 4, 'roll'],
    ['TEST carpet tile adhesive', 16, 'gal'],
  ];
  for (const [item, qty, unit] of expected) {
    assert.deepEqual([modelLine(m, item)?.qty, modelLine(m, item)?.unit], [qty, unit], item);
  }
  const priced = await api('/priced-estimate');
  assert.equal(priced.lines.length, 18);
  assert(priced.lines.every(l => l.qty != null && l.unit_price != null), 'No missing quantity or price');
  const data = await api('/exports/takeoff.json?prices=bid');
  assert.equal(data.lines.length, 18);
  assert.equal(data.purchase_inputs.find(l => l.product === 'TEST epoxy terrazzo complete kit').yield_cf, .5);
  fs.writeFileSync(path.join(out, 'purchase-takeoff.json'), JSON.stringify(data, null, 2));
  await page.goto(`${cfg.base}/projects/${id}#estimate`);
  await page.getByRole('textbox', { name: 'Material price for TEST LVT plank per carton', exact: true }).waitFor();
  const review = page.getByRole('button', { name: 'Mark all reviewed', exact: true });
  if (await review.count()) await review.click();
  await page.getByRole('button', { name: 'All reviewed', exact: true }).waitFor();
  const { questionLineFlags } = await import('../frontend/src/lib/projectWorkspace.js');
  let remaining = -1;
  for (let attempt = 0; attempt < 30; attempt++) {
    remaining = questionLineFlags((await api('/model')).questions, (await api('/priced-estimate')).lines).size;
    if (remaining === 0) break;
    await new Promise(r => setTimeout(r, 300));
  }
  assert.equal(remaining, 0, 'Bulk review must clear lines touched by an answered question too');
  await page.screenshot({ path: path.join(out, 'four-trade-estimate.png'), fullPage: true });
  assert.deepEqual(errors, []);
  console.log('PASS: four trades, 18 priced quantities, source inputs exported, phone modal, unit-change blocks old quote and restoring the unit restores the valid quote');
} catch (error) { console.error((await page.locator('body').innerText()).slice(0,12000)); await page.screenshot({path:path.join(out,'failure.png')}); throw error; } finally { await browser.close(); }
