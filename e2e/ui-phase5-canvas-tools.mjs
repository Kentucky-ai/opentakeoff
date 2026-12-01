// Phase 5 canvas tools in a real browser, on fictional fixtures (e2e/phase5-fixtures.py): the door model inside the
// normal doors takeoff (the Assistant's doors_windows_takeoff route; doors only the model found come in as pencil
// "check" suggestions), the Layers panel, the split-screen reference pane, the PDF page tools in the gallery (rotate,
// reorder, merge — takeoff moves with its pages) and stitch_sheets. Screenshots (2x) and a coverage file land in
// OTP_UI_ROOT. Local servers only.
//
//   python e2e/bootstrap.py <dir> && python e2e/phase5-fixtures.py <dir>
//   The door model needs the Kentucky AI platform client (backend/kentucky_ai.py) signed in with the door detector in
//   My models. Locally, run scripts/door_detect_local.py and put a stand-in kentucky_ai module whose predict forwards to
//   it on PYTHONPATH, with OTP_RECORD_DOORS=on so the Plan Indexer reads the doors the model's finds merge with, and
//   SPLINE_AGENT_TOKEN=<token> (the same value in OTP_E2E_AGENT_TOKEN) for the Assistant's route.
//   OTP_UI_ROOT=<dir> OTP_E2E_URL=http://127.0.0.1:8017 node e2e/ui-setup.mjs && node e2e/ui-phase5-canvas-tools.mjs
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium, request as requests } from 'playwright';

