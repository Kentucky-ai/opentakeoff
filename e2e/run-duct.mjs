// Point at a run on a double-line duct (2026-10-25): a duct drawn as its two faces has no line down its middle; a
// click between the faces snaps to the centreline, and the run clicked down the middle (its ends and its corner) is
// measured on the centreline with the size tagged inside it (systems_api.band_run), not along either face.
// Local synthetic tenant only (e2e/bootstrap.py); OTP_E2E_PDF: D101, faces (100,100)-(400,100)-(400,300) and
// (100,124)-(376,124)-(376,300), '24x12' between them, 0.1 ft/pt.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { armTool } from './canvasTools.mjs';
// Point at a run is the "Run ends" tile in More tools (2026-11-20; it was a rail tile). Sheets: `python e2e/w1-run-sheets.py DIR`.
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic test against a local test tenant.');
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'))[1];
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);   // 600x600 pt: a duct's two faces, 24 pt apart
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
  pid = (await json('post', '/api/projects', { name: 'Run duct' })).id;
  const root = `/api/projects/${pid}`;
  const up = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'D101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  await json('put', root + '/canvas/annotations', { conditions: [{ id: 'c1', finish_tag: 'SA-DUCT', color: '#3366cc', buildup: [] }], shapes: [],
    sheets: [{ sheet_id: 'D101.pdf', units_per_px: 0.05 }], sheet_tabs: ['D101.pdf'], units: 'imperial' });
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas`);
  await page.locator('[data-tool-rail]').getByRole('button', { name: 'Linear', exact: true }).waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll('canvas')].some((c) => c.width > 400), null, { timeout: 60000 });
  await page.waitForTimeout(1500);
  // a click snaps within 12 screen px (TakeoffCanvas queueRunSnap); with the docked panels the fitted sheet is drawn at
  // 0.73 screen px per render px, so the face nearest the click (9 pt) sits just out of reach. One step out brings it in.
  await page.getByRole('button', { name: 'Zoom out', exact: true }).click();
  await page.waitForTimeout(1000);
  const box = await page.evaluate(() => {
    const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.getBoundingClientRect().width - a.getBoundingClientRect().width)[0];
    const r = c.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height };
  });
  const at = (fx, fy) => [box.x + fx * box.w, box.y + fy * box.h];
  await page.getByText('SA-DUCT', { exact: true }).first().click();
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await armTool(page, 'Run ends');
  // a click in the middle of the duct, a little off its centre, lands on the centreline
  const [sx, sy] = at(104 / 600, 109 / 600);
  await page.mouse.move(sx - 10, sy, { steps: 3 }); await page.mouse.move(sx, sy, { steps: 2 });
  await page.locator('[data-run-snap="centre"]').waitFor({ timeout: 20000 });
  await page.mouse.click(sx, sy);
  await page.getByText(/Run start set on the centreline between its faces/).waitFor();
  // the far end, then the corner: measured down the middle (47.6 LF), with the size tagged inside the duct
  for (const q of [[388 / 600, 296 / 600], [386 / 600, 113 / 600]]) {
    const [x, y] = at(...q); await page.mouse.move(x, y, { steps: 4 }); await page.mouse.click(x, y); await page.waitForTimeout(600);
  }
  await page.getByText(/Run 47\.[0-9]+ LF · 24x12/).first().waitFor({ timeout: 20000 });
  await page.screenshot({ path: process.env.OTP_E2E_SHOT || '/tmp/run-duct.png' });
  await page.keyboard.press('Enter');
  await page.getByText(/Run committed: 47\.[0-9]+ LF to SA-DUCT/).waitFor();
  await page.locator('.cv-status[data-save-state=saved]').waitFor({ timeout: 30000 });
  const saved = await json('get', root + '/canvas/annotations');
  const lines = (saved.shapes || []).filter((x) => x.measure_role === 'linear');
  const lf = lines.reduce((s, x) => s + x.computed.perimeter_lf, 0);
  assert.ok(Math.abs(lf - 47.6) < 0.2, `committed ${lf} LF`);
  assert.deepEqual(errors, []);
  console.log('run duct: a click inside a double-line duct snaps to its centreline, and the run clicked down the middle (ends and corner) is measured on it: 47.6 LF of 24x12, committed');
} finally { if (pid) await context.request.delete(base + `/api/projects/${pid}`); await browser.close(); }
