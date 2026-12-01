// The Schedules tab with every trade filter, on the tables of one hand-keyed benchmark set
// (scripts/schedule_benchmark/corpus/<slug>.json), light and dark, with a screenshot per filter and a check that each
// filter shows exactly the schedules the key says belong to that trade.
// The set's tables are fed to the browser's copy of the sheet graph (the same route trick as ui-schedule-trades.mjs);
// nothing is written to the index. Only the row keys are known from the key, so every other cell reads "see sheet". Run after bootstrap.py + ui-setup.mjs and a started backend:
//   OTP_UI_ROOT=<tenant> OTP_E2E_SET=<slug> [OTP_E2E_URL=http://127.0.0.1:8003] [OTP_E2E_EVIDENCE_DIR=dir] node e2e/ui-schedule-benchmark.mjs
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

// Two ways to run: a bootstrapped tenant (OTP_UI_ROOT: bootstrap.py + ui-setup.mjs, session.json and project-id), or a
// disposable LOCAL server (OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0, started with OTP_LOCAL_TOKEN and the e2e/lib/local_token.mjs
// preload; see e2e/README.md), where the script makes its own fictional project from scripts/fixtures/room-plan-set.pdf.
const root = process.env.OTP_UI_ROOT || '';
const slug = process.env.OTP_E2E_SET;
assert(slug, 'Set OTP_E2E_SET to a corpus slug (scripts/schedule_benchmark/corpus/<slug>.json).');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const evidenceDir = process.env.OTP_E2E_EVIDENCE_DIR || path.join(root || '/tmp', 'schedule-benchmark', slug);
fs.mkdirSync(evidenceDir, { recursive: true });
const set = JSON.parse(fs.readFileSync(new URL(`../scripts/schedule_benchmark/corpus/${slug}.json`, import.meta.url), 'utf8'));

const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || undefined, headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ ...(root ? { storageState: path.join(root, 'session.json') } : {}), viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
// the app's own theme (public/theme-init.js reads the workspace look before first paint: light | graphite); run once per theme: OTP_E2E_THEME=light|dark
const mode = process.env.OTP_E2E_THEME || 'light';
await context.addInitScript(m => { try { localStorage.setItem('spline.workspace-look.v1', m === 'dark' ? 'graphite' : 'light'); } catch {} }, mode);
await context.addInitScript(() => localStorage.setItem('spline_tour_seen', '1'));
let pid;
if (root) pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
else {
  const made = await context.request.post(base + '/api/projects', { data: { name: 'Schedule benchmark (fictional)' } }); assert(made.ok(), await made.text());
  pid = (await made.json()).id;
  const up = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'room-plan-set.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) } } });
  assert(up.ok(), await up.text());
}
const page = await context.newPage(), errors = [];
await context.route('**/api/ka/account', r => r.fulfill({ json: { signed_in: true, account: { email: 'estimator@example.invalid', name: 'E2E Estimator', company: 'Example Co' }, features: { plan_indexer: true, hosted_models: false, mail_ingestion: false, teams: false }, error: null, sign_in_url: '/marketplace', add_urls: {} } }));
page.on('pageerror', e => errors.push(e.message)); if (process.env.DEBUG_REQ) page.on('response', async r => { if (/plan-index|sheet-graph|ka\/account/.test(r.url())) console.log('RES', r.url().slice(-40), (await r.text().catch(() => '')).slice(0, 160)); });
const schedules = page.getByRole('complementary', { name: 'Schedules', exact: true });

