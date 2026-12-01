// 20,000 shapes on one sheet, zoomed in (the canvas paints only the shapes near the view): the select paths still work
// from the data. (1) a marquee deletes exactly the shapes inside it; (2) a whole-sheet marquee and (2b) Ctrl+A on the
// zoomed-in, culled view each select all 20,000: Delete removes them all and one Ctrl+Z restores them; (3) after a long pan, a click on a painted shape selects exactly that shape (hit-testing), and the
// area tool snaps to an existing shape's corner. Counts come from the API, not the screen.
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
  const pj = await call('post', '/api/projects', { name: 'Cull select' });
  const pid = pj.id;
  const up = await ctx.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'S0.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(process.env.OTP_E2E_PDF) } } });
  assert.equal(up.status(), 200);
  const cond = { id: 'c1', work_package_id: pj.active_work_package_id || 'general', finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88' };
  // a 200 x 100 grid: every shape at its own place (0.0045 x 0.0095 apart, 0.003 x 0.006 in size)
  const W = 0.003, H = 0.006;
  const box = (i) => [0.02 + (i % 200) * 0.0045, 0.02 + Math.floor(i / 200) * 0.0095];
  const shapes = Array.from({ length: N }, (_, i) => { const [x, y] = box(i);
    return { id: `s${i}`, sheet_id: 'S0.pdf', condition_id: 'c1', kind: 'area', verts_norm: [[x, y], [x + W, y], [x + W, y + H], [x, y + H]], origin: { reviewed: true } }; });
  await call('put', `/api/projects/${pid}/canvas/annotations`, { conditions: [cond], shapes, sheets: [{ sheet_id: 'S0.pdf', units_per_px: 0.1 }], sheet_tabs: ['S0.pdf'], units: 'imperial', base_rev: 0 });
  const page = await ctx.newPage();
  const errors = []; page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas`);
  const firstRun = page.getByTestId('first-run');
  if (await firstRun.waitFor({ timeout: 4000 }).then(() => true, () => false)) await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
  await page.locator('.cv-status [data-shape-count]').waitFor({ timeout: 120000 });
  await page.waitForTimeout(3000);
  const stored = async () => (await call('get', `/api/projects/${pid}/canvas/annotations`)).shapes || [];
  const settle = async (want, what) => { const end = Date.now() + 60000; let n; while (Date.now() < end) { n = (await stored()).length; if (n === want) return; await page.waitForTimeout(500); } assert.fail(`${what}: the API holds ${n} shapes, expected ${want}${want === 0 ? ' (first: ' + (await stored()).slice(0, 3).map((x) => x.id) + ')' : ''}`); };
  const painted = () => page.evaluate(() => document.querySelectorAll("svg[style*='overflow: visible'] polygon, svg[style*='overflow: visible'] path, svg[style*='overflow: visible'] rect").length);
  const zoomIn = async (notches) => { for (let i = 0; i < notches; i++) { await page.mouse.move(640, 500); await page.keyboard.down('Control'); await page.mouse.wheel(0, -120); await page.keyboard.up('Control'); await page.waitForTimeout(350); } await page.waitForTimeout(1500); };
  // the stage transform and sheet size: screen point -> normalised sheet point
  const toNorm = async () => page.evaluate(() => {
    const stage = [...document.querySelectorAll('div')].find((d) => /scale\(/.test(d.style.transform) && d.querySelector("svg[style*='overflow: visible']"));
    const m = stage.style.transform.match(/translate\((-?[\d.]+)px, (-?[\d.]+)px\) scale\(([\d.]+)\)/);
    const svg = stage.querySelector("svg[style*='overflow: visible']"); const vb = svg.getAttribute('viewBox').split(' ').map(Number);
    const r = stage.parentElement.getBoundingClientRect();
    return { tx: +m[1], ty: +m[2], s: +m[3], w: vb[2], h: vb[3], left: r.left, top: r.top };
  });
  const norm = (t, sx, sy) => [((sx - t.left - t.tx) / t.s) / t.w, ((sy - t.top - t.ty) / t.s) / t.h];

  // (1) marquee: zoomed in, a box that takes most of the view; exactly the shapes it meets are deleted
  await zoomIn(3);
  if (!process.env.OTP_E2E_NO_CULL_CHECK) assert.ok(await painted() < N * 0.2, 'zoomed in, the overlay is culled');
  const t = await toNorm();
  // A marquee starts on empty sheet: a Shift-press ON a shape selects that shape instead (one deleted, not the box's).
  // Where a fixed (260, 200) falls depends on the layout around the canvas (integration 2026-11-20: with the merged
  // panels it landed inside a shape), so the start is the middle of the grid's gap nearest it, in screen pixels.
  const toScreen = (nx, ny) => [t.left + t.tx + nx * t.w * t.s, t.top + t.ty + ny * t.h * t.s];
  const [g0, h0] = norm(t, 260, 200);
  const col = Math.max(0, Math.floor((g0 - 0.02) / 0.0045)), row = Math.max(0, Math.floor((h0 - 0.02) / 0.0095));
  const [x0, y0] = toScreen(0.02 + col * 0.0045 + W + (0.0045 - W) / 2, 0.02 + row * 0.0095 + H + (0.0095 - H) / 2).map(Math.round);
  assert.ok(x0 > t.left + 20 && y0 > t.top + 20 && x0 < 700 && y0 < 500, `the marquee starts inside the view (${x0}, ${y0})`);
  const [x1, y1] = [1000, 800];
  const [n0, m0] = norm(t, x0, y0), [n1, m1] = norm(t, x1, y1);
  const meets = (i) => { const [x, y] = box(i); return x + W >= n0 && x <= n1 && y + H >= m0 && y <= m1; };
  const expected = Array.from({ length: N }, (_, i) => i).filter(meets).length;
  assert.ok(expected > 5 && expected < N / 2, `the marquee meets a sensible share (${expected})`);
  await page.keyboard.press('Escape');
  await page.keyboard.down('Shift'); await page.mouse.move(x0, y0); await page.mouse.down(); await page.mouse.move(x1, y1, { steps: 10 }); await page.mouse.up(); await page.keyboard.up('Shift');
  await page.waitForTimeout(800);
  await page.keyboard.press('Delete');
  await settle(N - expected, 'after the marquee delete');
  const left = new Set((await stored()).map((s) => s.id));
  const wrong = Array.from({ length: N }, (_, i) => i).filter((i) => meets(i) === left.has(`s${i}`));
  assert.equal(wrong.length, 0, `exactly the shapes inside the marquee are gone (wrong: ${wrong.slice(0, 5)})`);
  console.log(JSON.stringify({ marqueeDeleted: expected }));
  await page.keyboard.press('Control+z');
  await settle(N, 'after undoing the marquee delete');

  // (2) the whole sheet in one marquee: Delete removes all, one Ctrl+Z restores all
  await page.getByRole('button', { name: 'Fit sheet to view' }).click(); await page.waitForTimeout(1500);   // by name: the zoom stack moves with the panels around it
  assert.ok(await painted() >= N * 0.9, 'at Fit every shape is in view and painted');
  await page.keyboard.press('Escape');
  // corner to corner of the canvas viewport itself: fixed pixels landed on the sheet row once it was always shown (sweep-04)
  const vp = await page.evaluate(() => { const stage = [...document.querySelectorAll('div')].find((d) => /scale\(/.test(d.style.transform) && d.querySelector("svg[style*='overflow: visible']"));
    const r = stage.parentElement.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom }; });
  await page.keyboard.down('Shift'); await page.mouse.move(vp.l + 6, vp.t + 6); await page.mouse.down(); await page.mouse.move(vp.r - 6, vp.b - 6, { steps: 10 }); await page.mouse.up(); await page.keyboard.up('Shift');
  await page.waitForTimeout(2500);
  await page.keyboard.press('Delete');
  await settle(0, 'after a whole-sheet marquee + Delete');
  await page.keyboard.press('Control+z');
  await settle(N, 'after one Ctrl+Z');
  console.log(JSON.stringify({ wholeSheetMarqueeDelete: 0, undoRestored: N }));
  await zoomIn(3);

  // (2b) Ctrl+A zoomed in, where only the shapes near the view are painted: it selects every shape on the sheet, from the
  // data, not the painted few. Delete removes all 20,000 (counted by the API), one Ctrl+Z restores all 20,000.
  const paintedNow = await painted();
  if (!process.env.OTP_E2E_NO_CULL_CHECK) assert.ok(paintedNow < N * 0.2, `zoomed in, the overlay is culled (${paintedNow} painted)`);
  await page.keyboard.press('Escape');
  await page.mouse.move(1100, 150);
  await page.keyboard.press('Control+a');
  await page.waitForTimeout(1500);
  await page.keyboard.press('Delete');
  await settle(0, 'after Ctrl+A + Delete on the culled view');
  await page.keyboard.press('Control+z');
  await settle(N, 'after one Ctrl+Z of the Ctrl+A delete');
  console.log(JSON.stringify({ ctrlAPainted: paintedNow, ctrlADeleted: N, undoRestored: N }));

  // (3) a long pan, then hit-testing and snap
  await page.keyboard.press('Escape');
  for (let k = 0; k < 6; k++) { await page.keyboard.down('Space'); await page.mouse.move(900, 500); await page.mouse.down(); await page.mouse.move(k % 2 ? 1100 : 300, k % 3 ? 300 : 700, { steps: 8 }); await page.mouse.up(); await page.keyboard.up('Space'); await page.waitForTimeout(500); }
  await page.waitForTimeout(1200);
  const t2 = await toNorm();
  // a painted shape near the middle of the view
  const target = await page.evaluate(() => { const els = [...document.querySelectorAll("svg[style*='overflow: visible'] polygon")].map((e) => { const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; }).filter((p) => p.x > 450 && p.x < 900 && p.y > 300 && p.y < 700); return els[0]; });
  assert.ok(target, 'shapes are painted where the view landed after the pan');
  await page.mouse.move(target.x, target.y); await page.waitForTimeout(300);
  await page.mouse.click(target.x, target.y); await page.waitForTimeout(600);
  await page.keyboard.press('Delete');
  await settle(N - 1, 'a click on a painted shape after a long pan selects exactly that shape');
  await page.keyboard.press('Control+z'); await settle(N, 'undo of the single delete');
  // snap after the same long pan: a Rectangle corner clicked 3 px from a painted shape's corner lands where the snap puts it.
  // What it snaps to (this tool's snap sources) is not this test's subject; that it is the SAME place with and without
  // culling is: the printed gap is identical on a build with culling off (0.00013720659481085946 on this fixture).
  const corner = await page.evaluate(() => { const els = [...document.querySelectorAll("svg[style*='overflow: visible'] polygon")].map((e) => e.getBoundingClientRect()).filter((b) => b.left > 450 && b.left < 800 && b.top > 300 && b.top < 600 && b.width > 6); return els[0] ? { x: els[0].left, y: els[0].top } : null; });
  assert.ok(corner, 'a painted shape corner to snap to');
  const t3 = await toNorm();
  const [cx, cy] = norm(t3, corner.x, corner.y);
  const nearest = Array.from({ length: N }, (_, i) => i).map((i) => ({ i, d: Math.hypot(box(i)[0] - cx, box(i)[1] - cy) })).sort((a, b) => a.d - b.d)[0];
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'Rectangle', exact: true }).first().click();
  await page.mouse.move(corner.x + 3, corner.y + 3); await page.waitForTimeout(300);
  await page.mouse.click(corner.x + 3, corner.y + 3); await page.mouse.move(corner.x + 60, corner.y + 60, { steps: 4 }); await page.mouse.click(corner.x + 120, corner.y + 120);
  await settle(N + 1, 'the rectangle drawn after the pan is saved');
  const drawn = (await stored()).find((x) => !/^s\d+$/.test(x.id));
  const [sx, sy] = box(nearest.i);
  const gap = Math.hypot(drawn.verts_norm[0][0] - sx, drawn.verts_norm[0][1] - sy);
  assert.ok(gap < (12 / t3.s / t3.w), `the new corner is within the snap radius of shape s${nearest.i}'s corner (off by ${gap})`);
  console.log(JSON.stringify({ cornerNear: `s${nearest.i}`, gap }));
  assert.deepEqual(errors, [], 'no page errors');
  console.log(JSON.stringify({ afterPanClickSelected: 1 }));
} finally { await browser.close(); }
