// Run only against a disposable local tenant bootstrapped by e2e/bootstrap.py.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Local disposable tenant only');
const seatsFile = process.env.OTP_E2E_SEATS_FILE;
assert(seatsFile, 'Set OTP_E2E_SEATS_FILE');
const root = path.dirname(seatsFile), seat = JSON.parse(fs.readFileSync(seatsFile))[0];
const pdf = process.env.OTP_E2E_PDF || path.join(root, 'A101.pdf');
const evidence = process.env.OTP_E2E_EVIDENCE || root;
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage(), errors = [], ids = [], templates = [];
page.on('pageerror', e => errors.push(e.message));
const runTag = Date.now().toString(36); // a fresh row each run: a re-run would otherwise find nothing new to commit
const get = async url => { const r = await context.request.get(base + url); assert(r.ok(), await r.text()); return r.json(); };
try {
  await page.goto(base); await page.getByLabel('Work email').fill(seat.email); await page.getByLabel('Password', { exact: true }).fill(seat.password);
  await page.getByRole('checkbox').check(); await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.getByRole('link', { name: 'Projects', exact: true }).first().waitFor(); await context.storageState({ path: path.join(root, 'session.json') });
  await page.goto(base + '/library?tab=cost_items'); await page.keyboard.press('Escape');
  // The price-list import is the five-step wizard (Source → Columns → Check → Dry run → Done); nothing saves before Commit.
  await page.getByRole('button', { name: /^Import (your )?price list$/ }).first().click();
  const dialog = page.getByRole('dialog', { name: 'Import your price list' }); await dialog.waitFor();
  await dialog.getByLabel('Price list file', { exact: true }).setInputFiles({ name: 'custom.csv', mimeType: 'text/csv', buffer: Buffer.from(`Description,UOM,Purchase Price\nFictional recovery tile ${runTag},sf,2\n`) });
  const readColumns = dialog.getByRole('button', { name: 'Read the columns', exact: true }), nameColumn = dialog.getByLabel('Column for Name / description', { exact: true });
  await readColumns.or(nameColumn).first().waitFor(); if (await readColumns.isVisible()) await readColumns.click(); await nameColumn.waitFor();
  await nameColumn.selectOption(''); // unmapped name: the import cannot proceed
  assert(await dialog.getByRole('button', { name: 'Check the rows', exact: true }).isDisabled());
  for (const [label, column] of [['Name / description', 'Description'], ['Unit', 'UOM'], ['Unit price (one price)', 'Purchase Price']]) await dialog.getByLabel(`Column for ${label}`, { exact: true }).selectOption(column);
  await dialog.getByRole('button', { name: 'Check the rows', exact: true }).click();
  const seeDry = dialog.getByRole('button', { name: 'See the dry run', exact: true }), commitBtn = dialog.getByRole('button', { name: 'Commit import', exact: true });
  await seeDry.or(commitBtn).first().waitFor(); if (await seeDry.isVisible()) await seeDry.click();
  await commitBtn.waitFor(); assert(!(await commitBtn.isDisabled()));
  await page.screenshot({ path: path.join(evidence, 'cost-mapping.png') }); await commitBtn.click();
  await dialog.getByText('Saved to your library.', { exact: true }).waitFor();
  await dialog.locator('footer').getByRole('button', { name: 'Done', exact: true }).click(); await dialog.waitFor({ state: 'hidden' });
  assert((await get('/api/library/costbook')).items.some(row => row.name === `Fictional recovery tile ${runTag}` && row.unit_cost === 2));
  await page.goto(base + '/projects/new?form=full'); await page.getByLabel('Project name', { exact: true }).fill('Fictional recovery project');
  // Trades are chips: General takeoff is in the bid by default; another trade is added by name.
  const trades = page.getByRole('list', { name: 'Trades in this bid' });
  await trades.getByText('General takeoff', { exact: true }).waitFor();
  await page.getByRole('button', { name: '+ Add trade', exact: true }).click();
  await page.getByLabel('Another trade', { exact: true }).fill('paint'); await page.locator('.ot-trade-add').getByRole('button', { name: 'Add', exact: true }).click();
  await trades.getByText('paint', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Add plan files' }).locator('input[type=file]').setInputFiles(process.env.OTP_E2E_IMAGE ? [pdf, process.env.OTP_E2E_IMAGE] : pdf);
  page.on('response', async r => { if (r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/projects' && r.ok()) ids.push((await r.json()).id); });
  await page.route('**/api/projects/*/upload-chunk', r => r.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Fictional interrupted upload' }) }));
  await page.getByRole('button', { name: 'Create project and upload', exact: true }).click(); await page.getByText(/Fictional interrupted upload\. /).waitFor();
  assert.equal(ids.length, 1); await page.screenshot({ path: path.join(evidence, 'upload-recovery.png') });
  // The created project's details and trades are locked while its upload is resumed (no second project).
  assert(await page.getByLabel('Project name', { exact: true }).isDisabled());
  assert.equal(await page.getByRole('button', { name: '+ Add trade', exact: true }).count(), 0);
  assert.equal(await page.getByRole('button', { name: /from this bid$/ }).count(), 0);
  await page.unroute('**/api/projects/*/upload-chunk'); await page.getByRole('button', { name: /^(Continue|Retry) upload$/ }).click();
  await page.waitForURL(base + '/projects/' + ids[0]); assert.equal(ids.length, 1);
  const recovered = await get('/api/projects/' + ids[0]);
  assert.equal(recovered.source_files.length, process.env.OTP_E2E_IMAGE ? 2 : 1);
  assert(recovered.work_packages.some(p => p.id === 'general' && p.trade === 'general'));
  const paint = recovered.work_packages.find(p => p.trade === 'paint'); assert(paint, 'the added trade is a work package');
  // new takeoff goes to the job's own trade, not General (frontend/src/lib/projectPackages.js defaultActivePackageId)
  assert.equal(recovered.active_work_package_id, paint.id);
  const template = await context.request.post(base + '/api/library/templates/estimate', { data: { name: 'Fictional browser mobilization', items: [{ name: 'Mobilization', qty: 1, unit: 'ls', unit_cost: 50 }] } });
  assert(template.ok(), await template.text()); const tid = (await template.json()).id; templates.push(tid);
  await context.request.put(base + `/api/projects/${ids[0]}/library`, { data: { estimate: tid } });
  // the template picker is on the Estimate stage (its empty state: "Or start from a company template")
  await page.goto(base + `/projects/${ids[0]}#estimate`); await page.reload();   // a hash-only goto keeps the old library choice
  await page.getByRole('button', { name: 'Apply template…', exact: true }).click();
  const apply = page.getByRole('dialog', { name: 'Apply estimate template' }); await apply.waitFor();
  await apply.getByRole('button', { name: 'Apply to this estimate', exact: true }).click(); await apply.waitFor({ state: 'hidden' });
  const model = await get(`/api/projects/${ids[0]}/model`); assert.equal(model.addons[0].unit_cost, 50);
  await page.screenshot({ path: path.join(evidence, 'starter-estimate.png') });
  await page.goto(base + '/library?tab=estimate');
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Export template', exact: true }).click()]);
  const file = path.join(root, 'roundtrip.json'); await download.saveAs(file); const packet = JSON.parse(fs.readFileSync(file)); packet.template.name = 'Fictional browser imported defaults'; fs.writeFileSync(file, JSON.stringify(packet));
  const before = (await get('/api/library/templates/estimate')).templates.length;
  await page.getByLabel('Import estimate template', { exact: true }).setInputFiles(file);
  const transfer = page.getByRole('dialog', { name: 'Import template', exact: true }); await transfer.waitFor();
  assert.equal((await get('/api/library/templates/estimate')).templates.length, before);
  await transfer.getByRole('button', { name: 'Import as a new template', exact: true }).click(); await transfer.waitFor({ state: 'hidden' });
  const imported = (await get('/api/library/templates/estimate')).templates.find(t => t.name === packet.template.name); assert(imported); templates.push(imported.id);
  await page.screenshot({ path: path.join(evidence, 'template-import.png') });
  assert.deepEqual(errors, []); console.log('MVP setup: cost mapping, same-project retry, first estimate and template exchange passed');
} catch (e) { await page.screenshot({ path: path.join(evidence, 'failure.png') }); console.error((await page.locator('body').innerText()).slice(-3000)); throw e; }
finally { for (const id of ids) await context.request.delete(base + '/api/projects/' + id); for (const id of templates) await context.request.delete(base + '/api/library/templates/estimate/' + id); await browser.close(); }
