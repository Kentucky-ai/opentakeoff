// Point at a run (2026-10-24): an estimator clicks a drawn run's start and end on the canvas; each click snaps to the
// line's end, tee or turn (systems_api.snap), the canvas marks start / end, the run between is measured along the
// drawing (systems_api.pointed_run) and drawn with its LF, ⏎ commits it to the active condition, and the next
// Assistant message carries the snapped points as where.run_points. Local synthetic tenant only (e2e/bootstrap.py),
// PDF with one drawn run.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { armTool } from './canvasTools.mjs';
// Point at a run is the "Run ends" tile in More tools (2026-11-20; it was a rail tile). Sheets: `python e2e/w1-run-sheets.py DIR`.
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic test against a local test tenant.');
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'))[1];
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);   // 600x600 pt: a run (100,100) → (400,100) → (400,300)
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
  pid = (await json('post', '/api/projects', { name: 'Run points' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'P101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  await json('put', root + '/canvas/annotations', { conditions: [{ id: 'c1', finish_tag: 'CW-1', color: '#3366cc', buildup: [] }], shapes: [], sheets: [{ sheet_id: 'P101.pdf', units_per_px: 0.05 }], sheet_tabs: ['P101.pdf'], units: 'imperial' });
  // the snap route itself: a click 4 pt off the run's west end lands on the end
  const snapped = await json('get', `${root}/canvas/systems-snap?sheet=P101.pdf&x=${104 / 600}&y=${103 / 600}&r=0.01`);
  assert.equal(snapped.kind, 'end'); assert.deepEqual(snapped.at, [+(100 / 600).toFixed(5), +(100 / 600).toFixed(5)]);
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  let sent = null;
  // the tenant has no AI key; say it has one so the composer sends (the stream itself is stubbed: no model is called)
  await page.route('**/api/settings/assistant-provider', (r) => r.fulfill({ json: { provider: 'anthropic', model: 'stub', configured: true, cerebras: { configured: false, hint: '' }, anthropic: { configured: true, hint: '' }, supports_images: true } }));
  await page.route('**/api/assistant/stream', async (route) => { sent = route.request().postDataJSON(); await route.fulfill({ status: 503, body: '{"detail":"test stops here"}', contentType: 'application/json' }); });
  await page.goto(`${base}/projects/${pid}/canvas`);
  await page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true }).waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('canvas')].some((c) => c.width > 400), null, { timeout: 60000 });
  await page.waitForTimeout(1500);
  const box = await page.evaluate(() => {
    const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
    const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const at = (fx, fy) => [box.x + fx * box.w, box.y + fy * box.h];
  await armTool(page, 'Run ends');
  // the tray closes on a pick; reopened, the Run ends tile shows armed
  await page.getByRole('button', { name: 'More tools' }).first().click();
  assert.equal(await page.locator('#cv-tool-tray').getByRole('button', { name: 'Run between 2 ends', exact: true }).getAttribute('aria-pressed'), 'true');
  await page.getByRole('button', { name: 'More tools' }).first().click();
  await page.locator('#cv-tool-tray').waitFor({ state: 'detached' });
  const [sx, sy] = at(103 / 600, 102 / 600);           // near the west end, a few points off
  await page.mouse.click(sx, sy);
  await page.getByText(/Run start set at the end/).waitFor();
  const [ex, ey] = at(402 / 600, 296 / 600);           // near the south end
  // between the clicks the route follows the cursor, measured live
  await page.mouse.move(ex - 20, ey - 20, { steps: 4 });
  await page.mouse.move(ex, ey, { steps: 4 });
  await page.locator('[data-run-preview] polyline').first().waitFor({ timeout: 15000 });
  await page.locator('[data-run-preview] text', { hasText: /50 LF/ }).waitFor({ timeout: 15000 });
  await page.screenshot({ path: (process.env.OTP_E2E_SHOT || '/tmp/run-points.png').replace('.png', '-preview.png') });
  await page.mouse.click(ex, ey);
  await page.getByText(/Run 50 LF · CW 1"/).first().waitFor();       // 300 + 200 pt at 0.1 ft/pt, measured by the server
  assert.equal(await page.getByText(/another line also joins/).count(), 0, 'one line: no other walk offered');
  assert.equal(await page.locator('[data-run-points] circle').count(), 2);
  assert.equal(await page.locator('[data-run-proposal] polyline').count(), 1);
  assert.equal(await page.locator('[data-run-preview]').count(), 0, 'the live preview gives way to the measured run');
  await page.keyboard.press('Tab');                       // one drawn route only: Tab says so, the run stays
  await page.getByText(/Only one drawn route joins these points/).waitFor();
  assert.equal(await page.locator('[data-run-proposal] polyline').count(), 1);
  await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/run-points.png' });
  // the snapped points stay for the Assistant until the run is committed
  await page.getByText('CW-1', { exact: true }).first().click();
  await page.evaluate(() => document.activeElement && document.activeElement.blur());   // the tag box takes focus
  await page.keyboard.press('Enter');
  await page.getByText(/Run committed: 50 LF to CW-1/).waitFor();
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved = await json('get', root + '/canvas/annotations');
  const lines = (saved.shapes || []).filter((x) => x.measure_role === 'linear' && x.origin?.method === 'point_at_run');
  assert.equal(lines.length, 1); assert.ok(Math.abs(lines[0].computed.perimeter_lf - 50) < 0.1, `committed ${lines[0].computed.perimeter_lf} LF`);
  // point again for the Assistant
  await page.mouse.click(sx, sy);
  await page.getByText(/Run start set at the end/).waitFor();
  await page.mouse.click(ex, ey);
  await page.getByText(/Run 50 LF/).first().waitFor();
  // the canvas dock's Assistant button opens it (it was an "Open …" button); the composer is labelled "Message the assistant"
  await page.locator('.cv-dock').getByRole('button', { name: /^Assistant/ }).click();
  const box2 = page.getByRole('textbox', { name: 'Message the assistant' });
  await box2.fill('How long is this run?');
  await box2.press('Enter');
  await page.waitForFunction(() => true);
  for (let i = 0; i < 50 && !sent; i++) await page.waitForTimeout(200);
  assert.ok(sent, 'the Assistant message was sent');
  const pts = sent.where.run_points;
  assert.equal(pts.length, 2);
  for (const [q, want] of [[pts[0], [100 / 600, 100 / 600]], [pts[1], [400 / 600, 300 / 600]]])
    assert.ok(Math.abs(q[0] - want[0]) < 1e-4 && Math.abs(q[1] - want[1]) < 1e-4, `snapped to the run's end: ${q} vs ${want}`);
  assert.deepEqual(errors, []);
  console.log('run points: clicks snap to the run ends, the run between is measured (50 LF) and committed, the points reach the Assistant');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
