// Keyboard-only measuring (a11y pass 2, WCAG 2.1.1): with a drawing tool chosen and the drawing area focused, arrows move a
// crosshair (1 px, Shift 10 px), Enter places a point or the next vertex through the SAME pointer path as the mouse, Enter twice
// finishes a line or area, Backspace takes back the last vertex, Esc cancels. A count, a line and an area are placed with no
// mouse, saved, and still there after a reload; the live region says what happened. Fictional plan only.
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf OTP_E2E_CHROMIUM=/opt/pw-browsers/chromium node e2e/a11y-canvas-keyboard.mjs
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const pdf = process.env.OTP_E2E_PDF; assert(pdf, 'Set OTP_E2E_PDF');
const launch = process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {};
const browser = await chromium.launch(launch);
const ctx = await browser.newContext({ viewport: { width: 1366, height: 850 } });
const p = await ctx.newPage();

const active = () => p.evaluate(() => { const e = document.activeElement; if (!e || e === document.body) return null; return { name: (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.innerText || e.value || '').replace(/\s+/g, ' ').trim() }; });
async function tabTo(re, { max = 160 } = {}) {
  for (const back of [false, true]) {
    for (let i = 0; i < max; i++) { const a = await active(); if (a && re.test(a.name)) return a; await p.keyboard.press(back ? 'Shift+Tab' : 'Tab'); }
  }
  assert.fail(`${re} not reached; focus is on ${JSON.stringify(await active())}`);
}
const press = async (key, n = 1) => { for (let i = 0; i < n; i++) await p.keyboard.press(key); };
const live = () => p.locator('[data-kb-live]').innerText();

// a project with its plan, then the canvas with a printed scale chosen by keyboard
await p.goto(base + '/'); await p.waitForTimeout(2500);
if (await p.getByTestId('first-run').count()) { await tabTo(/Continue without an account/); await p.keyboard.press('Enter'); }
await p.goto(base + '/projects/new?form=full'); await p.getByLabel('Project name').fill('Keyboard Measure');
await p.locator('input[type=file]').first().setInputFiles(pdf);
await p.getByRole('button', { name: /^Create project/ }).click();
await p.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && u.pathname !== '/projects/new');
const pid = new URL(p.url()).pathname.split('/')[2];
await p.goto(`${base}/projects/${pid}/canvas`); await p.waitForTimeout(4500);
await tabTo(/^Scale/); await p.keyboard.press('Enter');
await p.getByLabel('Standard scale').focus(); await p.getByLabel('Standard scale').selectOption({ label: '1/8" = 1\'-0"' }); await p.waitForTimeout(800); await p.keyboard.press('Escape');

const ann = async () => (await p.request.get(`${base}/api/projects/${pid}/canvas/annotations`)).json();
async function condition(tag, measure) {   // Add a condition, keyboard only
  await tabTo(/^Add a condition/); await p.keyboard.press('Enter'); await p.waitForTimeout(600);
  await p.keyboard.type(tag);
  await tabTo(/^AREA/i); for (let i = 0; i < ['AREA', 'LINEAR', 'COUNT'].indexOf(measure); i++) await p.keyboard.press('ArrowRight');   // one Tab stop, arrows choose
  assert.match((await active()).name, new RegExp(`^${measure}`, 'i'));
  await tabTo(/^Create$/); await p.keyboard.press('Enter'); await p.waitForTimeout(1000);
  assert.equal(await p.locator('[role=dialog]').count(), 0, `${tag} created`);
}
async function arm(toolName) {   // choose the tool on the toolbar, then focus the drawing area
  await tabTo(new RegExp(`^${toolName}$`)); await p.keyboard.press('Enter');
  await tabTo(/^Drawing area/); assert.equal(await p.locator('[data-kb-crosshair]').evaluate((e) => e.style.display), 'block', 'the crosshair shows when the drawing area is focused');
}

