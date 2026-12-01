// Browser checks of reviewed assistance. Draft answers are fixtures, never live-model evidence.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import { openBidSettings } from './w2-estimate.mjs';
const root=process.env.OTP_UI_ROOT, base=process.env.OTP_E2E_URL || 'http://127.0.0.1:8128';
assert(root && ['127.0.0.1','localhost'].includes(new URL(base).hostname));
const pid=fs.readFileSync(path.join(root,'project-id'),'utf8').trim();
const evidence=path.join(root,'estimating-workspace');fs.mkdirSync(evidence,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1440,height:1000}});
const page=await ctx.newPage(), errors=[],checks=[];page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
async function api(route,body){const r=body===undefined?await ctx.request.get(base+'/api'+route):await ctx.request.post(base+'/api'+route,{data:body});assert(r.ok(),await r.text());return r.json();}
async function shot(name){await page.screenshot({path:path.join(evidence,name+'.png')});}
async function check(name,fn){await fn();checks.push({name,status:'passed'});console.log('PASS',name);}
// the assistant panel sits under a modal (the import wizard) while one is open: collapse it only when reachable
async function collapse(){const close=page.getByRole('button',{name:'Collapse the assistant',exact:true});if(await close.count()&&await close.click({trial:true,timeout:1500}).then(()=>true,()=>false))await close.click();}
try{
 assert.match((await api(`/projects/${pid}`)).name,/^Fictional /);
 // Fixture: e2e/ui-setup.mjs then e2e/seed-bid.py (a priced 10 SF line). The Library is the redesign-v2 index
 // (setup checklist at ?tab=setup), its import is the wizard, the assembly AI is "Draft with the assistant", the
 // estimate is EstimateWorkbench (region "Estimate lines") and the pre-bid review sits on Proposal › Send.
 const lib=page.getByRole('navigation',{name:'Library'});
 await check('Library sections and setup use actual saved data',async()=>{
  await page.goto(base+'/library?tab=setup');await page.getByText('Your estimating library',{exact:false}).first().waitFor();
  assert.equal(await lib.getByRole('link',{name:/Setup checklist/}).getAttribute('aria-current'),'page');
  assert.equal(await page.getByLabel('Library section',{exact:true}).inputValue(),'setup');
  await shot('library-setup');
  // Narrow screens keep the labelled select in place of the side list.
  await page.setViewportSize({width:390,height:844});await page.getByLabel('Library section',{exact:true}).selectOption('pricing');await page.waitForURL(u=>new URL(u).searchParams.get('tab')==='pricing');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=390),'narrow Library stays within the viewport');
  await page.setViewportSize({width:1440,height:1000});
  await page.goto(base+'/library?tab=setup');await page.getByText('Your estimating library',{exact:false}).first().waitFor();
  // A setup step opens its section in place (a client-side switch; Back returns to the checklist).
  await page.evaluate(()=>{window.__samePage=true});
  await page.getByRole('link',{name:/^Bring in your prices/}).first().click();
  await page.waitForURL(u=>new URL(u).searchParams.get('tab')==='cost_items');
  assert.equal(await page.evaluate(()=>window.__samePage),true,'opened in place, without a page load');
  await lib.locator('a[aria-current="page"]').filter({hasText:/Items/}).waitFor();
  await page.goBack();await page.waitForURL(u=>new URL(u).searchParams.get('tab')==='setup');
  await page.goForward();await page.waitForURL(u=>new URL(u).searchParams.get('tab')==='cost_items');
 });
 await check('AI import mapping remains a preview and survives returning to the preview',async()=>{
  const before=await api('/library/costbook');
  await page.locator('.lib-items').getByRole('button',{name:/^Import (your )?price list$/}).first().click();
  const wizard=page.getByRole('dialog',{name:'Import your price list',exact:true});
  await wizard.getByLabel('Price list file',{exact:true}).setInputFiles({name:'fictional-ai-mapping.csv',mimeType:'text/csv',buffer:Buffer.from('Description,Buy,Units\nFictional coating,12,gal\n')});
  await wizard.getByRole('button',{name:'Ask the assistant to map the columns',exact:true}).click();
  await wizard.getByLabel('What do these columns mean, or what needs explaining?',{exact:true}).fill('Description names the item, Buy is my unit cost, Units is the purchase unit.');
  const created=page.waitForResponse(r=>r.url().endsWith('/api/library/assistance')&&r.request().method()==='POST');
  await wizard.getByRole('button',{name:'Ask AI for a draft',exact:true}).click();const request=await(await created).json();
  assert.deepEqual((await api('/library/costbook')).items,before.items);
  assert.equal(request.context.source_samples[0].cells.Buy,'12');
  await collapse();
  await api(`/library/assistance/${request.id}/suggestion`,{mapping:{name:'Description',unit_cost:'Buy',unit:'Units'},explanation:'Scripted test draft: Buy is the explicitly stated unit cost.',questions:[]});
  await wizard.getByRole('button',{name:'Check for draft',exact:true}).click();
  await wizard.getByRole('button',{name:'Use mapping in preview',exact:true}).waitFor();await wizard.locator('.ew-draft').scrollIntoViewIfNeeded();await shot('import-ai-draft');
  await wizard.getByRole('button',{name:'Use mapping in preview',exact:true}).click();
  assert.equal(await wizard.getByLabel('Column for Unit price (one price)',{exact:true}).inputValue(),'Buy','the draft mapping fills the Columns step for review');
  assert.equal(await wizard.getByRole('button',{name:'Commit import',exact:true}).count(),0,'no commit before the rows are checked');
  await wizard.getByRole('button',{name:'Check the rows',exact:true}).click();
  const dryRun=wizard.getByRole('button',{name:'See the dry run',exact:true}),commit=wizard.getByRole('button',{name:'Commit import',exact:true});
  await Promise.race([commit.waitFor(),dryRun.waitFor()]);if(await dryRun.isVisible())await dryRun.click();await commit.waitFor();
  assert.deepEqual((await api('/library/costbook')).items,before.items);
  await wizard.getByRole('button',{name:'Close import',exact:true}).click();await page.getByRole('button',{name:'Leave',exact:true}).click();
 });
 await check('Assembly AI draft opens editable and only saves on human action',async()=>{
  const panel=page.getByRole('region',{name:'Build an assembly with AI'});
  await page.goto(base+'/library?tab=assembly');await page.getByRole('button',{name:'Draft with the assistant',exact:true}).first().click();
  await panel.getByLabel('Describe your build-up and the inputs you know',{exact:true}).fill('Draft a coating assembly with unknown rates left unbound.');
  const before=(await api('/library/templates/assembly')).templates.length;
  const created=page.waitForResponse(r=>r.url().endsWith('/api/library/assistance')&&r.request().method()==='POST');
  await panel.getByRole('button',{name:'Ask AI for a draft',exact:true}).click();const request=await(await created).json();await collapse();
  await api(`/library/assistance/${request.id}/suggestion`,{assembly:{name:'Fictional AI coating draft',trade:'paint',measure_kind:'area',components:[{item:'Fictional coating',role:'finish',unit:'sf',basis:'area_sf'}]},explanation:'Scripted test draft; rate remains unbound.',questions:['Which company coating cost applies?']});
  await page.goto(base+'/library?tab=equipment');
  await page.goto(base+'/library?tab=assembly');await page.getByRole('button',{name:'Draft with the assistant',exact:true}).first().click();
  await panel.getByLabel('Resume saved library help',{exact:true}).selectOption(request.id);
  await panel.getByRole('button',{name:'Open draft in assembly editor',exact:true}).waitFor();
  await panel.getByLabel('Describe your build-up and the inputs you know',{exact:true}).fill('Changed requirements need a fresh draft.');
  assert(await panel.getByRole('button',{name:'Open draft in assembly editor',exact:true}).isDisabled());
  await panel.getByLabel('Describe your build-up and the inputs you know',{exact:true}).fill(request.instructions);
  await panel.getByRole('button',{name:'Open draft in assembly editor',exact:true}).click();
  assert.equal((await api('/library/templates/assembly')).templates.length,before);
  assert.equal(await page.locator('.lib-asm-head input').first().inputValue(),'Fictional AI coating draft');await shot('assembly-ai-draft');
  await page.getByRole('button',{name:'Save assembly',exact:true}).click();await page.getByText('Fictional AI coating draft saved',{exact:true}).waitFor();
  assert.equal((await api('/library/templates/assembly')).templates.length,before+1);
 });
 const work=page.getByRole('region',{name:'Estimate lines',exact:true});
 const search=work.getByPlaceholder('Find a line');
 await check('Estimate exposes costs first and contextual AI without a visible drawing',async()=>{
  await page.goto(base+`/projects/${pid}#estimate`);await work.waitFor();
  assert.equal(await page.getByRole('dialog',{name:'Bid settings'}).count(),0,'settings stay folded away');
  assert(await work.locator('tbody tr').count()>0);
  const lines=await work.locator('tbody tr').count();
  await search.fill('no-such-work-row');await page.waitForTimeout(300);
  assert(await work.locator('tbody tr').count()<lines,'the search narrows the lines');
  await search.fill('');
  await work.evaluate(el=>el.scrollIntoView({block:'start'}));await shot('estimate-workspace');
  await work.getByRole('button',{name:/ in the inspector$/}).first().click();
  /* the line inspector's Source tab carries Explain this line */await page.locator('.eg-insp').getByRole('tab',{name:'Source',exact:true}).click();
  await page.getByRole('button',{name:'Explain this line',exact:true}).click();
  await page.getByRole('button',{name:'Collapse the assistant',exact:true}).waitFor();
  assert.match(await page.locator('.as-composer textarea').inputValue(),/Explain estimate line/);
  await shot('estimate-contextual-assistant');await collapse();await page.keyboard.press('Escape');
  /* prices are typed in the line itself (no separate rate list to jump to) */await work.locator('td.eg-rate input').first().focus();
  assert(await page.locator('td.eg-rate input:focus').count()>0);
  assert.equal(await page.getByText('Pattern carpet',{exact:true}).count(),0,'Carpet policy stays out of a coating-only job');
  await openBidSettings(page);await page.getByRole('heading',{name:'Pricing controls',exact:true}).waitFor();
  await page.getByRole('dialog',{name:'Bid settings'}).getByRole('button',{name:'Close',exact:true}).click();
 });
 await check('Cited prebid review supports notes and preserves estimate values',async()=>{
  const before=await api(`/projects/${pid}/model`),current=await api(`/projects/${pid}/estimate-review/context`);
  const record=before.scope_items[0];assert(record);
  const result=await api(`/projects/${pid}/estimate-review/proposals`,{revision:current.revision,coverage:'Scripted UI test: one saved scope record only; original documents not re-reviewed.',findings:[{title:'Confirm scoped finish',explanation:'Verify this saved condition against the original drawing.',recommendation:'Review the original condition before relying on the bid.',severity:'low',evidence:[{kind:'scope_item',id:record.id,quote:record.finish_tag}]}]});
  await page.goto(base+`/projects/${pid}#proposal/send`);const review=page.locator('#estimate-review');await review.waitFor();
  await review.getByText('Confirm scoped finish',{exact:true}).waitFor();await review.scrollIntoViewIfNeeded();await shot('prebid-cited-review');
  const note=review.getByLabel('Note for Confirm scoped finish',{exact:true});await note.fill('Scripted UI check: reviewed the saved condition; source verification remains separate.');
  await page.route('**/estimate-review/*/findings/*',route=>route.fulfill({status:503,json:{detail:'Fictional review save failure'}}));
  await review.getByRole('button',{name:'Mark resolved',exact:true}).click();await page.getByText('Fictional review save failure',{exact:false}).first().waitFor();assert.match(await note.inputValue(),/Scripted UI check/);await page.unroute('**/estimate-review/*/findings/*');
  await review.getByRole('button',{name:'Mark resolved',exact:true}).click();await review.getByText('low · resolved',{exact:true}).waitFor();
  assert.deepEqual(await api(`/projects/${pid}/model`),before);
  assert.equal((await api(`/projects/${pid}/estimating-workflow`)).reviews[0].id,result.review.id);
 });
 // The proposal and the bid workbook download from Proposal › Track › Files (internal drafts while items are open).
 await check('Proposal downloads through the workbench and the bid workbook from Bid & proposal',async()=>{
  const save=async(button,file)=>{const downloading=page.waitForEvent('download');await button.click();const draft=page.getByRole('button',{name:'Download internal draft',exact:true});
   await Promise.race([downloading,draft.waitFor()]);if(await draft.isVisible())await draft.click();const download=await downloading;await download.saveAs(path.join(evidence,file));assert(fs.statSync(path.join(evidence,file)).size>1000);};
  await page.goto(base+`/projects/${pid}#proposal/track`);const files=page.locator('#bid-outputs');await files.waitFor();
  await save(files.locator('li').filter({hasText:/^Proposal/}).getByRole('button',{name:'PDF',exact:true}),'proposal.pdf');
  await save(files.locator('li').filter({hasText:/^Bid sheet/}).getByRole('button',{name:'XLSX',exact:true}),'bid.xlsx');
 });
 await check('Configured contextual AI starts once from its task button',async()=>{
  let requests=[];
  await page.route('**/api/ka/account',route=>route.fulfill({json:{signed_in:true,account:{email:'owner@example.invalid',name:'Fictional Owner',company:'Fictional Flooring',company_id:'fictional-co',can_add_features:true},features:{plan_indexer:true,hosted_models:true,mail_ingestion:false,teams:false},error:null,can_add_features:true,teams:null,sign_in_url:'/marketplace',add_urls:{}}}));   // Kentucky AI models on the account
  await page.route('**/api/assistant/stream',route=>{requests.push(route.request().postDataJSON());return route.fulfill({status:503,json:{detail:'Fictional provider failure; no model called'}});});
  await page.goto(base+`/projects/${pid}#estimate`);
  const provider=page.waitForResponse(r=>r.url().endsWith('/api/ka/account'));
  await page.reload();await provider;await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  await work.waitFor();
  const sent=page.waitForResponse(r=>r.url().endsWith('/api/assistant/stream'));
  await work.getByRole('button',{name:/ in the inspector$/}).first().click();await page.locator('.eg-insp').getByRole('tab',{name:'Source',exact:true}).click();await page.getByRole('button',{name:'Explain this line',exact:true}).click();await sent;
  assert.equal(requests.length,1);assert.equal(requests[0].where.record_kind,'estimate_line');assert.equal(requests[0].project_id,pid);
  await page.unroute('**/api/ka/account');await page.unroute('**/api/assistant/stream');await collapse();
 });
 await check('390 pixel estimate keeps the page within the viewport',async()=>{
  await page.setViewportSize({width:390,height:844});await page.reload();await work.waitFor();await page.keyboard.press('Escape');await work.evaluate(el=>el.scrollIntoView({block:'start',inline:'nearest'}));
  await page.waitForTimeout(200);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await shot('estimate-mobile');
 });
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(evidence,'verification.json'),JSON.stringify({checks,errors,model_decisions:'scripted fixture drafts; no paid model calls',project_id:pid},null,2));
} catch(e){await shot('failure');console.error((await page.locator('body').innerText()).slice(-2500));throw e;} finally {await browser.close();}
