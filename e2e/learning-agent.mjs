// Fictional real API + browser review. Only the stored chat transport is scripted.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8017';
assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output=process.env.OTP_E2E_EVIDENCE;if(output)fs.mkdirSync(output,{recursive:true});
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1050}}),page=await context.newPage();
const errors=[],external=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(/anthropic|cerebras|openai|\/assistant\/(chat|stream)/i.test(r.url()))external.push(r.url());});
async function json(r){assert(r.ok(),await r.text());return r.json();}
const get=url=>context.request.get(base+url).then(json);
const post=(url,data)=>context.request.post(base+url,{data}).then(json);
async function op(pid,id,fields,operation='update'){
  const state=await get(`/api/projects/${pid}/state`);
  return post(`/api/projects/${pid}/ops`,{base_seq:state.seq,ops:[{kind:'condition',id,op:operation,fields,client_op_id:crypto.randomUUID()}]});
}
// Conditions carry the project's work package (new projects are active on 'general'); the app files a bare one under it.
try {
  await post('/api/login',{name:seats[0].email,password:seats[0].password,accept_terms:true});
  let settings=await get('/api/learning/settings');
  await context.request.put(base+'/api/company/learning',{data:{enabled:true,retention_days:30,revision:settings.policy_revision}}).then(json);
  settings=await get('/api/learning/settings');
  await context.request.patch(base+'/api/learning/settings',{data:{state:'ENABLED',revision:settings.revision,consent_version:settings.consent_version}}).then(json);
  const source=(await post('/api/projects',{name:'Fictional teaching blueprint'})).id;
  await op(source,'source',{id:'source',trade:'flooring',work_package_id:'general',finish_tag:'SOURCE',buildup:[{key:'source-row',waste_pct:.05}]},'create');
  const sid=crypto.randomUUID();await post('/api/learning/teach/'+sid,{action:'start',project_id:source});
  await op(source,'source',{finish_tag:'LEARNED'});await op(source,'source',{buildup:[{key:'source-row',waste_pct:.08}]});
  await post('/api/learning/teach/'+sid,{action:'finish',project_id:source});
  const body={source_kind:'teach',source_id:sid,start_index:0,end_index:1,region:'US-KY'};
  const compiled=await post('/api/learning/workflows/compile',body);
  const workflow=await post('/api/learning/workflows',{...body,name:'Fictional text workflow',source_digest:compiled.source_digest,request_id:crypto.randomUUID()});
  const pid=(await post('/api/projects',{name:'Different fictional blueprint'})).id;
  await op(pid,'target',{id:'target',trade:'flooring',work_package_id:'general',finish_tag:'TARGET',buildup:[{key:'target-row',item:'Fictional material',waste_pct:.05}]},'create');
  const before=await get(`/api/projects/${pid}/state`);
  const root=`/api/projects/${pid}/learning-agent`;
  const found=await get(root+'/workflows?query=Fictional');assert.equal(found.workflows[0].id,workflow.id);
  const handoff=await post(root+'/review',{workflow_id:workflow.id,workflow_revision:workflow.revision});
  assert.equal(handoff.status,'human_review_required');assert.equal(handoff.executable,false);
  const link={kind:'workflow_review',project_id:pid,workflow_id:handoff.workflow.id,workflow_revision:handoff.workflow.revision};
  // Replay the same bounded link the real loop emits. No provider request is made.
  await page.route(/\/api\/assistant\/conversations(?:\/[^?]+)?\?project_id=/,route=>{
    const single=new URL(route.request().url()).pathname.endsWith('/c_workflow_fixture');
    const value=single?{id:'c_workflow_fixture',turns:[{id:'t_fixture',ask:'Use my saved workflow',reply:'Ready for your review. No project changed.',steps:[{tool:'review_saved_workflow',state:'ok',summary:'Ready for your review',link}]}]}:
      {conversations:[{id:'c_workflow_fixture',title:'Saved workflow',updated:1}]};
    return route.fulfill({json:value});
  });
  await page.goto(base+`/projects/${pid}`);
  await page.getByRole('heading',{name:'Different fictional blueprint',exact:true}).waitFor();
  await page.evaluate(()=>window.dispatchEvent(new Event('spline:ask-open')));
  await page.getByRole('link',{name:/Review saved workflow/}).waitFor();
  if(output)await page.screenshot({path:path.join(output,'text-workflow-handoff.png'),fullPage:true});
  await page.getByRole('link',{name:/Review saved workflow/}).click();
  const preview=page.getByRole('region',{name:'Workflow project preview'});
  await preview.waitFor();
  await page.waitForFunction(project=>document.querySelector('select[aria-label="Target project"]')?.value===project,pid);
  assert.equal(await preview.getByLabel('Target project',{exact:true}).inputValue(),pid);
  assert.equal(await preview.getByLabel('TARGET',{exact:true}).isChecked(),false);
  assert.deepEqual(await get(`/api/projects/${pid}/state`),before);
  await preview.getByLabel('TARGET',{exact:true}).check();
  await preview.getByLabel('New finish tag for TARGET',{exact:true}).fill('REVIEWED');
  await preview.getByLabel(/Fictional material/).check();
  // Human confirmation is still blank after the assistant handoff.
  const confirm=preview.getByRole('checkbox',{name:/specifications/});
  assert.equal(await confirm.isChecked(),false);
  await confirm.check();
  await preview.getByRole('button',{name:'Preview selected changes',exact:true}).click();
  await preview.getByRole('button',{name:'Approve these exact changes',exact:true}).waitFor();
  assert.deepEqual(await get(`/api/projects/${pid}/state`),before);
  await preview.getByRole('button',{name:'Approve these exact changes',exact:true}).scrollIntoViewIfNeeded();
  if(output)await page.screenshot({path:path.join(output,'text-workflow-review.png'),fullPage:true});
  // A second SPA handoff for the same workflow must reset the target and choices.
  await page.evaluate(({id,revision,project})=>{
    const url=`/settings?workflow=${id}&revision=${revision}&project=${project}#account`;
    window.history.pushState(null,'',url);window.dispatchEvent(new PopStateEvent('popstate'));
  },{id:workflow.id,revision:workflow.revision,project:source});
  await page.waitForFunction(project=>document.querySelector('select[aria-label="Target project"]')?.value===project,source);
  assert.equal(await preview.getByRole('checkbox',{name:/specifications/}).isChecked(),false);
  // A stale chat link must never silently select a newer workflow revision.
  await page.evaluate(({id,project})=>{
    window.history.pushState(null,'',`/settings?workflow=${id}&revision=999&project=${project}#account`);
    window.dispatchEvent(new PopStateEvent('popstate'));
  },{id:workflow.id,project:pid});
  await page.getByText('This workflow changed or is unavailable. Select a current draft to review it again.',{exact:true}).waitFor();
  assert.equal(await page.getByRole('region',{name:'Workflow project preview'}).count(),0);
  assert.deepEqual(await get(`/api/projects/${pid}/state`),before);
  assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
  console.log('PASS: real private lookup, chat review link, fresh target binding, unchecked specification confirmation, native preview without mutation, stale handoff refusal; zero provider calls.');
} finally {await browser.close();}
