// Project page navigation: landing tab, the More menu, every historical hash, tabs that stay
// mounted, the header status line and the canvas's way back. Fictional local projects only;
// run after ui-setup.mjs against the disposable files-mode tenant (docs/MVP_UI_OPERABILITY.md).
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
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
// The project page is a set index (frontend/src/lib/projectNav.js, 2026-10-31): stage tabs Overview · Documents ·
// Estimate · Proposal, then the utilities Questions · Purchasing · Settings in the same "Project stages" tablist. It
// replaced the flat tab row and its "More" menu; every old hash still opens where its content lives (LEGACY_HASHES).
// Takeoff is a stage reached by hash and the header's "Open the canvas"; it has no tab of its own.
const tabs = () => page.getByRole('tablist', { name: 'Project stages', exact: true });
const tab = (name) => tabs().getByRole('tab', { name: new RegExp(`^${name}`) });
const stage = (name) => page.getByRole('region', { name, exact: true });
async function run(name, fn) { console.log('START', name); await fn(); console.log('PASS', name); }
try {
  await run('a project without documents lands on Overview, points at the plans and never asks for a missing model', async () => {
    const id = await project('Fictional navigation blank');
    const models = []; page.on('request', r => { if (new URL(r.url()).pathname === `/api/projects/${id}/model`) models.push(r.url()); });
    await page.goto(`${base}/projects/${id}`);
    await stage('Overview').waitFor();
    assert.equal(await tab('Overview').getAttribute('aria-selected'), 'true');
    assert.equal(new URL(page.url()).hash, '#overview');
    // the first thing to do is the plans; it opens Documents
    await hit(stage('Overview').getByRole('button', { name: /upload the plans/i }).first());
    await page.waitForFunction(() => location.hash.startsWith('#documents'));
    assert.equal(await tab('Documents').getAttribute('aria-selected'), 'true');
    assert.equal(models.length, 0);
    // a stage with nothing in it yet says what fills it, and links there
    await hit(tab('Proposal')); await stage('Proposal').getByText('Nothing priced to propose yet.', { exact: true }).waitFor();
    await stage('Proposal').getByRole('button', { name: 'Open the estimate', exact: true }).waitFor();
  });
  await run('a failed action lands in the header status line without moving the page', async () => {
    const id = projects[0], reason = 'Fictional archive refusal for the navigation check.';
    const route = (url) => url.pathname === `/api/projects/${id}/archive`;
    await page.route(route, (r) => r.fulfill({ status: 503, json: { detail: reason } }));
    const before = await page.locator('.pw-body').boundingBox();
    await hit(page.getByRole('button', { name: 'More project actions', exact: true }));
    await hit(page.getByRole('menuitem', { name: 'Archive project' }));
    await page.locator('[data-status-slot]').getByText(reason, { exact: true }).waitFor();
    await page.screenshot({ path: path.join(process.env.OTP_E2E_SHOTS || root, 'navigation-status-notice.png') });
    assert.equal((await page.locator('.pw-body').boundingBox()).y, before.y, 'the notice did not push the page down');
    await hit(page.locator('[data-status-slot]').getByRole('button', { name: 'Dismiss' }));
    await page.unroute(route);
  });
  let measured;
  await run('measured work lands on Overview; every historical hash opens its stage', async () => {
    measured = await project('Fictional navigation measured', { measured: true });
    await page.goto(`${base}/projects/${measured}`);
    await stage('Overview').waitFor();
    assert.equal(new URL(page.url()).hash, '#overview');
    // old hash → the stage tab now selected (null: the Takeoff stage, which has no tab)
    const expected = { docs: 'Documents', estimate: 'Estimate', 'estimate-review': 'Estimate', bid: 'Proposal', scope: null, materials: null,
      decisions: 'Questions', rfis: 'Questions', rfq: 'Purchasing', audit: 'Proposal', team: 'Settings', trades: 'Settings' };
    for (const [hash, label] of Object.entries(expected)) {
      await page.goto('about:blank'); await page.goto(`${base}/projects/${measured}#${hash}`);
      if (label) await page.waitForFunction((n) => [...document.querySelectorAll('[role=tab][aria-selected=true]')].some((t) => t.textContent.startsWith(n)), label);
      else { await stage('Takeoff').waitFor(); assert.equal(await tabs().locator('[aria-selected=true]').count(), 0); }
      assert.equal(await page.locator('.ot-module').count(), 1, `#${hash}: one open panel`);
    }
  });
  await run('the utilities sit in the stage tabs and open one in place', async () => {
    await page.goto('about:blank'); await page.goto(`${base}/projects/${measured}#estimate`);
    await stage('Estimate').waitFor();
    const labels = await tabs().getByRole('tab').allInnerTexts();
    for (const label of ['Overview', 'Documents', 'Estimate', 'Proposal', 'Questions', 'Purchasing', 'Settings']) assert(labels.some((t) => t.startsWith(label)), `${label} tab`);
    await hit(tab('Questions'));
    await hit(stage('Questions').getByRole('tablist', { name: 'Questions' }).getByRole('tab', { name: /^RFIs/ }));
    await stage('Questions').getByRole('button', { name: 'New RFI', exact: true }).first().waitFor();
    assert.match(new URL(page.url()).hash, /^#questions/);
    assert.equal(await page.locator('.ot-module').count(), 1);
  });
  await run('a tab opened before stays mounted: switching back refetches nothing', async () => {
    const seen = []; const watch = (r) => { if (new URL(r.url()).pathname.startsWith('/api/projects/')) seen.push(new URL(r.url()).pathname); };
    await hit(tab('Estimate')); await stage('Estimate').waitFor();
    await hit(tab('Proposal')); await stage('Proposal').waitFor(); await page.waitForTimeout(800);
    page.on('request', watch);
    await hit(tab('Estimate')); await hit(tab('Proposal')); await page.waitForTimeout(600);
    page.off('request', watch);
    assert.deepEqual(seen.filter((p) => /priced-estimate|readiness|estimating-workflow|cross-reference/.test(p)), []);
  });
  await run('the canvas link returns to the last stage', async () => {
    await page.goto(`${base}/projects/${measured}#materials`); await stage('Takeoff').waitFor();
    await page.goto(`${base}/projects/${measured}/canvas`);
    const back = page.locator('a.cv-back'); await back.waitFor();
    // the page remembers the stage (lib/projectNav.js rememberTab), not the section inside it
    assert.match(await back.getAttribute('href'), /#takeoff$/);
    await hit(back); await stage('Takeoff').waitFor(); await page.getByRole('button', { name: 'Add material', exact: true }).first().waitFor();
  });
  assert.deepEqual(errors, []);
  console.log('Project navigation verified');
} finally {
  for (const id of projects) await context.request.delete(`${base}/api/projects/${id}`).catch(() => {});
  await browser.close();
}
async function hit(loc) { await loc.click(); }
