// Project navigation, canvas first (pages/ProjectWorkspace.jsx, 2026-12-09): a project opens on its canvas; the old
// project page's addresses and hashes land where their content lives now (lib/projectNav.js projectAddress); the name in
// the top bar opens the project panel, whose page links each open a sheet over the canvas that closes back to it; the
// Canvas | Estimate switch flips without reloading either; a failed action surfaces in the status line without moving
// the page; a blank project shows the drop target and never asks for a missing model; /projects/start makes a blank
// canvas; and the way back to Projects. Fictional local projects only, deleted at the end; run after ui-setup.mjs
// against the disposable files-mode tenant (docs/MVP_UI_OPERABILITY.md).
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8004';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1400, height: 900 } });
await context.addInitScript(() => { try { localStorage.setItem('spline_tour_seen', '1'); } catch { /* storage blocked */ } });
const page = await context.newPage(); page.setDefaultTimeout(12000);
const errors = [], projects = []; page.on('pageerror', e => errors.push(e.message));
const api = async (method, route, data) => { const r = await context.request[method](base + '/api' + route, data === undefined ? {} : { data }); assert(r.ok(), await r.text()); return r.json(); };
const pdf = fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url));
async function project(name, { measured = false } = {}) {
  const { id } = await api('post', '/projects', { name }); projects.push(id);
  if (!measured) return id;
  const up = await context.request.post(`${base}/api/projects/${id}/upload`, { multipart: { files: { name: 'room-plan-set.pdf', mimeType: 'application/pdf', buffer: pdf } } }); assert(up.ok(), await up.text());
  const a = await api('get', `/projects/${id}/canvas/annotations`);
  await api('put', `/projects/${id}/canvas/annotations`, { base_rev: a.rev || 0, units: 'imperial', markups: [], sheets: [{ sheet_id: 'room-plan-set.pdf', units_per_px: 1 / 18 }], sheet_tabs: ['room-plan-set.pdf'],
    conditions: [{ id: 'nav-floor', finish_tag: 'CPT-1', flooring_type: 'carpet_tile', color: '#558866', fill: '#558866', hatch: 'solid', multiplier: 1, buildup: [{ key: 'nav-labor', item: 'Fictional labor', role: 'labor', unit: 'sf', basis: 'area_sf', unit_cost: 1.5 }] }],
    shapes: [{ id: 'nav-room', gid: 'nav-room', sheet_id: 'room-plan-set.pdf', condition_id: 'nav-floor', measure_role: 'floor_area', verts_norm: [[0.2, 0.2], [0.5, 0.2], [0.5, 0.4], [0.2, 0.4]] }] });
  await api('post', `/projects/${id}/canvas/commit`, {});
  return id;
}
// The project is one route, /projects/<id>/canvas; the hash names what lies over the canvas: #estimate (the Estimate
// tab, region "Estimate") or a page of the project, a drawer (aside[data-project-sheet]) that slides out from the right
// over the Estimate under its row of tabs, the page's tab pressed (owner 2026-12-11, as in the mockup; never over the canvas).
const topbar = () => page.locator('.cv-topbar');
const canvasPath = (id) => `/projects/${id}/canvas`;
const sheet = (stage) => page.locator(`section[data-tab-panel="${stage}"]:not([hidden])`);
const pageTab = (stage) => page.locator(`[data-project-panel] .es2-tabs-pages [data-page="${stage}"]`);
async function drawerUnderTabs(stage) {
  await page.locator(`aside.pcw-drawer[data-project-sheet="${stage}"]`).evaluate((e) => Promise.all(e.getAnimations().map((x) => x.finished)));   // measured once it has slid in
  // and once the Estimate under it has drawn its row of tabs (the drawer follows it)
  await page.waitForFunction(() => { const d = document.querySelector('aside.pcw-drawer:not([hidden])'), r = document.querySelector('[data-project-panel] .es2-tabs'); return d && r && Math.abs(d.getBoundingClientRect().top - r.getBoundingClientRect().bottom - 16) <= 1; }, null, { timeout: 3000 }).catch(() => {});
  const d = await page.locator(`aside.pcw-drawer[data-project-sheet="${stage}"]`).boundingBox(), row = await page.locator('[data-project-panel] .es2-tabs').boundingBox(), est = await estimate().boundingBox();
  assert(d && row && est, `${stage}: drawer, tabs and estimate on screen`);
  assert(d.x > est.x + 100, `${stage}: the drawer comes in from the right and leaves the estimate showing on the left`);
  assert(Math.abs((d.x + d.width) - (row.x + row.width)) <= 1, `${stage}: the drawer's right edge lines up with the row of tabs`);
  assert(Math.abs(d.y - (row.y + row.height + 16)) <= 1, `${stage}: the drawer's top lines up with the estimate's cards, 16 px under the tabs (drawer ${d.y}, tabs end ${row.y + row.height})`);
}
async function closedToEstimate() { await page.waitForFunction(() => location.hash === '#estimate' && !document.querySelector('[data-project-sheet]'), null, { timeout: 3000 }).catch(() => assert.fail(`the page closed back to the estimate (at ${at().hash})`)); await estimate().waitFor(); }
async function backToCanvas(id) { await closedToEstimate(); await hit(switchTab('canvas')); await onCanvas(id); }
const estimate = () => page.getByRole('region', { name: 'Estimate', exact: true });
const switchTab = (which) => page.locator(`[data-testid="tab-${which}"]`);
const at = () => { const u = new URL(page.url()); return { path: u.pathname, search: u.search, hash: u.hash }; };
async function onCanvas(id) {
  await page.waitForFunction((p) => location.pathname === p && !location.hash, canvasPath(id));
  await topbar().waitFor();
  await page.waitForFunction(() => !document.querySelector('[data-project-sheet]'), null, { timeout: 3000 })
    .catch(async () => assert.fail(`no page is open (open: ${await page.locator('[data-project-sheet]').getAttribute('data-project-sheet')}, at ${at().hash || 'no hash'})`));
  await estimate().waitFor({ state: 'hidden', timeout: 3000 });   // the estimate is not over the canvas
  await page.locator('[data-testid="tab-canvas"][aria-pressed="true"]').waitFor({ timeout: 3000 });
}
// a sheet slides in: its box once two reads agree
async function settled(loc) {
  let prev = null;
  for (let i = 0; i < 40; i++) {
    const b = await loc.boundingBox(); const r = b && Object.fromEntries(Object.entries(b).map(([k, v]) => [k, Math.round(v)]));
    if (prev && JSON.stringify(prev) === JSON.stringify(r)) return r;
    prev = r; await page.waitForTimeout(100);
  }
  return prev;
}
async function run(name, fn) { console.log('START', name); await fn(); console.log('PASS', name); }
try {
  let blank;
  await run('a project without documents opens on its canvas, shows the drop target and never asks for a missing model', async () => {
    blank = await project('Fictional navigation blank');
    const models = []; page.on('request', r => { if (new URL(r.url()).pathname === `/api/projects/${blank}/model`) models.push(r.url()); });
    await page.goto(`${base}/projects/${blank}`);
    await onCanvas(blank);
    const drop = page.locator('[data-testid="canvas-drop"]');
    await drop.getByText('Drop your plans and specs here', { exact: true }).waitFor();
    await drop.getByRole('button', { name: 'Browse files', exact: true }).waitFor();
    await drop.locator('[data-testid="canvas-practice"]').getByText('Try the practice set: Suite 100').waitFor();
    assert.equal(await drop.locator('input[type=file]').count(), 1, 'the drop target takes files');
    await topbar().getByText('Drop plans to start').first().waitFor();
    assert.equal(await topbar().locator('[data-testid="canvas-project"]').count(), 1);
    // the project's pages warm up behind the canvas (ProjectWorkspace WARM_MS); still no model request for a blank project
    await page.waitForTimeout(3500);
    assert.equal(models.length, 0, 'a blank project never requests a missing model');
    // Documents (from the project panel) opens on the Estimate, still without a model request
    await hit(topbar().locator('[data-testid="canvas-project"]'));
    await hit(page.locator('.pw-project-panel nav button[data-page="documents"]'));
    await sheet('documents').waitFor();
    assert.equal(at().hash, '#documents');
    assert.equal(models.length, 0);
    assert.equal(await pageTab('documents').getAttribute('aria-pressed'), 'true');
    await page.keyboard.press('Escape');
    await backToCanvas(blank);
  });
  await run('a failed action lands in the status line without moving the page', async () => {
    const reason = 'Fictional archive refusal for the navigation check.';
    const route = (url) => url.pathname === `/api/projects/${blank}/archive`;
    await page.route(route, (r) => r.fulfill({ status: 503, json: { detail: reason } }));
    await page.goto(`${base}/projects/${blank}/canvas#settings/project`);
    await sheet('settings').waitFor();
    const before = await settled(page.locator('[data-project-panel]')), hashBefore = at().hash;
    await hit(sheet('settings').getByRole('button', { name: 'Archive', exact: true }));
    await page.locator('[data-project-panel] [data-status-slot]').getByText(reason, { exact: true }).waitFor();
    await page.screenshot({ path: path.join(process.env.OTP_E2E_SHOTS || root, 'navigation-status-notice.png') });
    assert.deepEqual(await settled(page.locator('[data-project-panel]')), before, 'the notice did not move the Estimate screen');
    assert.equal(at().hash, hashBefore, 'the notice did not move the page');
    await hit(page.locator('[data-project-panel] [data-status-slot]').getByRole('button', { name: 'Dismiss' }));
    await page.unroute(route);
    assert.equal((await api('get', `/projects/${blank}`)).archived || false, false);
  });
  let measured;
  await run('measured work opens on the canvas; the old addresses and hashes land where their content lives', async () => {
    measured = await project('Fictional navigation measured', { measured: true });
    for (const addr of [`/projects/${measured}`, `/projects/${measured}#canvas`]) {
      await page.goto('about:blank'); await page.goto(base + addr);
      await onCanvas(measured);
    }
    await page.locator('.cv-state').first().waitFor({ state: 'detached', timeout: 30000 }).catch(() => {});
    assert.equal(await page.locator('[data-testid="canvas-drop"]').count(), 0, 'a project with plans shows its sheet, not the drop target');
    // old address → { hash it is rewritten to, what is on screen } (estimate: the Estimate tab; else the sheet of that page)
    const expected = {
      '#docs': ['#documents', 'documents'], '#bid-send': ['#proposal/send', 'proposal'], '#rfis': ['#questions/rfis', 'questions'],
      '#decisions': ['#questions', 'questions'], '#team': ['#settings/team', 'settings'], '#trades': ['#settings/trades', 'settings'],
      '#bid': ['#proposal', 'proposal'], '#audit': ['#proposal/track', 'proposal'], '#rfq': ['#purchasing/rfq', 'purchasing'],
      '#scope': ['#takeoff/scope', 'takeoff'], '#materials': ['#takeoff/materials', 'takeoff'], '#settings/project': ['#settings/project', 'settings'],
      '#estimate': ['#estimate', 'estimate'], '#estimate/placeholder': ['#estimate/placeholder', 'estimate'], '#estimate-review': ['#estimate/review', 'estimate'],
    };
    for (const [old, [hash, where]] of Object.entries(expected)) {
      await page.goto('about:blank'); await page.goto(`${base}/projects/${measured}${old}`);
      await page.waitForFunction((p) => location.pathname === p, canvasPath(measured)).catch(async (e) => { throw new Error(`${old}: still at ${page.url().replace(base, '')} (${e.message.split('\n')[0]}); page reads: ${(await page.locator('body').innerText()).slice(0, 300)}`); });
      assert.equal(at().hash, hash, `${old} → ${hash}`);
      if (where === 'estimate') {
        await estimate().waitFor();
        assert.equal(await switchTab('estimate').getAttribute('aria-pressed'), 'true', `${old}: the Estimate tab is on`);
        assert.equal(await page.locator('[data-project-sheet]').count(), 0, `${old}: no page open`);
      } else {
        await sheet(where).waitFor();
        assert(await estimate().isVisible(), `${old}: the page opens on the Estimate`); await drawerUnderTabs(where);
        assert.equal(await pageTab(where).getAttribute('aria-pressed'), 'true', `${old}: its tab is pressed`);
      }
      assert.equal(await page.locator('aside.pcw-drawer:not([hidden]) .ot-module').count(), ['canvas', 'estimate'].includes(where) ? 0 : 1, `${old}: at most one page in the drawer`);
    }
    // the activity link (alerts, emails) keeps its query and its section
    await page.goto('about:blank'); await page.goto(`${base}/projects/${measured}?activity_kind=project_meta#overview/activity`);
    await page.waitForFunction((p) => location.pathname === p, canvasPath(measured));
    assert.deepEqual(at(), { path: canvasPath(measured), search: '?activity_kind=project_meta', hash: '#overview/activity' });
    await sheet('overview').waitFor();
    assert.equal((await pageTab('overview').innerText()).trim(), 'Activity');
    assert.equal(await pageTab('overview').getAttribute('aria-pressed'), 'true');
  });
  await run('the project panel opens from the top bar; each page slides out from the right over the Estimate, under its tab, and slides away back to it', async () => {
    await page.goto('about:blank'); await page.goto(`${base}/projects/${measured}/canvas`);
    await onCanvas(measured);
    const panel = page.locator('.pw-project-panel');
    // page id → [label in the panel and on the sheet, hash it opens]
    const pages = { documents: ['Documents', '#documents'], takeoff: ['Scope', '#takeoff'], proposal: ['Proposal', '#proposal'], questions: ['Questions', '#questions'],
      purchasing: ['Purchasing', '#purchasing'], overview: ['Activity', '#overview/activity'], settings: ['Settings', '#settings'] };
    let first = true;
    for (const [id, [label, hash]] of Object.entries(pages)) {
      await hit(topbar().locator('[data-testid="canvas-project"]'));
      await panel.waitFor();
      if (first) {
        first = false;
        assert.equal(await panel.locator('.set-insp-title').innerText(), 'Fictional navigation measured');
        await panel.getByLabel('Client / GC', { exact: true }).waitFor();
        await panel.getByLabel('Bid due', { exact: true }).waitFor();
        await panel.getByRole('heading', { name: /Before the bid goes out|Bid status/ }).waitFor();
        const listed = await panel.locator('nav button[data-page]').evaluateAll((bs) => bs.map((b) => b.dataset.page));
        assert.deepEqual(listed, Object.keys(pages), 'the panel lists the project pages in order');
        await panel.getByRole('link', { name: 'Back to projects' }).waitFor();
      }
      await hit(panel.locator(`nav button[data-page="${id}"]`));
      await panel.waitFor({ state: 'detached' });
      await sheet(id).waitFor();
      assert.equal(at().hash, hash, `${label} opens at ${hash}`);
      assert.equal((await pageTab(id).innerText()).trim(), label);
      assert.equal(await pageTab(id).getAttribute('aria-pressed'), 'true');
      assert.equal(await page.locator('[data-project-panel] .es2-tabs-pages [aria-pressed="true"]').count(), 1, `${label}: one tab pressed`);
      assert.equal(await page.locator('aside.pcw-drawer').getAttribute('aria-label'), label);
      await drawerUnderTabs(id);
      assert.equal(await page.locator('aside.pcw-drawer:not([hidden]) .ot-module').count(), 1, `${label}: one page in the drawer`);
      await topbar().waitFor();   // the top bar stays above the page
      // Esc, the drawer's close button, or its own tab pressed again: each slides it away to the estimate; the switch goes back to the canvas
      const way = Object.keys(pages).indexOf(id) % 3;
      if (way === 1) await hit(page.locator('aside.pcw-drawer').getByRole('button', { name: 'Close', exact: true }));
      else if (way === 2) await hit(pageTab(id));
      else await page.keyboard.press('Escape');
      await backToCanvas(measured);
    }
    // a section inside a page still opens: Questions → RFIs
    await page.goto(`${base}/projects/${measured}/canvas#questions/rfis`);
    await sheet('questions').getByRole('button', { name: 'New RFI', exact: true }).first().waitFor();
    await page.keyboard.press('Escape');
    await backToCanvas(measured);
  });
  await run('Canvas | Estimate: the switch flips to the estimate and back without reloading either', async () => {
    await hit(switchTab('estimate'));
    await estimate().waitFor();
    assert.equal(at().hash, '#estimate');
    assert.equal(await switchTab('estimate').getAttribute('aria-pressed'), 'true');
    await estimate().locator('section[data-stage="estimate"]').waitFor();
    await page.waitForTimeout(800);
    await page.evaluate(() => { document.querySelector('section[data-stage="estimate"]').dataset.navMark = '1'; document.querySelector('.cv-topbar').dataset.navMark = '1'; });
    const seen = []; const watch = (r) => { const p = new URL(r.url()).pathname; if (p.startsWith('/api/projects/')) seen.push(p); };
    page.on('request', watch);
    await hit(switchTab('canvas')); await onCanvas(measured);
    await hit(switchTab('estimate')); await estimate().waitFor();
    await page.waitForTimeout(600);
    page.off('request', watch);
    assert.equal(await page.locator('section[data-stage="estimate"][data-nav-mark="1"]').count(), 1, 'the estimate stayed mounted');
    assert.equal(await page.locator('.cv-topbar[data-nav-mark="1"]').count(), 1, 'the canvas stayed mounted');
    assert.deepEqual(seen.filter((p) => /readiness|estimating-workflow|cross-reference|\/model$|canvas\/annotations$/.test(p)), [], 'flipping refetches nothing');
    // a page opened from the estimate closes back to the estimate
    await hit(topbar().locator('[data-testid="canvas-project"]'));
    await hit(page.locator('.pw-project-panel nav button[data-page="proposal"]'));
    await sheet('proposal').waitFor();
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => location.hash === '#estimate');
    await estimate().waitFor();
    await sheet('proposal').waitFor({ state: 'hidden' });
    await hit(switchTab('canvas')); await onCanvas(measured);
  });
  await run('the way back to Projects', async () => {
    await hit(topbar().locator('a.cv-back'));
    await page.waitForFunction(() => location.pathname === '/');
    // and from the project panel
    await page.goto(`${base}/projects/${measured}/canvas`); await onCanvas(measured);
    await hit(topbar().locator('[data-testid="canvas-project"]'));
    await hit(page.locator('.pw-project-panel').getByRole('link', { name: 'Back to projects' }));
    await page.waitForFunction(() => location.pathname === '/');
  });
  await run('/projects/start makes a "New project" and lands on its blank canvas', async () => {
    await page.goto(`${base}/projects/start`);
    await page.waitForFunction(() => /^\/projects\/[^/]+\/canvas$/.test(location.pathname));
    const id = decodeURIComponent(at().path.split('/')[2]); projects.push(id);
    assert(!projects.slice(0, -1).includes(id), 'a new project');
    await onCanvas(id);
    await page.locator('[data-testid="canvas-drop"]').waitFor();
    await topbar().getByText('Drop plans to start').first().waitFor();
    assert.equal((await api('get', `/projects/${id}`)).name, 'New project');
    assert.match(await topbar().locator('[data-testid="canvas-project"]').innerText(), /New project/);
    // Back skips /projects/start (it replaced itself), so it cannot make a second project
    const before = (await api('get', '/projects')); const n = (before.projects || before).length;
    await page.goBack(); await page.waitForTimeout(800);
    assert.notEqual(new URL(page.url()).pathname, '/projects/start');
    const after = (await api('get', '/projects')); assert.equal((after.projects || after).length, n, 'no second project');
  });
  assert.deepEqual(errors, []);
  console.log('Project navigation verified');
} finally {
  for (const id of projects) await context.request.delete(`${base}/api/projects/${id}`).catch(() => {});
  await browser.close();
}
async function hit(loc) { await loc.click(); }
