// Seat matrix for the live canvas, against a disposable local tenant (see README.md).
// Opening a canvas must never write, whatever the seat; every seat that can read receives pushed
// edits without a reload; the seats that cannot edit are refused by /ops; strangers see nothing.
import assert from 'node:assert/strict';
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const by = (name) => seats.find((s) => s.email.startsWith(name + '@'));
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
// OTP_E2E_CPU_THROTTLE=6 slows every page 6x (CDP), the stress setting that reproduces slow-runner races locally.
const throttle = Number(process.env.OTP_E2E_CPU_THROTTLE || 1);
async function newPage(context) {
  const page = await context.newPage();
  if (throttle > 1) await (await context.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: throttle });
  return page;
}
async function until(fn, what, timeout = 30000) {
  const end = Date.now() + timeout;
  for (;;) {
    if (await fn()) return;
    if (Date.now() > end) throw new Error(`timed out waiting for ${what}`);
    await new Promise((r) => setTimeout(r, 250));
  }
}
const names = ['dana', 'robin', 'vic', 'olive', 'eve'];
const ctx = {}, errors = [], writes = {};
let pid;
async function call(name, method, path, data, want = 200) {
  const r = await ctx[name].request[method](base + path, data ? { data } : {});
  assert.equal(r.status(), want, `${name} ${method} ${path}: ${r.status()} ${await r.text()}`);
  return r.headers()['content-type']?.includes('json') ? r.json() : null;
}
try {
  for (const n of names) {
    ctx[n] = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await call(n, 'post', '/api/login', { name: by(n).email, password: by(n).password, accept_terms: true });
  }
  const created = await call('dana', 'post', '/api/projects', { name: 'Maple Clinic' }); pid = created.id;
  const workPackage = created.active_work_package_id || 'general';
  const root = `/api/projects/${pid}`;
  for (const [n, role] of [['robin', 'estimator'], ['vic', 'viewer']]) {
    await call('dana', 'post', root + '/members', { user_id: (await call(n, 'get', '/api/me')).user_id, role });
  }
  const up = await ctx.dana.request.post(base + root + '/upload', { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(up.status(), 200);
  // seeded in the project's active work package, as the canvas files a condition: a bare one gets filed under it on
  // open, which is a write the reopen checks would (rightly) count
  const condition = { id: 'c1', work_package_id: workPackage, finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88', buildup: [{ key: 'b1', role: 'finish', item: 'Synthetic finish', unit: 'sf', waste_pct: 0.1 }] };
  const shape = { id: 's1', sheet_id: 'A101.pdf', condition_id: 'c1', kind: 'area', verts_norm: [[0.2, 0.2], [0.5, 0.2], [0.5, 0.5], [0.2, 0.5]], origin: { reviewed: true } };
  await call('dana', 'put', root + '/canvas/annotations', { conditions: [condition], shapes: [shape], sheets: [{ sheet_id: 'A101.pdf', units_per_px: 1 }], sheet_tabs: ['A101.pdf'], units: 'imperial' });
  // A hand-seeded condition is not this canvas's own work, so opening the canvas never sends it (FINAL2: a canvas
  // auto-sends only the conditions its own person changed; a teammate's unsent work reads as a calm note with a Send).
  // So a first open is a read like any other: the seeded shape shows, the canvas rests, nothing is committed.
  {
    const warm = await newPage(ctx.dana);
    await warm.goto(`${base}/projects/${pid}/canvas`);
    await warm.locator('.cv-status [data-shape-count="1"]').waitFor({ timeout: 20000 });
    await warm.getByText(/teammate edit unsent/).first().waitFor({ timeout: 20000 });
    await warm.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor({ timeout: 20000 });
    await warm.close();
    assert(!(await call('dana', 'get', root + '/state')).annotations.conditions?.[0]?.committed_fp, 'opening must not send a teammate\'s condition');
  }
  const seq0 = (await call('dana', 'get', root + '/state')).seq;

  // 1. Every seat that can read opens the canvas; nothing is written.
  const pages = {};
  for (const n of ['dana', 'robin', 'vic', 'olive']) {
    writes[n] = [];
    pages[n] = await newPage(ctx[n]);
    pages[n].on('pageerror', (e) => errors.push(`${n}: ${e.message}`));
    pages[n].on('request', (r) => { if (r.url().startsWith(base + '/api/') && !['GET', 'HEAD'].includes(r.method())) writes[n].push(`${r.method()} ${new URL(r.url()).pathname}` + (process.env.OTP_E2E_VERBOSE ? ' ' + (r.postData() || '').slice(0, 2500) : '')); });
    await pages[n].goto(`${base}/projects/${pid}/canvas`);
    await pages[n].locator('.cv-status [data-shape-count="1"]').waitFor({ timeout: 20000 });
  }
  // An ABSENCE cannot be waited for on a condition. The only timer that could produce a write after hydration is
  // the autosave debounce (700 ms) and its first run is already behind us once every page shows its shapes, so two
  // debounce periods bound it (the 8 s auto-send has nothing of this person's to send).
  await new Promise((r) => setTimeout(r, 1500 * throttle));
  // The one project-independent write a canvas may make on its own is the analytics/capture event stream
  // (POST /projects/<id>/events: tool and condition selection episodes); it carries no project data.
  // "Since you left" bookkeeping (collab/team/catchup_api.py: /visit, /sheets-seen) records where a reader has been, never
  // project data, so every seat, read-only included, keeps it (backend main.py `awareness`); the sequence check below
  // still proves no project data moved.
  const AWARENESS = [/^POST \/api\/projects\/[^/]+\/(visit|sheets-seen)$/];
  const ALLOWED_AUTO_WRITES = [/^POST \/api\/projects\/[^/]+\/events\b/, ...AWARENESS];
  const noise = (n) => writes[n].filter((w) => !ALLOWED_AUTO_WRITES.some((re) => re.test(w)));
  console.log('writes on open:', JSON.stringify(Object.fromEntries(names.slice(0, 4).map((n) => [n, noise(n)]))));
  for (const n of ['dana', 'robin', 'vic', 'olive']) assert.deepEqual(noise(n), [], `${n}: opening the canvas wrote`);
  for (const n of ['vic', 'olive']) assert.deepEqual(writes[n].filter((w) => !AWARENESS.some((re) => re.test(w))), [], `${n}: a read-only seat must not write anything but its own awareness, not even the event stream`);
  assert.equal((await call('dana', 'get', root + '/state')).seq, seq0, 'opening moved the project sequence');

  // 2. An edit by an editor reaches every reader without a reload.
  await call('robin', 'post', root + '/ops', { base_seq: seq0, ops: [{ kind: 'shape', id: 's2', op: 'create', client_op_id: 'seats-s2', fields: { ...shape, id: 's2', verts_norm: [[0.6, 0.6], [0.8, 0.6], [0.8, 0.8], [0.6, 0.8]] } }] });
  for (const n of ['dana', 'vic', 'olive']) await pages[n].locator('.cv-status [data-shape-count="2"]').waitFor({ timeout: 20000 });
  for (const n of ['vic', 'olive']) assert.deepEqual(noise(n).filter((w) => /canvas\/annotations|\/ops/.test(w)), [], `${n}: a read seat echoed a write`);
  assert.deepEqual(noise('dana').filter((w) => /\/ops|canvas\/annotations/.test(w)), [], 'receiving a push must not echo a write');

  // 3. Guarded ops: viewer, owner seat and stranger are refused; a stale field edit is a 409; an editor with a stale base on a different field merges.
  const seq1 = (await call('dana', 'get', root + '/state')).seq;
  const probe = (id) => ({ base_seq: seq1, ops: [{ kind: 'shape', id, op: 'create', client_op_id: 'seats-' + id, fields: { ...shape, id } }] });
  await call('vic', 'post', root + '/ops', probe('x1'), 403);
  await call('olive', 'post', root + '/ops', probe('x2'), 403);
  await call('eve', 'post', root + '/ops', probe('x3'), 403);
  await call('eve', 'get', root + '/state', null, 403);
  await call('olive', 'get', root + '/state');
  const rows = (pct) => (await_cur.buildup || []).map((row) => ({ ...row, waste_pct: pct }));
  let await_cur = (await call('dana', 'get', root + '/state')).annotations.conditions[0];
  await call('dana', 'post', root + '/ops', { base_seq: seq1, ops: [{ kind: 'condition', id: 'c1', op: 'update', client_op_id: 'seats-c1a', fields: { buildup: rows(0.2) } }] });
  // Robin still holds seq1: a different financial value on the same field must be refused, not overwritten.
  const stale = await ctx.robin.request.post(base + root + '/ops', { data: { base_seq: seq1, ops: [{ kind: 'condition', id: 'c1', op: 'update', client_op_id: 'seats-c1b', fields: { buildup: rows(0.3) } }] } });
  assert.equal(stale.status(), 409, 'a stale write to a financial field must be refused');
  const merge = await ctx.robin.request.post(base + root + '/ops', { data: { base_seq: seq1, ops: [{ kind: 'condition', id: 'c1', op: 'update', client_op_id: 'seats-c1c', fields: { finish_tag: 'LVT-2' } }] } });
  assert.equal(merge.status(), 200, 'a stale write to an unrelated field merges');
  const doc = (await call('dana', 'get', root + '/state')).annotations;
  assert.equal(doc.shapes.length, 2, 'refused ops created nothing');
  assert.equal(doc.conditions[0].buildup[0].waste_pct, 0.2); assert.equal(doc.conditions[0].finish_tag, 'LVT-2');

  // A seat that cannot save must never sit in "Saving…" after a push.
  for (const n of ['vic', 'olive']) {
    await pages[n].getByText(/^Saving/).first().waitFor({ state: 'hidden', timeout: 10000 }).catch(async (e) => { console.log(n, 'stuck Saving; writes:', JSON.stringify(writes[n]).slice(0, 3000), (await pages[n].locator('body').innerText()).replace(/\s+/g, ' ').slice(0, 1500)); throw e; });
  }
  // 4. The owner seat's canvas stays view-only after a push.
  assert.equal(await pages.olive.locator('[data-read-only-seat]').count() > 0 || /view-only|read-only/i.test(await pages.olive.locator('body').innerText()), true, 'owner canvas should say view-only');
  if (process.env.OTP_E2E_SCREENSHOTS) await pages.vic.screenshot({ path: process.env.OTP_E2E_SCREENSHOTS + '/viewer-seat-live.png' });
  assert.deepEqual(errors, []);
  console.log('Seat matrix: no write on open for any seat; pushes reach editor, viewer and owner canvases without reload or echo; viewer/owner/stranger refused by /ops; a stale financial write 409, an unrelated stale field merges passed');
} finally {
  if (pid) await ctx.dana.request.delete(base + `/api/projects/${pid}`).catch(() => {});
  await browser.close();
}