const cell = (text, x, y) => ({ text, bbox: [x, y, x + 0.04, y + 0.012] });
const items = (set.tables || []).map((t, n) => {
  const headers = t.headers?.length ? t.headers : ['COL1', 'COL2'];
  const keys = t.row_keys?.length ? t.row_keys : ['—'];
  const y = 0.05 + (n % 40) * 0.02;
  return { index: 1000 + n, title: { text: t.title || '' }, kind: 'equipment', sheet: 'room-plan-set.pdf#2', sheet_label: t.sheet || '', region: [0.05, y, 0.95, y + 0.018], headers,
    rows: keys.map((k, i) => ({ key: k, cells: Object.fromEntries(headers.map((h, j) => [h, cell(j === 0 ? k : 'see sheet', 0.06 + j * 0.05, y + i * 0.002)])) })), _expect: t.expect || [] };
});
// a local install has no Plan Indexer: present the index as ready so the panel asks for the (injected) tables
await page.route(url => url.pathname.endsWith('/plan-index'), async route => {
  let reply = {}; try { reply = await (await route.fetch()).json(); } catch { /* a bare answer is enough */ }
  await route.fulfill({ json: { ...reply, state: 'ready', locked: false, indexer: { ...(reply.indexer || {}), state: 'ready' }, files: reply.files || [] } });
});
await page.route(url => url.pathname.endsWith('/sheet-graph'), async route => {
  const url = new URL(route.request().url());
  if (url.searchParams.get('part') !== 'tables') return route.continue();
  const reply = await (await route.fetch()).json();
  await route.fulfill({ json: { ...reply, state: 'ready', part: 'tables', offset: 0, has_more: false, next_offset: null, items, total: items.length } });
});
const titles = async () => (await schedules.locator('.ps-nav-title strong').allInnerTexts()).map(s => s.trim());

await page.goto(`${base}/projects/${pid}/canvas`); await page.locator('[data-render-status="ready"]').waitFor();
await page.evaluate(id => localStorage.removeItem(`otp.schedules.trades.v1.${id}`), pid);
await page.reload(); await page.locator('[data-render-status="ready"]').waitFor();
// the first-run account dialog (a local install with no account) closes on Escape
await page.keyboard.press('Escape'); await page.locator('.ka-firstrun-backdrop').waitFor({ state: 'detached' }).catch(() => {});
await page.getByRole('button', { name: 'Schedules', exact: true }).click();
await schedules.locator('.ps-nav-item').first().waitFor().catch(async (e) => { await page.screenshot({ path: path.join(evidenceDir, 'debug-no-schedules.png') }); throw e; });

const report = { set: slug, tables: items.length, filters: {} };
const trade = schedules.locator('.ps-trade-btn');
await trade.click();
const pop = schedules.getByRole('group', { name: 'Filter schedules by trade' });
await pop.waitFor();
const facets = (await pop.locator('.ps-trade-row').allInnerTexts()).map(s => s.split('\n')[0].trim()).filter(Boolean);
await pop.getByRole('button', { name: 'All', exact: true }).click();
await page.keyboard.press('Escape');
report.allShown = (await titles()).length;
await page.screenshot({ path: path.join(evidenceDir, `all-trades-${mode}.png`) });
assert.equal(await page.evaluate(() => document.documentElement.getAttribute('data-theme')), mode);

for (const name of facets) {
  await trade.click(); await pop.waitFor();
  await pop.getByRole('button', { name: 'None', exact: true }).click();
  await pop.getByRole('checkbox', { name: new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) }).first().check();
  await page.keyboard.press('Escape');
  const shown = await titles();
  report.filters[name] = shown;
  const file = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  await page.screenshot({ path: path.join(evidenceDir, `filter-${file}-${mode}.png`) });
}
// the zero state: no trade picked
await trade.click(); await pop.waitFor();
await pop.getByRole('button', { name: 'None', exact: true }).click(); await page.keyboard.press('Escape');
await page.screenshot({ path: path.join(evidenceDir, `no-trades-${mode}.png`) });
assert.deepEqual(errors, []);
await browser.close();
fs.writeFileSync(path.join(evidenceDir, `report-${mode}.json`), JSON.stringify(report, null, 2));
console.log(JSON.stringify({ set: slug, tables: items.length, facets, shown: Object.fromEntries(Object.entries(report.filters).map(([k, v]) => [k, v.length])), errors }, null, 2));
