// Company preferences use a disposable tenant. Key controls use intercepted
// local responses only; no provider credential or paid request is involved.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root);const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8004';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1280,height:720}});let page=await ctx.newPage();const coverage=[],errors=[];page.setDefaultTimeout(12000);page.on('pageerror',e=>errors.push(e.message));
async function get(route,c=ctx){const r=await c.request.get(base+'/api'+route);assert(r.ok(),await r.text());return r.json()}
async function hit(loc,label){const control=label||await loc.getAttribute('aria-label')||await loc.innerText();await loc.click();coverage.push({control,status:'clicked'})}
async function run(name,fn){console.log('START',name);try{await fn();coverage.push({case:name,status:'passed'});console.log('PASS',name)}catch(e){coverage.push({case:name,status:'failed',error:e.message});await page.screenshot({path:path.join(root,'settings-controls-failure.png')});throw e}finally{fs.writeFileSync(path.join(root,'settings-controls-coverage.json'),JSON.stringify({coverage,errors},null,2))}}
try{
 // Company preferences are the setup sheets (pages/Setup/*), each saved on its own: Proposal (letterhead contact, validity,
 // warranty, inclusions/exclusions) and More settings (currency, units, unpriced items, flooring supporting waste, the
 // trade-tool switches). Trades in scope have their own chip sheet and the company default waste has no field any more.
 const sheet=async(id)=>{await page.goto(base+`/settings?section=${id}#company`);await page.locator('.setup-foot-go, .ot-card').first().waitFor()};
 const saveSheet=async()=>{await hit(page.locator('.setup-foot-go').getByRole('button',{name:'Save',exact:true}));await page.locator('.setup-foot-hint').filter({hasText:/^(Saving…|)$/}).waitFor();await page.waitForFunction(()=>!/Unsaved|Saving/.test(document.querySelector('.setup-foot-hint')?.textContent||''))};
 await run('company text, number and choice preferences save and reload',async()=>{
  const before=await get('/settings');
  const proposal={'g8-contact':'Fictional Contact','g8-email':'office@example.invalid','g8-phone':'555-0100','g8-address':'100 Fictional Avenue','g8-valid':'21','g8-warranty':'Fictional warranty','g8-incl':'Fictional inclusion','g8-excl':'Fictional exclusion'};
  await sheet('proposal');for(const [id,value]of Object.entries(proposal))await page.locator('#'+id).fill(value);await saveSheet();
  await sheet('more');await page.locator('#m-currency').fill('CAD');await page.locator('#m-units').selectOption('metric');await page.locator('#m-stub').selectOption('unpriced');const supporting=page.locator('#m-supporting');const hasSupporting=await supporting.count();if(hasSupporting)await supporting.selectOption('own');await saveSheet();
  await sheet('proposal');await page.reload();await page.locator('#g8-valid').waitFor();assert.equal(await page.locator('#g8-valid').inputValue(),'21');const after=await get('/settings');assert.equal(after.company_email,'office@example.invalid');assert.equal(after.currency,'CAD');assert.equal(after.units_system,'metric');assert.equal(after.proposal_valid_days,21);assert.deepEqual(after.standard_inclusions,['Fictional inclusion']);if(hasSupporting)assert.equal(after.supporting_waste,'own');
  const reverse={'g8-contact':'company_contact','g8-email':'company_email','g8-phone':'company_phone','g8-address':'company_address','g8-valid':'proposal_valid_days','g8-warranty':'warranty_text','g8-incl':'standard_inclusions','g8-excl':'standard_exclusions'};for(const [id,key]of Object.entries(reverse)){const v=before[key];await page.locator('#'+id).fill(Array.isArray(v)?v.join('\n'):String(v??''))}await saveSheet();
  await sheet('more');await page.locator('#m-currency').fill(before.currency||'USD');for(const [id,key]of [['m-units','units_system'],['m-stub','stub_mode'],...(hasSupporting?[['m-supporting','supporting_waste']]:[])])await page.locator('#'+id).selectOption(before[key]);if(await page.locator('.setup-foot-hint',{hasText:'Unsaved'}).count())await saveSheet();
  const restored=await get('/settings');for(const key of ['company_email','currency','units_system','proposal_valid_days'])assert.deepEqual(restored[key],before[key],key);
  const switches=page.getByRole('switch');for(let i=0;i<await switches.count();i++){const control=switches.nth(i),original=await control.isChecked(),name=(await control.locator('xpath=..').innerText()).split('\n')[0];await hit(control,name);await page.waitForFunction(([i,value])=>document.querySelectorAll('[role=switch]')[i]?.checked===value&&!document.querySelectorAll('[role=switch]')[i]?.disabled,[i,!original]);await hit(control,name);await page.waitForFunction(([i,value])=>document.querySelectorAll('[role=switch]')[i]?.checked===value&&!document.querySelectorAll('[role=switch]')[i]?.disabled,[i,original]);coverage.push({control:name,status:'toggled-and-restored'})}
 });
 await run('no key field anywhere: AI and paid features run through the signed-in Kentucky AI account',async()=>{
  // the app holds no key at all (no provider key, no Kentucky AI key): signed in or out, Settings never asks for one
  for(const state of ['signed_out','signed_in']){
   await page.route('**/api/account*',route=>route.fulfill({json:{available:true,state,profile:state==='signed_in'?{name:'Fictional Owner',email:'owner@example.invalid',company:'Fictional Flooring',role:'Owner',can_add_paid:true}:null,first_run:false,skipped:true,message:''}}));
   for(const hash of ['account-ai','ai']){
    await page.goto(base+'/settings#'+hash);await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('input[type=password]').count(),0,`${state} settings#${hash} shows a key field`);
    assert.equal(await page.getByPlaceholder('ka_…').count(),0);
    assert.doesNotMatch(await page.locator('body').innerText(),/Can't sign in here|Marketplace key|key instead/i);
   }
   await page.unroute('**/api/account*');
  }
  // the Kentucky AI API key note is information only: calling Kentucky AI from other software
  await page.goto(base+'/settings#account-ai');await page.getByRole('link',{name:'API keys',exact:true}).waitFor();
 });
 await run('estimator default waste and password changes, restored afterwards',async()=>{
  const own=await browser.newContext({viewport:{width:1280,height:720}});page=await own.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>errors.push(e.message));const seat=JSON.parse(fs.readFileSync(path.join(root,'seats.json'))).find(s=>s.email==='eve@example.invalid');const login=await own.request.post(base+'/api/login',{data:{name:seat.email,password:seat.password,accept_terms:true}});assert(login.ok());let release;const loaded=new Promise(resolve=>release=resolve);await page.route('**/api/me/prefs',async route=>{await loaded;await route.continue()});await page.goto(base+'/settings#account');const loading=page.getByLabel('My default waste');await loading.waitFor();assert(await loading.isDisabled());release();
  const input=page.getByLabel('My default waste');await input.fill('8.5');await hit(page.getByRole('button',{name:'Save',exact:true}));await page.getByText(/Saved — your new conditions start at 8.5%/).waitFor();await hit(page.getByRole('button',{name:'Use company default',exact:true}));await page.getByText(/Cleared — your new conditions take/).waitFor();
  await page.locator('#pw-cur').fill(seat.password);await page.locator('#pw-new').fill('Fictional-ui-password-2026');await page.locator('#pw-confirm').fill('mismatch');assert(await page.getByRole('button',{name:'Change password',exact:true}).isDisabled());await page.locator('#pw-confirm').fill('Fictional-ui-password-2026');await page.getByLabel('Show passwords',{exact:true}).check();await page.getByLabel('Show passwords',{exact:true}).uncheck();await hit(page.getByRole('button',{name:'Change password',exact:true}));await page.getByText('Password changed.',{exact:true}).waitFor();
  await page.locator('#pw-cur').fill('Fictional-ui-password-2026');await page.locator('#pw-new').fill(seat.password);await page.locator('#pw-confirm').fill(seat.password);await hit(page.getByRole('button',{name:'Change password',exact:true}));await page.getByText('Password changed.',{exact:true}).waitFor();await own.close();
 });
 assert.deepEqual(errors,[]);
}catch(e){console.error(e.stack);throw e}finally{await browser.close()}
