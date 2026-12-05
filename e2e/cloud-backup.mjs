// Cloud Backup (the paid add-on), in a real browser against the fake Kentucky AI platform (backend/tests/fake_ka_platform.py).
//   python backend/tests/fake_ka_platform.py --port 8766 --user pat &
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8767 OTP_E2E_PLATFORM=http://127.0.0.1:8766 node e2e/cloud-backup.mjs
// Signed out and without the extension: offered ("Cloud Backup is a paid add-on"), and the platform is called for nothing.
// With it: Back up now uploads, the card shows the last backup, size and space used against the quota; an outage or a refused payment say so in words and Back up now works again once cleared; over the included space it uploads and the usage says what it adds; Restore offers a source picker (a file or Cloud
// Backup), and restoring from Cloud Backup brings a deleted job back with its estimate to the cent, never overwriting.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8767';
const platform = process.env.OTP_E2E_PLATFORM || 'http://127.0.0.1:8766';
for (const u of [base, platform]) if (!['127.0.0.1', 'localhost'].includes(new URL(u).hostname)) throw new Error('Run this synthetic test against local servers.');
const fx = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'backend', 'tests', 'fixtures', 'oss_import');
const evidence = process.env.OTP_E2E_EVIDENCE; if (evidence) fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1300, height: 1100 } });
const page = await context.newPage();
const errors = []; page.on('pageerror', (e) => errors.push(e.message));
const shot = (n) => evidence && page.screenshot({ path: path.join(evidence, n + '.png'), fullPage: true });
const api = async (method, p, opts = {}) => { const r = await context.request[method](base + '/api' + p, opts); assert.ok(r.ok(), `${method} ${p}: ${r.status()} ${await r.text()}`); return r; };
const fake = async (q = '') => (await context.request.get(`${platform}/__test/backup?${q}`)).json();
const settings = async () => {
  await page.goto(base + '/settings');
  await page.locator('nav, aside').getByText('AI & data', { exact: true }).last().click();
  await page.locator('#set-cloud-backup').waitFor({ timeout: 30000 });
};
const total = async (id) => (await (await api('get', `/projects/${id}/priced-estimate`)).json()).totals.bid_total;
try {
  await fake('extension=off');
  await api('post', '/account/skip');

  // signed out: offered, nothing sent
  await settings();
  await page.locator('[data-cloud-backup-locked]').getByText(/Cloud Backup is a paid add-on/).waitFor();
  await page.locator('[data-paid-feature-locked=cloud_backup]').getByText('Sign in to Kentucky AI').first().waitFor();
  await shot('1-offered-signed-out');
  assert.deepEqual((await fake()).calls, [], 'the platform was not called for any backup');

  await context.request.get(`${platform}/__test/user?name=olive&allow=1`);   // the company owner, on the beta list: owners/admins see and restore backups
  // sign in (the platform's authorize page), still without the extension: "Add Cloud Backup"
  const terms = await (await api('get', '/account/terms')).json();    // the Terms box (ka_terms.py) comes before sign-in
  await api('post', '/account/terms/accept', { data: { terms_version: terms.terms_version, privacy_version: terms.privacy_version } });
  const start = await (await api('post', '/account/start', { data: { intent: 'signin' } })).json();
  await page.goto(start.authorize_url);
  await page.locator('#continue').click();
  await page.waitForURL((u) => u.origin === new URL(base).origin, { timeout: 30000 });
  await settings();
  await page.locator('[data-paid-feature-locked=cloud_backup]').getByText('Add Cloud Backup').first().waitFor({ timeout: 30000 });
  await page.locator('[data-cloud-backup-locked]').waitFor();
  assert.deepEqual((await fake()).calls, [], 'signed in without the add-on: still nothing sent');
  // the Restore source picker offers Cloud Backup as locked, a file stays available
  await page.locator('[data-restore-source=cloud]').check();
  await page.locator('[data-restore-cloud-locked]').getByText(/Cloud Backup is a paid add-on/).first().waitFor();
  await shot('2-locked-signed-in');

  // add the extension: the card turns on after "Check again" / a reload
  await fake('extension=on');
  await context.request.post(`${base}/api/kentucky/refresh`).catch(() => {});
  const imp = await context.request.post(base + '/api/project-import/preview', { multipart: { files: { name: 'northside-office.otk', mimeType: 'application/zip', buffer: fs.readFileSync(path.join(fx, 'northside-office.otk')) } } });
  const made = (await (await api('post', '/project-import/commit', { data: { token: (await imp.json()).token } })).json()).projects[0];
  const pid = made.project_id;
  assert.equal(await total(pid), 12761.67);
  await context.request.get(`${base}/api/account`, { params: { refresh: 'true' } });
  await settings();
  await page.locator('[data-cloud-backup-run]').waitFor({ timeout: 30000 });
  await page.locator('[data-cloud-backup-status]').getByText(/First backup runs tonight/).waitFor();
  await shot('3-on-before-first-backup');

  // an outage: the failure is shown in words, and nothing is lost
  await fake('fail_after=0');
  await page.locator('[data-cloud-backup-run]').click();
  await page.locator('[data-cloud-backup-error=unreachable]').waitFor({ timeout: 60000 });
  await page.getByText(/carry on where it stopped/).waitFor();
  await page.locator('[data-cloud-backup-status]').getByText(/did not finish/).waitFor();
  await shot('4-outage');
  await fake('fail_after=none');
  await page.locator('[data-cloud-backup-run]').click();
  await page.locator('[data-cloud-backup-status]').getByText(/Last backup/).waitFor({ timeout: 60000 });
  await page.locator('[data-cloud-backup-last]').getByText(/checked against its checksum/).waitFor();
  await page.locator('[data-cloud-backup-usage]').getByText(/of 50\.0 GB used/).waitFor();
  assert.equal((await fake()).backups, 1);
  await shot('5-backed-up');

  // there is no full account: over the included space is billed, so it uploads and the usage says what it adds
  await fake('quota=1024');
  await page.locator('[data-cloud-backup-run]').click();
  await page.locator('[data-cloud-backup-over]').getByText(/billed \$1 per extra 25 GB/).waitFor({ timeout: 60000 });
  await page.getByText(/Nothing is refused/).waitFor();
  assert.equal((await fake()).backups, 2, 'the backup was accepted over the included space');
  await shot('6-over-included');
  await fake(`quota=${50 * 1024 ** 3}`);
  // a refused payment: said in words, tomorrow night; Back up now tries again at once
  await fake('refuse=spend_limit');
  await page.locator('[data-cloud-backup-run]').click();
  await page.locator('[data-cloud-backup-error=spend_limit]').waitFor({ timeout: 60000 });
  await page.getByText(/monthly spend limit/).waitFor();
  await shot('6b-spend-limit');
  await fake('refuse=none');
  await page.locator('[data-cloud-backup-run]').click();
  await page.locator('[data-cloud-backup-status]').getByText(/Last backup/).waitFor({ timeout: 60000 });
  assert.equal((await fake()).backups, 3);

  // restore from Cloud Backup: a source picker, the same preview, never overwriting; a deleted job comes back to the cent
  await api('delete', `/projects/${pid}`);
  await settings();
  await page.locator('[data-restore-source=cloud]').check();
  await page.locator('[data-restore-cloud-pick]').waitFor();
  await page.locator('[data-restore-cloud-pick]').selectOption({ index: 1 });
  await page.locator('[data-restore-cloud-use]').click();
  const review = page.locator('[data-restore-review]');
  await review.waitFor({ timeout: 60000 });
  await review.getByText(/From Cloud Backup/).waitFor();
  const row = page.locator(`[data-restore-project="${pid}"]`);
  await row.getByText('Northside Office Fit-out').waitFor();
  assert.equal(await row.getByText('you already have it').count(), 0);
  await shot('7-restore-preview-cloud');
  await page.locator('[data-restore-commit]').click();
  await page.locator('[data-restore-done]').getByText(/— restored/).first().waitFor({ timeout: 60000 });
  assert.equal(await total(pid), 12761.67, 'the estimate came back to the cent');
  assert.equal((await (await api('get', `/projects/${pid}/canvas/annotations`)).json()).shapes.length, 17);
  // again: it exists now, so it is skipped by default and can be restored as a copy
  await settings();
  await page.locator('[data-restore-source=cloud]').check();
  await page.locator('[data-restore-cloud-pick]').selectOption({ index: 1 });
  await page.locator('[data-restore-cloud-use]').click();
  const again = page.locator(`[data-restore-project="${pid}"]`);
  await again.getByText('you already have it').waitFor({ timeout: 60000 });
  assert.equal(await again.locator('select').inputValue(), 'skip');
  // cancelled: the grace period lists and downloads only; no Back up now; restore still works; the deadline is said
  await fake('extension=read_only');
  await context.request.post(`${base}/api/kentucky/refresh`).catch(() => {});
  await settings();
  await page.locator('[data-cloud-backup-readonly]').waitFor({ timeout: 30000 });
  await page.getByText(/Your Cloud Backup was cancelled\. Download your backups before 2026-12-20/).waitFor();
  assert.equal(await page.locator('[data-cloud-backup-run]').count(), 0, 'no Back up now while cancelled');
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 60000 }), page.locator('[data-cloud-backup-download]').first().click()]);
  assert.ok(fs.statSync(await dl.path()).size > 1000, 'a backup downloads while cancelled');
  await shot('8-read-only');
  assert.deepEqual(errors, [], 'no page errors');
  console.log('OK: offered when off (nothing sent), Back up now, outage, over-the-included-space and refused-payment messages, restore from Cloud Backup to the cent');
} finally {
  await browser.close();
}
