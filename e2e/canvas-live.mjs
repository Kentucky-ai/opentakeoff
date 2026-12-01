import assert from 'node:assert/strict';
import fs from 'node:fs';
import { openQuantities } from './canvasTools.mjs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const contexts = await Promise.all([browser.newContext({viewport:{width:1440,height:1100}}), browser.newContext({viewport:{width:1440,height:1100}})]);
const errors = [], writes = [];
let pid, pages = [];
async function json(context, method, path, data) {
  const response = await context.request[method](base + path, data ? {data} : {});
  assert.equal(response.status(),200,`${method} ${path}: ${response.status()} ${await response.text()}`);
  return response.json();
}
try {
  for (let i=0;i<2;i++) await json(contexts[i],'post','/api/login',{name:seats[i].email,password:seats[i].password,accept_terms:true});
  const created=await json(contexts[0],'post','/api/projects',{name:'Maple Clinic'});pid=created.id;
  const workPackage=created.active_work_package_id||'general';
  const root=`/api/projects/${pid}`;
  const otherUser=await json(contexts[1],'get','/api/me');
  await json(contexts[0],'post',root+'/members',{user_id:otherUser.user_id,role:'estimator'});
  const upload=await contexts[0].request.post(base+root+'/upload',{multipart:{files:{name:'A101.pdf',mimeType:'application/pdf',buffer:pdf}}});assert.equal(upload.status(),200);
  // seeded in the project's active work package, as the canvas files a condition: a bare one gets filed under it on
  // open, which is a write the reopen checks would (rightly) count
  const condition={id:'c1',work_package_id:workPackage,finish_tag:'LVT-1',flooring_type:'lvt',surface:'floor',color:'#55aa88',buildup:[{key:'b1',role:'finish',item:'Synthetic finish',unit:'sf',waste_pct:0.1}]};
  const shape={id:'s1',sheet_id:'A101.pdf',condition_id:'c1',kind:'area',verts_norm:[[0.2,0.2],[0.5,0.2],[0.5,0.5],[0.2,0.5]],origin:{reviewed:true}};
  await json(contexts[0],'put',root+'/canvas/annotations',{conditions:[condition],shapes:[shape],sheets:[{sheet_id:'A101.pdf',units_per_px:1}],sheet_tabs:['A101.pdf'],units:'imperial'});
  pages=await Promise.all(contexts.map(context=>context.newPage()));
  for(const page of pages){page.on('pageerror',error=>errors.push(error.message));page.on('request',request=>{if(request.method()==='POST'&&request.url().endsWith('/ops'))writes.push(request.postDataJSON());});}
  await Promise.all(pages.map(page=>page.goto(`${base}/projects/${pid}/canvas`)));
  for (const page of pages) {
    if (!await page.getByLabel('Materials for LVT-1').isVisible()) await openQuantities(page);
  }
  await Promise.all(pages.map(page=>page.getByLabel('Materials for LVT-1').waitFor()));
  await Promise.all(pages.map(page=>page.getByLabel('Materials for LVT-1').click()));
  const field=page=>page.locator('input[name="finish-waste-pct"]');
  await Promise.all(pages.map(page=>field(page).waitFor()));
  await Promise.all(pages.map(page=>page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor()));
  async function remote(ops){const seq=(await json(contexts[1],'get',root+'/state')).seq;return json(contexts[1],'post',root+'/ops',{base_seq:seq,ops});}
  await remote([{kind:'shape',id:'s2',op:'create',fields:{...shape,id:'s2',verts_norm:[[0.6,0.6],[0.8,0.6],[0.8,0.8],[0.6,0.8]]},client_op_id:'browser-remote-shape'}]);
  await Promise.all(pages.map(page=>page.locator('.cv-status [data-shape-count="2"]').waitFor()));
  await pages[0].keyboard.press('Control+z');
  assert.equal((await json(contexts[0],'get',root+'/state')).annotations.shapes.length,2);
  await field(pages[0]).fill('14');
  await pages[0].waitForResponse(response=>response.url().endsWith('/ops')&&response.status()===200);
  await pages[1].waitForFunction(()=>document.querySelector('input[name="finish-waste-pct"]')?.value==='14');
  assert.ok(writes.some(batch=>batch.ops.some(op=>op.kind==='condition'&&op.fields.buildup?.[0]?.waste_pct===0.14)));
  await Promise.all(pages.map(page=>page.locator('.cv-status[data-save-state=saved], .cv-status[data-save-state=idle]').first().waitFor())); // the auto-send has booked its quantities
  const idleWrites=writes.length;
  await pages[0].waitForTimeout(1800); // observation window for an ABSENCE (no echo): three autosave debounces, not a wait for progress
  assert.equal(writes.length,idleWrites,'idle peers must not echo session heartbeats');
  // A teammate's waste change that lands while this tab edits the same value: the tab's edit saves over it (the later
  // edit wins) and an edit flag names both values, offering to keep the saved one or put the teammate's back
  // (EditFlagsTray; it replaced the blocking "Use stored values / Save my changes" bar for numeric edits).
  const flags=page=>page.locator('[data-edit-flags]');
  async function financialConflict(local,stored,id){
    await field(pages[0]).fill(String(local));
    const current=(await json(contexts[1],'get',root+'/state')).annotations.conditions[0];
    await remote([{kind:'condition',id:'c1',op:'update',fields:{buildup:current.buildup.map(row=>({...row,waste_pct:stored/100}))},client_op_id:id}]);
    await flags(pages[0]).getByText(new RegExp(`changed waste on LVT-1 \\(Synthetic finish\\) .*${stored}% while you edited`)).waitFor({timeout:20000});
    assert.equal(await field(pages[0]).inputValue(),String(local),'remote edit must preserve the local draft');
  }
  await financialConflict(20,30,'remote-waste-1');
  if(process.env.OTP_E2E_SCREENSHOTS) await pages[0].screenshot({path:process.env.OTP_E2E_SCREENSHOTS+'/canvas-conflict.png'});
  await flags(pages[0]).getByRole('button',{name:/^Put back .*'s 30%$/}).click();
  await Promise.all(pages.map(page=>page.waitForFunction(()=>document.querySelector('input[name="finish-waste-pct"]')?.value==='30')));
  await financialConflict(22,25,'remote-waste-2');
  await flags(pages[0]).getByRole('button',{name:'Keep 22%',exact:true}).click();
  await Promise.all(pages.map(page=>page.waitForFunction(()=>document.querySelector('input[name="finish-waste-pct"]')?.value==='22')));
  assert.equal((await json(contexts[0],'get',root+'/state')).annotations.conditions[0].buildup[0].waste_pct,0.22);
  let release, dropped, lostIds;
  const gate=new Promise(resolve=>{release=resolve;}), lost=new Promise(resolve=>{dropped=resolve;});
  let loseResponse=true;
  await pages[0].route('**/ops',async route=>{
    if(loseResponse){
      loseResponse=false;lostIds=route.request().postDataJSON().ops.map(op=>op.client_op_id);
      const response=await route.fetch();assert.equal(response.status(),200);
      await route.abort('failed');dropped(); // committed; this browser never gets its receipt
    }else{await gate;await route.continue();}
  });
  pages[0].on('dialog',dialog=>dialog.accept());
  await field(pages[0]).fill('32');await lost;
  const later=(await json(contexts[1],'get',root+'/state')).annotations.conditions[0];
  await remote([{kind:'condition',id:'c1',op:'update',fields:{buildup:later.buildup.map(row=>({...row,waste_pct:0.35}))},client_op_id:'deliberate-later-waste'}]);
  await pages[0].reload();
  await openQuantities(pages[0]);
  await pages[0].getByLabel('Materials for LVT-1').waitFor();
  await pages[0].getByLabel('Materials for LVT-1').click();
  assert.ok(await pages[0].evaluate(()=>Object.keys(sessionStorage).filter(key=>key.startsWith('otp:outbox:')).some(key=>JSON.parse(sessionStorage.getItem(key)).length)));
  release();
  await pages[0].locator('.cv-status[data-save-state=saved]').waitFor();
  await pages[1].waitForFunction(()=>document.querySelector('input[name="finish-waste-pct"]')?.value==='35');
  await pages[0].waitForFunction(()=>document.querySelector('input[name="finish-waste-pct"]')?.value==='35');
  const replayed=writes.filter(batch=>batch.ops.some(op=>op.client_op_id===lostIds[0]));
  assert.ok(replayed.length>=2);assert.deepEqual(replayed[0],replayed.at(-1),'reload must preserve UUIDs and original base');
  await pages[0].unroute('**/ops');
  if(process.env.OTP_E2E_SCREENSHOTS) await pages[1].screenshot({path:process.env.OTP_E2E_SCREENSHOTS+'/canvas-live.png'});
  assert.deepEqual(errors,[]);
  console.log('Two real browsers: pushed shape/undo safety, partial saves, no idle echo, local draft preserved, edit-flag choices, lost commit response/reload replay, preserving a later attributed edit and convergence passed');
} catch (error) {
  console.error('Page errors:', errors);
  console.error('Synthetic write patches:', JSON.stringify(writes.map(batch=>batch.ops.map(op=>({kind:op.kind,id:op.id,op:op.op,fields:op.fields,unset:op.unset})))));
  if (pages[0]) { console.error((await pages[0].locator('body').innerText()).slice(-4000)); await pages[0].screenshot({path:'/tmp/otp-canvas-debug.png'}); }
  throw error;
} finally {if(pid)await contexts[0].request.delete(base+`/api/projects/${pid}`);await browser.close();}
