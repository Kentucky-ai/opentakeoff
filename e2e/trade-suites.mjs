// The trade suites and the small canvas ports in a real signed-in browser (2026-11-20). Run only against a disposable
// local tenant bootstrapped by e2e/bootstrap.py (synthetic A101.pdf, invented seats):
//
//   OTP_E2E_URL=http://127.0.0.1:8013 OTP_E2E_SEATS_FILE=<tenant>/seats.json OTP_E2E_EVIDENCE=<dir> node e2e/trade-suites.mjs
//
// Checks: the Roofing quantities card figures from the drawn roof and edges and its rows land on the condition and in the
// estimate; Rise / Drop legs re-flow a run's LF; a selected area reads L x W; a {{qty}} note reads the live count; Copy
// text copies the page's text layer; the Library exports an .otprofile and imports one back. Screenshots go to EVIDENCE.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');
import { pickStandardScale } from './scalePicker.mjs';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Local disposable tenant only');
const seatsFile = process.env.OTP_E2E_SEATS_FILE;
assert(seatsFile, 'Set OTP_E2E_SEATS_FILE');
const root = path.dirname(seatsFile), seat = JSON.parse(fs.readFileSync(seatsFile))[0];
const evidence = process.env.OTP_E2E_EVIDENCE || root;
fs.mkdirSync(evidence, { recursive: true });
const STEP = process.env.OTP_E2E_STEP || 'all';

