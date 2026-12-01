// Finishing a trace by double-click, Enter, Backspace and Esc (sweep 06). A double-click lands two presses on one spot:
// the trace must keep ONE vertex there, not a zero-length edge with a second handle. Quantities are hand-computed
// from the clicked points, never read back from the app's own modules.
// Run against a disposable tenant: OTP_UI_ROOT=<bootstrap dir> node e2e/manual-draw-finish.mjs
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
// 600 pt square page drawn at 2x = 1200 px; 1/8" = 1'-0" => 8/72 ft per pt => 8/144 ft per px. One normalized unit = 66.667 ft.
const UNIT_FT = 1200 * 8 / 144, UPP = 8 / 144;
const conditions = [
  { id: 'area', finish_tag: 'AREA-1', trade: 'paint', measure_kind: 'area', multiplier: 1 },
  { id: 'line', finish_tag: 'LINE-1', trade: 'general', measure_kind: 'linear', thickness_in: 6, multiplier: 1 },
  { id: 'wall', finish_tag: 'WALL-1', trade: 'paint', measure_kind: 'area', height_ft: 8, multiplier: 1 },
].map((c, i) => ({ color: ['#448866', '#8855bb', '#bb7744'][i], fill: '#558866', hatch: 'solid', buildup: [], ...c }));
const pdf = path.join(root, 'A101.pdf'), name = 'A101.pdf';
const pid = (await request('post', '/api/projects', { data: { name: `Fictional draw finish ${Date.now() % 100000}` } })).id;
await request('post', `/api/projects/${pid}/upload`, { multipart: { files: { name, mimeType: 'application/pdf', buffer: fs.readFileSync(pdf) } } });
const ann = () => request('get', `/api/projects/${pid}/canvas/annotations`);
{ const v = await ann();
  await request('put', `/api/projects/${pid}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions, shapes: [], markups: [], sheet_tabs: [name], sheets: [{ sheet_id: name, units_per_px: UPP, scale_label: '1/8" = 1\'-0"' }] } }); }
await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
await page.getByRole('button', { name: 'Fit sheet to view', exact: true }).click().catch(() => {});
await page.evaluate(() => localStorage.removeItem('spline_draw_style'));
await page.waitForTimeout(500);
const at = async (x, y) => { const box = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); return [box.x + box.width * x, box.y + box.height * y]; };
const click = async (x, y) => { const [px, py] = await at(x, y); await page.mouse.click(px, py); };
const saved = async (count) => {
  const end = Date.now() + 20000;
  while (Date.now() < end) { const v = await ann(); if (v.shapes.length === count) return v.shapes.at(-1); await page.waitForTimeout(150); }
  throw Error(`Expected ${count} saved shape(s)`);
};
const near = (got, want, label) => assert(Math.abs(got - want) < 0.011, `${label}: ${got} vs ${want}`);
const begin = async (tag, tool) => {
  await page.keyboard.press('Escape');
  await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click();
  await armTool(page, tool);
};
let n = 0;
for (const [tag, tool, pts, check] of [
  ['AREA-1', 'Area', [[.5, .1], [.7, .1], [.7, .3]], s => near(s.computed.area_sf, .2 * .2 / 2 * UNIT_FT ** 2, 'triangle SF')],
  ['LINE-1', 'Linear', [[.1, .6], [.4, .6], [.4, .8]], s => near(s.computed.perimeter_lf, .5 * UNIT_FT, 'linear LF')],
  ['WALL-1', 'Surface Area', [[.5, .6], [.9, .6]], s => near(s.computed.area_sf, .4 * UNIT_FT * 8, 'wall SF')],
]) {
  await begin(tag, tool);
  for (const p of pts.slice(0, -1)) await click(...p);
  const [x, y] = await at(...pts.at(-1)); await page.mouse.dblclick(x, y);
  const shape = await saved(++n);
  assert.equal(shape.verts_norm.length, pts.length, `${tool}: a double-click finish keeps one vertex at the last spot (${JSON.stringify(shape.verts_norm)})`);
  pts.forEach((p, i) => { near(shape.verts_norm[i][0], p[0], `${tool} x${i}`); near(shape.verts_norm[i][1], p[1], `${tool} y${i}`); });
  check(shape);
  console.log(`PASS ${tool}: double-click finish`);
}
// Backspace takes the last point back; Enter finishes the triangle that is left
await begin('AREA-1', 'Area');
for (const p of [[.1, .1], [.3, .1], [.3, .3], [.9, .9]]) await click(...p);
await page.keyboard.press('Backspace'); await page.keyboard.press('Enter');
const tri = await saved(++n); assert.equal(tri.verts_norm.length, 3); near(tri.computed.area_sf, .2 * .2 / 2 * UNIT_FT ** 2, 'Backspace triangle SF');
// Esc cancels a trace in progress and saves nothing
await begin('AREA-1', 'Area'); await click(.1, .6); await click(.2, .6); await page.keyboard.press('Escape'); await page.waitForTimeout(1500);
assert.equal((await ann()).shapes.length, n); console.log('PASS Backspace and Esc');
assert.deepEqual(errors, []);
await browser.close();
