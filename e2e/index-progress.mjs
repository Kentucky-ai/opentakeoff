// Actual upload (locked without the paid Plan Indexer) plus controlled status replies for browser state transitions.
// Uses only the invented tenant and owned PDF fixture; no model calls.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {chromium} from 'playwright';
const base=process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1','localhost'].includes(new URL(base).hostname)) throw Error('Use a disposable local tenant');
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,'utf8'));
const pdf=fs.readFileSync(new URL('../scripts/fixtures/room-finish-schedule.pdf',import.meta.url));
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH});
const ctx=await browser.newContext({viewport:{width:1440,height:1000}});
const errors=[];
let pid;
async function call(method,path,data) {
  const r=await ctx.request[method](base+path,data?{data}:{});
  assert.equal(r.status(),200,`${method} ${path}: ${await r.text()}`);
  return r.json();
}
async function upload(name,bytes) {
  const r=await ctx.request.post(`${base}/api/projects/${pid}/upload`,{multipart:{files:{name,mimeType:'application/pdf',buffer:bytes}}});
  assert.equal(r.status(),200);
}
// Reading plans is the paid Plan Indexer (a Kentucky AI account). This build has no account, so the real upload must
// answer "locked" with the Add card, never a silent "indexing" that never ends; the progress states below are then
// driven with replies shaped like a ready index of exactly what was uploaded.
async function lockedIndex(nFiles) {
  const index=await call('get',`/api/projects/${pid}/plan-index`);
  assert.equal(index.state,'locked',`a build without the Plan Indexer answers locked (got ${index.state})`);
  assert.equal(index.locked?.code,'paid_feature_locked');
  assert.equal(index.locked?.feature,'plan_indexer');
  assert.ok(index.pages_total>0,'the upload is counted');
  const per=index.pages_total/nFiles;
  const files=Array.from({length:nFiles},(_,i)=>({name:i?'second.pdf':'schedule.pdf',pages:per,pages_indexed:per}));
  return {...index,state:'ready',locked:undefined,pages_read:index.pages_total,pages_indexed:index.pages_total,files,
    graph:{...(index.graph||{}),tables:1,schedules:1}};
}
try {
  await call('post','/api/login',{name:seats[0].email,password:seats[0].password,accept_terms:true});
  pid=(await call('post','/api/projects',{name:'Synthetic Index Progress'})).id;
  await upload('schedule.pdf',pdf);
  const first=await lockedIndex(1);
  assert.equal(first.pages_indexed,first.pages_total);
  assert.ok(first.graph.tables>0);
  const ann=await call('get',`/api/projects/${pid}/canvas/annotations`);
  await call('put',`/api/projects/${pid}/canvas/annotations`,{...ann,sheet_tabs:['schedule.pdf']});
  const page=await ctx.newPage();
  page.on('pageerror',e=>errors.push(e.message));
  let reply={...first,state:'indexing',pages_read:0,pages_indexed:0,progress:{stage:'pages',file:'schedule.pdf',done:0,total:first.pages_total}};
  await page.route(`**/api/projects/${pid}/plan-index?*`,route=>route.fulfill({json:reply}));
  await page.goto(`${base}/projects/${pid}/canvas`);
  const bar=page.locator('[data-index-progress]').first();
  // the compact status-bar line names the stage and its count while busy (lib/planIndexStatus progressWords)
  await bar.getByText(/^Parsing sheets · 0 of \d+ page/).waitFor();
  assert.equal(await bar.getByRole('progressbar').getAttribute('aria-valuenow'),'0');
  assert.equal(await page.locator('[data-next-step]').count(),0,'busy parsing stays in the strip, not a floating card');
  await page.waitForFunction(() => !document.body.textContent.includes('Rendering sheet…'));
  if(process.env.OTP_INDEX_SCREENSHOT_DIR) {
    fs.mkdirSync(process.env.OTP_INDEX_SCREENSHOT_DIR,{recursive:true});
    await page.screenshot({path:`${process.env.OTP_INDEX_SCREENSHOT_DIR}/reading.png`});
  }
  reply={...reply,pages_read:first.pages_total,progress:{stage:'schedules',done:0,total:0}};
  await bar.getByText(/^Finding schedules/).waitFor({timeout:15000});
  // the bar is the whole pass weighted across stages (UX audit #47): schedule assembly sits at its stage's floor, past
  // the pages stage and never at 100% done
  const assembling=Number(await bar.getByRole('progressbar').getAttribute('aria-valuenow'));
  assert(assembling>0&&assembling<100,`schedule assembly must not show 100% done (shows ${assembling}%)`);
  reply=first;
  // a read, healthy set leaves the progress strip quiet (quietWhenReady) without popping a floating card
  await bar.waitFor({state:'detached',timeout:15000});
  if(process.env.OTP_INDEX_SCREENSHOT_DIR) await page.screenshot({path:`${process.env.OTP_INDEX_SCREENSHOT_DIR}/ready.png`});
  // Add another actual PDF while this ready canvas remains mounted. The hook
  // must discover it without a project switch or remount.
  await upload('second.pdf',Buffer.concat([pdf,Buffer.from('\n% second synthetic source\n')]));
  const second=await lockedIndex(2);
  assert.equal(second.files.length,2);
  assert.equal(second.pages_total,2*first.pages_total);
  reply={...second,state:'indexing',pages_read:first.pages_total,progress:{stage:'pages',file:'second.pdf',done:0,total:first.pages_total}};
  await bar.getByText(/^Parsing sheets · \d+ of \d+ page/).waitFor({timeout:15000});
  await bar.locator('button').first().hover();
  assert.match(await bar.locator('button').first().getAttribute('title'),/second.pdf/);
  reply={...second,files:second.files.map((f,i)=>i?{...f,error:'could not read'}:f)};
  await bar.getByText('Some pages could not be read',{exact:true}).waitFor({timeout:15000});
  assert.notEqual(await bar.locator('button').first().evaluate(el=>getComputedStyle(el).color),'rgb(154, 240, 192)');
  await page.locator('[data-next-step=failed] button[aria-label="Hide this"]').click();
  assert.equal(await page.locator('[data-next-step]').count(),0);
  assert.equal(await bar.count(),1,'dismissing the failure card must retain the progress strip');
  reply={...second,graph:{...second.graph,tables:0}};
  await bar.getByText('Drawings read · no schedules found',{exact:true}).waitFor({timeout:15000});
  await bar.locator('button').first().click();
  await page.locator('[data-plan-index]').waitFor();
  await page.locator('[data-plan-index]').click();
  await page.locator('[data-plan-index-panel]').getByText('second.pdf',{exact:true}).waitFor();
  // Project/Docs surfaces use the same progress contract.
  // (the Documents stage shows its own reading status and hides the shared progress strip while it is open)
  await page.goto(`${base}/projects/${pid}#documents`);
  await page.getByRole('tab',{name:/^AI reading/}).or(page.getByRole('button',{name:/^AI reading/})).first().click();   // the Documents stage's reading view
  await page.locator('[data-index-state]:visible').filter({hasText:/^Drawings read · no schedules found/}).first().waitFor();
  assert.deepEqual(errors,[]);
  console.log('Index progress UI: real upload answers locked without the Plan Indexer, page and schedule states, second upload without remount, incomplete/no-schedule states, dismissal and gallery/Docs verified');
} finally {
  if(pid)await ctx.request.delete(`${base}/api/projects/${pid}`);
  await browser.close();
}
