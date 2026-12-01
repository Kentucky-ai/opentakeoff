// Pick a run (2026-10-24): hover a drawn line and its whole run lights up with its LF; click takes it; All like this
// adds every run drawn in the same pen with LF by size; untick one and the totals follow; ⏎ / Accept commits the
// ticked runs to the active condition. Local synthetic tenant only (e2e/bootstrap.py): a sheet with two conduits
// in one pen (50 ft and 20 ft at 0.1 ft/pt) and a wall line in a thinner pen (E101 from `python e2e/w1-run-sheets.py DIR`).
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
  pid = (await json('post', '/api/projects', { name: 'Pick a run' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'E101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  await json('put', root + '/canvas/annotations', { conditions: [{ id: 'c1', finish_tag: 'EMT-3/4', color: '#3366cc', buildup: [] }], shapes: [],
    sheets: [{ sheet_id: 'E101.pdf', units_per_px: 0.05 }], sheet_tabs: ['E101.pdf'], units: 'imperial' });
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas`);
  await page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true }).waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('canvas')].some((c) => c.width > 400), null, { timeout: 60000 });
  await page.waitForTimeout(1500);
  const box = await page.evaluate(() => {
    const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
    const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const at = (fx, fy) => [box.x + fx * box.w, box.y + fy * box.h];
  await page.getByText('EMT-3/4', { exact: true }).first().click();
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await armTool(page, 'Pick a drawn run');
  // hover the first conduit: its whole run lights up with its LF
  const [hx, hy] = at(250 / 600, 101 / 600);
  await page.mouse.move(hx - 10, hy - 10); await page.mouse.move(hx, hy, { steps: 3 });
  await page.locator('[data-net-hover] text', { hasText: /50 LF · C 3\/4"/ }).waitFor({ timeout: 20000 });
  await page.screenshot({ path: (process.env.OTP_E2E_SHOT || '/tmp/pick.png').replace('.png', '-hover.png') });
  await page.mouse.click(hx, hy);
  await page.locator('[data-run-pick]').getByText(/1 of 1 runs · 50 LF/).waitFor();
  await page.locator('[data-run-pick-fittings]', { hasText: /1 elbow/ }).waitFor();     // the L's corner, counted
  // All like this: the second conduit joins, the wall line (another pen) does not
  await page.keyboard.press('a');                         // A: All like this, from the keyboard
  await page.locator('[data-run-pick]').getByText(/2 of 2 runs · 70 LF/).waitFor({ timeout: 20000 });
  await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/pick.png' });
  // a picked run clicked again is unticked on the drawing, and a third click takes it back
  await page.mouse.move(hx - 10, hy - 10); await page.mouse.move(hx, hy, { steps: 3 });
  await page.locator('[data-net-hover] text', { hasText: /50 LF/ }).waitFor({ timeout: 20000 });
  await page.mouse.click(hx, hy);
  await page.locator('[data-run-pick]').getByText(/1 of 2 runs · 20 LF/).waitFor();
  await page.mouse.click(hx, hy);
  await page.locator('[data-run-pick]').getByText(/2 of 2 runs · 70 LF/).waitFor();
  // untick the 20 ft run: the totals follow
  await page.locator('[data-run-pick] input[type=checkbox][aria-label*="20 LF"]').uncheck();
  await page.locator('[data-run-pick]').getByText(/1 of 2 runs · 50 LF/).waitFor();
  await page.locator('[data-run-pick] button', { hasText: /^Accept 1$/ }).click();
  await page.getByText(/1 run committed: 50 LF to EMT-3\/4/).waitFor();
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved = await json('get', root + '/canvas/annotations');
  const lines = (saved.shapes || []).filter((x) => x.measure_role === 'linear' && String(x.origin?.method || '').startsWith('pick_a_run'));
  assert.equal(lines.length, 1); assert.ok(Math.abs(lines[0].computed.perimeter_lf - 50) < 0.1, `committed ${lines[0].computed.perimeter_lf} LF`);
  // the condition's runs by size, read off what the tracer saved on the committed run
  await page.locator('[data-run-breakdown]', { hasText: /3\/4"/ }).waitFor();
  assert.match(await page.locator('[data-run-breakdown]').innerText(), /50 LF[\s\S]*Fittings: 1 elbow/);
  // ⇧-click two corners: both conduits inside the box are listed, the wall line below it is not; the 50 LF one is
  // committed already, so it comes up taken and unticked (never counted twice)
  const [b0x, b0y] = at(80 / 600, 80 / 600), [b1x, b1y] = at(420 / 600, 470 / 600);
  await page.mouse.move(b0x, b0y); await page.keyboard.down('Shift'); await page.mouse.click(b0x, b0y);
  await page.getByText(/Box corner set/).waitFor();
  await page.mouse.move(b1x, b1y, { steps: 4 });
  await page.locator('[data-net-box]').waitFor();
  await page.mouse.click(b1x, b1y); await page.keyboard.up('Shift');
  await page.locator('[data-run-pick]').getByText(/1 of 2 runs · 20 LF/).waitFor({ timeout: 20000 });
  await page.getByText(/1 already taken, left unticked/).waitFor();
  await page.locator('[data-run-taken]', { hasText: 'EMT-3/4' }).waitFor();
  await page.screenshot({ path: (process.env.OTP_E2E_SHOT || '/tmp/pick.png').replace('.png', '-box.png') });
  await page.keyboard.press('Escape');
  await page.locator('[data-run-pick]').waitFor({ state: 'detached' });
  // double-click the 20 ft conduit: taken and committed at once
  const [dx, dy] = at(200 / 600, 451 / 600);
  await page.mouse.move(dx - 10, dy - 10); await page.mouse.move(dx, dy, { steps: 3 });
  await page.locator('[data-net-hover] text', { hasText: /20 LF/ }).waitFor({ timeout: 20000 });
  await page.mouse.dblclick(dx, dy);
  await page.getByText(/1 run committed: 20 LF to EMT-3\/4/).waitFor();
  await page.waitForTimeout(500);
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved2 = await json('get', root + '/canvas/annotations');
  const lf2 = (saved2.shapes || []).filter((x) => x.measure_role === 'linear' && String(x.origin?.method || '').startsWith('pick_a_run'))
    .map((x) => x.computed.perimeter_lf).sort((a, b) => a - b);
  assert.equal(lf2.length, 2); assert.ok(Math.abs(lf2[0] - 20) < 0.1 && Math.abs(lf2[1] - 50) < 0.1, `committed ${lf2}`);
  assert.deepEqual(errors, []);
  console.log('pick a run: hover shows the whole run (50 LF), All like this adds the same pen only (70 LF), a second click unticks and a third ticks on the drawing, untick and accept commit 50 LF, a box lists both conduits with the committed one taken and unticked (20 LF), a double-click commits 20 LF');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
