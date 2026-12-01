// Material-library controls against a disposable local tenant.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root);const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8014';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1366,height:900}});const page=await ctx.newPage();page.setDefaultTimeout(12000);const coverage=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
async function api(method,url,data){const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),await r.text());return r.json()}
async function hit(loc,label){const control=label||await loc.getAttribute('aria-label')||await loc.getAttribute('title')||await loc.innerText();await loc.click();coverage.push({control,status:'clicked'})}
async function run(name,fn){if(process.env.OTP_UI_CASE&&!name.includes(process.env.OTP_UI_CASE))return;console.log('START',name);try{await fn();coverage.push({case:name,status:'passed'});console.log('PASS',name)}catch(e){coverage.push({case:name,status:'failed',error:e.message});await page.screenshot({path:path.join(root,'material-control-failure.png')});throw e}finally{fs.writeFileSync(path.join(root,'material-control-coverage.json'),JSON.stringify({coverage,errors},null,2))}}
try{
 const p=await api('post','/projects',{name:'Fictional material controls'});await page.goto(base+`/projects/${p.id}#estimate`);/* the empty Estimate offers Apply template… */await hit(page.getByRole('button',{name:'Apply template…',exact:true}));await hit(page.getByRole('dialog',{name:'Apply estimate template'}).getByRole('button',{name:'Apply to this estimate',exact:true}));
 await page.getByRole('dialog',{name:'Apply estimate template'}).waitFor({state:'hidden'});await page.goto(base+`/projects/${p.id}#materials`);await hit(page.getByRole('button',{name:'Add material',exact:true}));const picker=page.getByRole('dialog',{name:'Add material',exact:true});await hit(picker.getByRole('button',{name:'My favorites',exact:true}));/* the saved-materials tab */const search=picker.getByPlaceholder('Search your saved materials…');
 const suffix=Date.now();const a=await api('post','/materials-library',{name:`Fictional search A ${suffix}`,unit:'ea',price:10});const b=await api('post','/materials-library',{name:`Fictional search B ${suffix}`,unit:'ea',price:20});
 await run('failed material removal retains the favorite and retries',async()=>{
  await search.fill(a.name);const row=picker.locator('.row').filter({hasText:a.name});await row.waitFor();await page.route(`**/api/materials-library/${a.id}`,r=>r.fulfill({status:503,json:{detail:'Fictional library delete failure'}}));await hit(row.getByTitle('Remove from my favorites',{exact:true}));
  await picker.getByText('Fictional library delete failure',{exact:true}).waitFor();assert(await row.isVisible());assert((await api('get','/materials-library')).materials.some(m=>m.id===a.id));
  await page.unroute(`**/api/materials-library/${a.id}`);let release;const gate=new Promise(r=>release=r);await page.route(`**/api/materials-library/${a.id}`,async r=>{await gate;await r.continue()});const remove=row.getByTitle('Remove from my favorites',{exact:true});await hit(remove);assert(await remove.isDisabled());coverage.push({control:'Remove from my favorites',status:'disabled-while-saving'});release();await row.waitFor({state:'hidden'});await page.unroute(`**/api/materials-library/${a.id}`);assert(!(await api('get','/materials-library')).materials.some(m=>m.id===a.id));
 });
 await run('material search ignores old responses',async()=>{
  // Re-create the first entry if the deletion scenario ran.
  await api('post','/materials-library',{name:a.name,unit:'ea',price:10});
  let release,started=false,finished;const gate=new Promise(r=>release=r),done=new Promise(r=>finished=r);
  await page.route('**/api/materials-library?*',async r=>{const old=new URL(r.request().url()).searchParams.get('q')===a.name;const response=await r.fetch();if(old){started=true;await gate}await r.fulfill({response});if(old)finished()});
  await search.fill('');await search.fill(a.name);for(let i=0;i<100&&!started;i++)await page.waitForTimeout(50);assert(started);await search.fill(b.name);await picker.getByText(b.name,{exact:true}).waitFor();release();await done;await page.waitForTimeout(250);assert.equal(await picker.getByText(a.name,{exact:true}).count(),0);assert(await picker.getByText(b.name,{exact:true}).isVisible());await page.unroute('**/api/materials-library?*');
 });
 await run('material search load failure offers a working retry',async()=>{
  await page.route('**/api/materials-library?*',r=>r.fulfill({status:503,json:{detail:'Fictional library read failure'}}));await search.fill(b.name+' retry');await picker.getByText('Fictional library read failure',{exact:false}).waitFor();
  await page.unroute('**/api/materials-library?*');await search.fill(b.name);await picker.getByText(b.name,{exact:true}).waitFor();
  await page.route('**/api/materials-library?*',r=>r.fulfill({status:503,json:{detail:'Fictional library read failure'}}));await search.fill(a.name);await picker.getByText('Fictional library read failure',{exact:false}).waitFor();await page.unroute('**/api/materials-library?*');await hit(picker.getByRole('button',{name:'Retry loading materials',exact:true}));await picker.getByText(a.name,{exact:true}).waitFor();
 });
 await page.screenshot({path:path.join(root,'material-controls.png')});assert.deepEqual(errors,[]);
}finally{await browser.close()}
