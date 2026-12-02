// The Sitework card (open-source PR #671 ported) in a real signed-in browser. Run only against a disposable local tenant
// bootstrapped by e2e/bootstrap.py (synthetic A101.pdf, invented seats):
//
//   OTP_E2E_URL=http://127.0.0.1:8922 OTP_E2E_SEATS_FILE=<tenant>/seats.json OTP_E2E_EVIDENCE=<dir> node e2e/sitework-card.mjs
//
// As an estimator: types four stations of the PR's worked example (Ferdinand culvert, printed end areas and CY) into the
// card and reads the cut and fill CY and the printed-CY check; undoes a typed end area with the canvas Undo; types a bad
// vertical scale (refused, named); leaves a station out (the gap is named); traces two stations' existing-ground and
// proposed-grade lines on the sheet, labelled with their stations, on a 1" = 10' / 1" = 5' section, and checks the card's
// areas against the same lines figured by hand; adds the rows to the estimate and undoes that in one step.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');
import { pickStandardScale } from './scalePicker.mjs';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8922';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Local disposable tenant only');
const seatsFile = process.env.OTP_E2E_SEATS_FILE;
assert(seatsFile, 'Set OTP_E2E_SEATS_FILE');
const root = path.dirname(seatsFile), seat = JSON.parse(fs.readFileSync(seatsFile))[0];
const evidence = process.env.OTP_E2E_EVIDENCE || root;
fs.mkdirSync(evidence, { recursive: true });

