// Linear tool, drawn along (2026-10-25): a line drawn by hand over a drawn pipe takes that pipe's system and size,
// as a picked run does, so it counts in the condition's runs by size; a line over empty paper takes nothing.
// Local synthetic tenant only (e2e/bootstrap.py); OTP_E2E_PDF: the M101 sheet (a 1" CW line (100,100)-(400,100) and
// a 3/4" HW line (100,200)-(300,200), each labelled, 600 pt, 0.1 ft/pt; made by `python e2e/w1-run-sheets.py DIR`).
import assert from 'node:assert/strict';
import fs from 'node:fs';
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
  pid = (await json('post', '/api/projects', { name: 'Linear along' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'M101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  await json('put', root + '/canvas/annotations', { conditions: [{ id: 'c1', finish_tag: 'PIPE', color: '#3366cc', buildup: [] }], shapes: [],
    sheets: [{ sheet_id: 'M101.pdf', units_per_px: 0.05 }], sheet_tabs: ['M101.pdf'], units: 'imperial' });
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas`);
  const rail = page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true });
  await rail.waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('canvas')].some((c) => c.width > 400), null, { timeout: 60000 });
  await page.waitForTimeout(1500);
  const box = await page.evaluate(() => {
    const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
    const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const at = (fx, fy) => [box.x + fx * box.w, box.y + fy * box.h];
  await page.getByText('PIPE', { exact: true }).first().click();
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  async function line(a, b) {
    await rail.click();
    for (const q of [a, b]) { const [x, y] = at(...q); await page.mouse.move(x, y, { steps: 3 }); await page.mouse.click(x, y); await page.waitForTimeout(150); }
    await page.keyboard.press('Enter');
  }
  // drawn by hand along the 1" CW line: tagged CW 1" afterwards, as a picked run is
  await line([0.2, 100 / 600], [0.6, 100 / 600]);
  await page.getByText(/Drawn along CW 1": the line is tagged/).waitFor({ timeout: 30000 });
  // drawn across empty paper: no tag
  await line([0.2, 0.8], [0.6, 0.8]);
  await page.waitForTimeout(2500);
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved = await json('get', root + '/canvas/annotations');
  const lines = (saved.shapes || []).filter((x) => x.measure_role === 'linear').sort((a, b) => a.verts_norm[0][1] - b.verts_norm[0][1]);
  assert.equal(lines.length, 2);
  assert.equal(lines[0].origin?.system, 'CW'); assert.equal(lines[0].origin?.size, 'pipe:1'); assert.equal(lines[0].origin?.drawn_along, true);
  assert.ok(!lines[1].origin?.system && !lines[1].origin?.size, `blank line tagged ${JSON.stringify(lines[1].origin)}`);
  await page.locator('[data-run-breakdown]', { hasText: /1"/ }).waitFor();
  await page.locator('[data-run-breakdown-other]', { hasText: /24 LF/ }).waitFor();          // the rows add up to 48 LF
  await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/linear-along.png' });
  assert.deepEqual(errors, []);
  console.log('linear along: a line drawn by hand along the 1" CW is tagged CW 1" and counts in the runs by size; one on empty paper is not');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