// ---- a count: one Enter ----------------------------------------------------------------------------------------------------------
await condition('KC-1', 'COUNT'); await arm('Count');
await press('ArrowRight', 5); await press('Shift+ArrowDown', 3);
await press('Enter'); await p.waitForTimeout(900);
assert.match(await live(), /Point placed/, 'the placed point is spoken');
await press('Shift+ArrowRight', 6); await press('Enter'); await p.waitForTimeout(900);

// ---- a line: three vertices, Enter twice to finish ----------------------------------------------------------------------------
await condition('KL-1', 'LINEAR'); await arm('Linear');
await press('Shift+ArrowLeft', 15); await press('Enter'); await p.waitForTimeout(500);
await press('Shift+ArrowRight', 20); await press('Enter'); await p.waitForTimeout(500);
assert.match(await live(), /2 of the shape/, 'the vertex count is spoken');
await press('Shift+ArrowDown', 8); await press('Enter'); await p.waitForTimeout(500);
await press('Backspace'); await p.waitForTimeout(500);                     // take back the third vertex
assert.match(await live(), /taken back, 2 left/);
await press('Shift+ArrowDown', 8); await press('Enter'); await p.waitForTimeout(500);   // and place it again
await press('Enter'); await p.waitForTimeout(1200);                       // Enter again finishes

// ---- an area: four corners, Enter twice ------------------------------------------------------------------------------------------
await condition('KA-1', 'AREA'); await arm('Area');
await press('Shift+ArrowUp', 12); await press('Shift+ArrowLeft', 12); await press('Enter'); await p.waitForTimeout(400);
await press('Shift+ArrowRight', 10); await press('Enter'); await p.waitForTimeout(400);
await press('Shift+ArrowDown', 10); await press('Enter'); await p.waitForTimeout(400);
await press('Shift+ArrowLeft', 10); await press('Enter'); await p.waitForTimeout(400);
await press('Enter'); await p.waitForTimeout(1500);

// ---- saved, and still there after a reload -----------------------------------------------------------------------------------------
const check = async (when) => {
  const a = await ann(); const by = (tag) => { const c = a.conditions.find((x) => x.finish_tag === tag); return a.shapes.filter((s) => s.condition_id === c?.id); };
  const count = by('KC-1'), line = by('KL-1'), area = by('KA-1');
  assert.equal(count.length, 2, `${when}: two counts placed by keyboard`);
  assert.equal(line.length, 1, `${when}: one line`); assert.equal(line[0].measure_role, 'linear');
  assert.equal(line[0].verts_norm.length, 3, `${when}: the line has 3 vertices (3 placed, the third taken back and placed again, finished with Enter twice)`);
  assert(line[0].computed.perimeter_lf > 10, `${when}: the line has a length (${line[0].computed.perimeter_lf} LF)`);
  assert.equal(area.length, 1, `${when}: one area`);
  assert.equal(area[0].verts_norm.length, 4, `${when}: the area has 4 corners`);
  assert(area[0].computed.area_sf > 10, `${when}: the area has a size (${area[0].computed.area_sf} SF)`);
  return { counts: count.length, line_vertices: line[0].verts_norm.length, line_lf: line[0].computed.perimeter_lf, area_corners: area[0].verts_norm.length, area_sf: area[0].computed.area_sf };
};
const before = await check('saved');
await p.reload(); await p.waitForTimeout(4000);
const after = await check('after reload');
assert.deepEqual(after, before, 'the same figures after a reload');

// ---- Esc cancels a shape in progress ---------------------------------------------------------------------------------------------------
await tabTo(/^Area$/); await p.keyboard.press('Enter'); await tabTo(/^Drawing area/);
await press('Enter'); await press('Shift+ArrowRight', 5); await press('Enter'); await p.waitForTimeout(400);
await press('Escape'); await p.waitForTimeout(500);
assert.equal((await ann()).shapes.length, 4, 'Esc left nothing half-drawn behind');
console.log('keyboard measuring ok', JSON.stringify(after));
await browser.close();
