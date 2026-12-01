// Explicit human approval and native atomic execution in a fictional tenant.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8015';
assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output = process.env.OTP_E2E_EVIDENCE;
if(output) fs.mkdirSync(output,{recursive:true});
const browser = await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
const context = await browser.newContext({viewport:{width:1440,height:1050}}), page = await context.newPage();
const errors=[], forbidden=[], projects=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(/anthropic|cerebras|openai|\/assistant\/(chat|stream)/i.test(r.url()))forbidden.push(r.url());});
async function json(r){assert(r.ok(),await r.text());return r.json();}
const state = id => context.request.get(base+`/api/projects/${id}/state`).then(json);
const settings = () => context.request.get(base+'/api/learning/settings').then(json);
async function op(pid,id,operation,fields,kind='condition'){
  await context.request.post(base+`/api/projects/${pid}/ops`,{data:{base_seq:(await state(pid)).seq,
    ops:[{kind,id,op:operation,fields,client_op_id:crypto.randomUUID()}]}}).then(json);
}
async function project(name){const p=await context.request.post(base+'/api/projects',{data:{name}}).then(json);projects.push(p.id);return p.id;}
// Conditions carry the project's work package (new projects are active on 'general'); the app files a bare one under it.
try {
  await context.request.post(base+'/api/login',{data:{name:seats[0].email,password:seats[0].password,accept_terms:true}}).then(json);
  let pref=await settings();
  if(pref.revision) await context.request.patch(base+'/api/learning/settings',{data:{state:'REVOKED',revision:pref.revision}}).then(json);
  pref=await settings();
  if(!pref.company_enabled) await context.request.put(base+'/api/company/learning',{data:{enabled:true,retention_days:30,revision:pref.policy_revision}}).then(json);
  pref=await settings();
  await context.request.patch(base+'/api/learning/settings',{data:{state:'ENABLED',revision:pref.revision,consent_version:pref.consent_version}}).then(json);
  const source=await project('Fictional source workflow'), target=await project('Fictional different target');
  await op(source,'source-condition','create',{id:'source-condition',trade:'flooring',work_package_id:'general',finish_tag:'SOURCE',buildup:[{key:'source-row',waste_pct:.05}]});
  const sid=crypto.randomUUID();
  await context.request.post(base+'/api/learning/teach/'+sid,{data:{action:'start',project_id:source}}).then(json);
  await op(source,'source-condition','update',{finish_tag:'SOURCE-RENAMED'});
  await op(source,'source-condition','update',{buildup:[{key:'source-row',waste_pct:.08}]});
  await context.request.post(base+'/api/learning/teach/'+sid,{data:{action:'finish',project_id:source}}).then(json);
  for(const label of ['A','B']) {
    await op(target,'target-'+label,'create',{id:'target-'+label,trade:'flooring',work_package_id:'general',finish_tag:'TARGET-'+label,
      buildup:[{key:'material-'+label,item:'Fictional material '+label,role:'finish',waste_pct:.05,unit_cost:83},
        {key:'labor-'+label,item:'Fictional labor '+label,role:'labor',waste_pct:0}]});
    await op(target,'shape-'+label,'create',{id:'shape-'+label,condition_id:'target-'+label,measure_role:'count',kind:'count',verts_norm:[[.2,.2]]},'shape');
  }
  await page.goto(base+'/settings#account');
  await page.getByRole('heading',{name:'Private workflow drafts',exact:true}).waitFor();
  await page.getByText('Create a workflow draft',{exact:true}).click();
  await page.getByLabel('Saved source',{exact:true}).selectOption('teach:'+sid);
  await page.getByLabel('Last action',{exact:true}).selectOption('1');
  await page.getByLabel('Workflow name',{exact:true}).fill('Fictional finish procedure');
  await page.getByLabel('Region scope',{exact:true}).fill('US-KY');
  await page.getByRole('button',{name:'Compile selected actions',exact:true}).click();
  await page.getByRole('button',{name:'Save workflow draft',exact:true}).waitFor();
  const attempts=[];
  await page.route('**/api/learning/workflows',async route=>{
    if(route.request().method()!=='POST')return route.continue();
    attempts.push(route.request().postDataJSON());
    const accepted=await route.fetch();assert(accepted.ok());
    await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Fixture: saved response was lost'})});
  });
  await page.getByRole('button',{name:'Save workflow draft',exact:true}).click();
  await page.getByText('Fixture: saved response was lost',{exact:true}).waitFor();
  await page.unroute('**/api/learning/workflows');
  await page.getByRole('button',{name:'Save workflow draft',exact:true}).click();
  const card=page.getByRole('article',{name:'Workflow Fictional finish procedure',exact:true});
  await card.waitFor();
  const workflows=await context.request.get(base+'/api/learning/workflows').then(json);
  assert.equal(workflows.workflows.length,1);
  assert(!JSON.stringify(workflows.workflows[0].definition).includes(source));
  assert.equal(attempts.length,1);
  await card.getByRole('button',{name:'Preview on a project',exact:true}).click();
  const preview=page.getByRole('region',{name:'Workflow project preview',exact:true});
  await preview.getByLabel('Target project',{exact:true}).selectOption(target);
  async function selectTargets(){
    for(const label of ['A','B']){
      await preview.getByLabel('TARGET-'+label,{exact:true}).check();
      await preview.getByLabel('New finish tag for TARGET-'+label,{exact:true}).fill('NEW-'+label);
      await preview.getByLabel(`Fictional material ${label} · current 5%`,{exact:true}).check();
    }
    await preview.getByLabel('Waste percentage for selected rows',{exact:true}).fill('13');
    await preview.getByLabel("I reviewed this project's specifications and the workflow's US-KY scope.",{exact:true}).check();
  }
  await selectTargets(); const before=await state(target);
  async function loseResponse(pattern, button, errorText) {
    const attempts=[];
    await page.route(pattern,async route=>{
      attempts.push(route.request().postDataJSON());
      const accepted=await route.fetch();assert(accepted.ok(),await accepted.text());
      await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:errorText})});
    });
    await preview.getByRole('button',{name:button,exact:true}).click();
    await preview.getByText(errorText,{exact:true}).waitFor();
    await page.unroute(pattern);
    const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().includes(pattern.replaceAll('*','')));
    // Record the successful retry without depending on transport timing.
    let retried;
    const watch=request=>{if(request.method()==='POST'&&request.url().includes(pattern.replaceAll('*','')))retried=request.postDataJSON();};
    page.on('request',watch);
    await preview.getByRole('button',{name:button,exact:true}).click();
    await response;page.off('request',watch);
    assert.equal(attempts.length,1);assert.deepEqual(retried,attempts[0]);
  }
  await loseResponse('**/api/learning/workflow-previews','Preview selected changes','Fixture: preview response lost');
  await preview.getByRole('heading',{name:'Proposed changes',exact:true}).waitFor();
  assert.deepEqual(await state(target),before);
  assert.equal(await preview.getByRole('button',{name:'Apply approved changes',exact:true}).count(),0);
  await loseResponse('**/approve','Approve these exact changes','Fixture: approval response lost');
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).waitFor();
  assert.deepEqual(await state(target),before);
  if(output)await page.screenshot({path:path.join(output,'approved-preview.png'),fullPage:true});
  await loseResponse('**/apply','Apply approved changes','Fixture: apply response lost');
  await preview.getByRole('button',{name:'Undo this workflow',exact:true}).waitFor();
  const applied=await state(target);
  for(const label of ['A','B']){
    const old=before.annotations.conditions.find(c=>c.id==='target-'+label);
    const expected=structuredClone(old);expected.finish_tag='NEW-'+label;
    Object.assign(expected.buildup[0],{waste_pct:.13,waste_src:'condition',waste_by:''});
    assert.deepEqual(applied.annotations.conditions.find(c=>c.id===old.id),expected);
  }
  assert.deepEqual(applied.annotations.shapes,before.annotations.shapes);
  const exported=await context.request.get(base+'/api/learning/export').then(json);
  assert.equal(exported.workflow_executions.length,1);
  assert.equal(exported.workflow_executions[0].receipt.seq,applied.seq);
  assert(!JSON.stringify(exported.workflow_executions).includes('nonce'));
  if(output)await page.screenshot({path:path.join(output,'workflow-applied.png'),fullPage:true});
  await preview.getByRole('button',{name:'Undo this workflow',exact:true}).click();
  await preview.getByLabel('TARGET-A',{exact:true}).waitFor();
  assert.deepEqual((await state(target)).annotations.conditions,before.annotations.conditions);
  await selectTargets();
  await preview.getByRole('button',{name:'Preview selected changes',exact:true}).click();
  await preview.getByRole('button',{name:'Approve these exact changes',exact:true}).click();
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).waitFor();
  await preview.getByLabel('Waste percentage for selected rows',{exact:true}).fill('14');
  assert.equal(await preview.getByRole('button',{name:'Apply approved changes',exact:true}).count(),0);
  assert.equal(await preview.getByRole('heading',{name:'Proposed changes',exact:true}).count(),0);
  await preview.getByRole('button',{name:'Preview selected changes',exact:true}).click();
  await preview.getByRole('button',{name:'Approve these exact changes',exact:true}).click();
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).waitFor();
  await op(target,'target-A','update',{color:'#778899'});
  const changed=await state(target);
  await preview.getByRole('button',{name:'Apply approved changes',exact:true}).click();
  await preview.getByText('Project changed; refresh its conditions and review the inputs again',{exact:true}).waitFor();
  assert.deepEqual(await state(target),changed);
  await page.setViewportSize({width:390,height:844});
  if((await page.locator('#ot-sidebar').getAttribute('class'))?.split(' ').includes('is-open'))await page.getByRole('button',{name:'Close navigation',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#ot-sidebar').getBoundingClientRect().right<=0);
  await preview.scrollIntoViewIfNeeded();
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(output)await page.screenshot({path:path.join(output,'workflow-mobile.png'),fullPage:true});
  await preview.getByRole('button',{name:'Close preview',exact:true}).click();
  await card.getByRole('button',{name:'Delete workflow draft',exact:true}).click();
  await card.getByRole('button',{name:'Confirm workflow deletion',exact:true}).click();
  await page.getByText('No private workflow drafts saved yet.',{exact:true}).waitFor();
  assert.deepEqual((await context.request.get(base+'/api/learning/export').then(json)).workflow_executions,[]);
  assert.deepEqual(errors,[]);assert.deepEqual(forbidden,[]);
  console.log('PASS: real Teach source, explicit preview/approval/apply, lost responses at all three steps reuse identical requests, one commit, unchanged shapes/financial fields, native grouped undo, input invalidation, stale project refusal, private deletion, 390px layout; no model or analytics calls.');
} catch(error) {
  if(output)await page.screenshot({path:path.join(output,'failure.png'),fullPage:true});
  throw error;
} finally {
  for(const id of projects)await context.request.delete(base+`/api/projects/${id}`);
  await browser.close();
}
