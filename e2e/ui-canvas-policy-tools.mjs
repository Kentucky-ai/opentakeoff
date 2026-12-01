// Cut, Esc and Select with each measure policy active: a Count, a Linear and an Area condition (the demo's general
// conditions) and a Base condition. Against a disposable local tenant (see README.md). Refuses non-local URLs.
//   OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_SEATS_FILE=<tenant>/seats.json OTP_E2E_PDF=<tenant>/A101.pdf node e2e/ui-canvas-policy-tools.mjs
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';
if(!['127.0.0.1','localhost'].includes(new URL(base).hostname))throw new Error('Run this write test against a local test tenant.');
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,'utf8'));
const browser=await chromium.launch({headless:true});const ctx=await browser.newContext({viewport:{width:1500,height:900},colorScheme:'dark'});
const j=async(m,u,d)=>{const r=await ctx.request[m](base+u,d?{data:d}:{});if(!r.ok())throw Error(u+' '+r.status()+await r.text());return r.json()};
await j('post','/api/login',{name:seats[0].email,password:seats[0].password,accept_terms:true});
const pid=(await j('post','/api/projects',{name:'Policy tools'})).id;
await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:'A101.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(process.env.OTP_E2E_PDF)}}});
const ann=async()=>(await ctx.request.get(base+`/api/projects/${pid}/canvas/annotations`)).json();
const general=(id,tag,kind)=>({id,finish_tag:tag,trade:'general',measure_kind:kind,flooring_type:'unknown',color:'#1f6feb',fill:'#1f6feb',hatch:'solid',multiplier:1,params:{},buildup:[]});
const room={id:'s1',sheet_id:'A101.pdf',condition_id:'floor',measure_role:'floor_area',kind:'area',verts_norm:[[0.2,0.2],[0.6,0.2],[0.6,0.6],[0.2,0.6]],origin:{reviewed:true}};
const conds=[general('doors','Doors','count'),general('walls','Interior walls','linear'),general('floor','Floor area','area'),{id:'base',finish_tag:'BASE-1',flooring_type:'base',color:'#a58',buildup:[]}];
const a0=await ann();await j('put',`/api/projects/${pid}/canvas/annotations`,{...a0,base_rev:a0.rev,conditions:conds,shapes:[room],sheets:[{sheet_id:'A101.pdf',units_per_px:0.05}],sheet_tabs:['A101.pdf'],units:'imperial'});
const page=await ctx.newPage();const errs=[];page.on('pageerror',e=>errs.push(e.message));
await page.goto(`${base}/projects/${pid}/canvas`);await page.locator('.cv-float-tools').waitFor();await page.waitForTimeout(2200);
const tool=()=>page.evaluate(()=>document.querySelector('.cv-status-tool')?.innerText);
const w=(n=280)=>page.waitForTimeout(n);
const tile=n=>page.locator('.cv-float-tools').getByRole('button',{name:n,exact:true});
const area=async()=>(await ann()).shapes.filter(s=>s.measure_role==='floor_area').reduce((n,s)=>n+(s.computed?.area_sf||0),0);
let pass=0,fail=0;const ok=(n,c,x='')=>{console.log((c?'PASS ':'FAIL ')+n,x);c?pass++:fail++};
const pick=async tag=>{await page.keyboard.press('Escape');await page.keyboard.press('Escape');await w(120);await page.locator('.cv-cond-col, [data-conditions]').getByText(tag,{exact:true}).first().click();await w()};
for(const [tag,own] of [['Doors','Count'],['Interior walls','Linear'],['Floor area','Area'],['BASE-1','Linear']]){
  await pick(tag);
  await tile('Cut').click();await w();ok(`${tag}: Cut stays armed`,(await tool())==='Polygon cutout',await tool());
  await page.getByRole('radio',{name:'Rectangle'}).click();await w();ok(`${tag}: Rectangle cutout stays armed`,(await tool())==='Rectangle cutout',await tool());
  await page.getByRole('radio',{name:'Polygon'}).click();await w();
  await page.keyboard.press('Escape');await w();ok(`${tag}: Esc from Cut goes to Select`,(await tool())==='Select',await tool());
  await tile(own).click();await w();const armed=await tool();await page.keyboard.press('Escape');await w();ok(`${tag}: Esc from ${own} goes to Select`,armed!=='Select'&&(await tool())==='Select',`${armed} -> ${await tool()}`);
  await tile(own).click();await w();await tile('Select').click();await w();ok(`${tag}: Select tile from ${own}`,(await tool())==='Select',await tool());
  const c=await page.locator('.cv-float-tools').getByRole('button',{name:'Select',exact:true}).getAttribute('aria-pressed');ok(`${tag}: Select shows pressed`,c==='true');
}
await pick('Doors');const sb=await page.locator('[data-presence-stage] canvas').first().boundingBox();const P=(u,v)=>[sb.x+sb.width*u,sb.y+sb.height*v];
const before=await area();await tile('Cut').click();await page.getByRole('radio',{name:'Rectangle'}).click();await w();
await page.mouse.move(...P(.3,.3));await page.mouse.click(...P(.3,.3));await page.mouse.move(...P(.4,.4),{steps:3});await page.mouse.click(...P(.4,.4));await page.waitForTimeout(1600);
const r=await area();ok('Doors active: rectangle cut takes area out of the room',r<before-1,`${before} -> ${r}`);
await page.getByRole('radio',{name:'Polygon'}).click();await w();for(const p of [[.45,.3],[.55,.3],[.5,.4]]){await page.mouse.move(...P(...p));await page.mouse.click(...P(...p));await w(120)}await page.keyboard.press('Enter');await page.waitForTimeout(1600);
const q=await area();ok('Doors active: polygon cut takes area out of the room',q<r-.5,`${r} -> ${q}`);
await page.keyboard.press('Escape');await w();ok('Doors active: Esc after cutting goes to Select',(await tool())==='Select',await tool());
const n0=(await ann()).shapes.length;await page.mouse.click(...P(.8,.8));await page.waitForTimeout(1200);ok('Select places no count marker',(await ann()).shapes.length===n0);
ok('No page errors',errs.length===0,errs.join(';'));console.log(`${pass} passed, ${fail} failed`);await browser.close();process.exit(fail?1:0);