const root = process.env.OTP_UI_ROOT; assert(root, 'Set OTP_UI_ROOT');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8017';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const shots = process.env.OTP_UI_SHOTS || root;
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/opt/pw-browsers/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await context.newPage(); page.setDefaultTimeout(20000);
const coverage = [], errors = [];
page.on('pageerror', (e) => errors.push(e.message));
const api = async (method, url, data) => { const r = await context.request[method](base + '/api' + url, data === undefined ? undefined : { data }); assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`); return r.json(); };
const shot = async (name) => { const p = path.join(shots, `phase5-${name}.png`); await page.screenshot({ path: p }); coverage.push({ screenshot: p }); };
async function run(name, fn) {
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(shots, `phase5-failure-${name.replace(/\W+/g, '-')}.png`) }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'phase5-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
const close = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;

try {
  const { id: pid } = await api('post', '/projects', { name: 'Fictional phase 5 canvas tools' });
  for (const name of ['phase5-plan.pdf', 'phase5-elec.pdf']) {
    const r = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name, mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, name)) } } });
    assert(r.ok(), await r.text());
  }
  const endpoint = `/projects/${pid}/canvas/annotations`, read = () => api('get', endpoint);
  async function wait(check, what) { for (let i = 0; i < 300; i++) { const a = await read(); if (check(a)) return a; await page.waitForTimeout(200); } assert.fail(`timed out: ${what}`); }
  const RECT = [[0.2, 0.3], [0.4, 0.3], [0.4, 0.5], [0.2, 0.5]];
  await api('put', endpoint, {
    base_rev: 0, units: 'imperial',
    conditions: [{ id: 'dr1', finish_tag: 'DR-1', trade: 'doors', measure_kind: 'count', color: '#cc5500' },
                 { id: 'fl1', finish_tag: 'CPT-1', trade: 'flooring', measure_kind: 'area', color: '#336699' }],
    shapes: [{ id: 'room-a', sheet_id: 'phase5-plan.pdf#2', condition_id: 'fl1', measure_role: 'floor_area', verts_norm: RECT, computed: { area_sf: 0 } }],
    sheets: [{ sheet_id: 'phase5-plan.pdf', units_per_px: 1 / 18 }, { sheet_id: 'phase5-plan.pdf#2', units_per_px: 1 / 18 }],
    sheet_tabs: ['phase5-plan.pdf'],
  });
  const gallery = async () => { if (!(await page.getByLabel('Find a sheet', { exact: true }).isVisible())) await page.getByTitle(/^Plan set/).first().click(); await page.getByLabel('Find a sheet', { exact: true }).waitFor(); };
  const card = (k) => page.locator(`[data-sheetkey="${k}"]`);
  const pick = async (...keys) => { await gallery(); if (await page.getByRole('button', { name: 'Clear', exact: true }).isVisible()) await page.getByRole('button', { name: 'Clear', exact: true }).click(); for (const k of keys) { await card(k).waitFor(); await card(k).locator('.sg-check').click(); } };
  const settled = async () => { await page.getByText(/^(Loading sheets…|Rendering sheet…)$/).waitFor({ state: 'hidden' }).catch(() => {}); await page.waitForTimeout(800); };

  await page.goto(base + `/projects/${pid}/canvas`);
  await page.locator('[data-tool-rail]').waitFor(); await settled();

  await run('the doors takeoff runs the door model and adds only the doors the plan read missed, as check suggestions', async () => {
    const token = process.env.OTP_E2E_AGENT_TOKEN; assert(token, 'Set OTP_E2E_AGENT_TOKEN (the server\'s SPLINE_AGENT_TOKEN)');
    // the Assistant's own client: no browser session, only its token
    const agent = await requests.newContext({ extraHTTPHeaders: { 'X-Spline-Agent-Token': token } });
    let out;
    // the Plan Indexer reads the doors after the upload; the model's finds merge with that read
    for (let i = 0; i < 120; i++) {
      const r = await agent.post(base + `/api/projects/${pid}/canvas/doors-windows-takeoff`, { data: { sheet_id: 'phase5-plan.pdf' }, timeout: 300000 });
      assert(r.ok(), await r.text()); out = await r.json();
      const st = out.door_model?.sheets?.[0]?.status;
      if (out.status !== 'running' && st !== 'not_indexed') break;
      await page.waitForTimeout(1000);
    }
    await agent.dispose();
    assert(out.door_model?.ran, JSON.stringify(out.door_model)); assert.equal(out.door_model.placed, 3, JSON.stringify(out.door_model));
    assert(out.conditions['DR-CHECK'] && /labelled 'check'/.test(out.next));
    const cid = out.conditions['DR-CHECK'];
    const a = await wait((x) => x.shapes.filter((s) => s.condition_id === cid).length === 3, 'three check suggestions saved');
    const checks = a.shapes.filter((s) => s.condition_id === cid);
    const xs = checks.map((s) => Math.round(s.verts_norm[0][0] * 1224)).sort((p, q) => p - q);
    // each at its scanned door (the patch spans x = door - 12 .. door + 42 pt on the 1224 pt sheet)
    [350, 750, 1040].forEach((door, i) => assert(xs[i] >= door - 12 && xs[i] <= door + 42, `door ${i}: ${xs}`));
    assert(checks.every((s) => s.label === 'check' && s.origin?.reviewed === false && s.sheet_id === 'phase5-plan.pdf'));
    // no special door UI: the suggestions are ordinary pencil counts on the canvas
    assert.equal(await page.locator('[data-find-more-doors], [data-found-doors]').count(), 0);
    // the Assistant's reply names the trade the work went to
    assert.deepEqual(out.booked_to, ['Doors & windows']); assert(/Booked to the Doors & windows trade/.test(out.next), out.next);
    // the Conditions panel opens on All, and what the Assistant just filled is listed and selected (under General it was
    // hidden: the doors conditions are booked to the Doors & windows package)
    const scope = page.locator('[data-cond-scope]'); await scope.waitFor();
    assert.equal(await scope.getByRole('button', { name: 'All', exact: true }).getAttribute('aria-pressed'), 'true');
    const checkRow = page.locator('.cv-cond-row').filter({ hasText: 'DR-CHECK' });
    await checkRow.waitFor({ timeout: 30000 });
    await page.locator('.cv-cond-row[data-active]').filter({ hasText: /DR-CHECK|DR 3-0/ }).first().waitFor({ timeout: 30000 });
    // a picked trade is strict (owner 2026-10-31) — but says what it hides: "6 new in Doors & windows" (3 + 3 suggestions)
    await scope.getByRole('button', { name: 'General', exact: true }).click();
    await page.locator('.cv-cond-row').filter({ hasText: 'CPT-1' }).waitFor();
    await checkRow.waitFor({ state: 'detached' });
    assert.equal(await page.locator('.cv-cond-row').filter({ hasText: 'DR 3-0' }).count(), 0);
    const tip = page.locator('[data-lens-hidden-trade="doors-windows"]');
    await tip.getByText('6 new in Doors & windows', { exact: true }).waitFor();
    await shot('conditions-general-says-what-it-hides');
    // clicking it switches to that trade, where the suggestions are listed
    await tip.click();
    await scope.getByRole('button', { name: 'Doors & windows', exact: true }).waitFor();
    await checkRow.waitFor(); await page.locator('.cv-cond-row').filter({ hasText: 'DR 3-0' }).waitFor();
    assert.equal(await page.locator('[data-lens-hidden]').count(), 0);
    await shot('conditions-switched-to-doors');
    await page.getByLabel('Active work package').selectOption('general');
    await scope.getByRole('button', { name: 'All', exact: true }).click();
    const caps = await api('get', `/projects/${pid}/capabilities`).catch(() => null);
    if (caps?.work_packages) assert(caps.work_packages.some((p) => p.trade === 'doors_windows' && p.label === 'Doors & windows'), JSON.stringify(caps.work_packages));
    await page.reload(); await page.locator('[data-tool-rail]').waitFor(); await settled();
    await page.getByText('FIRST FLOOR PLAN', { exact: true }).first().click(); await settled();
    await page.locator('.cv-status, body').getByText(/6 shapes on this sheet/).first().waitFor();
    await shot('doors-takeoff-check-suggestions');
  });

  await run('layers panel lists the stated layers and an Off override persists', async () => {
    await pick('phase5-plan.pdf#2'); await page.getByRole('button', { name: /^Open all selected/ }).click();
    await page.locator('[data-tool-rail]').waitFor(); await settled();
    await page.locator('[data-layers-toggle]').click();
    const panel = page.locator('[data-layer-panel]'); await panel.waitFor();
    assert.equal(await panel.locator('[data-layer-row]').count(), 3);
    const demo = panel.locator('[data-layer-row]').filter({ hasText: 'A-DEMO' });
    await demo.getByText('demolition').waitFor();
    await panel.locator('[data-layer-row]').filter({ hasText: 'A-FURN' }).getByText('hidden', { exact: false }).waitFor();
    await demo.getByRole('button', { name: 'wall', exact: true }).click();
    const a = await wait((x) => Object.values(x.layer_overrides?.['phase5-plan.pdf#2'] || {}).includes('include'), 'layer override saved');
    assert.equal(Object.keys(a.layer_overrides['phase5-plan.pdf#2']).length, 1);
    await shot('layers-panel');
    await page.locator('[data-layers-toggle]').click();
  });

  await run('reference pane: a second read-only sheet at its own zoom, persisted per person', async () => {
    await page.locator('[data-split-toggle]').click();
    const pane = page.locator('[data-reference-pane]'); await pane.waitFor();
    // the pane opens on the other open sheet (phase5-plan.pdf); pick it from the strip when it is not already framed
    if (!(await page.locator('[data-reference-pane="phase5-plan.pdf"]').count())) await pane.getByLabel('Show another sheet in the reference pane').selectOption('phase5-plan.pdf');
    await page.locator('[data-reference-pane="phase5-plan.pdf"] [data-reference-overlay]').waitFor();
    const stage = page.locator('[data-presence-stage]');
    const before = await stage.evaluate((el) => el.style.transform || getComputedStyle(el).transform).catch(() => '');
    const vp = await page.locator('[data-reference-viewport]').boundingBox();
    await page.mouse.move(vp.x + vp.width / 2, vp.y + vp.height / 2);
    for (let i = 0; i < 5; i++) await page.mouse.wheel(0, -240);
    await page.waitForTimeout(600);
    const after = await stage.evaluate((el) => el.style.transform || getComputedStyle(el).transform).catch(() => '');
    assert.equal(after, before, 'zooming the reference pane moved the primary canvas');
    // the shapes on the reference sheet mirror read-only: the doors takeoff's counts (3 plan-read + 3 check)
    assert.equal(await page.locator('[data-reference-overlay] circle').count(), 6);
    const a = await wait((x) => x.split_view?.refKey === 'phase5-plan.pdf', 'split view saved');
    assert.deepEqual(a.split_view.refSet.includes('phase5-plan.pdf'), true);
    await shot('reference-pane');
    await page.locator('[data-split-toggle]').click();
    await wait((x) => !x.split_view, 'split view closed');
  });

  await run('rotate a page: a new revision, the original kept, shapes turned with the page', async () => {
    await pick('phase5-plan.pdf#2');
    await page.getByRole('button', { name: 'Pages…', exact: true }).click();
    await page.locator('[data-page-tool="Rotate right"]').click();
    await page.locator('[data-page-tools] [role="status"]').filter({ hasText: /Saved as phase5-plan-2\.pdf/ }).waitFor({ timeout: 60000 });
    const a = await wait((x) => x.shapes.some((s) => s.id === 'room-a' && s.sheet_id === 'phase5-plan-2.pdf#2'), 'room moved to the revision');
    const room = a.shapes.find((s) => s.id === 'room-a');
    RECT.forEach(([u, v], i) => { assert(close(room.verts_norm[i][0], 1 - v) && close(room.verts_norm[i][1], u), JSON.stringify(room.verts_norm)); });
    assert(a.shapes.filter((s) => s.label === 'check').every((s) => s.sheet_id === 'phase5-plan-2.pdf'));
    assert(a.layer_overrides['phase5-plan-2.pdf#2'] && !a.layer_overrides['phase5-plan.pdf#2']);
    const files = (await api('get', `/projects/${pid}/canvas/sheets`)).sheets;
    const orig = files.find((f) => f.name === 'phase5-plan.pdf'), rev = files.find((f) => f.name === 'phase5-plan-2.pdf');
    assert.equal(orig.superseded_by, 'phase5-plan-2.pdf'); assert.equal(rev.revises, 'phase5-plan.pdf');
    await card('phase5-plan-2.pdf#2').waitFor();
    // the superseded file stays listed, says what replaced it, and takes no new takeoff
    await card('phase5-plan.pdf').getByText('Superseded by phase5-plan-2.pdf').waitFor();
    const late = await read();
    const refused = await context.request.put(base + `/api${endpoint}`, { data: { ...late, base_rev: late.rev,
      shapes: [...late.shapes, { id: 'late', sheet_id: 'phase5-plan.pdf', condition_id: 'dr1', measure_role: 'count', verts_norm: [[0.5, 0.5]], computed: { count: 1 } }] } });
    assert.equal(refused.status(), 409);
    await shot('page-tools-rotated');
  });

  await run('move a page earlier: takeoff follows its page into the new order', async () => {
    await pick('phase5-plan-2.pdf#2');
    if (!(await page.locator('[data-page-tools]').isVisible())) await page.getByRole('button', { name: 'Pages…', exact: true }).click();
    await page.locator('[data-page-tool="Move earlier"]').click();
    await page.locator('[data-page-tools] [role="status"]').filter({ hasText: /Saved as phase5-plan-3\.pdf/ }).waitFor({ timeout: 60000 });
    const a = await wait((x) => x.shapes.some((s) => s.id === 'room-a' && s.sheet_id === 'phase5-plan-3.pdf'), 'room on page 1 of the reordered file');
    assert(a.shapes.filter((s) => s.label === 'check').every((s) => s.sheet_id === 'phase5-plan-3.pdf#2'));
  });

  await run('merge two files: one file, both files superseded, every page keeps its takeoff', async () => {
    await pick('phase5-plan-3.pdf', 'phase5-elec.pdf');
    if (!(await page.locator('[data-page-tools]').isVisible())) await page.getByRole('button', { name: 'Pages…', exact: true }).click();
    await page.locator('[data-page-tool="Merge files"]').click();
    await page.locator('[data-page-tools] [role="status"]').filter({ hasText: /Saved as phase5-plan-4\.pdf/ }).waitFor({ timeout: 60000 });
    const a = await wait((x) => x.shapes.some((s) => s.id === 'room-a' && s.sheet_id === 'phase5-plan-4.pdf'), 'room on the merged file');
    assert(a.shapes.filter((s) => s.label === 'check').every((s) => s.sheet_id === 'phase5-plan-4.pdf#2'));
    const files = (await api('get', `/projects/${pid}/canvas/sheets`)).sheets;
    assert.equal(files.find((f) => f.name === 'phase5-elec.pdf').superseded_by, 'phase5-plan-4.pdf');
    assert.equal(files.find((f) => f.name === 'phase5-plan-4.pdf').pages || 3, 3);
    await card('phase5-plan-4.pdf#3').waitFor();
    await shot('page-tools-merged');
  });

  await run('stitch_sheets (the Assistant route) makes a stitch the canvas opens, with a graded seam check', async () => {
    const out = await api('post', `/projects/${pid}/canvas/stitches`, { sheet_ids: ['phase5-plan-4.pdf#2', 'phase5-plan-4.pdf#3'], name: 'Fictional stitch' });
    assert(out.stitch_id.startsWith('stitch:')); assert.equal(typeof out.seam_check.passed, 'boolean');
    assert.equal(out.seam_check.withheld, !out.seam_check.passed);
    await page.reload(); await page.locator('[data-tool-rail]').waitFor();
    const a = await read(); assert(a.stitches.some((s) => s.id === out.stitch_id && s.seam_check));
  });

  assert.deepEqual(errors, [], 'page errors');
} finally {
  fs.writeFileSync(path.join(root, 'phase5-coverage.json'), JSON.stringify({ coverage, errors }, null, 2));
  await browser.close();
}
