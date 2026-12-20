// W1: an edit made just before a reload is still there after it (frontend lib/unloadFlush.js, TakeoffCanvas flushSaveRef).
// The canvas saves 700 ms after the last edit; a reload inside that wait lost a drawn shape, a count, a units change and a
// scale change. Each check edits, reloads within 150 ms and reads the saved document back. Two more: a reload while an
// older save is still in the air (the latest goes at once, after that save: backend main.py after_save), and a scale set
// while a send to the estimate waits on its capture enrichment (the send's older payload must not put the old scale back).
// The desktop shell's close is checked through its page hook (window.__otpFlushSaves), not the real window.
//
// Local-mode server with the local token (e2e/README.md "The local token"); the fake platform is optional:
//   python backend/tests/fake_ka_platform.py --port 8766 --user pat --scripted-tools &
//   KENTUCKY_AI_URL=http://127.0.0.1:8766 OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 SPLINE_WORKSPACE=$(mktemp -d) ... \
//     python backend/local_server.py --port 8765 &
//   python e2e/integration-plan.py /tmp/A101.pdf
//   NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf \
//     OTP_PLAYWRIGHT_MODULE=/opt/node22/lib/node_modules/playwright/index.mjs node e2e/reload-keeps-edits.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const out = process.env.OTP_E2E_EVIDENCE || '/tmp/reload-keeps-edits';
fs.mkdirSync(out, { recursive: true });
const RELOAD_WITHIN_MS = 150;
const QUARTER_INCH = "1/4\" = 1'-0\"";
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const errors = [];
const call = async (method, path, data) => { const r = await context.request[method](base + path, data ? { data } : {}); assert.ok(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`); return r.json(); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function project(name, { count = false } = {}) {
  const created = await call('post', '/api/projects', { name });
  const pid = created.id, wp = created.active_work_package_id || 'general';
  const up = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  const area = { id: 'c1', work_package_id: wp, finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88' };
  const fixture = { id: 'c2', work_package_id: wp, finish_tag: 'FX-1', measure_kind: 'count', color: '#cc5500' };
  // the first condition is the one in hand when the canvas opens
  await call('put', `/api/projects/${pid}/canvas/annotations`, { conditions: count ? [fixture, area] : [area], shapes: [],
    sheets: [{ sheet_id: 'A101.pdf', units_per_px: 1 }], sheet_tabs: ['A101.pdf'], units: 'imperial', base_rev: 0 });
  return pid;
}
const doc = (pid) => call('get', `/api/projects/${pid}/canvas/annotations`);
async function settled(page) {
  await page.locator('.cv-status').waitFor({ timeout: 30000 });
  await page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor({ timeout: 30000 });
}
async function open(pid, before) {
  const page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  if (before) await before(page);
  await page.goto(`${base}/projects/${pid}/canvas`);
  const firstRun = page.getByTestId('first-run');   // the free app asks once about a Kentucky AI account
  if (await firstRun.waitFor({ timeout: 4000 }).then(() => true, () => false)) {
    await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
    await firstRun.waitFor({ state: 'detached' });
  }
  await settled(page);
  return page;
}
const rail = (page, name) => page.locator('[data-tool-rail]').getByRole('button', { name, exact: true });
async function drawRect(page) {
  await rail(page, 'Rect').click();
  await page.mouse.click(420, 330); await page.mouse.move(520, 420, { steps: 6 }); await page.mouse.click(600, 540);
}
async function scaleMenu(page) {
  await page.keyboard.press('Escape');
  await page.locator('[data-tour="canvas-scale"]').getByRole('button').first().click();
}
async function reloadSoon(page) {
  await page.waitForTimeout(RELOAD_WITHIN_MS);
  await page.reload();
  await settled(page);
}
const upp = (d) => d.sheets.find((s) => s.sheet_id === 'A101.pdf')?.units_per_px;

try {
  {
    const pid = await project('Reload Rect');
    const page = await open(pid);
    await drawRect(page);
    await reloadSoon(page);
    assert.equal((await doc(pid)).shapes.length, 1, 'the rectangle drawn just before the reload is saved');
    await page.locator('.cv-status [data-shape-count="1"]').waitFor({ timeout: 10000 }).catch(() => {});
    await page.screenshot({ path: `${out}/rect.png` });
    await page.close();
    console.log('ok  a rectangle drawn 150 ms before a reload is kept');
  }
  {
    const pid = await project('Reload Count', { count: true });
    const page = await open(pid);
    await rail(page, 'Count').click();
    await page.mouse.click(500, 400);
    await reloadSoon(page);
    const d = await doc(pid);
    assert.equal(d.shapes.length, 1, 'the count placed just before the reload is saved');
    assert.equal(d.shapes[0].condition_id, 'c2');
    await page.close();
    console.log('ok  a count placed 150 ms before a reload is kept');
  }
  {
    const pid = await project('Reload Units');
    const page = await open(pid);
    await scaleMenu(page);
    await page.getByRole('button', { name: 'm · m²' }).first().click();
    await reloadSoon(page);
    assert.equal((await doc(pid)).units, 'metric', 'the units switched just before the reload are saved');
    await page.close();
    console.log('ok  a units change 150 ms before a reload is kept');
  }
  {
    const pid = await project('Reload Scale');
    const page = await open(pid);
    await scaleMenu(page);
    await page.getByLabel('Standard scale').selectOption({ label: QUARTER_INCH });
    await page.keyboard.press('Escape');
    await reloadSoon(page);
    assert.ok(Math.abs(upp(await doc(pid)) - 1 / 36) < 1e-9, 'the scale set just before the reload is saved');
    await page.close();
    console.log('ok  a scale change 150 ms before a reload is kept');
  }
  {
    // the desktop shell's close (desktop/src-tauri/src/close.rs) runs window.__otpFlushSaves and closes the window when it
    // resolves: by then the edit is on the server
    const pid = await project('Desktop Close');
    const page = await open(pid);
    await drawRect(page);
    await page.evaluate(() => window.__otpFlushSaves());
    assert.equal((await doc(pid)).shapes.length, 1, 'the flush resolved before the rectangle was saved');
    await page.close();
    console.log('ok  the desktop close\'s flush resolves once the edit made just before it is saved');
  }
  {
    // the rectangle's save reaches the server, but its answer is held 1.5 s: the page still has it in the air when the
    // units change and the page reloads, so the units' save goes at once, naming it (after_save)
    const pid = await project('Reload In Flight');
    let hold = false;
    const page = await open(pid, (p) => p.route(`**/api/projects/${pid}/canvas/annotations`, async (route) => {
      if (route.request().method() !== 'PUT' || !hold) return route.continue().catch(() => {});
      hold = false;
      const answer = await route.fetch();
      await sleep(1500);
      await route.fulfill({ response: answer }).catch(() => {});
    }));
    const jumps = [];
    page.on('request', (r) => { if (r.method() === 'PUT' && r.url().endsWith('/canvas/annotations') && (r.postData() || '').includes('"after_save"')) jumps.push(r); });
    hold = true;
    await drawRect(page);
    await page.waitForTimeout(900);   // the rectangle's save has left and is held
    await scaleMenu(page);
    await page.getByRole('button', { name: 'm · m²' }).first().click();
    await reloadSoon(page);
    let d = await doc(pid);
    for (let i = 0; i < 20 && (d.units !== 'metric' || d.shapes.length !== 1); i++) { await sleep(250); d = await doc(pid); }
    assert.equal(d.shapes.length, 1, 'the rectangle in the air is saved');
    assert.equal(d.units, 'metric', 'the units changed behind it are saved too');
    assert.ok(jumps.length >= 1, 'the latest save went at once, naming the save in the air');
    await page.close();
    console.log('ok  a reload while an older save is in the air keeps both edits');
  }
  {
    // a send to the estimate (8 s after the last edit) waits on the sheet's words; the scale is set meanwhile
    const pid = await project('Send Over Scale');
    const page = await open(pid, (p) => p.route('**/canvas/sheet-words**', async (route) => { await sleep(16000); await route.continue().catch(() => {}); }));
    await drawRect(page);
    await page.keyboard.press('Escape');
    await page.waitForRequest((r) => r.url().includes('/canvas/sheet-words'), { timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(9500);   // past the auto-send's settle: the send is waiting on the words
    await scaleMenu(page);
    await page.getByLabel('Standard scale').selectOption({ label: QUARTER_INCH });
    await page.keyboard.press('Escape');
    const seen = [];
    const end = Date.now() + 10000;
    while (Date.now() < end) { const d = await doc(pid); seen.push([d.rev, upp(d)]); await sleep(100); }
    const landed = seen.findIndex(([, u]) => Math.abs(u - 1 / 36) < 1e-9);
    assert.ok(landed >= 0, 'the scale was saved');
    const reverted = seen.slice(landed).find(([, u]) => Math.abs(u - 1 / 36) >= 1e-9);
    assert.equal(reverted, undefined, `a later save put the old scale back: ${JSON.stringify(seen.filter((x, i) => i === 0 || x[0] !== seen[i - 1][0]))}`);
    await page.close();
    console.log('ok  a send that waited on its enrichment does not put the old scale back');
  }
  assert.deepEqual(errors, []);
  console.log('Reload keeps edits: all checks passed');
} finally {
  await browser.close();
}