const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1, permissions: ['clipboard-read', 'clipboard-write'] });
const page = await context.newPage(), errors = [], report = { checks: [], errors };
page.on('pageerror', (e) => errors.push(e.message));
const shot = async (name, target = page) => { await target.screenshot({ path: path.join(evidence, `${name}.png`) }); report.checks.push(`screenshot ${name}`); };
const request = async (method, route, options) => {
  const r = await context.request[method](base + route, options);
  assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`);
  return r.headers()['content-type']?.includes('json') ? r.json() : r.text();
};
let pid, fileName = 'A101.pdf';
const ann = () => request('get', `/api/projects/${pid}/canvas/annotations`);
async function waitFor(predicate, what, ms = 25000) {
  const end = Date.now() + ms;
  while (Date.now() < end) { const v = await ann(); if (predicate(v)) return v; await page.waitForTimeout(200); }
  throw Error(`timed out waiting for ${what}`);
}
const rail = (name) => page.locator('[data-tool-rail]').getByRole('button', { name, exact: true });
async function click(x, y) {
  const box = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
  await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
}
async function activate(tag) { await page.keyboard.press('Escape'); await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); }
async function draw(tag, tool, points, finish = true) {
  await activate(tag); await rail(tool).click();
  const before = (await ann()).shapes.length;
  for (const p of points) await click(...p);
  if (finish) await page.keyboard.press('Enter');
  return (await waitFor((a) => a.shapes.length === before + 1, `${tag} shape`)).shapes.at(-1);
}
const conditions = [
  { id: 'rf', finish_tag: 'RF-FIELD', trade: 'roofing', measure_kind: 'area' },
  { id: 'ea', finish_tag: 'RF-EAVE', trade: 'roofing', measure_kind: 'linear' },
  { id: 'rk', finish_tag: 'RF-RAKE', trade: 'roofing', measure_kind: 'linear' },
  { id: 'br', finish_tag: 'E-BR', trade: 'electrical', measure_kind: 'linear' },
  { id: 'em', finish_tag: 'E-EM', trade: 'electrical', measure_kind: 'count' },
].map((c, i) => ({ color: ['#c96442', '#2563eb', '#249268', '#8b5cf6', '#dc3d43'][i], fill: '#c96442', hatch: 'solid', buildup: [], ...c }));

try {
  await page.goto(base);
  await page.getByLabel('Work email').fill(seat.email); await page.getByLabel('Password', { exact: true }).fill(seat.password);
  await page.getByRole('checkbox').check(); await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.getByText('Dana', { exact: true }).first().waitFor();   // signed in (a fresh tenant opens company setup)
  pid = (await request('post', '/api/projects', { data: { name: 'Fictional Cedar Duplex roof' } })).id;
  await request('post', `/api/projects/${pid}/upload`, { multipart: { files: { name: fileName, mimeType: 'application/pdf', buffer: fs.readFileSync(path.join(root, 'A101.pdf')) } } });
  const v0 = await ann();
  await request('put', `/api/projects/${pid}/canvas/annotations`, { data: { ...v0, base_rev: v0.rev, conditions, shapes: [], markups: [],
    sheet_tabs: [fileName], sheets: [{ sheet_id: fileName }] } });
  await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
  const view = page.getByRole('button', { name: 'View', exact: true }); if (await view.count() && await view.first().isVisible()) await view.first().click();
  await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(650);
  await pickStandardScale(page, '1/8" = 1\'-0"');   // as a person sets it: the Scale chip's Standard scale list
  const scaled = await waitFor((a) => a.sheets.find((s) => s.sheet_id === fileName)?.units_per_px > 0, 'scale');
  assert.ok(Math.abs(scaled.sheets.find((s) => s.sheet_id === fileName).units_per_px - 1 / 18) < 1e-9, '1/8" = 1\'-0" is 18 px per foot at 2x');
  await page.waitForTimeout(400);

  // ── the roof: a field and two edges, then the Roofing quantities card ──
  const field = await draw('RF-FIELD', 'Rectangle', [[.2, .2], [.6, .5]], false);
  await draw('RF-EAVE', 'Linear', [[.2, .52], [.6, .52]]);
  await draw('RF-RAKE', 'Linear', [[.62, .2], [.62, .5]]);
  await activate('RF-FIELD');
  const card = page.locator('[data-trade-quantities="roofing"]');
  await card.waitFor({ timeout: 15000 });
  await shot('01-roofing-card-asks-for-pitch', card);
  assert.match(await card.innerText(), /pitch/i, 'without a pitch the card asks for one');
  await card.locator('input[name="trade-pitch"]').fill('6/12');
  await card.locator('input[name="trade-ice_eave_ft"]').fill('3');
  await card.locator('[data-trade-rows]').waitFor();
  await shot('02-roofing-card-figured', card);
  await card.getByRole('button', { name: 'Add to estimate' }).click();
  const withRows = await waitFor((a) => (a.conditions.find((c) => c.id === 'rf')?.buildup || []).some((r) => r.source?.row === 'drip_edge'), 'roof rows');
  const rows = Object.fromEntries(withRows.conditions.find((c) => c.id === 'rf').buildup.map((r) => [r.source?.row, r]));
  const eave = withRows.shapes.find((s) => s.condition_id === 'ea').computed.perimeter_lf;
  const rake = withRows.shapes.find((s) => s.condition_id === 'rk').computed.perimeter_lf;
  const near = (a, b, e = 0.011) => assert.ok(Math.abs(a - b) <= e, `${a} vs ${b}`);
  near(rows.drip_edge.manual_qty, +(eave + rake * Math.sqrt(1.25)).toFixed(2), 0.02);
  near(rows.starter.manual_qty, eave);
  near(rows.ice_water.manual_qty, +(eave * 3).toFixed(2), 0.02);
  report.roof = { field_sf: field.computed.area_sf, eave, rake, rows: Object.fromEntries(Object.entries(rows).map(([k, r]) => [k, r.manual_qty])) };
  await page.waitForTimeout(300);
  await shot('03-roofing-rows-added', card);
  await request('post', `/api/projects/${pid}/canvas/commit`, { data: {} });
  const model = await request('get', `/api/projects/${pid}/model`);
  const lines = (model.estimate_lines || []).filter((l) => l.finish_tag === 'RF-FIELD');
  report.roof.estimate_lines = lines.map((l) => [l.item, l.qty, l.unit]);
  assert.ok(lines.some((l) => l.item === 'Drip edge' && Math.abs(l.qty - rows.drip_edge.manual_qty) < 0.011), 'drip edge reaches the estimate');
  report.checks.push('roofing card rows reach the estimate');
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));
  if (STEP === 'roof') process.exit(0);

  // ── Rise / Drop legs on a branch run ──
  const run = await draw('E-BR', 'Linear', [[.2, .7], [.6, .7]]);
  const plan = run.computed.perimeter_lf;
  await activate('E-BR');
  await page.locator('input[name="condition-rise-ft"]').fill('2');
  await page.locator('input[name="condition-drop-ft"]').fill('8');
  const legs = await waitFor((a) => (a.shapes.find((s) => s.id === run.id)?.computed?.vertical_lf || 0) === 10, 'legs');
  const total = legs.shapes.find((s) => s.id === run.id).computed;
  near(total.perimeter_lf, plan + 10); near(total.plan_lf, plan);
  report.legs = total;
  await shot('04-rise-drop-condition-bar', page.locator('input[name="condition-drop-ft"]').locator('xpath=ancestor::div[2]'));
  report.checks.push('rise / drop re-flow the run');
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));

  // ── L x W on an area's readout (the hover label; the selected-shape card in layouts that show it) ──
  await page.keyboard.press('Escape');
  const stage = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
  await page.mouse.move(stage.x + stage.width * .4, stage.y + stage.height * .35);
  await page.mouse.move(stage.x + stage.width * .41, stage.y + stage.height * .36);
  const hover = page.locator('[data-shape-hover]');
  await hover.waitFor({ timeout: 10000 });
  report.lxw = await hover.innerText();
  assert.match(report.lxw, /L × W/);
  await shot('05-area-readout-l-x-w', page.locator('[data-presence-stage]').first());
  report.checks.push('an area reads L x W');
  await page.mouse.move(stage.x + stage.width * .4, stage.y + stage.height * .7);
  await page.mouse.move(stage.x + stage.width * .41, stage.y + stage.height * .7);
  await page.waitForTimeout(200);
  report.run_readout = await hover.innerText();
  assert.match(report.run_readout, /plan \+ .* rise\/drop/);
  report.checks.push('a run reads plan + legs');

  // ── {{qty}} in a note linked to a count condition ──
  for (const p of [[.7, .3], [.75, .3], [.8, .3]]) await draw('E-EM', 'Count', [p], false);
  const v1 = await ann();
  await request('put', `/api/projects/${pid}/canvas/annotations`, { data: { ...v1, base_rev: v1.rev, markups: [...(v1.markups || []),
    { id: 'mk_qty', type: 'text', sheet_id: fileName, at: [.7, .4], text: 'Install x{{qty}} emergency lights', condition_id: 'em' }] } });
  await page.reload(); await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(800);
  const note = page.locator('svg text', { hasText: 'Install x3 EA emergency lights' });
  await note.first().waitFor({ timeout: 10000 });
  assert.equal((await ann()).markups.find((m) => m.id === 'mk_qty').text, 'Install x{{qty}} emergency lights', 'the stored text keeps the template');
  await shot('06-note-live-qty');
  report.checks.push('{{qty}} note reads the live count; the stored text keeps the template');
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));

  // ── Copy text: box the title on the sheet, then the whole page (the page's own text layer, on demand) ──
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'More tools' }).first().click();
  await page.getByRole('button', { name: /Copy text/ }).first().click();
  const box2 = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
  const at = (x, y) => [box2.x + box2.width * x, box2.y + box2.height * y];
  await page.mouse.move(...at(.18, .19)); await page.mouse.down(); await page.mouse.move(...at(.35, .22)); await page.mouse.move(...at(.5, .225)); await page.mouse.up();
  const receipt = page.locator('[data-copy-receipt]');
  await receipt.waitFor({ timeout: 15000 });
  report.copy_box = await receipt.innerText();
  const clip = await page.evaluate(() => navigator.clipboard.readText()).catch(() => null);
  report.copy_clipboard = clip;
  assert.equal(clip, 'Maple Clinic - Synthetic A101');
  await shot('07-copy-text-box-receipt', receipt);
  await receipt.getByRole('button', { name: 'Copy page text' }).click();
  await page.waitForFunction(() => document.querySelector('[data-copy-receipt]')?.innerText.includes('whole page'), null, { timeout: 10000 });
  await shot('08-copy-text-page-receipt', receipt);
  report.checks.push('copy text: a box and the whole page, in reading order, onto the clipboard');
  await page.keyboard.press('Escape');
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));

  // ── .otprofile: export the company library, import a profile back ──
  await request('post', '/api/library/conditions', { data: { tag: 'RF-FIELD', trade: 'roofing', measure_kind: 'area', pitch_rise: 6, look: { color: '#c96442' } } });
  await page.goto(base + '/library'); await page.waitForLoadState('networkidle');
  await page.getByText('Conditions', { exact: true }).first().click();
  const exportBtn = page.locator('button[name="otprofile-export"]');
  await exportBtn.scrollIntoViewIfNeeded(); await exportBtn.waitFor({ timeout: 15000 });
  await shot('09-library-otprofile-buttons', exportBtn.locator('xpath=ancestor::*[contains(@class,"lib-conds")][1]'));
  const [download] = await Promise.all([page.waitForEvent('download'), exportBtn.click()]);
  const exported = JSON.parse(fs.readFileSync(await download.path(), 'utf8'));
  assert.equal(exported.schema, 'opentakeoff.profile.v1');
  assert.ok(exported.condition_templates.some((t) => t.finish_tag === 'RF-FIELD' && t.pitch_rise === 6));
  report.export_name = download.suggestedFilename();
  const incoming = { schema: 'opentakeoff.profile.v1', name: 'Fictional estimator', condition_templates: [{ finish_tag: 'E-HR', measure_kind: 'linear', rise_ft: 2, drop_ft: 8, color: '#8b5cf6' }],
    assembly_library: [{ id: 'x', name: 'Fictional glue-down', items: [{ name: 'Adhesive', unit: 'gal', per: 200, basis: 'area' }] }], material_library: [{ id: 'm', name: 'Fictional tile' }] };
  const file = path.join(evidence, 'fictional.otprofile'); fs.writeFileSync(file, JSON.stringify(incoming));
  page.once('dialog', (d) => d.accept());
  await page.locator('input[name="otprofile-file"]').setInputFiles(file);
  const confirm = page.getByRole('button', { name: /^Import, skip 1 unmatched$/ });   // the unmatched tile is skipped, by choice
  await confirm.waitFor({ timeout: 10000 });
  await shot('10-otprofile-import-preview', page.getByRole('dialog').first());
  await confirm.click();
  await page.getByText(/Profile imported/).first().waitFor({ timeout: 10000 });
  const lib = await request('get', '/api/library/conditions');
  const hr = lib.conditions.find((c) => c.tag === 'E-HR');
  assert.ok(hr && hr.trade === 'electrical' && hr.rise_ft === 2, 'the profile condition landed with its legs');
  await shot('11-otprofile-imported');
  report.checks.push('.otprofile exported and imported through the Library');
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));
} catch (e) {
  report.failed = String(e.stack || e);
  await shot('zz-failure').catch(() => {});
  fs.writeFileSync(path.join(evidence, 'trade-suites.json'), JSON.stringify(report, null, 1));
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser.close();
}
console.log(JSON.stringify({ checks: report.checks, errors, failed: report.failed ? 'yes' : 'no' }));
