// Pick a run, Accept by system (2026-10-25): runs of two systems picked together (a box round a cold and a hot water
// line) go each to the condition its system names - CW to CW-1, HW to HW-1 - not all to the active condition; a
// system no condition names gets a condition of its own.
// Local synthetic tenant only (e2e/bootstrap.py); OTP_E2E_PDF: a 600 pt sheet with a 1" CW line (100,100)-(400,100)
// and a 3/4" HW line (100,200)-(300,200), each labelled, at 0.1 ft/pt (M101 from `python e2e/w1-run-sheets.py DIR`).
// Pick a run is the "Pick run" tile in More tools (2026-11-20; it was a rail tile).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { armTool } from './canvasTools.mjs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic test against a local test tenant.');
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'))[1];
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const errors = [];
let pid;
async function json(method, path, data) {
  const r = await context.request[method](base + path, data ? { data } : {});
  assert.equal(r.status(), 200, `${method} ${path}: ${r.status()} ${await r.text()}`);
  return r.json();
}
try {
  await json('post', '/api/login', { name: seat.email, password: seat.password, accept_terms: true });
  pid = (await json('post', '/api/projects', { name: 'Pick by system' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'M101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  // one pass: the conditions given, a box round both lines, ⇧⏎; what the panel routes and what is saved, by tag
  async function pass(conditions, route, said, key = 'Shift+Enter', again = false) {
    const { rev } = await json('get', root + '/canvas/annotations');
    await json('put', root + '/canvas/annotations', { ...(rev ? { base_rev: rev } : {}), conditions, shapes: [],
      sheets: [{ sheet_id: 'M101.pdf', units_per_px: 0.05 }], sheet_tabs: ['M101.pdf'], units: 'imperial' });
    await page.goto(`${base}/projects/${pid}/canvas`);
    await page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true }).waitFor();
    await page.waitForFunction(() => [...document.querySelectorAll('canvas')].some((c) => c.width > 400), null, { timeout: 60000 });
    await page.waitForTimeout(1500);
    const box = await page.evaluate(() => {
      const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
      const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };
    });
    const at = (fx, fy) => [box.x + fx * box.w, box.y + fy * box.h];
    if (conditions.length) await page.getByText('PIPE', { exact: true }).first().click();
    await page.evaluate(() => document.activeElement && document.activeElement.blur());
    await armTool(page, 'Pick a drawn run');
    const [b0x, b0y] = at(60 / 600, 60 / 600), [b1x, b1y] = at(440 / 600, 240 / 600);
    await page.mouse.move(b0x, b0y); await page.keyboard.down('Shift'); await page.mouse.click(b0x, b0y);
    await page.getByText(/Box corner set/).waitFor();
    await page.mouse.move(b1x, b1y, { steps: 4 }); await page.mouse.click(b1x, b1y); await page.keyboard.up('Shift');
    await page.locator('[data-run-pick]').getByText(/2 of 2 runs · 50 LF/).waitFor({ timeout: 20000 });
    await page.locator('[data-run-pick-systems]', { hasText: route }).waitFor();
    await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/pick-by-system.png' });
    await page.keyboard.press(key);                                           // ⇧⏎ = Accept by system
    await page.getByText(said).waitFor();
    await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
    if (again) {                     // the same box again: both runs are taken now, listed unticked, never counted twice
      await page.mouse.move(b0x, b0y); await page.keyboard.down('Shift'); await page.mouse.click(b0x, b0y);
      await page.getByText(/Box corner set/).waitFor();
      await page.mouse.move(b1x, b1y, { steps: 4 }); await page.mouse.click(b1x, b1y); await page.keyboard.up('Shift');
      await page.getByText(/2 already taken, left unticked/).waitFor({ timeout: 20000 });
      await page.locator('[data-run-pick]').getByText(/0 of 2 runs/).waitFor();
      assert.equal(await page.locator('[data-run-taken]').count(), 2);
      await page.keyboard.press('Escape');
    }
    const saved = await json('get', root + '/canvas/annotations');
    const tag = Object.fromEntries((saved.conditions || []).map((c) => [c.id, c.finish_tag]));
    return Object.fromEntries((saved.shapes || []).filter((x) => x.measure_role === 'linear').map((x) => [tag[x.condition_id], +x.computed.perimeter_lf.toFixed(1)]));
  }
  const pipe = { id: 'c3', finish_tag: 'PIPE', color: '#333333', buildup: [] };
  const cw = { id: 'c1', finish_tag: 'CW-1', color: '#3366cc', buildup: [] };
  assert.deepEqual(await pass([cw, { id: 'c2', finish_tag: 'HW-1', color: '#cc3333', buildup: [] }, pipe],
    /CW → CW-1 · HW → HW-1/, /2 runs committed: 30 LF to CW-1, 20 LF to HW-1/, 'Shift+Enter', true), { 'CW-1': 30, 'HW-1': 20 });
  // no condition names HW: it gets one of its own rather than landing in PIPE
  assert.deepEqual(await pass([cw, pipe], /CW → CW-1 · HW → new HW/, /2 runs committed: 30 LF to CW-1, 20 LF to HW/), { 'CW-1': 30, HW: 20 });
  // no conditions at all: ⏎ takes the runs by system, a condition for each
  assert.deepEqual(await pass([], /CW → new CW · HW → new HW/, /2 runs committed: 30 LF to CW, 20 LF to HW/, 'Enter'), { CW: 30, HW: 20 });
  assert.deepEqual(errors, []);
  console.log('pick by system: a box takes a CW and an HW line (50 LF), ⇧⏎ commits 30 LF to CW-1 and 20 LF to HW-1, none to the active PIPE; with no HW condition, HW gets a new one; with none, ⏎ makes CW and HW; boxed again, both runs come up taken and unticked');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
