// Mail ingestion in the real UI, against e2e/mail-ingest-server.py (local mode, a fake Gmail, synthetic mail):
// connect the mailbox through the OAuth screens, watch the invites become jobs, answer the question the scanned
// invite raises with one click, undo a filing. Never uses a provider or a model.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8031';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const shots = process.env.OTP_E2E_SCREENSHOTS || '';
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage();
page.setDefaultTimeout(15000);
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
const shot = async (name) => { if (shots) await page.screenshot({ path: path.join(shots, `mail-ingest-${name}.png`), fullPage: true }); };
const api = async (p, init) => (await page.request.fetch(base + '/api' + p, init)).json();

// Google's consent screen: the person says yes; the browser returns to the app's callback with a code.
await page.route('https://accounts.google.com/**', (route) => {
  const u = new URL(route.request().url());
  const back = `${u.searchParams.get('redirect_uri')}?state=${encodeURIComponent(u.searchParams.get('state'))}&code=fictional-code`;
  return route.fulfill({ status: 302, headers: { location: back } });
});

console.log('START connect a mailbox');
await page.goto(base + '/settings#account');
const firstRun = page.getByTestId('first-run');
if (await firstRun.isVisible().catch(() => false) || await firstRun.waitFor({ timeout: 3000 }).then(() => true, () => false)) {
  await firstRun.getByRole('button', { name: 'Continue without an account' }).click();
  await firstRun.waitFor({ state: 'detached' });
}
await page.getByRole('button', { name: /Connect Gmail/ }).first().click();
await page.waitForURL(/mailbox=connected/);
await shot('connected');
console.log('PASS connect a mailbox');

console.log('START jobs appear');
let projects = [];
for (let i = 0; i < 60; i++) {
  projects = (await api('/projects')).projects || (await api('/projects'));
  if (Array.isArray(projects) && projects.length >= 2) break;
  await page.waitForTimeout(500);
}
assert(Array.isArray(projects) && projects.length >= 2, 'two invites became two jobs');
await page.goto(base + '/inbox');
await page.getByText(/Started a job|Filed to/).first().waitFor({ state: 'attached' }).catch(() => {});
const box = await api('/inbox');
assert(box.messages.length >= 4, 'job mail is in the Inbox (the personal message was filtered out)');
assert(!box.messages.some((m) => /Dinner|soccer|fantasy|order|enrollment|Payroll/i.test(m.subject)), 'personal mail never stored');
await shot('inbox');
console.log('PASS jobs appear');

console.log('START answer a question');
const qs = (await api('/inbox/ingest/questions')).questions;
assert(qs.length >= 1, 'the scanned invite is asked about');
await page.goto(base + `/inbox?m=${encodeURIComponent(qs[0].message_id)}`);
await page.getByTestId('ingest-question').waitFor();
await shot('question');
await page.getByTestId('ingest-question').getByRole('button', { name: /Start a new job/ }).click();
await page.getByTestId('ingest-filed').waitFor();
const after = await api(`/inbox/${encodeURIComponent(qs[0].message_id)}`);
assert.equal(after.ingest.state, 'filed');
assert(after.ingest.applied.created, 'one click started the job');
await shot('answered');
console.log('PASS answer a question');

console.log('START undo');
const nProjects = ((await api('/projects')).projects || (await api('/projects'))).length;
await page.getByTestId('ingest-filed').getByRole('button', { name: 'Undo' }).click();
await page.getByTestId('ingest-question').waitFor();
const undone = await api(`/inbox/${encodeURIComponent(qs[0].message_id)}`);
assert.equal(undone.ingest.state, 'undone');
const nAfter = ((await api('/projects')).projects || (await api('/projects'))).length;
assert.equal(nAfter, nProjects - 1, 'undo removed the job it had started');
await shot('undone');
console.log('PASS undo');

const usage = fs.existsSync(process.env.OTP_E2E_USAGE || '') ? fs.readFileSync(process.env.OTP_E2E_USAGE, 'utf8').trim().split('\n') : [];
if (usage.length) {
  const keys = usage.map((l) => JSON.parse(l)).filter((e) => e.feature === 'mail_ingestion').map((e) => e.key);
  assert.equal(new Set(keys).size, keys.length, 'one billable read per message');
  assert.equal(keys.length, box.messages.length, 'every stored job message read once, nothing else billed');
  console.log(`PASS billing: ${keys.length} reads for ${box.messages.length} messages`);
}
assert.deepEqual(errors, [], 'no page errors');
await browser.close();
console.log('ALL PASSED');
