// Actual local Decisions controls, saved answers/notes, evidence and withdrawal.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8017';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1366, height: 900 } });
const page = await context.newPage(); page.setDefaultTimeout(10000);
const coverage = [], errors = []; page.on('pageerror', e => errors.push(e.message));
async function api(method, url, data) { const r = await context.request[method](base + '/api' + url, { data }); assert(r.ok(), await r.text()); return r.json(); }
async function hit(loc, label) { await loc.click(); coverage.push({ control: label, status: 'clicked' }); }
async function run(name, fn) {
  if (process.env.OTP_UI_CASE && !name.includes(process.env.OTP_UI_CASE)) return;
  console.log('START', name);
  try { await fn(); coverage.push({ case: name, status: 'passed' }); console.log('PASS', name); }
  catch (e) { coverage.push({ case: name, status: 'failed', error: e.message }); await page.screenshot({ path: path.join(root, 'decisions-recovery-failure.png'), fullPage: true }); throw e; }
  finally { fs.writeFileSync(path.join(root, 'decisions-recovery-coverage.json'), JSON.stringify({ coverage, errors }, null, 2)); }
}
try {
  const { id: pid } = await api('post', '/projects', { name: 'Fictional decisions recovery' });
  const r = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: 'room-plan-set.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url)) } } }); assert(r.ok(), await r.text());
  const endpoint = `/projects/${pid}/questions`;
  const { question: q } = await api('post', endpoint, { title: 'Fictional finish clarification', context: 'Verify the finish against its cited sheet.', options: [
    { label: 'Carry the plan finish', citations: [{ sheet_id: 'room-plan-set.pdf', sheet_label: 'A101', bbox_norm: [.1, .1, .3, .3], text: 'Room 101' }] },
    { label: 'Carry the alternate finish', citations: [{ sheet_id: 'room-plan-set.pdf#2', sheet_label: 'A601', bbox_norm: [.2, .15, .8, .4], text: 'Finish schedule' }] },
  ] });
  // Questions (#decisions → the Questions stage): each question is a <details> card (components/DecisionsPanel.jsx) with
  // its options as radios, the note, "Show N on the sheet" and Withdraw (an in-app confirm).
  const card = page.locator(`[id="decision-${q.id}"]`), note = card.getByLabel(`Note for ${q.title}`, { exact: true });
  const openCard = async () => { await card.waitFor(); await card.evaluate(d => { d.open = true; }); };
  const optB = card.getByRole('radio', { name: /Carry the alternate finish/ }), carry = card.locator('.qn-carry');
  const confirmBox = page.locator('[aria-labelledby="ot-dialog-title"]');
  const read = async () => (await api('get', endpoint)).questions.find(x => x.id === q.id);
  await run('decisions load failure exposes a working retry', async () => {
    await page.route('**/questions', route => route.request().method() === 'GET' ? route.fulfill({ status: 503, json: { detail: 'Fictional decisions unavailable' } }) : route.continue());
    await page.goto(base + `/projects/${pid}#decisions`);
    await page.getByText('Fictional decisions unavailable', { exact: true }).waitFor();
    await page.unroute('**/questions');
    await hit(page.getByRole('region', { name: 'Questions', exact: true }).getByRole('button', { name: 'Retry', exact: true }), 'Retry decisions'); await card.waitFor();
  });
  await run('decision notes are protected during save and retained for retry', async () => {
    await page.goto(base + `/projects/${pid}#decisions`); await openCard();
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/questions/' + q.id, async route => { if (route.request().method() !== 'PATCH') return route.continue(); started = true; await gate; await route.fulfill({ status: 503, json: { detail: 'Fictional note save failed' } }); });
    await note.fill('Fictional review note'); await note.press('Tab');
    for (let i = 0; i < 100 && !started; i++) await page.waitForTimeout(25); assert(started);
    try { assert(await note.isDisabled(), 'The note can change before an older save replaces it'); coverage.push({ control: 'Decision note', status: 'disabled-while-saving' }); }
    finally { release(); }
    await page.getByText('Fictional note save failed', { exact: true }).waitFor(); assert.equal(await note.inputValue(), 'Fictional review note');
    await page.unroute('**/questions/' + q.id);
    await hit(card.getByRole('button', { name: 'Save note', exact: true }), 'Retry note save');
    for (let i = 0; i < 100 && (await read()).note !== 'Fictional review note'; i++) await page.waitForTimeout(50);
    assert.equal((await read()).note, 'Fictional review note');
    await hit(optB, 'Choose alternate B');
    await carry.filter({ hasText: 'Answered: Carry the alternate finish' }).waitFor();
    await page.reload(); await openCard(); assert.equal(await note.inputValue(), 'Fictional review note'); assert.equal((await read()).choice, 'B');
    await hit(optB, 'Clear decision');
    await carry.filter({ hasText: 'Carrying: Carry the plan finish' }).waitFor(); assert.equal((await read()).choice, '');
  });
  await run('older question load cannot replace a newer answer', async () => {
    await page.goto(base + `/projects/${pid}#decisions`); await page.reload(); await openCard();
    let release, started = false; const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/questions', async route => { if (route.request().method() !== 'GET') return route.continue(); const response = await route.fetch(); started = true; await gate; await route.fulfill({ response }); });
    await api('post', endpoint, { title: 'Fictional remote clarification', citations: [{ sheet_id: 'room-plan-set.pdf', ref: 'A101 fixture sheet' }], options: [{ label: 'Option one' }, { label: 'Option two' }] });
    for (let i = 0; i < 240 && !started; i++) await page.waitForTimeout(50); assert(started, 'The model refresh did not reload questions');
    await hit(optB, 'Answer while old load is pending'); await carry.filter({ hasText: 'Answered: Carry the alternate finish' }).waitFor();
    release(); await page.waitForTimeout(350); await page.unroute('**/questions');
    assert.equal(await optB.getAttribute('aria-checked'), 'true'); assert.equal((await read()).choice, 'B');
  });
  await run('decision evidence navigation and Markdown export match the saved question', async () => {
    await page.goto(base + `/projects/${pid}#decisions`); await openCard();
    const downloading = page.waitForEvent('download'); await hit(page.getByRole('link', { name: 'Download list', exact: true }), 'Download questions');
    const downloaded = await downloading, target = path.join(root, 'fictional-questions.md'); await downloaded.saveAs(target); const text = fs.readFileSync(target, 'utf8'); assert(text.includes(q.title) && text.includes('Fictional review note'));
    await hit(card.getByRole('link', { name: /^Show \d+ on the sheet$/ }), 'Open cited evidence');
    await page.locator('[data-decision-focus]').waitFor(); const bar = page.locator('[data-decision-bar]');
    await hit(bar.getByTitle('Next cited spot', { exact: true }), 'Next evidence'); await page.locator('[data-decision-focus]').waitFor();
    await hit(bar.getByTitle('Previous cited spot', { exact: true }), 'Previous evidence');
    await hit(bar.getByTitle('Zoom back to the cited region', { exact: true }), 'Recenter evidence');
    await hit(bar.getByTitle('Back to the Decisions list', { exact: true }), 'Return to Decisions'); await card.waitFor();
  });
  await run('withdraw cancel and failed withdrawal retain the question', async () => {
    await page.goto(base + `/projects/${pid}#decisions`); await openCard();
    await hit(card.getByRole('button', { name: 'Withdraw this question', exact: true }), 'Withdraw (then cancel)'); await hit(confirmBox.getByRole('button', { name: 'Cancel', exact: true }), 'Cancel withdrawal'); assert(await read());
    await page.route('**/questions/' + q.id, route => route.request().method() === 'DELETE' ? route.fulfill({ status: 503, json: { detail: 'Fictional withdrawal failed' } }) : route.continue());
    await hit(card.getByRole('button', { name: 'Withdraw this question', exact: true }), 'Withdraw question'); await hit(confirmBox.getByRole('button', { name: 'Withdraw', exact: true }), 'Confirm withdrawal');
    await page.getByText('Fictional withdrawal failed', { exact: true }).waitFor(); assert(await card.isVisible()); assert(await read());
    await page.unroute('**/questions/' + q.id); await hit(card.getByRole('button', { name: 'Withdraw this question', exact: true }), 'Retry withdrawal'); await hit(confirmBox.getByRole('button', { name: 'Withdraw', exact: true }), 'Confirm withdrawal'); await card.waitFor({ state: 'hidden' }); assert.equal(await read(), undefined);
  });
  assert.deepEqual(errors, []); await page.screenshot({ path: path.join(root, 'decisions-recovery.png'), fullPage: true });
} finally { await browser.close(); }
