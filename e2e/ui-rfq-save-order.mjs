// Holds actual local HTTP writes to verify that a tab's own saves stay ordered.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const root = process.env.OTP_UI_ROOT;
assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
let release;
try {
  const context = await browser.newContext({ storageState: path.join(root, 'session.json') });
  const page = await context.newPage();
  await page.goto(`${base}/projects/${pid}#purchasing/rfq`); // Purchasing › Vendor quotes
  await page.getByRole('button', { name: /^(Build requests|Rebuild)$/ }).click();
  const card = page.locator('.spline-rfq-card').first();
  await card.waitFor();
  await card.getByRole('button', { name: 'Edit', exact: true }).click();
  let firstSeen, secondSeen, firstDone, secondDone, writes = 0;
  const statuses = [];
  const firstStarted = new Promise(resolve => { firstSeen = resolve; });
  const secondStarted = new Promise(resolve => { secondSeen = resolve; });
  const firstReturned = new Promise(resolve => { firstDone = resolve; });
  const secondReturned = new Promise(resolve => { secondDone = resolve; });
  const gate = new Promise(resolve => { release = resolve; });
  await page.route('**/api/projects/*/rfq', async route => {
    if (route.request().method() !== 'PATCH') return route.continue();
    const ordinal = ++writes;
    if (ordinal === 1) { firstSeen(); await gate; }
    if (ordinal === 2) secondSeen();
    const response = await route.fetch();
    statuses.push({ ordinal, status: response.status() });
    await route.fulfill({ response });
    if (ordinal === 1) firstDone();
    if (ordinal === 2) secondDone();
  });
  const subject = card.getByLabel('RFQ subject');
  await subject.fill('Fictional older subject');
  await Promise.race([firstStarted, new Promise((_, reject) => setTimeout(() => reject(Error('No first save')), 5000))]);
  await subject.fill('Fictional newest subject');
  const overlapped = await Promise.race([secondStarted.then(() => true), new Promise(resolve => setTimeout(() => resolve(false), 1500))]);
  if (process.env.OTP_RFQ_EXPECT_CONFLICT === '1') {
    assert(overlapped, 'Baseline reproducer must observe concurrent writes');
    await secondReturned;
  } else assert.equal(overlapped, false, 'Do not send the newer write while the older write is held');
  release();
  await firstReturned;
  await secondReturned;
  const response = await context.request.get(`${base}/api/projects/${pid}/model`);
  assert(response.ok());
  const model = await response.json();
  const expected = 'Fictional newest subject';
  assert(model.vendor_rfq.drafts.some(d => d.subject === expected), `Expected saved subject: ${expected}`);
  if (process.env.OTP_RFQ_EXPECT_CONFLICT === '1') {
    assert.equal(statuses.find(s => s.ordinal === 1).status, 409, 'Existing server revision guard refuses the stale older write');
    console.log('Reproduced unnecessary RFQ self-conflict; existing server guard preserved newest text');
  } else {
    assert.equal(writes, 2);
    assert(statuses.every(s => s.status === 200), 'Both ordered writes succeed');
    console.log('Serialized actual RFQ writes retain newest text; both saves succeed without a self-conflict');
  }
} finally { release?.(); await browser.close(); }
