// Run against an isolated fictional tenant: OTP_UI_ROOT contains session.json (e2e/ui-setup.mjs).
// The estimate is the grid (components/EstimateWorkbench.jsx, redesign v2 §4): prices are typed in each line's rate
// cell and the arrow keys move between typed cells. This script makes its own fictional project with two priced
// conditions (a material and a labor line each) so there are at least two labor and two material rates, and deletes it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

const root = process.env.OTP_UI_ROOT;
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8128';
assert(root && ['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const out = process.env.OTP_E2E_SHOTS || path.join(root, 'project-stability'); fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const errors = [], checks = [];
const setup = await browser.newContext({ storageState: path.join(root, 'session.json') });
async function api(method, url, data) { const r = await setup.request[method](base + '/api' + url, data === undefined ? {} : { data }); assert(r.ok(), await r.text()); return r.json(); }
const { id } = await api('post', '/projects', { name: 'Fictional estimate stability' });
{
  const up = await setup.request.post(`${base}/api/projects/${id}/upload`, { multipart: { files: { name: 'room-plan-set.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) } } });
  assert(up.ok(), await up.text());
  const a = await api('get', `/projects/${id}/canvas/annotations`);
  const cond = (n, mat, lab) => ({ id: `st-${n}`, finish_tag: `CPT-ST${n}`, flooring_type: 'carpet_tile', color: '#558866', fill: '#558866', hatch: 'solid', multiplier: 1, buildup: [
    { key: `st-${n}-mat`, item: `Fictional stability material ${n}`, role: 'finish', unit: 'sf', basis: 'area_sf', unit_cost: mat },
    { key: `st-${n}-lab`, item: `Fictional stability labor ${n}`, role: 'labor', unit: 'sf', basis: 'area_sf', unit_cost: lab }] });
  const room = (n, y) => ({ id: `st-room-${n}`, gid: `st-room-${n}`, sheet_id: 'room-plan-set.pdf', condition_id: `st-${n}`, measure_role: 'floor_area', verts_norm: [[0.2, y], [0.4, y], [0.4, y + 0.15], [0.2, y + 0.15]] });
  await api('put', `/projects/${id}/canvas/annotations`, { base_rev: a.rev || 0, units: 'imperial', markups: [], sheets: [{ sheet_id: 'room-plan-set.pdf', units_per_px: 1 / 18 }], sheet_tabs: ['room-plan-set.pdf'],
    conditions: [cond(1, 2.25, 1.5), cond(2, 3.1, 1.75)], shapes: [room(1, 0.2), room(2, 0.5)] });
  await api('post', `/projects/${id}/canvas/commit`, {});
  // price every line (the project's own rates, through the same edit targets the grid writes), so the bid total is a
  // real figure that a re-price can make stale
  for (const n of [1, 2]) {
    await api('post', `/projects/${id}/edit`, { target: 'finish_price', fields: { label: `Fictional stability material ${n}`, price: 2 + n } });
    await api('post', `/projects/${id}/edit`, { target: 'labor_override', fields: { label: `Fictional stability labor ${n}`, rate: 1 + n } });
  }
}
// Wait until an element stops moving (scroll restoration and layout settling).
const settle = (locator) => locator.evaluate(el => new Promise(resolve => {
  let last, stable = 0, count = 0;
  const tick = () => {
    const top = el.getBoundingClientRect().top;
    stable = top === last ? stable + 1 : 0; last = top;
    if (stable >= 8 || ++count > 180) resolve(); else requestAnimationFrame(tick);
  }; requestAnimationFrame(tick);
}));
async function run(name, viewport, test) {
  const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport });
  await context.addInitScript(() => { try { localStorage.setItem('spline_tour_seen', '1'); } catch { /* storage blocked */ } });
  const page = await context.newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', e => errors.push(e.message));
  try {
    await test(page, context);
    await page.screenshot({ path: path.join(out, name + '.png') });
    checks.push({ name, status: 'passed' }); console.log('PASS', name);
  } catch (error) {
    checks.push({ name, status: 'failed', error: error.message });
    await page.screenshot({ path: path.join(out, name + '-failure.png') });
    console.log('FAIL', name, error.message);
  } finally { await context.close(); }
}
const total = page => page.locator('.eg-totals .eg-total dd');
try {
  for (const width of [1440, 390]) {
    const viewport = { width, height: 900 };
    for (const scenario of ['labor', 'material', 'labor-refresh-failure']) await run(`${width}-${scenario}-rate-save`, viewport, async (page) => {
      const kind = scenario.startsWith('material') ? 'material' : 'labor';
      const failRefresh = scenario.endsWith('failure');
      await page.goto(`${base}/projects/${id}#estimate`);
      const grid = page.getByRole('region', { name: 'Estimate lines', exact: true });
      await grid.getByRole('button', { name: 'Refresh prices', exact: true }).waitFor();
      await page.waitForFunction(() => /^\$/.test(document.querySelector('.eg-totals .eg-total:not(.is-unpriced) dd')?.textContent || ''));
      const rows = grid.getByRole('textbox', { name: kind === 'labor' ? /^Labor rate for / : /^Material price for / });
      assert(await rows.count() >= 2, `two ${kind} rates`);
      const first = rows.nth(0);
      // Prices are typed in the line itself; Down moves to the next typed rate (the grid's arrow keys).
      await first.scrollIntoViewIfNeeded(); await first.click(); await settle(first);
      const valueBefore = await first.inputValue();
      let release;
      const held = new Promise(resolve => { release = resolve; });
      await page.route(`**/projects/${id}/priced-estimate*`, async route => {
        await held;
        if (failRefresh) await route.fulfill({ status: 503, json: { detail: 'Fictional price refresh failure' } });
        else await route.continue();
      });
      try {
        const requested = page.waitForRequest(`**/projects/${id}/priced-estimate*`);
        const typed = Number(valueBefore.replace(/[^0-9.]/g, '') || 0) + .07;
        await first.fill(String(Number(typed.toFixed(2)))); await page.keyboard.press('ArrowDown');
        await page.waitForFunction(() => document.activeElement?.matches?.('input[data-grid-row]'));
        await page.evaluate(() => { window.nextRate = document.activeElement; });
        const next = page.locator('input[data-grid-row]:focus');
        const nextBefore = await next.inputValue();
        await requested;
        await settle(next);
        await page.screenshot({ path: path.join(out, `${width}-${scenario}-repricing.png`) });
        const during = await page.evaluate(() => ({ connected: window.nextRate.isConnected, focused: document.activeElement === window.nextRate,
          top: window.nextRate.getBoundingClientRect().top, rate: window.nextRate.dataset.gridCol }));
        assert(during.connected && during.focused, 'Saving a rate detached the next input or lost keyboard focus');
        assert.equal(during.rate, '1', 'Down from a rate lands on the next rate');
        assert(during.top >= 55 && during.top < viewport.height, 'The next rate jumped out of the viewport');
        // while the new prices are out, the old bid dollars are not shown as current
        assert.equal((await total(page).innerText()).trim(), '—', 'Old bid dollars cannot be presented as current');
        const draft = String(Number((Number(nextBefore.replace(/[^0-9.]/g, '') || 0) + .11).toFixed(2)));
        await next.fill(draft); release();
        if (failRefresh) {
          await page.getByText(/Prices could not refresh: Fictional price refresh failure/).waitFor();
          assert.equal((await total(page).innerText()).trim(), '—');
        } else await page.waitForFunction(() => /^\$/.test(document.querySelector('.eg-totals .eg-total:not(.is-unpriced) dd')?.textContent || ''));
        await settle(next);
        assert.equal(await next.inputValue(), draft, 'Repricing overwrote a newer unsaved draft');
        assert(await page.evaluate(() => document.activeElement === window.nextRate), 'Repricing took keyboard focus away');
        const savedTop = await page.evaluate(() => window.nextRate.getBoundingClientRect().top);
        // A new "◆ your price" mark or a re-priced status may grow the preceding row slightly.
        assert(Math.abs(savedTop - during.top) <= 24, `Repricing moved the active row ${savedTop - during.top}px`);
        // Esc puts the unsaved draft back (nothing saved from it)
        await page.keyboard.press('Escape');
        assert.equal(await page.evaluate(() => window.nextRate.value), nextBefore);
      } finally { release(); await page.unrouteAll({ behavior: 'wait' }); }
    });
    await run(`${width}-drawing-progress`, viewport, async page => {
      let release, calls = 0, reading = false;
      const held = new Promise(resolve => { release = resolve; });
      await page.route(`**/projects/${id}/plan-index?*`, async route => {
        const first = ++calls === 1 || reading; if (first) await held;
        await route.fulfill({ json: { state: first ? 'indexing' : 'ready', pages_total: 10, pages_read: first ? 2 : 10,
          pages_total_known: true, progress: { stage: 'pages', done: first ? 2 : 10, total: 10 }, graph: { tables: 1 } } });
      });
      try {
        const requested = page.waitForRequest(`**/projects/${id}/plan-index?*`);
        await page.goto(`${base}/projects/${id}#estimate`);
        await page.getByRole('button', { name: 'Refresh prices', exact: true }).waitFor(); await requested;
        const body = page.locator('.pw-body'); await settle(body);
        const top = await body.evaluate(el => el.getBoundingClientRect().top);
        release();
        await page.locator('.pw-progress [data-index-progress]').waitFor(); await settle(body);
        await page.screenshot({ path: path.join(out, `${width}-drawing-progress-reading.png`) });
        const readingTop = await body.evaluate(el => el.getBoundingClientRect().top);
        assert(Math.abs(top - readingTop) <= 1, `Starting drawing progress moved the project ${readingTop - top}px`);
        await page.waitForFunction(() => !document.querySelector('.pw-progress [data-index-progress]'));
        await settle(body);
        const readyTop = await body.evaluate(el => el.getBoundingClientRect().top);
        assert(Math.abs(top - readyTop) <= 1, `Completing drawing progress moved the project ${readyTop - top}px`);
        // The full progress remains available on the stage that owns the drawings.
        reading = true; await page.goto(`${base}/projects/${id}#documents`);   // the drawings are being read again
        assert.equal(await page.locator('[data-tab-panel="documents"]').getAttribute('hidden'), null);
        // Documents' own reading status (pages/project/DocsTab.jsx ReadStatus): the stage, its step and the rule
        const read = page.locator('[data-tab-panel="documents"] .pw-read[data-index-state="indexing"]');
        await read.waitFor(); await read.getByText(/^Step \d+ of \d+$/).waitFor();
      } finally { release(); }
    });
  }
  assert.deepEqual(errors, []);
} finally {
  fs.writeFileSync(path.join(out, 'checks.json'), JSON.stringify({ checks, errors }, null, 2));
  await setup.request.delete(`${base}/api/projects/${id}`).catch(() => {});
  await browser.close();
}
assert(checks.every(check => check.status === 'passed'), 'A project stability check failed');
