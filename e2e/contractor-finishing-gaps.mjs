// Prepared, isolated real-plan control only. No paid models, sending or order placement.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {chromium} from '../frontend/node_modules/@playwright/test/index.mjs';
const cfg=JSON.parse(fs.readFileSync(process.env.OTP_CONTRACTOR_CONFIG,'utf8'));
assert(['localhost','127.0.0.1'].includes(new URL(cfg.base).hostname));
const id=process.env.OTP_CONTRACTOR_PROJECT;assert(id);
const out=process.env.OTP_CONTRACTOR_EVIDENCE || '/tmp/contractor-finishing-gaps';fs.mkdirSync(out,{recursive:true});
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1600,height:1100}});
await context.addCookies([{name:'spline_session',value:cfg.cookie,url:cfg.base}]);
const page=await context.newPage();page.setDefaultTimeout(45000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
const api=async suffix=>{const r=await context.request.get(`${cfg.base}/api/projects/${id}${suffix}`);assert(r.ok(),`${suffix} ${r.status()}`);return r.json();};
const until=async fn=>{const end=Date.now()+60000;while(Date.now()<end){if(await fn())return;await new Promise(r=>setTimeout(r,400));}throw Error('Saved estimate did not reach the expected state');};
const scope=async tag=>(await api('/model')).scope_items.find(s=>s.finish_tag===tag);
const block=async prefix=>(await api('/client-readiness')).blockers.some(b=>b.key.startsWith(prefix));
async function materials(tag){
  await page.goto(`${cfg.base}/projects/${id}/canvas`,{waitUntil:'domcontentloaded'});
  await page.getByText('13 shapes on this sheet',{exact:true}).waitFor();
  if(!await page.getByText(tag,{exact:true}).first().isVisible())await page.getByRole('button',{name:/^Conditions/}).click();
  await page.getByText(tag,{exact:true}).first().click();
  const primary=page.getByRole('button',{name:'Set product & purchase quantity',exact:true});
  if(!await primary.isVisible()){
    const mat=page.getByRole('button',{name:`Materials for ${tag}`,exact:true});
    if(await mat.isVisible())await mat.click();else await page.getByRole('button',{name:/^Supporting materials/}).click();
  }
  await page.getByRole('button',{name:`Edit settings settings for ${tag}`,exact:true}).waitFor();
}
try{
  assert((await api('')).name.startsWith('AUDIT'));
  await materials('WT-TEST');
  await page.getByRole('button',{name:'Tile layout',exact:true}).click();
  const panel=page.locator('[data-tile-panel]');
  await panel.locator('[data-tile-setup]').getByText('WT-TEST', {exact:false}).waitFor();
  assert.equal(await panel.getByLabel('pattern',{exact:true}).inputValue(),'brick_33');
  await panel.getByTitle('Close',{exact:true}).click();
  await materials('CP-7');
  const stock=page.getByText('Max roll (ft)',{exact:true}).locator('..').getByRole('spinbutton');
  const original=await stock.inputValue();
  await stock.fill('20');await stock.blur();
  await until(async()=> (await scope('CP-7')).measure.roll_plan_note.includes('stock roll'));
  assert(await block('roll_stock_'),'An unbuildable cut must block client documents');
  await page.screenshot({path:path.join(out,'oversize-carpet.png')});
  await stock.fill(original);await stock.blur();
  await until(async()=> (await scope('CP-7')).measure.roll_plan==='figured');
  assert(!await block('roll_stock_'));
  await materials('CT-1');
  await page.getByRole('button',{name:'Set product & purchase quantity',exact:true}).click();
  let d=page.getByRole('dialog');const current=await d.getByLabel('Tile layout SKU').inputValue();
  await d.getByLabel('Tile layout SKU').selectOption('accent-control');
  await d.getByRole('button',{name:'Apply purchase setup'}).click();
  await until(async()=>await block('tile_skus_'));
  await page.screenshot({path:path.join(out,'missing-sku-blocked.png')});
  await page.getByRole('button',{name:'Set product & purchase quantity',exact:true}).click();d=page.getByRole('dialog');
  await d.getByLabel('Tile layout SKU').selectOption(current);await d.getByRole('button',{name:'Apply purchase setup'}).click();
  await until(async()=>!await block('tile_skus_'));
  await materials('TZ-1');
  await page.getByRole('button',{name:'Add separate mix component',exact:true}).click();
  await page.getByRole('button',{name:/Purchase setup: Separate terrazzo component/}).click();d=page.getByRole('dialog');
  await d.getByLabel('Product / SKU').fill('TEST duplicate binder control');
  await d.getByLabel('Purchase unit',{exact:true}).fill('lb');
  await d.getByLabel('Calculate from').selectOption('yield');
  await d.getByLabel('Terrazzo material scope').selectOption('binder');
  await d.getByLabel('Installed thickness (in)').fill('.375');
  await d.getByLabel('Batch yield (cubic feet)').fill('.5');
  await d.getByLabel('Purchase units per batch').fill('25');
  await d.getByLabel('Supplier / source reference').fill('Fictional duplicate-mix control: 25 lb/batch, intentionally overlaps the complete system');
  await d.getByRole('button',{name:'Apply purchase setup'}).click();
  await until(async()=>await block('terrazzo_system_'));
  await page.screenshot({path:path.join(out,'double-system-blocked.png')});
  const row=page.locator('input[placeholder="material"][value="TEST duplicate binder control"]').locator('..').locator('..');
  await row.getByTitle('Remove this material',{exact:true}).click();
  await until(async()=>!await block('terrazzo_system_'));
  const m=await api('/model');
  const expected=[['TEST patterned broadloom',660,'sy'],['TEST field tile',33,'carton'],['TEST border tile',10,'carton'],['TEST partial leveling compound',5,'bag'],['Substrate preparation labor',117.31,'sf'],['TEST doorway transition',3,'stick'],['Transitions / exposed edges labor',20,'lf'],['TEST terrazzo joint sealant',2,'tube'],['Movement / control joints labor',18,'lf'],['TEST wall tile',24,'carton'],['Wall Tile Labor',370.01,'sf'],['TEST terrazzo cove system',1,'kit'],['TEST cove sealer',1,'gal']];
  for(const [item,qty,unit] of expected){const ln=m.estimate_lines.find(l=>l.item===item);assert.deepEqual([ln?.qty,ln?.unit],[qty,unit],item);}
  assert.equal(m.estimate_lines.filter(l=>l.finish_tag==='TZB-TEST'&&l.role==='labor').length,2);
  const cp=await scope('CP-7');assert.equal(cp.measure.area_sf,4553.47);
  assert((await scope('CT-1')).measure.tile_sku_orders.length===2);
  fs.writeFileSync(path.join(out,'saved-quantities.json'),JSON.stringify(m.estimate_lines,null,2));
  assert.deepEqual(errors,[]);
  console.log('PASS: seven-room patterned carpet, per-SKU tile/border, opening/corner wall tile, partial prep and labor, transition stock, joints and independent cove; oversize cuts, missing SKU and duplicate terrazzo systems block until corrected.');
}catch(e){console.error((await page.locator('body').innerText()).slice(0,9000));await page.screenshot({path:path.join(out,'failure.png')});throw e;}finally{await browser.close();}
