// Sweep 06 regressions on the manual canvas, in a real browser:
//  (1) Ctrl+A selects every shape on the sheet (and the browser's own select-all stays out of it);
//  (2) a burst of Ctrl+Z / Ctrl+Y one millisecond apart drops no step and throws no React error (#185);
//  (3) reading the document never moves its revision (the server used to book a work package on conditions that had
//      none on every read): a single seat's first edit after any read draws no 409 and no "another session" notice.
// Run against a disposable tenant: OTP_UI_ROOT=<bootstrap dir> node e2e/manual-history-select.mjs
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { armTool } from './canvasTools.mjs';

const root = process.env.OTP_UI_ROOT;
assert(root, 'Set OTP_UI_ROOT to a disposable bootstrap tenant');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Local disposable tenant only');
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1800, height: 1100 }, storageState: path.join(root, 'session.json') });
const page = await context.newPage(), errors = [];
page.on('pageerror', e => errors.push(e.message));
const request = async (method, route, options) => {
  const r = await context.request[method](base + route, options); assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`); return r.json();
};
const UPP = 8 / 144;   // 1/8" = 1'-0" on the 600 pt page drawn at 2x
const conditions = [{ id: 'area', finish_tag: 'AREA-1', trade: 'paint', measure_kind: 'area', multiplier: 1, color: '#448866', fill: '#558866', hatch: 'solid', buildup: [] }];
const name = 'A101.pdf';
async function newProject(label, shapes) {
  const pid = (await request('post', '/api/projects', { data: { name: `Fictional ${label} ${Date.now() % 100000}` } })).id;
  await request('post', `/api/projects/${pid}/upload`, { multipart: { files: { name, mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, name)) } } });
  const v = await request('get', `/api/projects/${pid}/canvas/annotations`);
  await request('put', `/api/projects/${pid}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions, shapes, markups: [], sheet_tabs: [name], sheets: [{ sheet_id: name, units_per_px: UPP, scale_label: '1/8" = 1\'-0"' }] } });
  return pid;
}
const ann = pid => request('get', `/api/projects/${pid}/canvas/annotations`);
async function open(pid) {
  await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
  await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
  await page.getByRole('button', { name: 'Fit sheet to view', exact: true }).click().catch(() => {});
  await page.evaluate(() => localStorage.removeItem('spline_draw_style'));
  await page.waitForTimeout(500);
}
const at = async (x, y) => { const b = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); return [b.x + b.width * x, b.y + b.height * y]; };
const click = async (x, y) => { const [px, py] = await at(x, y); await page.mouse.click(px, py); };
const waitShapes = async (pid, n, ms = 30000) => {
  const end = Date.now() + ms; let last = -1;
  while (Date.now() < end) { last = (await ann(pid)).shapes.length; if (last === n) { await page.waitForTimeout(1500); if ((await ann(pid)).shapes.length === n) return; } await page.waitForTimeout(200); }
  assert.equal(last, n, `saved shapes should settle at ${n}`);
};
const selectTool = () => page.locator('[data-tool-rail]').getByRole('button', { name: 'Select', exact: true }).click();
const rect = (id, x, y) => ({ id, sheet_id: name, condition_id: 'area', measure_role: 'floor_area', verts_norm: [[x, y], [x + .05, y], [x + .05, y + .05], [x, y + .05]], computed: {} });

// (1) Ctrl+A
{
  const pid = await newProject('select all', [rect('a', .1, .5), rect('b', .3, .5), rect('c', .5, .5), rect('d', .7, .5), rect('e', .1, .7)]);
  await open(pid); await page.keyboard.press('Escape'); await selectTool();
  await page.keyboard.press('Control+a');
  assert.equal(await page.evaluate(() => String(window.getSelection())), '', "the browser's own select-all must not run");
  await page.keyboard.press('Delete'); await waitShapes(pid, 0);
  await page.keyboard.press('Control+z'); await waitShapes(pid, 5);
  console.log('PASS Ctrl+A selects all five shapes (Delete removed them, one undo brought them back)');
}
// (2) rapid undo / redo
{
  const pid = await newProject('rapid undo', []);
  await open(pid);
  await page.locator(`[title^="AREA-1 — press"], [title^="AREA-1 · click activates"]`).first().click();
  await armTool(page, 'Rectangle');
  const N = 110;   // the undo history holds 100 gestures
  for (let i = 0; i < N; i++) { const x = .03 + (i % 12) * .075, y = .03 + Math.floor(i / 12) * .08; await click(x, y); await click(x + .05, y + .05); }
  await waitShapes(pid, N);
  await page.keyboard.press('Escape'); await selectTool();
  for (let i = 0; i < N; i++) { await page.keyboard.press('Control+z'); await page.waitForTimeout(1); }
  await waitShapes(pid, N - 100);
  for (let i = 0; i < N; i++) { await page.keyboard.press('Control+Shift+z'); await page.waitForTimeout(1); }
  await waitShapes(pid, N);
  assert.deepEqual(errors, [], 'no React error under a 1 ms undo/redo burst');
  console.log(`PASS ${N} undos at 1 ms: exactly ${N - 100} left (history cap 100), ${N} redos restore all, no page error`);
}
// (3) a read does not move the revision
{
  const pid = await newProject('own rev', []);
  const seen = []; page.on('response', async r => { if (r.url().includes('/canvas/annotations') && r.request().method() === 'PUT') seen.push(r.status()); });
  await open(pid); await page.waitForTimeout(3500);   // the first autosave (conditions stamped by the client) has landed
  const rev = (await ann(pid)).rev;
  for (let i = 0; i < 5; i++) await ann(pid);   // reads (a second tab, an agent) must not move the rev
  assert.equal((await ann(pid)).rev, rev, 'reads must not change the rev');
  await page.keyboard.press('Escape');
  await page.locator(`[title^="AREA-1 — press"], [title^="AREA-1 · click activates"]`).first().click();
  await armTool(page, 'Rectangle'); await click(.2, .3); await click(.4, .4);
  await waitShapes(pid, 1);
  assert(!(await page.locator('body').innerText()).includes('from another session'), 'the first edit after a server-side rev bump must not claim another session');
  assert(!seen.includes(409), `no stale-rev conflict after reads (PUT statuses ${seen.join(',')})`);
  console.log(`PASS reads leave the rev alone: no 409, no "another session" notice (PUT statuses ${seen.join(',')})`);
}
assert.deepEqual(errors, []);
await browser.close();
