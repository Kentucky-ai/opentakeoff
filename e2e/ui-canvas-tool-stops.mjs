// Esc, Select, Cut and the inverted sheet, against a disposable local tenant (see README.md). Refuses non-local URLs.
//   OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_SEATS_FILE=<tenant>/seats.json OTP_E2E_PDF=<tenant>/A101.pdf node e2e/ui-canvas-tool-stops.mjs
// OTP_E2E_SHOTS=<dir> also writes the screenshots.
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';
if(!['127.0.0.1','localhost'].includes(new URL(base).hostname))throw new Error('Run this write test against a local test tenant.');
const out=process.env.OTP_E2E_SHOTS||fs.mkdtempSync('/tmp/otp-tool-stops-');fs.mkdirSync(out,{recursive:true});
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,'utf8'));
const browser=await chromium.launch({headless:true});const ctx=await browser.newContext({viewport:{width:1500,height:900},colorScheme:'light'});
const j=async(m,u,d)=>{const r=await ctx.request[m](base+u,d?{data:d}:{});if(!r.ok())throw Error(u+' '+r.status()+await r.text());return r.json()};
await j('post','/api/login',{name:seats[0].email,password:seats[0].password,accept_terms:true});
const pid=(await j('post','/api/projects',{name:'Verify'})).id;
await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:'A101.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(process.env.OTP_E2E_PDF)}}});
const ann=await (await ctx.request.get(base+`/api/projects/${pid}/canvas/annotations`)).json();
await j('put',`/api/projects/${pid}/canvas/annotations`,{...ann,base_rev:ann.rev,conditions:[{id:'c1',finish_tag:'GEN-1',color:'#55aa88',buildup:[]}],shapes:[{id:'s1',sheet_id:'A101.pdf',condition_id:'c1',measure_role:'floor_area',kind:'area',verts_norm:[[0.2,0.2],[0.5,0.2],[0.5,0.5],[0.2,0.5]],origin:{reviewed:true}}],sheets:[{sheet_id:'A101.pdf',units_per_px:0.05}],sheet_tabs:['A101.pdf'],units:'imperial'});
const page=await ctx.newPage();const errs=[];page.on('pageerror',e=>errs.push(e.message));
await page.goto(`${base}/projects/${pid}/canvas`);await page.locator('.cv-float-tools').waitFor();await page.waitForTimeout(2000);
const tname=()=>page.evaluate(()=>document.querySelector('.cv-status .cv-status-tool')?.innerText);
const tile=n=>page.locator('.cv-float-tools').getByRole('button',{name:n,exact:true});
const b=await page.locator('[data-presence-canvas]').boundingBox();const at=(x,y)=>[b.x+b.width*x,b.y+b.height*y];
const anns=async()=>(await ctx.request.get(base+`/api/projects/${pid}/canvas/annotations`)).json();
const area=async()=>(await anns()).shapes.filter(s=>s.measure_role==='floor_area').reduce((n,s)=>n+(s.computed?.area_sf||0),0);
let pass=0,fail=0;const ok=(n,c,x='')=>{console.log((c?'PASS ':'FAIL ')+n,x);c?pass++:fail++};
const w=()=>page.waitForTimeout(280);
const xhair=()=>page.evaluate(()=>{const c=document.querySelector('[data-presence-canvas]');return {cursor:c.style.cursor}});
// Esc from focused tile: every primary tool
for(const t of ['Area','Rectangle','Linear','Count','Cut']){await tile(t).click();await w();const a=await tname();await page.keyboard.press('Escape');await w();ok(`Esc leaves ${t} right after clicking its tile`,(await tname())==='Select',`armed=${a}`);}
// letter shortcuts work after a tile click
await tile('Area').click();await page.keyboard.press('v');await w();ok('V works with a clicked tile',(await tname())==='Select');
await tile('Area').click();await page.keyboard.press('l');await w();ok('L works with a clicked tile',(await tname())==='Linear');await page.keyboard.press('Escape');await w();
// Select: no crosshair, draft gone
await tile('Area').click();await page.mouse.click(...at(.6,.6));await page.mouse.click(...at(.7,.6));await w();
await page.screenshot({path:out+'/select-before.png'});
await tile('Select').click();await page.mouse.move(...at(.7,.7),{steps:3});await w();await page.screenshot({path:out+'/select-after.png'});
ok('Select shows the arrow, not the crosshair',(await xhair()).cursor==='default',JSON.stringify(await xhair()));
ok('Select stays Select',(await tname())==='Select');
await tile('Area').click();await page.mouse.click(...at(.6,.6));await w();await page.keyboard.press('Escape');await w();ok('Esc 1 cancels the shape and keeps the tool',(await tname())==='Area');await page.keyboard.press('Escape');await w();ok('Esc 2 stops the tool',(await tname())==='Select');
// click shape from Select does not arm anything
await page.mouse.click(...at(.35,.35));await w();ok('Clicking a shape on Select stays Select',(await tname())==='Select');await page.keyboard.press('Escape');await w();
// drag on Select pans
const tf=()=>page.evaluate(()=>document.querySelector('[data-presence-stage]')?.style.transform);
const t0=await tf();await page.mouse.move(...at(.86,.86));await page.mouse.down();await page.mouse.move(...at(.8,.8),{steps:5});await page.mouse.up();await w();ok('Drag on Select pans',t0!==await tf());await page.keyboard.press('0');await w();
// Rectangle cutout
const before=await area();const sb=await page.locator('[data-presence-stage] canvas').first().boundingBox();const sx=(u,v)=>[sb.x+sb.width*u,sb.y+sb.height*v];
await tile('Cut').click();await w();await page.screenshot({path:out+'/cut-polygon-armed.png'});
await page.getByRole('radio',{name:'Rectangle'}).click();await w();ok('Cut mode switch arms rectangle',(await tname())==='Rectangle cutout');await page.screenshot({path:out+'/cut-rect-armed.png'});
await page.mouse.click(...sx(.3,.3));await page.mouse.move(...sx(.4,.4),{steps:3});await w();await page.screenshot({path:out+'/cut-rect-drawing.png'});await page.mouse.click(...sx(.4,.4));await page.waitForTimeout(1500);
const afterRect=await area();ok('Rectangle cut removes area',afterRect<before-1,`${before} -> ${afterRect}`);
await page.getByRole('radio',{name:'Polygon'}).click();await w();ok('Cut mode switch arms polygon',(await tname())==='Polygon cutout');
for(const p of [[.22,.22],[.28,.22],[.25,.28]])await page.mouse.click(...sx(...p));await page.keyboard.press('Enter');await page.waitForTimeout(1500);
const afterPoly=await area();ok('Polygon cut removes area',afterPoly<afterRect-.5,`${afterRect} -> ${afterPoly}`);
await page.keyboard.press('Escape');await w();await tile('Cut').click();await w();ok('Cut tile re-arms the last shape used',(await tname())==='Polygon cutout');await page.keyboard.press('Shift+D');await w();await page.keyboard.press('Escape');await w();await page.screenshot({path:out+'/cut-result.png'});
await page.keyboard.press('Meta+z');await page.waitForTimeout(1200);ok('Undo restores the cut',(await area())>afterPoly,String(await area()));
// dark
const paper=()=>page.evaluate(()=>{const cs=[...document.querySelectorAll('[data-presence-stage] canvas')].filter(c=>c.width>100);const c=cs[0];const d=c.getContext('2d').getImageData(4,4,1,1).data;return [...d].slice(0,3)});
await w();ok('Light look: paper is white',(await paper()).every(v=>v>240),JSON.stringify(await paper()));await page.screenshot({path:out+'/light.png'});
await page.evaluate(()=>{localStorage.setItem('spline.workspace-look.v1','graphite')});await page.reload();await page.locator('.cv-float-tools').waitFor();await page.waitForTimeout(2500);
for(const sel of ['.cv-float-tools .annotation-tool-row','.cv-float-view','.cv-dock','.cv-status','.cv-cond-col']){const c=await page.evaluate(q=>{const e=document.querySelector(q);return e?getComputedStyle(e).backgroundColor:''},sel);if(!c)continue;const[r,g,b]=c.match(/[\d.]+/g).map(Number);ok(`Dark look: ${sel} is dark`,.2126*r+.7152*g+.0722*b<90,c)}
ok('Dark look: paper is inverted',(await paper()).every(v=>v<16),JSON.stringify(await paper()));await page.screenshot({path:out+'/dark.png'});
await page.evaluate(()=>{localStorage.setItem('spline.workspace-look.v1','hud')});await page.reload();await page.locator('.cv-float-tools').waitFor();await page.waitForTimeout(2500);
ok('Deep dark look: paper is inverted',(await paper()).every(v=>v<16),JSON.stringify(await paper()));await page.screenshot({path:out+'/deep-dark.png'});
ok('No page errors',errs.length===0,errs.join(';'));
console.log(`${pass} passed, ${fail} failed`);await browser.close();process.exit(fail?1:0);
