// Point at a run, fast (2026-10-25): before a click, a marker shows where it will land (the run's end, tee or turn,
// or the line); Backspace takes back the last point; ⇧⏎ commits a run and carries on from its end, so an L-shaped run
// is taken as two chained legs - each its own measured run - with a running total. Local synthetic tenant only
// (e2e/bootstrap.py), the P101 PDF with one run (100,100) -> (400,100) -> (400,300) at 0.1 ft/pt.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { armTool } from './canvasTools.mjs';
// Point at a run is the "Run ends" tile in More tools (2026-11-20; it was a rail tile). Sheets: `python e2e/w1-run-sheets.py DIR`.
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
  pid = (await json('post', '/api/projects', { name: 'Run chain' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'P101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  await json('put', root + '/canvas/annotations', { conditions: [{ id: 'c1', finish_tag: 'CW-1', color: '#3366cc', buildup: [] }], shapes: [], sheets: [{ sheet_id: 'P101.pdf', units_per_px: 0.05 }], sheet_tabs: ['P101.pdf'], units: 'imperial' });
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
  await page.getByText('CW-1', { exact: true }).first().click();
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await armTool(page, 'Run ends');
  // before any click, the marker shows the end the click will land on
  const [sx, sy] = at(103 / 600, 102 / 600);
  await page.mouse.move(sx - 15, sy - 15); await page.mouse.move(sx, sy, { steps: 3 });
  await page.locator('[data-run-snap="end"]').waitFor({ timeout: 20000 });
  const [mx, my] = at(250 / 600, 101 / 600);
  await page.mouse.move(mx, my, { steps: 3 });
  await page.locator('[data-run-snap="line"]').waitFor({ timeout: 20000 });
  await page.mouse.click(sx, sy);
  await page.getByText(/Run start set at the end/).waitFor();
  // the corner: a turn; a click there measures the first leg
  const [cx, cy] = at(401 / 600, 102 / 600);
  await page.mouse.move(cx - 10, cy + 10); await page.mouse.move(cx, cy, { steps: 3 });
  await page.locator('[data-run-snap="turn"]').waitFor({ timeout: 20000 });
  await page.mouse.click(cx, cy);
  await page.getByText(/Run 30 LF/).first().waitFor();
  // Backspace takes back the corner: one point left, no measured run
  await page.keyboard.press('Backspace');
  await page.getByText(/Last point taken back/).waitFor();
  assert.equal(await page.locator('[data-run-points] circle').count(), 1);
  assert.equal(await page.locator('[data-run-proposal]').count(), 0);
  await page.mouse.move(cx - 10, cy + 10); await page.mouse.move(cx, cy, { steps: 3 });
  await page.mouse.click(cx, cy);
  await page.getByText(/Run 30 LF/).first().waitFor();
  // ⇧⏎: committed, and the next leg starts at the corner
  await page.keyboard.press('Shift+Enter');
  await page.getByText(/Carrying on from its end/).waitFor();
  assert.equal(await page.locator('[data-run-points] circle').count(), 1);
  const [ex, ey] = at(402 / 600, 296 / 600);
  await page.mouse.move(ex - 10, ey - 20, { steps: 3 }); await page.mouse.move(ex, ey, { steps: 3 });
  await page.locator('[data-run-chain]', { hasText: /chain: 1 run, 30 LF so far/ }).waitFor({ timeout: 20000 });
  await page.locator('[data-run-preview] text', { hasText: /20 LF/ }).first().waitFor({ timeout: 20000 });
  await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/run-chain.png' });
  await page.mouse.click(ex, ey);
  await page.getByText(/Run 20 LF/).first().waitFor();
  await page.keyboard.press('Enter');
  await page.getByText(/Run committed: 20 LF to CW-1/).waitFor();
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved = await json('get', root + '/canvas/annotations');
  const lines = (saved.shapes || []).filter((x) => x.measure_role === 'linear' && x.origin?.method === 'point_at_run');
  assert.equal(lines.length, 2);
  const lf = lines.map((x) => x.computed.perimeter_lf).sort((a, b) => a - b);
  assert.ok(Math.abs(lf[0] - 20) < 0.1 && Math.abs(lf[1] - 30) < 0.1, `legs ${lf}`);
  assert.deepEqual(errors, []);
  console.log('run chain: the marker shows end / line / turn before a click, Backspace takes back a point, ⇧⏎ chains a 30 LF leg into a 20 LF one');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
