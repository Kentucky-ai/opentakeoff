// Actual owned PDF/index + browser geometry. Assistant stream is scripted from
// the real query response; this does not evaluate a live model/provider.
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { evidenceFocus, scheduleCitations } from '../frontend/src/lib/planEvidence.js';

const root = process.env.OTP_UI_ROOT;
assert(root, 'Run bootstrap.py and ui-setup.mjs; set OTP_UI_ROOT to that disposable tenant.');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8');
const evidenceDir = process.env.OTP_E2E_EVIDENCE_DIR || path.join(root, 'plan-evidence');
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
const near = (a, b) => Math.abs(a - b) < .000002;
async function highlighted(expected) {
  await page.waitForFunction(box => {
    const g = document.querySelector('[data-decision-focus]');
    if (!g) return false;
    const frame = g.querySelector('path')?.getAttribute('d')?.match(/^M0 0H([\d.]+)V([\d.]+)/);
    if (!frame) return false;
    const rect = [...g.querySelectorAll('rect')].find(r => r.getAttribute('fill')?.includes('255'));
    if (!rect) return false;
    const w = +frame[1], h = +frame[2], x = +rect.getAttribute('x'), y = +rect.getAttribute('y');
    return [x/w, y/h, (x + +rect.getAttribute('width'))/w, (y + +rect.getAttribute('height'))/h].every((v, i) => Math.abs(v - box[i]) < .000002);
  }, expected);
  await page.locator('[data-render-status="ready"]').waitFor();
  await page.getByText('Rendering sheet…', { exact:true }).waitFor({ state:'hidden' });
  const frame = evidenceFocus([{sheet:'fixture.pdf',bbox:expected}]).spots[0].box;
  await page.waitForFunction(frame => {
    const stage=document.querySelector('[data-presence-stage]'),canvas=document.querySelector('[data-presence-canvas]');
    const path=document.querySelector('[data-decision-focus] path')?.getAttribute('d')?.match(/^M0 0H([\d.]+)V([\d.]+)/);
    if(!stage || !canvas || !path) return false;
    const rect=canvas.getBoundingClientRect(), w=+path[1],h=+path[2];
    const expectedScale=Math.max(.05,Math.min(6,(rect.width-48)/((frame[2]-frame[0])*w),(rect.height-48)/((frame[3]-frame[1])*h)));
    const actual=Number(stage.style.transform.match(/scale\(([^)]+)\)/)?.[1]);
    return Math.abs(actual-expectedScale)<.0001;
  },frame);
  checks.push({ check: 'SVG highlight equals indexed source box', expected });
}
try {
  const graphResponse = await context.request.get(`${base}/api/projects/${pid}/sheet-graph?part=tables&limit=1000`);
  assert(graphResponse.ok()); const graph = await graphResponse.json();
  assert.equal(graph.state, 'ready'); assert(graph.items.length >= 2);
  const table = graph.items[0], row = table.rows[0], column = table.headers.find(h => h === 'FLOOR') || table.headers[1];
  const queryResponse = await context.request.get(`${base}/api/projects/${pid}/reading/query-table?row_key=${encodeURIComponent(row.key)}&include_cells=true`);
  assert(queryResponse.ok()); const query = await queryResponse.json(); assert(query.matches?.length);
  const queryFile = path.join(root, 'evidence-query.json'); fs.writeFileSync(queryFile, JSON.stringify(query));
  const python = process.env.OTP_E2E_PYTHON || path.resolve('backend/.venv/bin/python');
  const result = spawnSync(python, ['-c', 'import json,sys;sys.path.insert(0,"backend");from assistant_citations import source_link;print(json.dumps(source_link("query_table",{},json.load(open(sys.argv[1])),sys.argv[2])))', queryFile, pid], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr); const link = JSON.parse(result.stdout); assert(link.citations.length);
  const cellCite = link.citations.find(c => c.column === column); assert(cellCite);
  // the assistant runs on Kentucky AI models: the account says it has them (GET /api/ka/account features.hosted_models)
  await page.route('**/api/ka/account', r => r.fulfill({ json: {signed_in:true,account:{email:'owner@example.invalid',name:'Fictional Owner',company:'Fictional Flooring',company_id:'fictional-co',can_add_features:true},features:{plan_indexer:true,hosted_models:true,mail_ingestion:false,teams:false},error:null,can_add_features:true,teams:null,sign_in_url:'/marketplace',add_urls:{}} }));
  await page.route('**/assistant/stream', r => {
    const events = [{kind:'start',turn_id:r.request().postDataJSON().turn_id}, {kind:'tool',tool:'query_table'},
      {kind:'done_tool',tool:'query_table',ok:true,summary:'Read the indexed room row',link},
      {kind:'final',reply:`Room **${row.key}** uses **${cellCite.text}** in the ${column} column.\n\n| Room | ${column} |\n| --- | --- |\n| ${row.key} | ${cellCite.text} |`,suggestions:[]}];
    return r.fulfill({ contentType:'text/event-stream', body:events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('') });
  });
  await page.goto(base); await page.getByRole('link', { name:'Projects', exact:true }).first().waitFor();
  // the canvas dock (components/CanvasDock.jsx: Conditions · Schedules · Assistant) replaced the right-edge launchers
  const dock = page.getByRole('toolbar', { name: 'Panels', exact: true });
  const assistantBtn = dock.getByRole('button', { name: /^Assistant/ });
  assert.equal(await page.locator('.cv-dock, .as-panel').count(), 0);
  assert.equal(await page.locator('#ot-sidebar').getByRole('button', { name:/Assistant/ }).count(), 0);
  await page.keyboard.press('Control+k'); await page.getByRole('combobox',{name:'Search everything',exact:true}).fill('assistant');
  assert.equal(await page.getByText('Open the assistant',{exact:true}).count(),0); await page.keyboard.press('Escape');
  checks.push({check:'No agent outside plan view'});
  await page.goto(canvasUrl); await page.locator('[data-render-status="ready"]').waitFor();
  const readyCard = page.getByRole('button', {name:'Hide this',exact:true});
  if (await readyCard.count()) await readyCard.click();
  await dock.waitFor();
  await page.keyboard.press('Control+k'); await page.getByRole('combobox',{name:'Search everything',exact:true}).fill('assistant');
  await page.getByText('Open the assistant',{exact:true}).waitFor(); await page.keyboard.press('Escape');
  checks.push({check:'Command palette offers the robot agent only in the open plan view'});
  const dockNames = (await dock.getByRole('button').allInnerTexts()).map(t => t.trim().split('\n')[0]);
  const at = dockNames.findIndex(t => /^Schedules/.test(t)); assert(at >= 0 && /^Assistant/.test(dockNames[at + 1] || ''), JSON.stringify(dockNames));
  checks.push({check:'The canvas dock offers Schedules next to the Assistant'});
  await page.screenshot({ path:path.join(evidenceDir,'plan-agent-tab.png') });
  await page.getByRole('button', {name:'Schedules',exact:true}).click(); await schedules.locator('.ps-table').first().waitFor();
  assert.equal(await schedules.locator('.ps-table').count(), graph.items.length);
  checks.push({check:'All indexed schedules are digital tables without opening Sheets'});
  // docked against the window's right edge: the launcher strip that took the last 64 px became the floating canvas dock
  const scheduleBounds=await schedules.boundingBox();
  assert(scheduleBounds.x>500 && near(scheduleBounds.x+scheduleBounds.width,1600),'Schedules must dock beside the original plan viewer on the right '+JSON.stringify(scheduleBounds));
  await schedules.getByRole('navigation',{name:'Schedules found'}).waitFor();
  assert.equal(await page.locator('[data-tour="canvas-conditions"]').isVisible(),false,'Schedule browsing gives the drawing room without changing saved condition preferences');
  assert.equal(await schedules.locator('.ps-nav-item').count(),graph.items.length);
  // the review layer adds Status / Plans / Takeoff columns when the plan index has drawn-tag observations
  const reviewColumns = await schedules.locator('.ps-table').first().locator('thead .ps-col-status').count() ? 3 : 0;
  assert.equal(await schedules.locator('.ps-table').first().locator('thead th').count(),table.headers.length + reviewColumns,'The room identity must not be duplicated');
  checks.push({check:'Master-plan schedule index and digital detail use the Premium workspace styling'});
  await schedules.getByRole('button',{name:'Collapse all',exact:true}).click();
  assert.equal(await schedules.locator('.ps-table').count(),0);
  await schedules.getByRole('button',{name:'Expand all',exact:true}).click();
  assert.equal(await schedules.locator('.ps-table').count(),graph.items.length);
  await schedules.locator('.ps-nav-item').first().getByRole('button',{name:'View',exact:true}).click();
  await highlighted(table.region);
  assert.equal(await schedules.locator('.ps-nav-item').first().getAttribute('data-current'),'true');
  checks.push({check:'Grouped schedule navigator opens the digital detail and bounds its source on the original drawing'});
  const resize=schedules.getByRole('separator',{name:'Resize schedules',exact:true});
  await resize.focus(); await page.keyboard.press('ArrowLeft');
  assert(near((await schedules.boundingBox()).width,scheduleBounds.width+40));
  await page.keyboard.press('ArrowRight');
  assert(near((await schedules.boundingBox()).width,scheduleBounds.width));
  checks.push({check:'Schedule workspace resizes while retaining the original plan viewer'});
  await schedules.locator('.ps-title').first().click(); await highlighted(table.region);
  assert.equal(await page.locator('[data-decision-focus]').getAttribute('data-evidence-sheet'),table.sheet);
  assert.equal(await page.locator('[data-presence-canvas]').count(),1,'The original plan viewer remains the only drawing viewer');
  assert((await page.locator('[data-presence-stage] canvas').count())>=1,'The plan viewer must render the original PDF source');
  await page.screenshot({ path:path.join(evidenceDir,'schedule-table-highlight.png') });
  const first = schedules.locator('.ps-table').first();
  await first.locator('tbody th').getByRole('button', {name:row.key,exact:true}).click();
  await highlighted(scheduleCitations(table, row)[0].bbox);
  assert.equal(await page.locator('[data-decision-focus]').getAttribute('data-evidence-sheet'),row.sheet || table.sheet);
  assert.equal(await first.locator('tbody th').getByRole('button', {name:row.key,exact:true}).getAttribute('aria-pressed'), 'true');
  await page.screenshot({ path:path.join(evidenceDir,'schedule-row-highlight.png') });
  await first.locator('tbody tr').first().locator(`td[data-column="${column}"]`).getByRole('button').click();
  await highlighted(row.cells[column].bbox);
  checks.push({check:'Cell click highlights only that cell'});
  await schedules.locator('.ps-title').nth(1).click(); await highlighted(graph.items[1].region);
  await page.getByRole('button', {name:'Close schedules',exact:true}).click();
  assert.equal(await page.locator('[data-tour="canvas-conditions"]').isVisible(),true,'Closing schedules restores the conditions rail');
  await assistantBtn.click(); await page.getByLabel('Message the assistant').fill('What finish does this room use?');
  await page.getByRole('button', {name:'Send',exact:true}).click(); await page.locator('.as-md .as-cite-inline').first().waitFor();
  // hovering a citation previews the cited region (server crop) without leaving the answer
  await page.locator('.as-md .as-cite-inline').first().hover(); await page.locator('[data-source-peek] img').waitFor();
  assert.match(await page.locator('[data-source-peek]').innerText(), /Row/);
  checks.push({check:'Citation hover previews the cited source region'});
  await page.mouse.move(5, 500);
  await page.locator('.as-md .as-cite-inline').first().click();
  const sameRow = link.citations.filter(c => c.row_key === row.key && c.sheet_id === cellCite.sheet_id).map(c=>c.bbox_norm);
  await highlighted([Math.min(...sameRow.map(b=>b[0])),Math.min(...sameRow.map(b=>b[1])),Math.max(...sameRow.map(b=>b[2])),Math.max(...sameRow.map(b=>b[3]))]);
  checks.push({check:'Cited row identities in agent prose and Markdown tables open a row highlight'});
  await page.screenshot({ path:path.join(evidenceDir,'agent-citation-highlight.png') });
  await page.getByRole('button', {name:'Collapse the assistant',exact:true}).click();
  // The assistant stays available on every project page, the sheet gallery included (Assistant.jsx: project and
  // Library work share it, including pages without a drawing), so the gallery no longer hides it.
  await page.getByRole('button', {name:'Sheets',exact:true}).click(); await page.getByText('Plan set',{exact:true}).waitFor();
  await page.locator('[data-plan-index]').click(); await page.locator('[data-plan-index-table="0"]').click();
  await schedules.waitFor(); await highlighted(table.region); await assistantBtn.waitFor();
  checks.push({check:'Gallery index schedule shortcut opens the digital tables and highlights the schedule'});
  await page.getByRole('button', {name:'Close schedules',exact:true}).click();
  await page.setViewportSize({width:390,height:844}); await page.keyboard.press('Control+j');
  const panel = await page.locator('.as-panel').boundingBox(); assert(panel.x >= 0 && panel.width <= 390);
  await page.getByRole('button', {name:'Collapse the assistant',exact:true}).click();
  checks.push({check:'Agent panel fits a phone viewport'});
  await page.setViewportSize({width:1600,height:1000});
  await page.route('**/sheet-graph?*', route => new URL(route.request().url()).searchParams.get('part') === 'tables'
    ? route.fulfill({status:503,json:{detail:'Fictional schedule read failed'}}) : route.continue());
  await page.goto(canvasUrl); await page.getByRole('button', {name:'Schedules',exact:true}).click();
  await schedules.getByText('Fictional schedule read failed',{exact:true}).waitFor();
  await page.unroute('**/sheet-graph?*'); await page.getByRole('button',{name:'Retry schedules',exact:true}).click();
  await schedules.locator('.ps-table').first().waitFor();
  checks.push({check:'Failed schedule reads show an error and working retry'});
  const offsets=[];
  await page.route('**/sheet-graph?*', route => {
    const params=new URL(route.request().url()).searchParams;
    if(params.get('part') !== 'tables') return route.continue();
    const offset=Number(params.get('offset')||0); offsets.push(offset);
    return route.fulfill({json:{...graph,offset,items:graph.items.slice(offset,offset+1)}});
  });
  await page.goto(canvasUrl); await page.getByRole('button',{name:'Schedules',exact:true}).click();
  await schedules.locator('.ps-table').nth(graph.items.length-1).waitFor();
  // An index refresh can cancel an initial GET and restart it; all source
  // pages still have to arrive, in order, without duplicate digital tables.
  assert.deepEqual([...new Set(offsets)],[0,1]);
  assert.equal(await schedules.locator('.ps-table').count(),graph.items.length);
  checks.push({check:'Schedule pagination loads every digital table'});
  await page.unroute('**/sheet-graph?*');
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({checks:checks.length,errors,actualTables:graph.items.length,scriptedProvider:true},null,2));
} catch (error) {
  // Playwright request errors can include session headers; report the reason only.
  console.error(error.message.split('\n')[0]); console.error((error.stack||'').split('\n').filter(l=>l.includes('plan-evidence.mjs')).join('\n'));
  await page.screenshot({path:path.join(evidenceDir,'failure.png'),timeout:5000}).catch(() => {}); process.exitCode=1;
} finally {
  fs.writeFileSync(path.join(evidenceDir,'checks.json'),JSON.stringify({checks,errors},null,2)); await browser.close();
}
