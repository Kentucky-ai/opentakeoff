// Schedules by trade, and export of the schedules a person ticks.
// The project's own two room finish schedules come from the fictional PDF/index of ui-setup.mjs; three more FICTIONAL
// tables (a door, a light fixture and a plumbing fixture schedule) are added to the browser's copy of the schedule list
// so the trade filter has other trades to sort. Nothing is written to the index.
// Run after bootstrap.py + ui-setup.mjs: OTP_UI_ROOT=<tenant> node e2e/ui-schedule-trades.mjs
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { withFlooring } from './w3-helpers.mjs';

const root = process.env.OTP_UI_ROOT;
assert(root, 'Run bootstrap.py and ui-setup.mjs; set OTP_UI_ROOT to that disposable tenant.');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const evidenceDir = process.env.OTP_E2E_EVIDENCE_DIR || path.join(root, 'schedule-trades');
fs.mkdirSync(evidenceDir, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
await context.addInitScript(() => localStorage.setItem('spline_tour_seen', '1'));
const page = await context.newPage(), errors = [], checks = [];
// Schedules open only for a company that added the Plan Indexer on Kentucky AI: this run is one
await context.route('**/api/ka/account', r => r.fulfill({ json: { signed_in: true, account: { email: 'estimator@example.invalid', name: 'E2E Estimator', company: 'Example Co' }, features: { plan_indexer: true, hosted_models: false, mail_ingestion: false, teams: false }, error: null, sign_in_url:'/marketplace', add_urls: {} } }));
page.on('pageerror', e => errors.push(e.message)); page.setDefaultTimeout(20000);
const schedules = page.getByRole('complementary', { name: 'Schedules', exact: true });

const cell = (text, x, y) => ({ text, bbox: [x, y, x + 0.04, y + 0.012] });
const fictional = (title, headers, rows, y) => ({ index: 900 + Math.round(y * 100), title: { text: title }, kind: 'equipment', sheet: 'room-plan-set.pdf#2', region: [0.55, y, 0.95, y + 0.1], headers,
  rows: rows.map((r, i) => ({ key: r[0], cells: Object.fromEntries(headers.map((h, j) => [h, cell(r[j], 0.56 + j * 0.05, y + 0.02 + i * 0.015)])) })) });
const extra = [
  fictional('DOOR SCHEDULE', ['MARK', 'TYPE', 'HW SET'], [['D101', 'Flush wood', '3'], ['D102', 'Hollow metal', '4']], 0.62),
  fictional('LIGHT FIXTURE SCHEDULE', ['TYPE', 'DESCRIPTION', 'LAMPS', 'VOLTS'], [['LA', 'Fictional 2x4 troffer', 'LED', '120']], 0.74),
  fictional('PLUMBING FIXTURE SCHEDULE', ['MARK', 'FIXTURE', 'CW', 'HW', 'WASTE'], [['P-1', 'Water closet', '1"', '-', '4"']], 0.86),
];
await page.route(url => url.pathname.endsWith('/sheet-graph'), async route => {
  const url = new URL(route.request().url());
  if (url.searchParams.get('part') !== 'tables') return route.continue();
  const reply = await (await route.fetch()).json();
  const items = [...(reply.items || []), ...extra];
  await route.fulfill({ json: { ...reply, items, total: items.length } });
});
const titles = async () => schedules.locator('.ps-nav-title strong').allInnerTexts();
const open = async () => { await page.getByRole('button', { name: 'Schedules', exact: true }).click(); await schedules.locator('.ps-nav-item').first().waitFor(); };

// the project bids flooring (its work package), so the panel opens on flooring's schedules only; ui-setup's project
// bids General only, so this run adds a Flooring package and takes it away again afterwards
const restorePackages = await withFlooring(context.request, base, pid);
try {
  await page.goto(`${base}/projects/${pid}/canvas`); await page.locator('[data-render-status="ready"]').waitFor();
  await page.evaluate(id => localStorage.removeItem(`otp.schedules.trades.v1.${id}`), pid);
  await page.reload(); await page.locator('[data-render-status="ready"]').waitFor();
  await open();
  const trade = schedules.locator('.ps-trade-btn');
  assert.match(await trade.innerText(), /My trades · Flooring/);
  assert.deepEqual((await titles()).sort(), ['ROOM FINISH SCHEDULE', 'TYPICAL ROOM FINISH SCHEDULE']);
  checks.push({ check: "Schedules open on the person's own trades (the bid's Flooring package)" });

  await trade.click();
  const pop = schedules.getByRole('group', { name: 'Filter schedules by trade' });
  await pop.waitFor();
  await page.screenshot({ path: path.join(evidenceDir, 'trade-dropdown.png') });
  for (const name of ['Flooring', 'Doors & windows', 'Electrical', 'Plumbing']) assert(await pop.locator('.ps-trade-row', { hasText: name }).count(), `${name} facet`);
  assert.match(await pop.locator('.ps-trade-row', { hasText: 'Flooring' }).innerText(), /Your trade/);
  await pop.getByRole('checkbox', { name: /^Electrical/ }).check();
  assert((await titles()).includes('LIGHT FIXTURE SCHEDULE'));
  assert(!(await titles()).includes('DOOR SCHEDULE'));
  checks.push({ check: 'Ticking a trade adds its schedules' });
  // a sub-trade on its own: Doors & windows → only Door hardware is not the door schedule's
  await pop.getByRole('button', { name: 'Show Doors & windows sub-trades' }).click().catch(() => {});
  await pop.getByRole('checkbox', { name: /^Doors & windows/ }).check();
  assert((await titles()).includes('DOOR SCHEDULE'));
  await pop.getByRole('checkbox', { name: /^Flooring/ }).uncheck();
  assert(!(await titles()).some(t => /ROOM FINISH/.test(t)), 'unticking Flooring hides the finish schedules');
  checks.push({ check: 'Unticking a trade hides its schedules' });
  await pop.getByRole('button', { name: 'All', exact: true }).click();
  assert.equal((await titles()).length, 5);
  assert.equal(await trade.innerText().then(t => t.trim()), 'All trades');
  await pop.getByRole('button', { name: 'None', exact: true }).click();
  await schedules.getByText('No schedules for the trades picked').waitFor();
  checks.push({ check: 'All and None quick picks; an empty pick says so and offers every trade' });
  await pop.getByRole('button', { name: 'My trades', exact: true }).click();
  assert.equal((await titles()).length, 2);
  // a custom pick survives a reload (per project, this browser)
  await pop.getByRole('checkbox', { name: /^Plumbing/ }).check();
  await page.keyboard.press('Escape');
  await page.reload(); await page.locator('[data-render-status="ready"]').waitFor(); await open();
  assert.deepEqual((await titles()).sort(), ['PLUMBING FIXTURE SCHEDULE', 'ROOM FINISH SCHEDULE', 'TYPICAL ROOM FINISH SCHEDULE']);
  checks.push({ check: 'The trade pick is remembered for the project after a reload' });

  // ── export the tables a person ticks ──
  await schedules.locator('.ps-trade-btn').click();
  await schedules.getByRole('group', { name: 'Filter schedules by trade' }).getByRole('button', { name: 'All', exact: true }).click();
  await page.keyboard.press('Escape');
  await schedules.getByRole('checkbox', { name: 'Select DOOR SCHEDULE for export' }).check();
  await schedules.getByRole('checkbox', { name: 'Select ROOM FINISH SCHEDULE for export' }).check();
  const bar = schedules.locator('.ps-export-bar');
  assert.match(await bar.innerText(), /2 selected/);
  await page.screenshot({ path: path.join(evidenceDir, 'export-picks.png') });
  const [download] = await Promise.all([page.waitForEvent('download'), bar.getByRole('button', { name: 'Export CSV' }).click()]);
  const csv = fs.readFileSync(await download.path(), 'utf8');
  assert.equal(download.suggestedFilename(), 'schedules-2.csv');
  assert(csv.includes('DOOR SCHEDULE') && csv.includes('ROOM FINISH SCHEDULE') && !csv.includes('LIGHT FIXTURE') && !csv.includes('TYPICAL ROOM FINISH'), csv.slice(0, 400));
  assert.match(csv, /DOOR SCHEDULE,[^\r\n]*,Doors & windows – Doors & frames/);
  fs.writeFileSync(path.join(evidenceDir, 'export-selected.csv'), csv);
  checks.push({ check: 'Export CSV writes only the ticked schedules, each headed with its trade' });
  // a ticked table hidden by the trade filter still exports, and the bar says it is hidden
  await schedules.locator('.ps-trade-btn').click();
  await schedules.getByRole('group', { name: 'Filter schedules by trade' }).getByRole('button', { name: 'My trades', exact: true }).click();
  await page.keyboard.press('Escape');
  assert.match(await bar.innerText(), /2 selected \(1 hidden by filters\)/);
  await schedules.getByRole('checkbox', { name: 'Select all shown for export' }).check();
  assert.match(await bar.innerText(), /3 selected/);
  await schedules.getByRole('button', { name: 'More schedule options' }).click();
  const [one] = await Promise.all([page.waitForEvent('download'), page.getByRole('menuitem', { name: /Export selected \(3\)/ }).click()]);
  assert.equal(one.suggestedFilename(), 'schedules-3.csv');
  checks.push({ check: 'Select shown for export, and Export selected from the ⋯ menu' });
  await bar.getByRole('button', { name: 'Clear' }).click();
  assert.equal(await bar.count(), 0);
  await page.screenshot({ path: path.join(evidenceDir, 'my-trades.png') });

  // a phone-width panel keeps the dropdown usable
  await page.setViewportSize({ width: 390, height: 844 });
  await schedules.locator('.ps-trade-btn').click();
  const box = await schedules.getByRole('group', { name: 'Filter schedules by trade' }).boundingBox();
  assert(box && box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box));
  await page.screenshot({ path: path.join(evidenceDir, 'trade-dropdown-phone.png') });
  checks.push({ check: 'The trade dropdown fits a 390 px screen' });
  assert.deepEqual(errors, []);
} finally {
  await restorePackages();
  await browser.close();
}
fs.writeFileSync(path.join(evidenceDir, 'ui-schedule-trades-checks.json'), JSON.stringify({ checks, errors, fictionalTablesAdded: extra.length }, null, 2));
console.log(JSON.stringify({ checks: checks.length, errors, fictionalTablesAdded: extra.length }, null, 2));
