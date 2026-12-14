// Fictional fixture checks against a disposable loopback tenant only.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { pickStandardScale } from './scalePicker.mjs';
import { armTool, headerMenuItem } from './canvasTools.mjs';
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
assert(process.env.OTP_E2E_SEATS_FILE, 'Set OTP_E2E_SEATS_FILE');
const root = path.dirname(process.env.OTP_E2E_SEATS_FILE), evidence = process.env.OTP_E2E_EVIDENCE || root;
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1800, height: 1100 } });
// The schedule tools need the Plan Indexer; the local tenant has no Kentucky AI key, so the extension view is stubbed
// (as ui-schedules-chat does) and flipped on once the locked state has been checked.
let planIndexer = false;
await context.route('**/api/kentucky/extensions', r => r.fulfill({ json: { loaded: true, connected: planIndexer, plan_indexer: planIndexer, extensions: planIndexer ? ['plan-indexer'] : [], add_plan_indexer_url: 'https://example.invalid/plan-indexer', owner_name: 'Fictional Owner' } }));
const page = await context.newPage(), errors = [], projects = [];
page.on('pageerror', e => errors.push(e.message));
let pid;
const get = async route => { const r = await context.request.get(base + route); assert(r.ok(), await r.text()); return r.json(); };
const ann = () => get(`/api/projects/${pid}/canvas/annotations`);
const waitSaved = async predicate => { const until = Date.now() + 20000; while (Date.now() < until) { const a = await ann(); if (predicate(a)) return a; await page.waitForTimeout(150); } throw Error('Expected saved takeoff did not arrive'); };
const click = async (x, y, w, h) => { const b = await page.locator('[data-presence-stage] > canvas').first().boundingBox(); assert(b); await page.mouse.click(b.x + b.width * x / w, b.y + b.height * y / h); };
async function create(name, file, fields = {}) {
  const r = await context.request.post(base + '/api/projects', { data: { name, ...fields } }); assert(r.ok(), await r.text()); pid = (await r.json()).id; projects.push(pid);
  const upload = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: path.basename(file), mimeType: 'application/pdf', buffer: fs.readFileSync(file) } } }); assert(upload.ok(), await upload.text());
  await page.goto(base + `/projects/${pid}/canvas`); await page.waitForTimeout(1200); const view = page.getByRole('button', { name: 'View', exact: true }).first(); if (await view.count() && await view.isVisible()) await view.click(); await page.locator('[data-tour="canvas-scale"]').waitFor(); await page.waitForTimeout(800);
}
async function condition(tag, measure) { await page.getByRole('button', { name: 'Add a condition', exact: true }).click(); await page.getByRole('textbox', { name: 'New condition tag' }).fill(tag); if (measure) await page.getByRole('radiogroup', { name: 'Measure' }).getByRole('radio', { name: new RegExp(`^${measure}`) }).click(); await page.getByRole('button', { name: 'Create', exact: true }).click(); }
const scale = async label => { await pickStandardScale(page, label); await page.waitForTimeout(1100); };
try {
  const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE))[0]; await page.goto(base); await page.getByLabel('Work email').fill(seat.email); await page.getByLabel('Password', { exact: true }).fill(seat.password); await page.getByRole('checkbox').check(); await page.getByRole('button', { name: 'Sign in', exact: true }).click(); await page.getByRole('link', { name: 'Projects', exact: true }).first().waitFor();
  await create('Fictional partial-trace check', path.join(root, 'dashed.pdf'));
  await scale('1/8" = 1\'-0"'); await condition('DASHED-RUN', 'Linear');
  await page.keyboard.press('Escape'); await page.evaluate(() => document.activeElement?.blur()); await page.keyboard.press('Shift+L'); await click(110,120,600,400);
  await page.getByText(/Partial run — review continuation/).first().waitFor(); await page.keyboard.press('Enter'); await page.waitForTimeout(1000);
  assert.equal((await ann()).shapes.length, 0, 'First Enter must not silently accept the fragment');
  await page.evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter',repeat:true,bubbles:true})));
  await page.waitForTimeout(800);
  assert.equal((await ann()).shapes.length, 0, 'Key repeat must not confirm a partial trace');
  await page.screenshot({ path: path.join(evidence, 'partial-trace-review.png') }); await page.keyboard.press('Enter');
  const dashed = await waitSaved(a => a.shapes.length === 1); assert.equal(dashed.shapes[0].computed.perimeter_lf.toFixed(2), "2.22"); assert.equal(dashed.shapes[0].origin.confidence, 0.5); assert(dashed.shapes[0].origin.reviewed_fragment);
  await condition('SOLID-RUN', 'Linear'); await page.keyboard.press('Escape'); await page.evaluate(() => document.activeElement?.blur()); await page.keyboard.press('Shift+L'); await click(110,200,600,400); await page.keyboard.press('Enter');
  const straight = await waitSaved(a => a.shapes.length === 2); assert.equal(straight.shapes[1].computed.perimeter_lf.toFixed(2), "12.22");
  await create('Fictional reviewed-schedule check', new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url).pathname, { work_packages: [{ id: 'floors', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' }], active_work_package_id: 'floors' });
  // Without the Plan Indexer the room binder keeps its place but shows the locked state and never runs; Import from
  // schedule is free (the open-source reader), so it never shows the lock.
  await page.getByRole('button', { name: 'More tools' }).first().click();
  assert.match(await page.locator('#cv-tool-tray').getByRole('button', { name: /^Rooms/ }).first().innerText(), /Needs Plan Indexer/);
  assert.doesNotMatch(await page.locator('#cv-tool-tray').getByRole('button', { name: /^From schedule/ }).first().innerText(), /Needs Plan Indexer/);
  await page.screenshot({ path: path.join(evidence, 'schedule-tools-need-plan-indexer.png') });
  await page.locator('#cv-tool-tray').getByRole('button', { name: /^Rooms/ }).first().click();
  await page.getByText(/Needs Plan Indexer\. Ask .+ to add this|example\.invalid/).first().waitFor({ timeout: 5000 }).catch(() => {});
  // the locked tile opens the Marketplace (the add-feature page): back to the canvas with the indexer stubbed on
  planIndexer = true; await page.goto(base + `/projects/${pid}/canvas`); await page.locator('[data-tour="canvas-scale"]').waitFor();
  await page.getByRole('button', { name: 'Sheets', exact: true }).click(); await page.locator('[data-preview-well]').nth(1).click(); await page.waitForTimeout(1000);
  await armTool(page, 'Import from schedule'); await click(25,25,900,500); await click(800,240,900,500);
  const schedule = page.getByRole('region', { name: 'Room finish schedule' }); await schedule.waitFor(); await schedule.locator('[data-rf-create]').click();
  await waitSaved(a => a.conditions.some(c => c.schedule_rooms?.length));
  await page.getByRole('button', { name: 'Sheets', exact: true }).click(); await page.locator('[data-preview-well]').first().click(); await page.waitForTimeout(1000); await scale('1/8" = 1\'-0"');
  await page.reload(); await page.locator('[data-tour="canvas-scale"]').waitFor(); await page.waitForTimeout(1000);
  await page.locator('[title^="CPT-1 — press"]').click(); await armTool(page, 'One-click area'); await click(160,140,900,600); await page.waitForTimeout(900); await page.keyboard.press('Enter');
  const room = await waitSaved(a => a.shapes.some(s => s.origin?.method === 'one_click_v1')); const original = room.shapes.find(s => s.origin?.method === 'one_click_v1'); const originalArea = original.computed.area_sf;
  await page.getByRole('button', { name: 'More tools' }).first().click(); const propose = page.locator('#cv-tool-tray').getByRole('button', { name: 'Rooms from schedule', exact: true }); assert(!(await propose.isDisabled()), 'Reviewed schedule mappings must enable binder after reload'); await propose.click(); await page.waitForTimeout(1400);
  const proposed = await ann(); assert.equal(proposed.shapes.filter(s => s.origin?.room_number === '101' && s.condition_id === original.condition_id && s.measure_role === 'floor_area').length, 0, 'Existing room 101 must not be proposed a second time');
  assert.equal(proposed.shapes.filter(s => s.origin?.room_number === '103' && s.condition_id === original.condition_id && s.measure_role === 'floor_area').length, 1, 'A different room with the same finish must remain');
  await page.screenshot({ path: path.join(evidence, 'room-duplicate-skipped.png') });
  const keep = page.getByRole('button', { name: /^Keep (all|\d+ on this sheet)/ }); if (await keep.count()) await keep.first().click(); await page.waitForTimeout(1200);
  await headerMenuItem(page, 'Revisions'); await page.locator('input[name=revision-name]').fill('Fictional original scale'); await page.getByRole('button', { name: 'Save revision', exact: true }).click(); await page.waitForTimeout(500); await page.getByRole('button', { name: '✕ Close', exact: true }).click();
  await scale('1/4" = 1\'-0"'); const rescaled = await waitSaved(a => Math.abs(a.shapes.find(s => s.id === original.id).computed.area_sf - originalArea/4) < 0.02);
  await page.getByRole('button', { name: 'Sheets', exact: true }).click(); await page.locator('[data-preview-well]').nth(1).click(); await page.waitForTimeout(700);
  await headerMenuItem(page, 'Revisions'); const row = page.getByRole('row').filter({ hasText: 'Fictional original scale' }); await row.getByRole('button', { name: 'Restore', exact: true }).click(); await row.getByRole('button', { name: 'Really restore? (auto-backup saved)', exact: true }).click(); await page.waitForTimeout(700); await page.getByRole('button', { name: '✕ Close', exact: true }).click();
  const restored = await waitSaved(a => Math.abs(a.shapes.find(s => s.id === original.id).computed.area_sf - originalArea/4) < 0.02); assert.equal(restored.sheets[0].units_per_px, rescaled.sheets[0].units_per_px); assert.notEqual(restored.shapes.find(s => s.id === original.id).computed.area_sf, originalArea);
  const expectedCpt = Math.round((originalArea / 4) * 100) / 100 * 2;
  let estimateArea;
  const estimateDeadline = Date.now() + 20000;
  while (Date.now() < estimateDeadline) {
    const response = await context.request.get(base + `/api/projects/${pid}/model`);
    if (response.ok()) estimateArea = (await response.json()).scope_items.find(item => item.finish_tag === 'CPT-1')?.measure?.area_sf;
    if (Math.abs(estimateArea - expectedCpt) < 0.02) break;
    await page.waitForTimeout(200);
  }
  assert(Math.abs(estimateArea - expectedCpt) < 0.02, `Expected estimate ${expectedCpt} SF, got ${estimateArea}`);
  await page.getByRole('button', { name: 'Sheets', exact: true }).click(); await page.locator('[data-preview-well]').first().click(); await page.waitForTimeout(700);
  await page.screenshot({ path: path.join(evidence, 'revision-current-calibration.png') });
  // A real package interaction: the same finish/room already accepted in a
  // different flooring package must neither block import nor suppress a proposal.
  const sourceRoom = proposed.shapes.find(s => s.origin?.room_number === '103' && s.measure_role === 'floor_area');
  const sourceCondition = proposed.conditions.find(c => c.id === sourceRoom.condition_id);
  await create('Fictional separate-package room check', new URL('../scripts/fixtures/room-plan-set.pdf', import.meta.url).pathname, {
    work_packages: [{id:'east',label:'East flooring',trade:'flooring',suite_id:'flooring'}, {id:'west',label:'West flooring',trade:'flooring',suite_id:'flooring'}],
    active_work_package_id: 'east',
  });
  await scale('1/8" = 1\'-0"');
  const empty = await ann(), foreign = {...sourceCondition,id:'west-cpt',work_package_id:'west'};
  delete foreign.schedule_rooms;
  const foreignRoom = {...sourceRoom,id:'west-room-103',gid:'west-room-103',condition_id:foreign.id,origin:{...sourceRoom.origin,reviewed:true}};
  const seeded = await context.request.put(base + `/api/projects/${pid}/canvas/annotations`, {
    data: {...empty,base_rev:empty.rev,conditions:[foreign],shapes:[foreignRoom]},
  });
  assert(seeded.ok(), await seeded.text());
  await page.reload(); await page.locator('[data-tour="canvas-scale"]').waitFor();
  await page.getByRole('button', {name:'Sheets',exact:true}).click(); await page.locator('[data-preview-well]').nth(1).click();
  await page.waitForFunction(() => {
    const canvas = document.querySelector('[data-presence-stage] > canvas');
    return canvas?.width > 0 && Math.abs(canvas.width / canvas.height - 900 / 500) < 0.01;
  });
  await armTool(page, 'Import from schedule'); await click(25,25,900,500); await click(800,240,900,500);
  const packageSchedule = page.getByRole('region', {name:'Room finish schedule'}); await packageSchedule.waitFor(); await packageSchedule.locator('[data-rf-create]').click();
  const imported = await waitSaved(a => a.conditions.some(c => c.work_package_id === 'east' && c.finish_tag === 'CPT-1'));
  const east = imported.conditions.find(c => c.work_package_id === 'east' && c.finish_tag === 'CPT-1');
  assert.equal(imported.conditions.find(c => c.id === foreign.id).schedule_rooms, undefined);
  await page.getByRole('button', {name:'Sheets',exact:true}).click(); await page.locator('[data-preview-well]').first().click();
  await page.waitForFunction(() => {
    const canvas = document.querySelector('[data-presence-stage] > canvas');
    return canvas?.width > 0 && Math.abs(canvas.width / canvas.height - 900 / 600) < 0.01;
  });
  await armTool(page, 'Propose rooms');
  const separated = await waitSaved(a => a.shapes.some(s => s.origin?.room_number === '103' && s.condition_id === east.id));
  assert.deepEqual(separated.shapes.find(s => s.id === foreignRoom.id).verts_norm, foreignRoom.verts_norm);
  assert(separated.conditions.find(c => c.id === foreign.id).work_package_id === 'west');
  assert.deepEqual(errors, []); console.log('MVP takeoff: partial trace review, solid length, schedule without parse, duplicate room prevention, revision recalculation and separate-package room binding passed');
} catch (error) { await page.screenshot({ path: path.join(evidence, 'takeoff-failure.png') }); console.error((await page.locator('body').innerText()).slice(-2400)); throw error; }
finally { for (const id of projects) await context.request.delete(base + '/api/projects/' + id); await browser.close(); }
