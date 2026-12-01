import fs from 'node:fs';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root);const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));const pid=fs.readFileSync(root+'/project-id','utf8');
const browser=await chromium.launch({headless:true,executablePath:'/usr/bin/chromium',args:['--no-sandbox']});const context=await browser.newContext({viewport:{width:1280,height:720},storageState:root+'/session.json'});const page=await context.newPage();const errors=[];page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));await page.goto(base+`/projects/${pid}/canvas`);await page.locator('[data-tool-rail]').waitFor();await page.waitForTimeout(1000);const closePin=page.getByRole('button',{name:'Close pin',exact:true});if(await closePin.count())await closePin.click();
const report=[];
for(const [w,h]of[[1800,1100],[1366,768],[1280,720],[1024,768],[900,600]]){
 await page.setViewportSize({width:w,height:h});await page.waitForTimeout(200);
 const rail=page.locator('[data-tool-rail]');const info=await rail.evaluate(e=>({height:e.clientHeight,scrollHeight:e.scrollHeight,last:e.querySelector('button:last-of-type')?.getBoundingClientRect().toJSON()}));
 const titles=await page.locator('.cv-menu-face').evaluateAll(es=>es.filter(e=>e.checkVisibility()).map(e=>e.title));
 for(const title of titles){
  const pinClose=page.getByRole('button',{name:'Close pin',exact:true});if(await pinClose.count()){await pinClose.click();await pinClose.waitFor({state:'hidden'});}
  const real=page.getByTitle(title,{exact:true}).and(page.locator('.cv-menu-face')).filter({visible:true});
  if(!await real.count())continue;
  if(await real.first().isDisabled())continue;
  await real.first().click();await page.waitForTimeout(120);
  const menu=page.locator('[data-tool-menu]');if(await menu.count()){
   const bounds=await menu.evaluate(e=>{const r=e.getBoundingClientRect();return{box:r.toJSON(),scrollHeight:e.scrollHeight,height:e.clientHeight,items:[...e.querySelectorAll('button')].map(b=>({label:(b.innerText||b.title),disabled:b.disabled}))}});report.push({w,h,title,...bounds});
   assert(bounds.box.bottom<=h+1&&bounds.box.right<=w+1&&bounds.box.left>=0&&bounds.box.top>=0,`Menu outside ${w} x ${h}: ${title}`);
   await menu.evaluate(e=>e.scrollTop=e.scrollHeight);
  }
  await page.keyboard.press('Escape');
 }
 console.log(w,h,info);await page.screenshot({path:root+`/fixed-canvas-${w}x${h}.png`});
}
fs.writeFileSync(root+'/menus.json',JSON.stringify({report,errors},null,2));assert.deepEqual(errors,[]);console.log('menus checked',report.length,errors);await browser.close();
