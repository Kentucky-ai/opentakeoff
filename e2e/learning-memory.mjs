// Real, fictional-tenant preference -> company review -> versioned workflow reuse.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8016';
assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output=process.env.OTP_E2E_EVIDENCE;if(output)fs.mkdirSync(output,{recursive:true});
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
const manager=await browser.newContext({viewport:{width:1440,height:1050}}), peer=await browser.newContext({viewport:{width:1440,height:1050}});
const page=await manager.newPage(), other=await peer.newPage();
const errors=[],forbidden=[],projects=[];
for(const p of [page,other]){p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(/anthropic|cerebras|openai|\/assistant\/(chat|stream)/i.test(r.url()))forbidden.push(r.url());});}
async function json(r){assert(r.ok(),await r.text());return r.json();}
async function get(ctx,url){return ctx.request.get(base+url).then(json);}
async function post(ctx,url,data){return ctx.request.post(base+url,{data}).then(json);}
async function signIn(ctx,seat){await post(ctx,'/api/login',{name:seat.email,password:seat.password,accept_terms:true});}
async function enable(ctx){const s=await get(ctx,'/api/learning/settings');await ctx.request.patch(base+'/api/learning/settings',{data:{state:'ENABLED',revision:s.revision,consent_version:s.consent_version}}).then(json);}
async function project(ctx,name){const p=await post(ctx,'/api/projects',{name});projects.push(p.id);return p.id;}
async function op(ctx,pid,id,fields,operation='update'){
  const state=await get(ctx,`/api/projects/${pid}/state`);
  await post(ctx,`/api/projects/${pid}/ops`,{base_seq:state.seq,ops:[{kind:'condition',id,op:operation,fields,client_op_id:crypto.randomUUID()}]});
}
async function settingsPage(p){await p.goto(base+'/settings#account');await p.getByRole('heading',{name:'Private preferences and company standards',exact:true}).waitFor();}
async function share(p,card){await card.getByRole('button',{name:'Propose company standard',exact:true}).click();await card.getByRole('button',{name:'Submit for manager review',exact:true}).click();await p.getByText('Snapshot submitted for manager review.',{exact:true}).waitFor();}
let priorTrades=null;
// Conditions carry the project's work package (new projects are active on 'general'); the app files a bare one under it.
try{
  await signIn(manager,seats[0]);
  // Preferences are offered for General and the trades the company bids: the company picks Flooring (restored below).
  priorTrades=(await get(manager,'/api/settings')).trades_in_scope||[];
  if(!priorTrades.map(t=>String(t).toLowerCase()).includes('flooring'))await post(manager,'/api/settings',{trades_in_scope:[...priorTrades,'flooring']});
  let settings=await get(manager,'/api/learning/settings');
  if(settings.policy_revision){await manager.request.delete(base+'/api/company/learning',{data:{revision:settings.policy_revision,confirmation:'DELETE_LEARNING_RECORDS'}}).then(json);settings=await get(manager,'/api/learning/settings');}
  await manager.request.put(base+'/api/company/learning',{data:{enabled:true,retention_days:30,revision:settings.policy_revision}}).then(json);await enable(manager);
  const source=await project(manager,'Fictional memory source');
  await op(manager,source,'recorded',{id:'recorded',trade:'flooring',work_package_id:'general',finish_tag:'SOURCE',buildup:[{key:'row',waste_pct:.05}]},'create');
  const sid=crypto.randomUUID();await post(manager,'/api/learning/teach/'+sid,{action:'start',project_id:source});
  await op(manager,source,'recorded',{finish_tag:'RECORDED'});await op(manager,source,'recorded',{buildup:[{key:'row',waste_pct:.08}]});
  await post(manager,'/api/learning/teach/'+sid,{action:'finish',project_id:source});
  const sourceBody={source_kind:'teach',source_id:sid,start_index:0,end_index:1,region:'US-KY'};
  const compiled=await post(manager,'/api/learning/workflows/compile',sourceBody);
  await post(manager,'/api/learning/workflows',{...sourceBody,name:'Fictional company procedure',source_digest:compiled.source_digest,request_id:crypto.randomUUID()});
  await settingsPage(page);await page.getByText('Remember a waste preference',{exact:true}).click();
  // the trade now starts on General: choose Flooring, the workflow's trade
  await page.getByLabel('Preference trade',{exact:true}).selectOption('flooring');
  await page.getByLabel('Preference region',{exact:true}).fill('US-KY');await page.getByLabel('Remembered waste percentage',{exact:true}).fill('8');
  let lostBody;
  await page.route('**/api/learning/preferences',async route=>{
    if(route.request().method()!=='POST')return route.continue();lostBody=route.request().postDataJSON();const accepted=await route.fetch();assert(accepted.ok());
    await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Fixture: preference response lost'})});
  });
  await page.getByRole('button',{name:'Save private preference',exact:true}).click();await page.getByText('Fixture: preference response lost',{exact:true}).waitFor();await page.unroute('**/api/learning/preferences');
  const retried=page.waitForRequest(r=>r.method()==='POST'&&r.url().endsWith('/learning/preferences'));
  await page.getByRole('button',{name:'Save private preference',exact:true}).click();assert.deepEqual((await retried).postDataJSON(),lostBody);
  const pref=page.getByRole('article',{name:'Private preference flooring US-KY',exact:true});await pref.waitFor();
  assert.equal((await get(manager,'/api/learning/preferences')).preferences.length,1);
  await share(page,pref);
  const review=page.getByRole('article',{name:'Review Waste allowance US-KY',exact:true});await review.waitFor();
  await review.getByLabel('I reviewed the shared scope and changes.',{exact:true}).check();await review.getByRole('button',{name:'Approve company standard',exact:true}).click();
  await page.getByText('Company standard published.',{exact:true}).waitFor();
  await pref.getByLabel('Private waste percentage',{exact:true}).fill('14');await pref.getByRole('button',{name:'Save preference changes',exact:true}).click();await page.getByText('Private preference updated.',{exact:true}).waitFor();
  assert.equal((await post(manager,'/api/learning/memory/resolve',{trade:'flooring',region:'US-KY'})).selected.value,8);
  await share(page,pref);await review.getByLabel('I reviewed the shared scope and changes.',{exact:true}).check();
  if(output)await page.screenshot({path:path.join(output,'company-review.png'),fullPage:true});
  await review.getByRole('button',{name:'Approve company standard',exact:true}).click();await page.getByText('Company standard published.',{exact:true}).waitFor();
  const standard=page.getByRole('article',{name:'Company standard Waste allowance US-KY',exact:true});
  await standard.getByText(/pinned version 2/).waitFor();
  await standard.getByText('Review and pin a company version',{exact:true}).click();await standard.getByLabel('Published version',{exact:true}).selectOption('1');
  await standard.getByRole('button',{name:'Save company version',exact:true}).click();await page.getByText('Company version pin saved. Existing project conditions were not changed.',{exact:true}).waitFor();
  assert.equal((await post(manager,'/api/learning/memory/resolve',{trade:'flooring',region:'US-KY'})).selected.value,8);
  const workflow=page.getByRole('article',{name:'Workflow Fictional company procedure',exact:true});await share(page,workflow);
  const workflowReview=page.getByRole('article',{name:'Review Fictional company procedure US-KY',exact:true});
  await workflowReview.getByLabel('I reviewed the shared scope and changes.',{exact:true}).check();await workflowReview.getByRole('button',{name:'Approve company standard',exact:true}).click();await page.getByText('Company standard published.',{exact:true}).waitFor();
  await signIn(peer,seats[1]);await enable(peer);
  assert.deepEqual((await get(peer,'/api/learning/preferences')).preferences,[]);
  assert.deepEqual((await get(peer,'/api/learning/workflows')).workflows,[]);
  await post(peer,'/api/learning/preferences',{trade:'flooring',region:'US-KY',value:21,request_id:crypto.randomUUID()});
  assert.equal((await post(peer,'/api/learning/memory/resolve',{trade:'flooring',region:'US-KY'})).selected.value,8);
  const pid=await project(peer,'Fictional new memory target');
  await op(peer,pid,'target',{id:'target',trade:'flooring',work_package_id:'general',finish_tag:'TARGET',buildup:[{key:'material',item:'Fictional material',waste_pct:.05,unit_cost:83}]},'create');
  await settingsPage(other);
  const companyWorkflow=other.getByRole('article',{name:'Company standard Fictional company procedure US-KY',exact:true});
  await companyWorkflow.getByRole('button',{name:'Save this company workflow for me',exact:true}).click();
  const adopted=other.getByRole('article',{name:'Workflow Fictional company procedure',exact:true});await adopted.waitFor();
  await adopted.getByRole('button',{name:'Preview on a project',exact:true}).click();
  const preview=other.getByRole('region',{name:'Workflow project preview',exact:true});
  async function choose(){
    await preview.getByLabel('TARGET',{exact:true}).check();await preview.getByLabel('New finish tag for TARGET',{exact:true}).fill('RESULT');
    await preview.getByLabel('Fictional material · current 5%',{exact:true}).check();
    await preview.getByRole('button',{name:'Find remembered allowance',exact:true}).click();
    await preview.getByRole('button',{name:'Use remembered allowance',exact:true}).click();
    await preview.getByLabel("I reviewed this project's specifications and the workflow's US-KY scope.",{exact:true}).check();
    await preview.getByRole('button',{name:'Preview selected changes',exact:true}).click();
    await preview.getByRole('button',{name:'Approve these exact changes',exact:true}).click();
    await preview.getByRole('button',{name:'Apply approved changes',exact:true}).waitFor();
  }
  await preview.getByLabel('Target project',{exact:true}).selectOption(pid);await choose();
  assert.equal(await preview.getByLabel('Waste percentage for selected rows',{exact:true}).inputValue(),'8');
  if(output)await other.screenshot({path:path.join(output,'remembered-preview.png'),fullPage:true});
  const before=await get(peer,`/api/projects/${pid}/state`);
  const company=(await get(manager,'/api/learning/company-standards')).standards.find(s=>s.kind==='preference');
  await post(manager,`/api/learning/company-standards/${company.id}/pin`,{revision:company.revision,version:2,enabled:true});
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).click();
  await preview.getByText('Remembered allowance changed; review and select it again',{exact:true}).waitFor();
  assert.deepEqual(await get(peer,`/api/projects/${pid}/state`),before);
  await preview.getByRole('button',{name:'Refresh project conditions',exact:true}).click();await choose();
  assert.equal(await preview.getByLabel('Waste percentage for selected rows',{exact:true}).inputValue(),'14');
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).click();await preview.getByRole('button',{name:'Undo this workflow',exact:true}).waitFor();
  const after=await get(peer,`/api/projects/${pid}/state`);assert.equal(after.annotations.conditions[0].buildup[0].waste_pct,.14);assert.equal(after.annotations.conditions[0].buildup[0].unit_cost,83);
  await preview.getByRole('button',{name:'Undo this workflow',exact:true}).click();await preview.getByLabel('TARGET',{exact:true}).waitFor();
  assert.deepEqual((await get(peer,`/api/projects/${pid}/state`)).annotations.conditions,before.annotations.conditions);
  await other.setViewportSize({width:390,height:844});
  if((await other.locator('#ot-sidebar').getAttribute('class'))?.split(' ').includes('is-open'))await other.getByRole('button',{name:'Close navigation',exact:true}).click();
  await other.waitForFunction(()=>document.querySelector('#ot-sidebar').getBoundingClientRect().right<=0);await preview.scrollIntoViewIfNeeded();
  assert(await other.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));if(output)await other.screenshot({path:path.join(output,'memory-mobile.png'),fullPage:true});
  assert.deepEqual(errors,[]);assert.deepEqual(forbidden,[]);
  console.log('PASS: private preference lost-response retry, deliberate shared snapshots, manager review, version rollback, peer isolation, company precedence, workflow adoption, new-project memory selection, stale-memory apply refusal, native apply/undo, 390px layout; no model or analytics calls.');
} catch(error){if(output)await page.screenshot({path:path.join(output,'failure-manager.png'),fullPage:true});if(output)await other.screenshot({path:path.join(output,'failure-peer.png'),fullPage:true});throw error;}
finally {if(priorTrades)await manager.request.post(base+'/api/settings',{data:{trades_in_scope:priorTrades}});for(const id of projects)await manager.request.delete(base+`/api/projects/${id}`);await browser.close();}
