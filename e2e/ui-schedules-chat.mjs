// The Schedules workspace and the assistant: one docks at a time, the other floats (docs/plans/2026-10-26-chat-and-schedules-ux-plan.md).
// Actual owned PDF/index from ui-setup.mjs + browser review; the assistant stream is SCRIPTED (no model or provider runs).
// Run after bootstrap.py + ui-setup.mjs: OTP_UI_ROOT=<tenant> node e2e/ui-schedules-chat.mjs
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const root = process.env.OTP_UI_ROOT;
assert(root, 'Run bootstrap.py and ui-setup.mjs; set OTP_UI_ROOT to that disposable tenant.');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const evidenceDir = process.env.OTP_E2E_EVIDENCE_DIR || path.join(root, 'schedules-chat');
fs.mkdirSync(evidenceDir, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ storageState: path.join(root, 'session.json'), viewport: { width: 1600, height: 1000 } });
await context.addInitScript(() => localStorage.setItem('spline_tour_seen', '1'));
const page = await context.newPage(), errors = [], checks = [];
// Schedules open only for a company that added the Plan Indexer on Kentucky AI: this run is one
await context.route('**/api/ka/account', r => r.fulfill({ json: { signed_in: true, account: { email: 'estimator@example.invalid', name: 'E2E Estimator', company: 'Example Co' }, features: { plan_indexer: true, hosted_models: false, mail_ingestion: false, teams: false }, error: null, sign_in_url:'/marketplace', add_urls: {} } }));
page.on('pageerror', e => errors.push(e.message)); page.setDefaultTimeout(20000);
const canvasUrl = `${base}/projects/${pid}/canvas`;
const schedules = page.getByRole('complementary', { name: 'Schedules', exact: true });
const annUrl = `${base}/api/projects/${pid}/canvas/annotations`;
try {
  // two pending assistant proposals on the plan sheet (one traced from the image), for the chat's change set
  const ann = await (await context.request.get(annUrl)).json();
  const proposal = (id, y, extra = {}) => ({ id, gid: `gid-${id}`, sheet_id: 'room-plan-set.pdf', condition_id: 'ui-floor', measure_role: 'area',
    verts_norm: [[0.12, y], [0.22, y], [0.22, y + 0.14], [0.12, y + 0.14]],
    origin: { method: 'mcp_agent_v1', actor: 'agent:mcp', reviewed: false, proposed_ts: new Date().toISOString(), ...extra } });
  const seeded = await context.request.put(annUrl, { data: { ...ann, base_rev: ann.rev || 0,
    // this disposable tenant's other pending proposals are cleared, so the card counts only these two
    shapes: [...(ann.shapes || []).filter(s => !s.id.startsWith('shp-e2e-') && s.origin?.reviewed !== false), proposal('shp-e2e-1', 0.27), proposal('shp-e2e-2', 0.52, { raster_traced: true })] } });
  assert(seeded.ok(), await seeded.text());

  // ── Schedules: review layer ─────────────────────────────────────────────
  // start from no review on the cells this test marks (a rerun on the same tenant)
  const cleared = await context.request.post(`${base}/api/projects/${pid}/schedule-review`, { data: { items: ['101', '102'].map(row_key =>
    ({ sheet: 'room-plan-set.pdf#2', table_title: 'ROOM FINISH SCHEDULE', row_key, column: 'FLOOR', state: 'clear', value: '' })) } });
  assert(cleared.ok(), await cleared.text());
  await page.goto(canvasUrl); await page.locator('[data-render-status="ready"]').waitFor();
  await page.getByRole('button', { name: 'Schedules', exact: true }).click();
  const first = schedules.locator('.ps-table').first(); await first.waitFor();
  await first.locator('td.ps-col-status').first().waitFor();
  const statuses = await first.locator('td.ps-col-status').allInnerTexts();
  assert(statuses.includes('Not found on plans') && statuses.includes('Seen on plans'), JSON.stringify(statuses));
  checks.push({ check: 'Each schedule row reconciles drawn-tag observations (not counts)' });
  const floor = (n) => first.locator('tbody tr').nth(n).locator('td[data-column="FLOOR"]');
  await floor(0).locator('button').click(); await page.keyboard.press('v');
  await page.waitForFunction(() => document.querySelector('.ps-table tbody tr td[data-column="FLOOR"]')?.dataset.review === 'verified');
  await page.keyboard.press('j'); await page.keyboard.press('e');
  await page.getByLabel(/Corrected value for 102/).fill('VCT-2'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelectorAll('.ps-table')[0].querySelectorAll('tbody tr')[1].querySelector('td[data-column="FLOOR"]')?.dataset.review === 'edited');
  checks.push({ check: 'Keyboard review: verify and correct a cell' });
  await first.getByRole('button', { name: 'Compare with source' }).click(); await first.locator('.ps-source img').waitFor();
  await page.waitForFunction(() => document.querySelectorAll('.ps-source-box').length > 0);
  await first.locator('.ps-source-box').nth(2).click();
  assert.equal(await first.locator('[data-picked]').count(), 1);
  checks.push({ check: 'Compare with source: a box on the printed schedule selects its cell' });
  const issuesBtn = first.locator('button[aria-expanded]').filter({ hasText: /issue/ });
  if (await issuesBtn.getAttribute('aria-expanded') !== 'true') await issuesBtn.click();
  await first.locator('.ps-issues').waitFor();
  assert.match(await first.locator('.ps-issues').innerText(), /Not found on plans[\s\S]*recall is not certified/);
  checks.push({ check: 'Issues list a row not seen on plans without calling it absent' });
  await page.screenshot({ path: path.join(evidenceDir, 'schedules-review.png') });
  await page.reload(); await page.locator('[data-render-status="ready"]').waitFor();
  await page.getByRole('button', { name: 'Schedules', exact: true }).click(); await first.waitFor();
  await page.waitForFunction(() => document.querySelector('.ps-table tbody tr td[data-column="FLOOR"]')?.dataset.review === 'verified');
  assert.equal(await floor(1).innerText(), 'VCT-2');
  checks.push({ check: 'Cell reviews and corrections survive a reload' });

  // ── one right-side panel at a time: opening the assistant closes Schedules, like tabs (lib/rightDock.js, owner
  // November 6: "it should open one at a time"; the earlier rule floated the second panel over the drawing) ──
  // the assistant runs on Kentucky AI models: the account says it has them (re-read when the panel opens)
  await page.route('**/api/ka/account', r => r.fulfill({ json: {signed_in:true,account:{email:'owner@example.invalid',name:'Fictional Owner',company:'Fictional Flooring',company_id:'fictional-co',can_add_features:true},features:{plan_indexer:true,hosted_models:true,mail_ingestion:false,teams:false},error:null,can_add_features:true,teams:null,sign_in_url:'/marketplace',add_urls:{}} }));
  await page.keyboard.press('Control+j'); await page.locator('.as-panel').waitFor();
  await schedules.waitFor({ state: 'detached' });
  assert.notEqual(await page.locator('.as-panel').getAttribute('data-floating'), 'true', 'the assistant docks in the place Schedules left');
  checks.push({ check: 'Opening a right-side panel closes the other (no side-by-side stack, nothing floats over the drawing)' });
  await page.screenshot({ path: path.join(evidenceDir, 'one-panel-at-a-time.png') });

  // ── chat: @ mention, scripted run, citation preview, question, change set ──
  const q = await (await context.request.get(`${base}/api/projects/${pid}/reading/query-table?row_key=101&include_cells=true`)).json();
  const qf = path.join(root, 'schedules-chat-query.json'); fs.writeFileSync(qf, JSON.stringify(q));
  const python = process.env.OTP_E2E_PYTHON || path.resolve('backend/.venv/bin/python');
  const built = spawnSync(python, ['-c', 'import json,sys;sys.path.insert(0,"backend");from assistant_citations import source_link;print(json.dumps(source_link("query_table",{},json.load(open(sys.argv[1])),sys.argv[2])))', qf, pid], { encoding: 'utf8' });
  assert.equal(built.status, 0, built.stderr); const link = JSON.parse(built.stdout);
  let sentWhere = null;
  await page.route('**/assistant/stream', r => {
    const body = r.request().postDataJSON(); sentWhere = body.where;
    const events = [{ kind: 'start', turn_id: body.turn_id },
      { kind: 'plan', goal: 'Floors on room-plan-set', items: [{ id: 'step0', label: 'Outline the rooms' }] }, { kind: 'plan_step', id: 'step0', state: 'done' },
      { kind: 'tool', tool: 'floor_takeoff' }, { kind: 'done_tool', tool: 'floor_takeoff', ok: true, writes: true, summary: 'floor_takeoff — 2 rooms', link: { kind: 'canvas', count: 2, sheet_id: 'room-plan-set.pdf' } },
      { kind: 'tool', tool: 'query_table' }, { kind: 'done_tool', tool: 'query_table', ok: true, summary: 'Read the row', link },
      { kind: 'question', id: 'withheld:floor_takeoff:room-plan-set.pdf', text: "Room 120 wasn't added. Its outline runs into the next space, so I can't measure it on its own.", detail: ["Room 120: its outline runs into the next space, so I can't measure it on its own"],
        choices: [{ label: 'Show it on the plan', reply: 'Show me each room you could not add.' }, { label: 'Skip it', reply: 'Leave the rooms you could not add out.' }], rfi: false },
      { kind: 'final', reply: 'Room **101** uses the floor finish in its schedule row. Two rooms are proposed for your review.', suggestions: [] }];
    return r.fulfill({ contentType: 'text/event-stream', body: events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('') });
  });
  const box = page.getByLabel('Message the assistant');
  await box.fill(''); await box.pressSequentially('Check @roo'); await page.locator('.as-picker').waitFor();
  await page.keyboard.press('Enter'); await box.pressSequentially('row 101');
  assert.match(await box.inputValue(), /^Check @[A-Z-]+ row 101$/);
  await page.keyboard.press('Enter');
  await page.locator('.as-turn-actions').waitFor();
  assert(sentWhere?.mentions?.length === 1 && sentWhere.mentions[0].label, JSON.stringify(sentWhere?.mentions));
  checks.push({ check: '@ mention rides with the turn as a bounded pointer' });
  assert.equal(await page.locator('.as-scroll').getAttribute('role'), 'log');
  await page.waitForFunction(() => document.querySelector('.as-panel > .ot-sr[role="status"]')?.textContent === 'Answer ready');
  checks.push({ check: 'Thread is a log; one status line announces the outcome' });
  await page.locator('.as-md .as-cite-inline').first().hover(); await page.locator('[data-source-peek] img').waitFor();
  await page.mouse.move(5, 500); await page.locator('[data-source-peek]').waitFor({ state: 'detached' });
  checks.push({ check: 'Citation hover preview' });
  await page.locator('[data-testid="question-card"]').waitFor();
  const changeSet = page.locator('[data-testid="change-set"]');
  await changeSet.locator('[data-testid="question-card"]').waitFor();
  assert.match(await changeSet.textContent(), /1 room not added[\s\S]*Room 120 wasn't added/);
  assert.equal(await page.getByRole('button', { name: 'Draft an RFI' }).count(), 0);
  checks.push({ check: 'Rooms the takeoff could not add sit on its proposal card, named in plain words' });
  await changeSet.getByRole('button', { name: 'Review', exact: true }).waitFor();
  assert.match(await changeSet.textContent(), /2 suggestions[\s\S]*1 to check/);
  assert.equal(await changeSet.locator('.as-review-list li').count(), 0, 'collapsed by default: one line and one action');
  await changeSet.getByRole('button', { name: 'Review', exact: true }).click();
  await changeSet.locator('.as-review-list li').first().waitFor();
  await changeSet.getByRole('button', { name: /Keep 1 unflagged/ }).click();
  await page.waitForFunction(() => /(^|\D)1 suggestion(?!s)/.test(document.querySelector('[data-testid="change-set"]')?.textContent || ''));
  await page.screenshot({ path: path.join(evidenceDir, 'chat-review.png') });
  let saved = [];
  for (let i = 0; i < 20; i++) {
    saved = (await (await context.request.get(annUrl)).json()).shapes.filter(s => s.id.startsWith('shp-e2e-')).map(s => [s.id, s.origin.reviewed]);
    if (saved.some(([id, reviewed]) => id === 'shp-e2e-1' && reviewed === true)) break;
    await page.waitForTimeout(500);
  }
  assert.deepEqual(saved, [['shp-e2e-1', true], ['shp-e2e-2', false]], 'Accept from the chat saves through the canvas; the flagged proposal stays pending');
  checks.push({ check: 'Change set: accept unflagged proposals from the chat through the canvas Accept' });
  // ── floating: hold a header and drag it off the side; drag it back to the right edge to dock ──
  const dragFrom = async (sel, to) => { const b = await page.locator(sel).boundingBox();
    await page.mouse.move(b.x + 60, b.y + b.height / 2); await page.mouse.down(); await page.mouse.move(to.x, to.y, { steps: 12 }); await page.mouse.up(); };
  await dragFrom('.as-head', { x: 700, y: 300 });
  assert.equal(await page.locator('.as-panel').getAttribute('data-floating'), 'true');
  assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--assistant-w').trim()), '0px', 'a floating assistant takes no room');
  checks.push({ check: 'The assistant floats when dragged off the side' });
  // one right panel at a time, docked or floating (lib/rightDock.js closeOther): opening Schedules closes the assistant
  await page.getByRole('button', { name: 'Schedules', exact: true }).click(); await schedules.waitFor();
  await page.locator('.as-panel').waitFor({ state: 'hidden' });
  await dragFrom('.ps-heading', { x: 300, y: 500 });
  assert.equal(await schedules.getAttribute('data-floating'), 'true');
  assert(await page.locator('[data-tour="canvas-conditions"]').isVisible(), 'a floating Schedules window gives the drawing its rails back');
  await page.screenshot({ path: path.join(evidenceDir, 'floating.png') });
  checks.push({ check: 'Schedules floats when dragged off the side; opening it closed the floating assistant' });
  // double-click the title bar: the window collapses to it and back
  await page.locator('.ps-heading').dblclick({ position: { x: 150, y: 20 } });
  assert.equal(await schedules.getAttribute('data-minimized'), 'true');
  assert((await schedules.boundingBox()).height <= 46);
  await page.locator('.ps-heading').dblclick({ position: { x: 150, y: 20 } });
  assert.equal(await schedules.getAttribute('data-minimized'), null);
  checks.push({ check: 'Double-clicking a floating title bar minimizes and restores it' });
  // any edge resizes: drag the left edge in, the right edge stays put
  const before = await schedules.boundingBox(), west = await schedules.locator('.ot-win-edge-w').boundingBox();
  await page.mouse.move(west.x + 3, west.y + 100); await page.mouse.down(); await page.mouse.move(west.x + 103, west.y + 100, { steps: 6 }); await page.mouse.up();
  const after = await schedules.boundingBox();
  assert(Math.abs(after.width - (before.width - 100)) <= 2 && Math.abs((after.x + after.width) - (before.x + before.width)) <= 2, JSON.stringify([before, after]));
  checks.push({ check: 'Dragging a floating window edge resizes it from that edge' });
  // the Dock / Float button does the same from the keyboard
  await schedules.getByRole('button', { name: 'Dock', exact: true }).press('Enter');
  assert.equal(await schedules.getAttribute('data-floating'), null);
  await schedules.getByRole('button', { name: 'Float', exact: true }).press('Enter');
  assert.equal(await schedules.getAttribute('data-floating'), 'true');
  checks.push({ check: 'Float / Dock buttons work from the keyboard' });
  // the assistant remembers it floats; opening it closes Schedules; dropping it on the right edge docks it again
  await page.reload(); await page.locator('[data-render-status="ready"]').waitFor(); await page.waitForTimeout(500);
  if (!(await page.locator('.as-panel').isVisible())) await page.keyboard.press('Control+j');
  await page.locator('.as-panel').waitFor(); await schedules.waitFor({ state: 'detached' });
  assert.equal(await page.locator('.as-panel').getAttribute('data-floating'), 'true', 'floating is remembered across a reload');
  const head = await page.locator('.as-head').boundingBox();
  await page.mouse.move(head.x + 60, head.y + head.height / 2); await page.mouse.down(); await page.mouse.move(1595, 300, { steps: 14 });
  await page.locator('.ot-dock-ghost[data-near]').waitFor(); await page.mouse.up();
  assert.equal(await page.locator('.as-panel').getAttribute('data-floating'), null);
  assert.equal(Math.round((await page.locator('.as-panel').boundingBox()).x + (await page.locator('.as-panel').boundingBox()).width), 1600);
  checks.push({ check: 'Dropping a floating panel on the right edge docks it again' });
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ checks: checks.length, errors, scriptedProvider: true }, null, 2));
} catch (error) {
  console.error(error.message.split('\n')[0]); console.error((error.stack||'').split('\n').filter(l=>l.includes('ui-schedules-chat')).join('\n'));
  await page.screenshot({ path: path.join(evidenceDir, 'failure.png'), timeout: 5000 }).catch(() => {}); process.exitCode = 1;
} finally {
  fs.writeFileSync(path.join(evidenceDir, 'checks.json'), JSON.stringify({ checks, errors }, null, 2)); await browser.close();
}
