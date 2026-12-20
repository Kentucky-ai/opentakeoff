// New-project upload controls and partial-upload recovery using real local PDFs.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8016';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(12000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'upload-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'upload-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
async function pick(files) {
  const choosing = page.waitForEvent('filechooser'); await hit(page.getByRole('button', { name: 'Add plan files', exact: true }), 'Browse plan files'); await (await choosing).setFiles(files);
}
try {
  await run('new-project validation rejects unsupported plans and allows removal', async () => {
    await page.goto(base + '/projects/new?form=full');
    await hit(page.getByRole('button', { name: 'Create project', exact: true }), 'Create unnamed project');
    await page.getByText('Give the project a name.', { exact: true }).waitFor();
    await pick([{ name: 'unsupported.dwg', mimeType: 'application/octet-stream', buffer: Buffer.from('fictional unsupported format') }, { name: 'A-plan.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) }]);
    await page.getByText('unsupported.dwg', { exact: true }).waitFor();
    assert.equal(await page.locator('#np-name').inputValue(), 'A plan');
    await hit(page.getByRole('button', { name: 'Remove A-plan.pdf', exact: true }), 'Remove selected plan');
    assert.equal(await page.getByLabel('Files to upload', { exact: true }).count(), 0);
    await hit(page.getByRole('button', { name: 'Cancel', exact: true }), 'Cancel new project'); await page.waitForURL(base + '/');
  });
  await run('partial upload retries the failed file in the same project', async () => {
    await page.goto(base + '/projects/new?form=full');
    const name = 'Fictional upload recovery'; await page.locator('#np-name').fill(name);
    await pick([
      { name: 'A-plan.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) },
      { name: 'B-schedule.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-finish-schedule.pdf', import.meta.url)) },
    ]);
    let fail = true, created = [], fileCalls = [];
    const response = async r => { if (r.url() === base + '/api/projects' && r.request().method() === 'POST' && r.ok()) created.push((await r.json()).id); };
    page.on('response', response);
    await page.route('**/upload-chunk', async route => {
      const body = route.request().postDataBuffer().toString('latin1');
      const file = body.includes('B-schedule.pdf') ? 'B' : 'A'; fileCalls.push(file);
      if (fail && file === 'B') return route.fulfill({ status: 503, json: { detail: 'Fictional second file unavailable' } });
      return route.continue();
    });
    await hit(page.getByRole('button', { name: 'Create project and upload', exact: true }), 'Create project and upload');
    await page.getByText(/Fictional second file unavailable/).waitFor();
    assert.equal(created.length, 1); assert(await page.locator('#np-name').isDisabled());
    const pid = created[0]; assert((await page.getByRole('link', { name: 'Open the project', exact: true }).getAttribute('href')).endsWith(pid));
    assert.equal(fileCalls.filter(x => x === 'A').length, 1);
    fail = false;
    await hit(page.getByRole('button', { name: /^(Continue|Retry) upload$/ }), 'Retry remaining upload');
    await page.waitForURL(base + '/projects/' + pid);
    assert.equal(created.length, 1); assert.equal(fileCalls.filter(x => x === 'A').length, 1);
    const sheets = await context.request.get(base + `/api/projects/${pid}/canvas/sheets`); assert(sheets.ok());
    const body = await sheets.text(); assert(body.includes('A-plan.pdf') && body.includes('B-schedule.pdf'));
    await page.unroute('**/upload-chunk'); page.off('response', response);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'upload-recovery.png'), fullPage: true });
} finally { await browser.close(); }
