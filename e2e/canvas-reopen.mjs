// Opening a canvas must not write, in files mode and in live (Postgres) mode alike (see README.md).
// One editor seat opens a hand-seeded project twice (the first open may legitimately repair a seeded
// document), then reopens it: no non-GET request to the project API other than session capture, and neither
// the annotations rev nor the live sequence moves. A read request that moves nothing is the only traffic allowed.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const errors = [];
let pid;
async function call(method, path, data, want = 200) {
  const r = await context.request[method](base + path, data ? { data } : {});
  assert.equal(r.status(), want, `${method} ${path}: ${r.status()} ${await r.text()}`);
  return r.headers()['content-type']?.includes('json') ? r.json() : null;
}
async function open() {
  const writes = [], page = await context.newPage();
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('request', (r) => { if (r.url().startsWith(base + '/api/') && !['GET', 'HEAD'].includes(r.method())) writes.push(`${r.method()} ${new URL(r.url()).pathname}`); });
  await page.goto(`${base}/projects/${pid}/canvas`);
  const status = page.locator('.cv-status');
  await status.locator('[data-shape-count="1"]').waitFor({ timeout: 20000 });
  // The debounced autosave fires 700 ms after hydration: wait for the canvas to settle on a resting status, then
  // for one full debounce window by round-tripping a no-op read in the page (a condition, not a sleep).
  await page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor({ timeout: 20000 });
  await page.waitForFunction(() => new Promise((resolve) => { const t0 = performance.now(); const tick = () => performance.now() - t0 > 2500 ? resolve(true) : requestAnimationFrame(tick); tick(); }));
  return { page, writes };
}
const watch = async () => {
  const ann = await call('get', `/api/projects/${pid}/canvas/annotations`);
  const state = await context.request.get(`${base}/api/projects/${pid}/state`);
  return { rev: ann.rev, seq: state.ok() ? (await state.json()).seq : null };
};
try {
  await call('post', '/api/login', { name: seats[0].email, password: seats[0].password, accept_terms: true });
  const created = await call('post', '/api/projects', { name: 'Maple Clinic' }); pid = created.id;
  const workPackage = created.active_work_package_id || 'general';
  const up = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  // seeded in the project's active work package, as the canvas files a condition: a bare one gets filed under it on
  // open, which is a write the reopen checks would (rightly) count
  const condition = { id: 'c1', work_package_id: workPackage, finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88', buildup: [{ key: 'b1', role: 'finish', item: 'Synthetic finish', unit: 'sf', waste_pct: 0.1 }] };
  const shape = { id: 's1', sheet_id: 'A101.pdf', condition_id: 'c1', kind: 'area', verts_norm: [[0.2, 0.2], [0.5, 0.2], [0.5, 0.5], [0.2, 0.5]], origin: { reviewed: true } };
  await call('put', `/api/projects/${pid}/canvas/annotations`, { conditions: [condition], shapes: [shape], sheets: [{ sheet_id: 'A101.pdf', units_per_px: 1 }], sheet_tabs: ['A101.pdf'], units: 'imperial' });
  // The first open of a hand-seeded project initializes it (shape ids, default settings, and the auto-send commits the
  // unsent condition to the estimate after its 8 s settle and stamps it). That one-time write is not what is
  // measured: wait on the concrete end state, read back from the server, before closing the first page.
  {
    const first = await open();
    const end = Date.now() + 90000;
    for (;;) {
      const a = await call('get', `/api/projects/${pid}/canvas/annotations`);
      if (a.shapes?.[0]?.gid && a.conditions?.[0]?.committed_fp) {
        // Wait for the client's post-commit stamp autosave (700ms debounce) to finish before closing,
        // so unloadFlush (keepalive PUT on pagehide) cannot land after `before = await watch()`.
        await first.page.waitForFunction(() => new Promise((resolve) => { const t0 = performance.now(); const tick = () => performance.now() - t0 > 1200 ? resolve(true) : requestAnimationFrame(tick); tick(); }));
        await first.page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor({ timeout: 20000 });
        break;
      }
      // collaboration mode: a hand-seeded condition is a teammate's, never auto-sent by this canvas (FINAL2), so the
      // first open rests on the "teammate edit unsent" note instead of committing
      if (await first.page.getByText(/teammate edits? unsent/).count() && await first.page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').count()) break;
      if (Date.now() > end) throw new Error('timed out waiting for first-open initialization');
      await new Promise((r) => setTimeout(r, 250));
    }
    await first.page.close();
  }
  const before = await watch();
  for (const attempt of [1, 2]) {
    const { page, writes } = await open();
    // the capture/analytics event stream (and the usage relay, /api/app/activity) carries no project data; with awareness, the only automatic writes allowed
    // "Since you left" awareness (/visit, /sheets-seen) records where the reader has been, never project data
    const writesNow = writes.filter((w) => !/^POST \/api\/projects\/[^/]+\/(events|visit|sheets-seen)$/.test(w) && w !== 'POST /api/app/activity');
    console.log(`reopen ${attempt}: writes ${JSON.stringify(writesNow)}`);
    assert.deepEqual(writesNow, [], `reopen ${attempt} wrote`);
    await page.close();
    assert.deepEqual(await watch(), before, `reopen ${attempt} moved the rev or sequence`);
  }
  assert.deepEqual(errors, []);
  console.log(`Reopen: two reopens of an unedited canvas wrote nothing and left rev ${before.rev}${before.seq == null ? '' : ` / seq ${before.seq}`} unchanged`);
} finally {
  if (pid) await context.request.delete(base + `/api/projects/${pid}`).catch(() => {});
  await browser.close();
}
