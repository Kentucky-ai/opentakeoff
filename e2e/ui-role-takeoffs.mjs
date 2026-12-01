// Existing fictional local seats only; no company invitations or hosted identity calls.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root);
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8020';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({headless:true,executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
const seats=JSON.parse(fs.readFileSync(path.join(root,'seats.json'))),coverage=[],errors=[];
async function login(prefix,viewport){const ctx=await browser.newContext({viewport,hasTouch:true});const seat=seats.find(s=>s.email.startsWith(prefix+'@'));const r=await ctx.request.post(base+'/api/login',{data:{name:seat.email,password:seat.password,accept_terms:true}});assert(r.ok(),await r.text());return ctx;}
async function api(ctx,method,url,data){const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),await r.text());return r.json();}
async function wait(fn){for(let i=0;i<160;i++){const value=await fn();if(value)return value;await new Promise(r=>setTimeout(r,100));}throw Error('Persisted takeoff not observed');}
try{
  const owner=await login('olive',{width:390,height:844});
  for(const [seat,mode,width,height]of[['dana','full',390,844],['robin','quick',844,390]]){
    const ctx=await login(seat,{width,height});
    const {id}=await api(ctx,'post','/projects',{name:`Fictional ${seat} ${mode} mobile takeoff`,takeoff_mode:mode});
    const uploaded=await ctx.request.post(base+`/api/projects/${id}/upload`,{multipart:{files:{name:'room-plan-set.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf',import.meta.url))}}});assert(uploaded.ok());
    await api(ctx,'put',`/projects/${id}/canvas/annotations`,{base_rev:0,units:'imperial',conditions:[{id:'audit-condition',finish_tag:'F-1',flooring_type:'carpet_tile',color:'#558866',fill:'#558866',hatch:'solid'}],shapes:[],sheets:[{sheet_id:'room-plan-set.pdf',units_per_px:1/18}],sheet_tabs:['room-plan-set.pdf']});
    const page=await ctx.newPage();page.on('pageerror',e=>errors.push(e.message));
    await page.goto(base+`/projects/${id}/canvas`);await page.locator('[data-tool-rail]').waitFor();
    await page.getByText(/^(Loading sheets…|Rendering sheet…)$/).waitFor({state:'hidden'});
    const rail=page.locator('[data-tool-rail]');
    await wait(async()=>{const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();return b&&b.width>100&&b.height>100;});
    // the sheet is fitted and the docks open a beat after the first paint; tap only once the layout has settled
    for(let last='',i=0;i<20;i++){const now=JSON.stringify(await page.locator('[data-presence-stage] > canvas').first().boundingBox());if(now===last)break;last=now;await page.waitForTimeout(500);}
    async function tap(x,y){const box=await page.locator('[data-presence-stage] > canvas').first().boundingBox();assert(box&&box.width>50&&box.height>50);await page.touchscreen.tap(box.x+box.width*x,box.y+box.height*y);}
    await rail.getByRole('button',{name:'Rectangle',exact:true}).tap();await tap(.3,.35);await tap(.5,.55);
    await wait(async()=>(await api(ctx,'get',`/projects/${id}/canvas/annotations`)).shapes.some(s=>s.measure_role==='floor_area'&&s.computed.area_sf>0));
    await rail.getByRole('button',{name:'Linear',exact:true}).tap();await tap(.55,.65);await tap(.75,.65);await page.keyboard.press('Enter');
    const saved=await wait(async()=>{const a=await api(ctx,'get',`/projects/${id}/canvas/annotations`);return a.shapes.some(s=>s.measure_role==='linear'&&s.computed.perimeter_lf>0)&&a;});
    assert(saved.shapes.some(s=>s.measure_role==='floor_area'));
    // a project saved as Quick opens as Full now (Quick mode retired): same conditions rail
    // the conditions column opens from the canvas dock's Conditions button (it starts closed on a phone in portrait,
    // open in landscape) and hides from its own header button
    if(!(await page.locator('[data-tour="canvas-conditions"]').first().isVisible()))await page.locator('.cv-dock').getByRole('button',{name:/^Conditions/}).tap();
    await page.locator('[data-tour="canvas-conditions"]').first().waitFor();
    await page.getByRole('button',{name:'Hide the takeoff column',exact:true}).tap();
    await wait(async()=>await page.locator('[data-tour="canvas-conditions"]').first().evaluate(el=>el.getBoundingClientRect().width<=47));
    await page.screenshot({path:path.join(root,`touch-${mode}.png`)});
    await page.reload();await page.locator('[data-tool-rail]').waitFor();
    assert.equal((await api(ctx,'get',`/projects/${id}/canvas/annotations`)).shapes.length,2);
    coverage.push({case:`${seat} ${mode} touch area and linear persist at ${width}x${height}`,status:'passed'});
    const readonly=await owner.newPage();readonly.on('pageerror',e=>errors.push(e.message));const writes=[];
    readonly.on('request',r=>{if(r.url().includes(`/api/projects/${id}/`)&&!['GET','HEAD'].includes(r.method())&&!r.url().endsWith('/events'))writes.push(r.url());});
    await readonly.goto(base+`/projects/${id}/canvas`);await readonly.locator('[data-tool-rail]').waitFor();
    for(const tool of ['Rectangle','Linear'])assert(await readonly.locator('[data-tool-rail]').getByRole('button',{name:tool,exact:true}).isDisabled());
    const refusal=await owner.request.post(base+`/api/projects/${id}/upload-chunk`,{multipart:{upload_id:'readonly',name:'no.pdf',index:'0',total:'1',chunk:{name:'part',mimeType:'application/octet-stream',buffer:Buffer.from('%PDF-refused')}}});assert.equal(refusal.status(),403);
    assert.deepEqual(writes,[]);coverage.push({case:`owner reads ${mode} takeoffs but cannot draw or upload`,status:'passed'});
    await readonly.close();await ctx.close();
  }
  assert.deepEqual(errors,[]);console.log(JSON.stringify(coverage));
}catch(e){console.error(e.stack);throw e;}finally{fs.writeFileSync(path.join(root,'role-takeoffs-coverage.json'),JSON.stringify({coverage,errors},null,2));await browser.close();}
