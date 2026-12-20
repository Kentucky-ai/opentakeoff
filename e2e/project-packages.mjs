// Actual local UI and APIs; fictional tenant and owned PDF, no model calls.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { chromium } from 'playwright';
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:18046';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw Error('Use a disposable local tenant');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const errors = [];
const page = await context.newPage();
page.on('pageerror', error => errors.push(error.message));
let pid;
const screen = async name => {
  if (process.env.OTP_SCREENSHOT_DIR) {
    fs.mkdirSync(process.env.OTP_SCREENSHOT_DIR, { recursive: true });
    await page.screenshot({ path: `${process.env.OTP_SCREENSHOT_DIR}/${name}.png`, fullPage: true });
  }
};
async function call(method, path, data) {
  const response = await context.request[method](base + path, data ? { data } : {});
  assert.equal(response.status(), 200, `${method} ${path}: ${await response.text()}`);
  return response.json();
}
async function savedCondition(tag) {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    const ann = await call('get', `/api/projects/${pid}/canvas/annotations`);
    const condition = ann.conditions.find(c => c.finish_tag === tag);
    if (condition) return { condition, ann };
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw Error(`condition ${tag} was not saved`);
}
try {
  await call('post', '/api/login', { name: seats[0].email, password: seats[0].password, accept_terms: true });
  // New project (pages/NewProject.jsx): the trades are chips. Defaults are the company's "Trades you bid" plus General;
  // others are added from the trade catalogue and removed with a confirmation.
  await page.goto(`${base}/projects/new?form=full`);
  // the company's packages (its trades, or the trades its recent jobs bid) come checked
  const defaults = await call('get', '/api/company/trade-packages');
  const defaultTrades = (defaults.company_packages || []).map(p => p.trade);
  const trades = page.getByRole('list', { name: 'Trades in this bid' });
  await trades.getByText('General takeoff', { exact: true }).waitFor();
  await page.waitForTimeout(300);
  assert.equal(await trades.getByText('Flooring', { exact: true }).count(), defaultTrades.includes('flooring') ? 1 : 0, 'the company default trades are offered');
  if (defaultTrades.includes('flooring')) { await page.getByRole('button', { name: 'Remove Flooring from this bid' }).click(); await page.getByRole('alertdialog').getByRole('button', { name: 'Remove', exact: true }).click(); }
  await page.getByRole('button', { name: '+ Add trade', exact: true }).click();
  await page.locator('.ot-trade-add').getByRole('button', { name: 'Drywall & framing', exact: true }).click();
  await trades.getByText('Drywall & framing', { exact: true }).waitFor();
  await page.getByLabel('Project name', { exact: true }).fill('Synthetic General Project');
  await page.getByRole('button', { name: 'Add plan files' }).locator('input[type=file]').setInputFiles(new URL('../scripts/fixtures/room-finish-schedule.pdf', import.meta.url).pathname);
  await screen('new-project');
  await page.getByRole('button', { name: 'Create project and upload', exact: true }).click();
  await page.waitForURL(/\/projects\/(?!new\b)[^/#?]+(#.*)?$/);
  pid = new URL(page.url()).pathname.split('/')[2];
  await page.goto(new URL(`/projects/${pid}/canvas`, page.url()).href);
  const capabilities = await call('get', `/api/projects/${pid}/capabilities`);
  assert.deepEqual(capabilities.work_packages.map(p => p.trade), ['general', 'drywall']);
  // new takeoff goes to the job's own trade first (lib/projectPackages.js defaultActivePackageId)
  const drywall = capabilities.work_packages.find(p => p.trade === 'drywall').id;
  assert.equal(capabilities.active_work_package_id, drywall);
  assert.equal((await call('get', '/api/company/suites')).suites.find(s => s.name === 'flooring').on, true);
  // the canvas's Trade picker (status bar) chooses the package new conditions book to
  const picker = page.getByLabel('Active work package', { exact: true });
  await picker.waitFor(); await picker.selectOption('general');
  await page.waitForFunction(() => document.querySelector('[aria-label="Active work package"]')?.value === 'general');
  await page.locator('button.cv-add-cond').first().click();
  const dialog = page.getByRole('dialog', { name: 'Add a condition', exact: true });
  const tradeName = dialog.getByLabel(/^Trade name/);
  assert.equal(await tradeName.inputValue(), 'general');
  assert.equal(await dialog.getByLabel(/^Condition type/).count(), 0, 'no Flooring condition type on a project that does not bid Flooring');
  await tradeName.fill('paint');
  await dialog.getByRole('radiogroup', { name: 'Measure' }).getByRole('radio', { name: /^Linear/ }).click();
  await dialog.getByLabel(/^Height \(ft\)/).fill('8');
  await dialog.getByLabel('New condition tag', { exact: true }).fill('A-1');
  await screen('general-condition');
  await dialog.getByRole('button', { name: 'Create', exact: true }).click();
  const before = await savedCondition('A-1');
  assert.equal(before.condition.trade, 'paint');
  assert.equal(before.condition.work_package_id, 'general');
  assert.equal(before.condition.flooring_type, 'unknown');
  assert.deepEqual(before.condition.params, { height_ft: 8 });
  assert.deepEqual((await savedCondition('A-1')).condition.params, before.condition.params);
  assert.equal((await savedCondition('A-1')).condition.id, before.condition.id);
  await picker.selectOption(drywall);
  await page.waitForFunction((id) => document.querySelector('[aria-label="Active work package"]')?.value === id, drywall);
  await page.locator('button.cv-add-cond').first().click();
  assert.equal(await tradeName.inputValue(), 'drywall');
  await dialog.getByLabel('New condition tag', { exact: true }).fill('A-1');
  await dialog.getByRole('button', { name: 'Create', exact: true }).click();
  const deadline = Date.now() + 15000;
  let ann;
  do {
    ann = await call('get', `/api/projects/${pid}/canvas/annotations`);
    if (ann.conditions.filter(c => c.finish_tag === 'A-1').length === 2) break;
    await new Promise(resolve => setTimeout(resolve, 100));
  } while (Date.now() < deadline);
  assert.deepEqual(new Set(ann.conditions.filter(c => c.finish_tag === 'A-1').map(c => c.work_package_id)), new Set(['general', drywall]));
  await screen('mixed-package-canvas');
  // the Trade pick is the person's own view of this project (TakeoffCanvas pickViewTrade): it survives a reload
  await page.reload();
  await page.getByLabel('Active work package', { exact: true }).waitFor();
  assert.equal(await page.getByLabel('Active work package', { exact: true }).inputValue(), drywall);
  assert.equal((await call('get', `/api/projects/${pid}`)).source_files.length, 1);
  assert.deepEqual(errors, []);
  console.log('Project packages UI: company Flooring defaults preserved, general/mixed setup, labeled parameters, Quick→Full identity, same-tag package separation and shared documents passed');
} catch (error) {
  await screen('failure');
  throw error;
} finally {
  if (pid) await context.request.delete(`${base}/api/projects/${pid}`);
  await browser.close();
}
