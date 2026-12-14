// Restore from a backup, through Settings → AI & data (backend/workspace_restore.py), in a real browser.
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 node e2e/restore-backup.mjs
// A job is imported, the whole workspace downloaded (Download everything), the job deleted; the zip is then chosen in
// Settings: the preview names the job and what it holds, Restore brings it back exactly (estimate to the cent); choosing
// the zip again shows "you already have it", and "Restore as a copy" makes a second project and leaves the first alone.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const fx = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'backend', 'tests', 'fixtures', 'oss_import');
const evidence = process.env.OTP_E2E_EVIDENCE; if (evidence) fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1300, height: 1000 } });
const page = await context.newPage();
const errors = []; page.on('pageerror', (e) => errors.push(e.message));
const shot = (n) => evidence && page.screenshot({ path: path.join(evidence, n + '.png') });
const api = async (method, p, opts = {}) => { const r = await context.request[method](base + '/api' + p, opts); assert.ok(r.ok(), `${method} ${p}: ${r.status()} ${await r.text()}`); return r; };
try {
  await api('post', '/account/skip');
  const imp = await context.request.post(base + '/api/project-import/preview', { multipart: { files: { name: 'northside-office.otk', mimeType: 'application/zip', buffer: fs.readFileSync(path.join(fx, 'northside-office.otk')) } } });
  const token = (await imp.json()).token;
  const made = (await (await api('post', '/project-import/commit', { data: { token } })).json()).projects[0];
  const pid = made.project_id;
  const total = async (id) => (await (await api('get', `/projects/${id}/priced-estimate`)).json()).totals.bid_total;
  assert.equal(await total(pid), 12761.67);
  const zip = path.join(os.tmpdir(), `otp-restore-${Date.now()}.zip`);
  fs.writeFileSync(zip, await (await api('get', '/workspace/export')).body());
  await api('delete', `/projects/${pid}`);
  assert.equal((await (await api('get', '/projects')).json()).length, 0, 'the job is gone');

  const choose = async () => {
    await page.goto(base + '/settings');
    await page.locator('nav, aside').getByText('AI & data', { exact: true }).last().click();
    await page.locator('[data-restore-file]').setInputFiles(zip);
    await page.locator('[data-restore-review]').waitFor({ timeout: 60000 });
  };
  // A verified but excluded legacy file must be visible before the user decides to restore.
  execFileSync(process.env.OTP_PYTHON || (process.platform === 'win32' ? 'python' : 'python3'), ['-c', `
import sys, zipfile, json, hashlib
with zipfile.ZipFile(sys.argv[1]) as z:
    entries = {p: z.read(p) for p in z.namelist()}
m = json.loads(entries["manifest.json"])
name, payload = "Bids/Secrets/quote.pdf", b"fictional"
m["files"].append({"path": name, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
m["file_count"] += 1
m["byte_count"] += len(payload)
entries["workspace/" + name] = payload
entries["manifest.json"] = json.dumps(m).encode()
with zipfile.ZipFile(sys.argv[1], "w") as z:
    for p, data in entries.items():
        z.writestr(p, data)
`, zip]);
  await choose();
  const review = page.locator('[data-restore-review]');
  await review.locator('[data-restore-skipped]').getByText('Bids/Secrets/quote.pdf').waitFor();
  if (evidence) await review.screenshot({ path: path.join(evidence, 'skipped-files.png') });
  const row = page.locator(`[data-restore-project="${pid}"]`);
  await row.getByText('Northside Office Fit-out').waitFor();
  assert.equal(await row.getByText('you already have it').count(), 0);
  await shot('1-restore-preview');
  await page.locator('[data-restore-commit]').click();
  await page.locator('[data-restore-done]').getByText(/Northside Office Fit-out/).waitFor({ timeout: 60000 });
  await page.locator('[data-restore-done]').getByText(/— restored/).first().waitFor();
  await shot('2-restored');
  assert.equal(await total(pid), 12761.67, 'the estimate came back to the cent');
  const ann = await (await api('get', `/projects/${pid}/canvas/annotations`)).json();
  assert.equal(ann.shapes.length, 17);

  // again: now the job exists; it is skipped by default and can be restored as a copy
  await choose();
  const again = page.locator(`[data-restore-project="${pid}"]`);
  await again.getByText('you already have it').waitFor();
  assert.equal(await again.locator('select').inputValue(), 'skip');
  await again.locator('select').selectOption('copy');
  await shot('3-restore-as-copy');
  await page.locator('[data-restore-commit]').click();
  await page.locator('[data-restore-done]').getByText(/restored copy\)/).waitFor({ timeout: 60000 });
  const projects = await (await api('get', '/projects')).json();
  assert.deepEqual(projects.map((p) => p.name).sort(), ['Northside Office Fit-out', 'Northside Office Fit-out (restored copy)']);
  const copy = projects.find((p) => p.name.endsWith('(restored copy)'));
  assert.notEqual(copy.id, pid);
  assert.equal(await total(copy.id), 12761.67);
  assert.equal(await total(pid), 12761.67, 'the original is untouched');
  assert.deepEqual(errors, [], 'no page errors');
  console.log('OK: backup previewed, job restored exactly ($12,761.67), second restore skipped by default and made a copy beside it');
} finally {
  await browser.close();
}