const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
const page = await context.newPage(), errors = [], report = { checks: [], errors };
page.on('pageerror', (e) => errors.push(e.message));
const shot = async (name, target = page) => { await target.screenshot({ path: path.join(evidence, `${name}.png`) }); report.checks.push(`screenshot ${name}`); };
const save = () => fs.writeFileSync(path.join(evidence, 'sitework-card.json'), JSON.stringify(report, null, 1));
const request = async (method, route, options) => {
  const r = await context.request[method](base + route, options);
  assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`);
  return r.headers()['content-type']?.includes('json') ? r.json() : r.text();
};
let pid; const fileName = 'A101.pdf';
const ann = () => request('get', `/api/projects/${pid}/canvas/annotations`);
async function waitFor(predicate, what, ms = 25000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const v = await ann(); if (predicate(v)) return v; await page.waitForTimeout(250); }
  throw Error(`timed out waiting for ${what}`);
}
const rail = (name) => page.locator('[data-tool-rail]').getByRole('button', { name, exact: true });
async function click(x, y) {
  const box = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
  await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
}
async function activate(tag) {
  await page.keyboard.press('Escape');
  const c = page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first();
  if (!(await c.isVisible())) await page.getByRole('button', { name: /^Conditions/ }).first().click();
  await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); }
async function draw(tag, tool, points) {
  await activate(tag); await rail(tool).click();
  const before = (await ann()).shapes.length;
  for (const p of points) await click(...p);
  await page.keyboard.press('Enter');
  return (await waitFor((a) => a.shapes.length === before + 1, `${tag} shape`)).shapes.at(-1);
}
async function newLabel(v) {
  await page.keyboard.press('Escape');
  await page.locator('select.cv-label-select').first().selectOption('__add__');
  const dlg = page.getByRole('dialog');
  await dlg.getByLabel('Label').fill(v);
  await dlg.getByRole('button', { name: 'Add label' }).click();
}
const card = page.locator('[data-trade-quantities="sitework"]');
const cardText = () => card.innerText();
async function untilCard(re, what) {
  const end = Date.now() + 15000;
  while (Date.now() < end) { if (re.test(await cardText())) return; await page.waitForTimeout(200); }
  throw Error(`card never showed ${what}: ${await cardText()}`);
}
const conditions = [
  { id: 'cut', finish_tag: 'EW-CUT', trade: 'sitework', measure_kind: 'volume', unit: 'cy' },
  { id: 'eg', finish_tag: 'EW-EG', trade: 'sitework', measure_kind: 'linear' },
  { id: 'fg', finish_tag: 'EW-FG', trade: 'sitework', measure_kind: 'linear' },
].map((c, i) => ({ color: ['#8b5cf6', '#249268', '#c96442'][i], fill: '#8b5cf6', hatch: 'solid', buildup: [], ...c }));

try {
  await page.goto(base);
  await page.getByLabel('Work email').fill(seat.email); await page.getByLabel('Password', { exact: true }).fill(seat.password);
  await page.getByRole('checkbox').check(); await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.getByText('Dana', { exact: true }).first().waitFor();
  pid = (await request('post', '/api/projects', { data: { name: 'Fictional Mill Creek culvert sitework' } })).id;
  await request('post', `/api/projects/${pid}/upload`, { multipart: { files: { name: fileName, mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, 'A101.pdf')) } } });
  const v0 = await ann();
  await request('put', `/api/projects/${pid}/canvas/annotations`, { data: { ...v0, base_rev: v0.rev, conditions, shapes: [], markups: [],
    sheet_tabs: [fileName], sheets: [{ sheet_id: fileName }] } });
  await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
  const view = page.getByRole('button', { name: 'View', exact: true }); if (await view.count() && await view.first().isVisible()) await view.first().click();
  await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(650);
  await pickStandardScale(page, '1" = 10\'');
  await waitFor((a) => a.sheets.find((s) => s.sheet_id === fileName)?.units_per_px > 0, 'scale');

  // ── 1. typed stations: four of the Ferdinand culvert's printed stations ──
  await activate('EW-CUT');
  await card.waitFor({ timeout: 15000 });
  assert.match(await cardText(), /two stations or more/, 'with no station the card says what it needs');
  await shot('01-card-empty', card);
  const FER = [['14+00.00', '0', '0', '0', '0'], ['14+27.00', '2.4', '1.5', '1', '1'], ['14+50.00', '20.9', '25.8', '10', '12'], ['14+68.50', '43.4', '28.1', '22', '13']];
  for (const [i, row] of FER.entries()) {
    await card.locator('button[name="sitework-add-station"]').click();
    for (const [j, k] of ['station', 'cut_sf', 'fill_sf', 'printed_cut_cy', 'printed_fill_cy'].entries()) await card.locator(`input[name="sitework-${k}-${i}"]`).fill(row[j]);
  }
  await card.locator('input[name="trade-shrink_pct"]').fill('10');
  await card.locator('input[name="trade-swell_pct"]').fill('25');
  await card.locator('[data-sitework-aea]').waitFor();
  // by hand: 14+00 to 14+27: (0 + 2.4) / 2 x 27 / 27 = 1.2 cut, 0.75 fill; to 14+50: (2.4 + 20.9) / 2 x 23 / 27 = 9.92, (1.5 + 25.8) / 2 x 23 / 27 = 11.63;
  // to 14+68.50: (20.9 + 43.4) / 2 x 18.5 / 27 = 22.03, (25.8 + 28.1) / 2 x 18.5 / 27 = 18.47 (printed 13: the sheet's own adjustment)
  const t1 = await cardText();
  report.typed_card = t1;
  for (const want of ['9.92', '11.63', '22.03', '18.47', 'matches printed', 'differs from printed', '3 of 4 stations match the printed CY']) assert.ok(t1.includes(want), `card shows ${want}`);
  const { averageEndArea } = await import('../frontend/src/suites/trades/siteworkMath.js');
  const exp = averageEndArea(FER.map(([station, c, f, pc, pf]) => ({ station, cut_sf: +c, fill_sf: +f, printed_cut_cy: +pc, printed_fill_cy: +pf })), { swell_pct: 25, shrink_pct: 10 }).totals;
  assert.ok(t1.includes(`Excavation (cut), bank CY\n${exp.cut_bcy} CY`) || new RegExp(`Excavation \\(cut\\), bank CY\\s+${exp.cut_bcy} CY`).test(t1), `cut ${exp.cut_bcy}`);
  assert.ok(new RegExp(`Embankment \\(fill\\), compacted CY\\s+${exp.fill_ccy} CY`).test(t1), `fill ${exp.fill_ccy}`);
  assert.ok(new RegExp(`Import borrow, bank CY\\s+${exp.import_bcy} CY`).test(t1), `import ${exp.import_bcy}`);
  report.typed_expected = exp;
  await shot('02-typed-stations-figured', card);
  await shot('02b-typed-stations-whole-window');
  report.checks.push('typed stations: per-segment CY, printed-CY check 3 of 4, cut and fill apart, borrow with shrink');
  save();

  // ── 2. Undo a typed end area with the canvas Undo ──
  await page.waitForTimeout(1700);   // a pause: typing within 1.5 s folds into one undo step, as for every condition setting
  await card.locator('input[name="sitework-cut_sf-3"]').fill('99');
  await untilCard(/41\.08/, 'the change');   // (20.9 + 99) / 2 x 18.5 / 27 = 41.08
  await page.getByRole('button', { name: /^Undo: / }).first().click();
  await untilCard(/22\.03/, 'the undone value');
  assert.equal(await card.locator('input[name="sitework-cut_sf-3"]').inputValue(), '43.4', 'Undo puts the typed end area back');
  const saved = await waitFor((a) => a.conditions.find((c) => c.id === 'cut')?.trade_inputs?.stations?.[3]?.cut_sf === '43.4', 'undo saved');
  report.after_undo = saved.conditions.find((c) => c.id === 'cut').trade_inputs.stations[3];
  await shot('03-after-undo', card);
  report.checks.push('canvas Undo restores the typed end area on the card and in the saved condition');
  save();

  await activate('EW-CUT'); await card.waitFor();
  // ── 3. a missing station: a far station is a gap the card names, not a silent volume ──
  await card.locator('button[name="sitework-add-station"]').click();
  await card.locator('input[name="sitework-station-4"]').fill('20+00');
  await card.locator('input[name="sitework-cut_sf-4"]').fill('7.4');
  await card.locator('input[name="sitework-fill_sf-4"]').fill('0');
  await untilCard(/No volume between 14\+68\.50 and 20\+00/, 'the gap');
  assert.match(await cardText(), /A missing station between them\?/);
  await shot('04-missing-station-named', card);
  await card.getByRole('button', { name: 'Remove station row 5' }).click();
  await untilCard(/^(?![\s\S]*No volume between)/, 'the gap gone');
  report.checks.push('a station 531 ft on is named as a gap (missing station?), not figured');

  // ── 4. a half-typed station and a duplicate are refused ──
  await card.locator('button[name="sitework-add-station"]').click();
  await card.locator('input[name="sitework-station-4"]').fill('14+50');
  await card.locator('input[name="sitework-cut_sf-4"]').fill('1');
  await card.locator('input[name="sitework-fill_sf-4"]').fill('1');
  await untilCard(/given twice/, 'the duplicate');
  assert.equal(await card.locator('[data-trade-rows]').count(), 0, 'nothing figured from a duplicate station');
  await shot('05-duplicate-station-refused', card);
  await card.getByRole('button', { name: 'Remove station row 5' }).click();
  await card.locator('[data-trade-rows]').waitFor();
  report.checks.push('a duplicate station is refused');
  save();

  // ── 5. traced: two stations' ground lines on a 1" = 10' / 1" = 5' section ──
  // clear the typed rows (the traced stations are another run of sections)
  for (let i = 3; i >= 0; i--) await card.getByRole('button', { name: `Remove station row ${i + 1}` }).click();
  await newLabel('0+00');
  const eg0 = await draw('EW-EG', 'Linear', [[.20, .30], [.30, .29], [.40, .30]]);
  const fg0 = await draw('EW-FG', 'Linear', [[.20, .33], [.40, .33]]);
  await newLabel('0+50');
  const eg1 = await draw('EW-EG', 'Linear', [[.20, .50], [.40, .50]]);
  const fg1 = await draw('EW-FG', 'Linear', [[.20, .53], [.40, .47]]);
  assert.deepEqual([eg0.label, fg0.label, eg1.label, fg1.label], ['0+00', '0+00', '0+50', '0+50'], 'the lines carry their stations');
  await activate('EW-CUT');
  await card.locator('input[name="trade-h_scale"]').fill('1"=10\'');
  await card.locator('input[name="trade-v_scale"]').fill('five');
  await untilCard(/Vertical scale "five" does not read/, 'the bad scale');
  assert.equal(await card.locator('[data-trade-rows]').count(), 0, 'nothing figured from a bad scale');
  await shot('06-bad-vertical-scale-refused', card);
  report.checks.push('a bad vertical scale is refused and named');
  await card.locator('input[name="trade-v_scale"]').fill('1"=5\'');
  await card.locator('[data-trade-rows]').waitFor();
  // by hand from the saved lines: a 600 x 600 pt sheet = 1200 x 1200 baseline px; 144 px per paper inch; x in ft = xn x 1200 / 144 x 10,
  // elevation in ft = -yn x 1200 / 144 x 5
  const { sectionAreas } = await import('../frontend/src/suites/trades/siteworkMath.js');
  const ft = (s, h, v) => s.verts_norm.map(([x, y]) => [x * 1200 / 144 * h, -y * 1200 / 144 * v]);
  const a0 = sectionAreas(ft(eg0, 10, 5), ft(fg0, 10, 5)), a1 = sectionAreas(ft(eg1, 10, 5), ft(fg1, 10, 5));
  report.traced_by_hand = { '0+00': a0, '0+50': a1 };
  const t5 = await cardText(); report.traced_card = t5;
  assert.ok(t5.includes(`0+00: cut ${a0.cut_sf} SF, fill ${a0.fill_sf} SF`), `0+00 traced ${JSON.stringify(a0)}`);
  assert.ok(t5.includes(`0+50: cut ${a1.cut_sf} SF, fill ${a1.fill_sf} SF`), `0+50 traced ${JSON.stringify(a1)}`);
  assert.ok(a0.cut_sf > 0 && a1.cut_sf > 0 && a1.fill_sf > 0, 'the crossing station has both cut and fill');
  const cy = (a, b) => Math.round((a + b) / 2 * 50 / 27 * 100) / 100;
  assert.match(t5, new RegExp(`Excavation \\(cut\\), bank CY\\s+${cy(a0.cut_sf, a1.cut_sf)} CY`));
  assert.match(t5, /measured at 1"=10' horizontal, 1"=5' vertical/);
  // the same lines at one scale (no exaggeration) give a different number: the vertical scale matters
  const flat = sectionAreas(ft(eg0, 10, 10), ft(fg0, 10, 10));
  assert.ok(Math.abs(flat.cut_sf - 2 * a0.cut_sf) < 0.02, 'double the vertical scale, double the area');
  await shot('07-traced-stations-figured', card);
  await card.locator('[data-trade-rows]').scrollIntoViewIfNeeded();
  await shot('07c-traced-whole-window');
  await shot('07b-traced-lines-on-sheet', page.locator('[data-presence-stage]').first());
  report.checks.push('traced EG / FG lines measured on the typed H / V scales, matching the hand figure');
  save();

  // ── 6. a station with one line only is named; then Add to estimate, and Undo it in one step ──
  await newLabel('1+00');
  await draw('EW-EG', 'Linear', [[.20, .70], [.40, .70]]);
  await activate('EW-CUT');
  await untilCard(/Station 1\+00 has no proposed-grade line yet/, 'the missing line');
  assert.equal(await card.locator('[data-trade-rows]').count(), 0);
  await shot('08-missing-proposed-line-named', card);
  await page.getByRole('button', { name: /^Undo: / }).first().click();      // take the lone line back
  await card.locator('[data-trade-rows]').waitFor();
  await card.getByRole('button', { name: 'Add to estimate' }).click();
  const added = await waitFor((a) => (a.conditions.find((c) => c.id === 'cut')?.buildup || []).some((r) => r.source?.row === 'cut'), 'rows');
  const rows = Object.fromEntries(added.conditions.find((c) => c.id === 'cut').buildup.map((r) => [r.source.row, [r.manual_qty, r.unit, r.source.tool]]));
  report.rows = rows;
  assert.equal(rows.cut[0], cy(a0.cut_sf, a1.cut_sf)); assert.equal(rows.cut[2], 'earthwork_takeoff');
  await shot('09-rows-added', card);
  await page.getByRole('button', { name: /^Undo: / }).first().click();
  await waitFor((a) => !(a.conditions.find((c) => c.id === 'cut')?.buildup || []).length, 'undo of the add');
  report.checks.push('Add to estimate writes cut / fill rows (tool earthwork_takeoff); one Undo takes them all back');
  // a reload reads the card back from the condition (typed scales, shrink / swell) and the labelled lines
  await page.reload(); await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(800);
  await activate('EW-CUT');
  await card.locator('[data-trade-rows]').waitFor({ timeout: 15000 });
  assert.match(await cardText(), new RegExp(`Excavation \\(cut\\), bank CY\\s+${cy(a0.cut_sf, a1.cut_sf)} CY`), 'the same figure after a reload');
  report.checks.push('reload: the card figures the same from what the condition kept');
  // the EG / EW-FG section lines are measure-only feeders: no card of their own
  await activate('EW-EG');
  await page.waitForTimeout(400);
  assert.equal(await page.locator('[data-trade-quantities]').count(), 0, 'no card on a section-line condition');
  report.checks.push('no card on EW-EG');
  assert.deepEqual(errors, [], 'no page errors');
  report.ok = true;
  save();
  console.log(JSON.stringify(report.checks, null, 1));
} catch (e) {
  report.failure = String(e.stack || e);
  save();
  await shot('zz-failure').catch(() => {});
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
