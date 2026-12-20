// The New project page names each plan file the server would not store, and why, and the rest still land.
// Local-mode server (OTP_LOCAL=1, fresh SPLINE_WORKSPACE):  OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=<a real PDF> node e2e/new-project-refused-files.mjs
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
// A damaged "PDF" (cut off) is dropped between two good plans. The server refuses it in words (an upload of only that file
// is a 422; main._pdf_problem); the page says "Not stored: damaged.pdf — …cut off or damaged…", keeps the project open
// for reading, and both good plans are in the project. Before integration 2026-11-20 the 422 stopped the run at the bad file
// with "Upload failed … Retry upload" and the plan after it was never sent.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['127.0.0.1', 'localhost'].includes(new URL(base).hostname), 'Use a disposable local server');
const good = fs.readFileSync(process.env.OTP_E2E_PDF);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'np-refused-'));
const files = [['A101.pdf', good], ['damaged.pdf', good.subarray(0, 300)], ['A102.pdf', Buffer.concat([good, Buffer.from('\n% second copy\n')])]]
  .map(([name, bytes]) => { const p = path.join(dir, name); fs.writeFileSync(p, bytes); return p; });
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
try {
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const errors = []; page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/projects/new?form=full`);
  const firstRun = page.getByTestId('first-run');
  if (await firstRun.waitFor({ timeout: 4000 }).then(() => true, () => false)) await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
  await page.getByLabel('Project name').fill('Fictional refused-file job');
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Add plan files' }).click();
  await (await chooser).setFiles(files);
  await page.getByRole('button', { name: /Create project and upload/ }).click();
  const notice = page.getByText(/some files were left out/);
  await notice.waitFor({ timeout: 120000 });
  const text = await notice.locator('xpath=..').innerText();
  assert.match(text, /Not stored: damaged\.pdf — this PDF is cut off or damaged/, text);
  assert.doesNotMatch(text, /A101\.pdf —|A102\.pdf —/, text);
  assert.equal(await page.getByText(/Upload failed/).count(), 0, 'no "Upload failed" for a file the server refused in words');
  const projects = await (await page.request.get(`${base}/api/projects`)).json();
  const job = (projects.projects || projects).find((p) => p.name === 'Fictional refused-file job');
  const record = await (await page.request.get(`${base}/api/projects/${job.id}`)).json();
  assert.deepEqual((record.source_files || []).map((f) => f.name).sort(), ['A101.pdf', 'A102.pdf'], JSON.stringify(record.source_files));
  assert.deepEqual(errors, []);
  console.log('OK: the page named damaged.pdf and why; A101.pdf and A102.pdf are in the project');
} finally {
  await browser.close();
  fs.rmSync(dir, { recursive: true, force: true });
}
