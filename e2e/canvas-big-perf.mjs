// 20,000 shapes on one sheet: zoomed in, the canvas paints only the shapes near the view (lib/viewportCull.js) and a zoom
// step stays cheap. No fixed millisecond budget (machines differ): the step is compared with a calibration loop run in the
// same page, the time to restyle and lay out 2,000 SVG rectangles, so a slow machine slows both.
// Local-mode server (OTP_LOCAL=1, fresh SPLINE_WORKSPACE): OTP_E2E_URL, OTP_E2E_PDF.
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const N = 20000;
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const call = async (m, p, d) => { const r = await ctx.request[m](base + p, d ? { data: d } : {}); assert.ok(r.ok(), `${m} ${p}: ${r.status()}`); return r.json(); };
try {
  const pj = await call('post', '/api/projects', { name: 'Cull perf' });
  const pid = pj.id;
  const up = await ctx.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'S0.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(process.env.OTP_E2E_PDF) } } });
  assert.equal(up.status(), 200);
  const cond = { id: 'c1', work_package_id: pj.active_work_package_id || 'general', finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88' };
  const shapes = Array.from({ length: N }, (_, i) => { const x = 0.05 + ((i * 37) % 80) / 100, y = 0.05 + ((i * 53) % 80) / 100;
    return { id: `s${i}`, sheet_id: 'S0.pdf', condition_id: 'c1', kind: 'area', verts_norm: [[x, y], [x + 0.01, y], [x + 0.01, y + 0.01], [x, y + 0.01]], origin: { reviewed: true } }; });
  await call('put', `/api/projects/${pid}/canvas/annotations`, { conditions: [cond], shapes, sheets: [{ sheet_id: 'S0.pdf', units_per_px: 0.1 }], sheet_tabs: ['S0.pdf'], units: 'imperial', base_rev: 0 });
  const page = await ctx.newPage();
  await page.addInitScript(() => { window.__gaps = []; let last = performance.now(); const tick = () => { const n = performance.now(); window.__gaps.push([n, n - last]); last = n; requestAnimationFrame(tick); }; requestAnimationFrame(tick); });
  await page.goto(`${base}/projects/${pid}/canvas`);
  const firstRun = page.getByTestId('first-run');
  if (await firstRun.waitFor({ timeout: 4000 }).then(() => true, () => false)) await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
  await page.locator('.cv-status [data-shape-count]').waitFor({ timeout: 120000 });
  await page.waitForTimeout(3000);
  const painted = () => page.evaluate(() => document.querySelectorAll("svg[style*='overflow: visible'] polygon, svg[style*='overflow: visible'] path, svg[style*='overflow: visible'] rect").length);
  assert.ok(await painted() >= N * 0.9, 'zoomed out, every shape is in view and painted');
  // calibration: restyle + lay out 2,000 rectangles, the median of 15 runs
  const unit = await page.evaluate(() => {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('width', 600); svg.setAttribute('height', 600);
    svg.style.cssText = 'position:fixed;left:-9999px;top:0';
    for (let i = 0; i < 2000; i++) { const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect'); r.setAttribute('x', (i * 7) % 580); r.setAttribute('y', (i * 13) % 580); r.setAttribute('width', 8); r.setAttribute('height', 8); svg.appendChild(r); }
    document.body.appendChild(svg);
    const runs = [];
    for (let k = 0; k < 15; k++) { const t = performance.now(); for (const r of svg.children) r.setAttribute('stroke-width', String(1 + (k % 3) / 10)); svg.getBoundingClientRect(); svg.getBBox(); runs.push(performance.now() - t); }
    svg.remove(); return runs.sort((a, b) => a - b)[7];
  });
  for (let i = 0; i < 6; i++) { await page.mouse.move(640, 500); await page.keyboard.down('Control'); await page.mouse.wheel(0, -120); await page.keyboard.up('Control'); await page.waitForTimeout(400); }
  await page.waitForTimeout(1500);
  const near = await painted();
  assert.ok(near < N * 0.1, `zoomed in, only the shapes near the view are painted (${near} of ${N})`);
  const steps = [];
  for (let i = 0; i < 10; i++) {
    const t0 = await page.evaluate(() => performance.now());
    await page.mouse.move(640, 500); await page.keyboard.down('Control'); await page.mouse.wheel(0, i % 2 ? -120 : 120); await page.keyboard.up('Control');
    await page.waitForTimeout(450);
    steps.push(await page.evaluate((t) => Math.max(...window.__gaps.filter((g) => g[0] >= t).map((g) => g[1])), t0));
  }
  const median = steps.sort((a, b) => a - b)[5];
  // measured on one machine: culled 26-28 ms, unculled 163 ms, calibration unit 6 ms; a frame is at least one 16.7 ms tick
  const budget = Math.max(16.7, unit) * 5;
  console.log(JSON.stringify({ painted: near, of: N, calibrationUnitMs: +unit.toFixed(2), medianZoomStepMs: Math.round(median), budgetMs: Math.round(budget) }));
  assert.ok(median <= budget, `a zoom step costs ${median} ms against a ${budget.toFixed(0)} ms budget (5 x the calibration frame)`);
} finally { await browser.close(); }
