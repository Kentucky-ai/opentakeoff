// Prepared, isolated real-plan control only. No paid models, sending or order placement.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {chromium} from '../frontend/node_modules/@playwright/test/index.mjs';
const cfg=JSON.parse(fs.readFileSync(process.env.OTP_CONTRACTOR_CONFIG,'utf8'));
assert(['localhost','127.0.0.1'].includes(new URL(cfg.base).hostname));
const id=process.env.OTP_CONTRACTOR_PROJECT;assert(id);
const out=process.env.OTP_CONTRACTOR_EVIDENCE || '/tmp/contractor-finishing-bid';fs.mkdirSync(out,{recursive:true});
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1600,height:1100}});
await context.addCookies([{name:'spline_session',value:cfg.cookie,url:cfg.base}]);
const page=await context.newPage();page.setDefaultTimeout(45000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
const api=async suffix=>{const r=await context.request.get(`${cfg.base}/api/projects/${id}${suffix}`);assert(r.ok(),`${suffix} ${r.status()}`);return r.json();};

// All rates below are fictional QA controls. This runner only accepts a prepared
// local AUDIT project and never sends email or submits a bid.
const rates={
  "Glue-Down Broadloom Labor": 6.75,
  "TEST patterned broadloom": 18.0,
  "TEST broadloom adhesive": 40.0,
  "Tile Labor": 5.5,
  "TEST field tile": 60.0,
  "TEST porcelain mortar": 25.0,
  "TEST porcelain grout": 35.0,
  "TEST border tile": 45.0,
  "Epoxy terrazzo placement labor": 3.0,
  "Terrazzo grinding and polishing labor": 2.0,
  "TEST epoxy terrazzo complete kit": 150.0,
  "TEST divider strip": 5.0,
  "TEST terrazzo sealer": 40.0,
  "TEST terrazzo joint sealant": 9.0,
  "Movement / control joints labor": 2.0,
  "Luxury Vinyl Tile Labor": 2.25,
  "TEST LVT plank": 72.0,
  "TEST LVT adhesive": 35.0,
  "TEST partial leveling compound": 25.0,
  "Substrate preparation labor": 1.1,
  "TEST doorway transition": 30.0,
  "Transitions / exposed edges labor": 1.5,
  "Broadloom Carpet Labor": 6.0,
  "TEST 12-foot broadloom": 18.0,
  "TEST broadloom cushion": 45.0,
  "Terrazzo cove placement labor": 5.0,
  "Terrazzo cove grinding and polishing labor": 3.0,
  "TEST terrazzo cove system": 120.0,
  "TEST cove sealer": 40.0,
  "TEST wall tile": 60.0,
  "Wall Tile Labor": 6.25,
  "TEST wall mortar": 28.0,
  "TEST wall grout": 38.0
};
try {
 assert((await api('')).name.startsWith('AUDIT'));
 const model=await api('/model');assert.equal(model.estimate_lines.length,33);
 await page.goto(`${cfg.base}/projects/${id}#estimate`);
 for(const l of model.estimate_lines){
  assert(rates[l.item]!==undefined,`Unexpected material ${l.item}`);
  const input=page.getByRole('textbox',{name:`${l.role==='labor'?'Labor rate':'Material price'} for ${l.item} per ${l.unit}`,exact:true});
  if(Number((await input.inputValue()).replaceAll(',',''))!==rates[l.item]){
   await input.fill(String(rates[l.item]));
   const saved=page.waitForResponse(r=>r.url().endsWith('/edit')&&r.request().method()==='POST');
   await input.press('Enter');assert((await saved).ok());await page.waitForTimeout(200);
  }
 }
 const review=page.getByRole('button',{name:'Mark all reviewed',exact:true});
 if(await review.count())await review.click();
 await page.getByRole('button',{name:'All reviewed',exact:true}).waitFor();
 await page.getByText('$61,476.48',{exact:true}).last().waitFor();
 await page.waitForTimeout(600);
 const priced=await api('/priced-estimate');assert.equal(priced.totals.bid_total,61476.48);
 assert(priced.lines.every(l=>l.qty!=null&&l.unit_price!=null&&l.review?.current));
 assert.equal(new Set(priced.lines.map(l=>l.line_key)).size,33);
 await page.screenshot({path:path.join(out,'larger-estimate.png'),fullPage:true});
 fs.writeFileSync(path.join(out,'priced-controls.json'),JSON.stringify({fictional:true,lines:priced.lines,totals:priced.totals},null,2));
 const data=await api('/exports/takeoff.json?prices=bid');assert.equal(data.lines.length,33);
 assert.equal(data.purchase_inputs.find(r=>r.product==='TEST partial leveling compound').area_fraction,.25);
 assert.equal(data.purchase_inputs.find(r=>r.product==='TEST field tile').tile_sku_id,model.estimate_lines.find(r=>r.item==='TEST field tile').purchase_calculation.tile_sku_id);
 assert.equal(data.purchase_inputs.find(r=>r.product==='TEST epoxy terrazzo complete kit').terrazzo_part,'complete_system');
 assert.equal(data.purchase_inputs.find(r=>r.product==='TEST cove sealer').height_in,6);
 fs.writeFileSync(path.join(out,'purchase-controls.json'),JSON.stringify(data.purchase_inputs,null,2));
 await page.goto(`${cfg.base}/projects/${id}#proposal/send`);
 await page.getByRole('heading',{name:'Readiness',exact:true}).waitFor();
 const gate=await api('/client-readiness');assert.deepEqual(gate.blockers,[]);
 const checks=page.locator('[data-section="gate"] input[type=checkbox]');
 for(let i=0;i<await checks.count();i++)await checks.nth(i).check();
 const client=page.getByRole('button',{name:'Client copy',exact:true});
 await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='Client copy'&&!b.disabled));
 const [proposal]=await Promise.all([page.waitForEvent('download'),client.click()]);await proposal.saveAs(path.join(out,'test-proposal.pdf'));
 await page.screenshot({path:path.join(out,'reviewed-proposal.png')});
 await page.goto(`${cfg.base}/projects/${id}#proposal/track`);
 const estimate=page.locator('li').filter({has:page.getByText('Estimate',{exact:true})});
 await estimate.getByRole('button',{name:'XLSX',exact:true}).click();
 const dialog=page.getByRole('dialog');await dialog.waitFor();
 const internal=dialog.getByRole('button',{name:/^(Download internal draft|Internal draft)$/});
 await internal.waitFor();
 const [workbook]=await Promise.all([page.waitForEvent('download'),internal.click()]);
 await workbook.saveAs(path.join(out,'test-estimate.xlsx'));
 assert.deepEqual(errors,[]);
 console.log('PASS: 33 quantities priced and reviewed, distinct edit identities, selected SKU/partial prep/complete-kit/cove inputs exported, TEST proposal and internal XLSX downloaded through UI; 61,476.48 fictional bid.');
}catch(e){console.error((await page.locator('body').innerText()).slice(0,9000));await page.screenshot({path:path.join(out,'failure.png')});throw e;}finally{await browser.close();}
