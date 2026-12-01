// A save that hits a full disk says so and keeps retrying; the edit is not lost and lands when the disk has room.
// Local-mode server (OTP_LOCAL=1, fresh SPLINE_WORKSPACE). The disk failure is the server's own answer (507
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
// disk_full), injected on the annotations PUT; nothing real is filled.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { armTool } from './canvasTools.mjs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const out = process.env.OTP_E2E_EVIDENCE || '/tmp/failure-save';
fs.mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const call = async (method, path, data) => { const r = await context.request[method](base + path, data ? { data } : {}); assert.ok(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`); return r.json(); };
try {
  const created = await call('post', '/api/projects', { name: 'Full Disk Test' });
  const pid = created.id;
  const up = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  const condition = { id: 'c1', work_package_id: created.active_work_package_id || 'general', finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88' };
  await call('put', `/api/projects/${pid}/canvas/annotations`, { conditions: [condition], shapes: [], sheets: [{ sheet_id: 'A101.pdf', units_per_px: 1 }], sheet_tabs: ['A101.pdf'], units: 'imperial', base_rev: 0 });
  const page = await context.newPage();
  await page.goto(`${base}/projects/${pid}/canvas`);
  const firstRun = page.getByTestId('first-run');   // the free app asks once about a Kentucky AI account
  if (await firstRun.waitFor({ timeout: 4000 }).then(() => true, () => false)) {
    await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
    await firstRun.waitFor({ state: 'detached' });
  }
  await page.locator('.cv-status').waitFor({ timeout: 30000 });
  await page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor({ timeout: 30000 });
  let full = true, attempts = 0;
  await page.route(`**/api/projects/${pid}/canvas/annotations`, async (route) => {
    if (route.request().method() !== 'PUT' || !full) return route.continue();
    attempts++;
    await route.fulfill({ status: 507, contentType: 'application/json', body: JSON.stringify({ detail: { code: 'disk_full', message: 'The disk is full, so this was not saved. Your earlier work is untouched. Free some space (or move the workspace) and try again.' } }) });
  });
  await armTool(page, 'Rectangle');
  // Rectangle: click one corner, click the opposite corner (the Office room of the fictional plan)
  await page.mouse.click(420, 330); await page.mouse.move(520, 420, { steps: 6 }); await page.mouse.click(600, 540);
  const bar = page.locator('.cv-status-right [role=alert]');
  await bar.waitFor({ timeout: 20000 }).catch(async (e) => { await page.screenshot({ path: `${out}/debug.png` }); throw e; });
  const text = await bar.innerText();
  assert.match(text, /Not saved — the disk is full; retrying/);
  // the header says the same thing, not "Saving…"
  const header = page.locator('[data-tour="send-to-scope"]').first();
  await header.waitFor({ timeout: 10000 });
  assert.match(await header.innerText(), /Not saved — the disk is full/);
  assert.equal(await header.getAttribute('data-save-status'), 'error');
  await page.screenshot({ path: `${out}/disk-full.png` });
  // the disk has room again: the retry lands the shape, the warning goes
  full = false;
  await page.locator('.cv-status[data-save-state=saved]').first().waitFor({ timeout: 60000 });
  assert.equal(await bar.count(), 0);
  const saved = await call('get', `/api/projects/${pid}/canvas/annotations`);
  assert.equal(saved.shapes.length, 1, 'the shape drawn while the disk was full landed once it had room');
  console.log(JSON.stringify({ ok: true, failedAttempts: attempts, message: text }));
} finally { await browser.close(); }
