// Run against a disposable tenant and the public architectural/electrical plans
// used by docs/MANUAL_TAKEOFF_AUDIT.md. PDFs and session tokens stay outside git.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {chromium} from 'playwright';import {armTool} from './canvasTools.mjs';
const root=process.env.OTP_UI_ROOT, plans=process.env.OTP_MANUAL_PDFS;
assert(root&&plans,'Set OTP_UI_ROOT and OTP_MANUAL_PDFS to the disposable tenant and public-plan directory');
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';
assert(['127.0.0.1','localhost'].includes(new URL(base).hostname));
const output=process.env.OTP_MANUAL_REPORT||path.join(root,'manual-assistance.json');
const shots=path.dirname(output),report={completed:false,cases:[],errors:[],sources:[]};
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1800,height:1100}});
const page=await ctx.newPage();page.setDefaultTimeout(15000);page.on('pageerror',e=>report.errors.push(e.message));
let pid,sheet;
const api=async(method,url,data)=>{const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),`${url}: ${r.status()} ${await r.text()}`);return r.json()};
const ann=()=>api('get',`/projects/${pid}/canvas/annotations`);
const wait=async predicate=>{for(let end=Date.now()+20000;Date.now()<end;){const a=await ann();if(predicate(a))return a;await page.waitForTimeout(150)}throw Error('Expected saved effect did not arrive')};
async function open(){await page.goto(base+`/projects/${pid}/canvas?sheet=${encodeURIComponent(sheet)}`);await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});await page.waitForTimeout(900)}
async function project(file,conditions,shapes=[]){
 sheet=file;pid=(await api('post','/projects',{name:'Fictional manual assistance validation',work_packages:[{id:'floors',label:'Flooring',trade:'flooring',suite_id:'flooring'}],active_work_package_id:'floors'})).id;
 const buffer=fs.readFileSync(path.join(plans,file));report.sources.push({file,sha256:createHash('sha256').update(buffer).digest('hex')});
 const r=await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:file,mimeType:'application/pdf',buffer}}});assert(r.ok(),await r.text());
 const a=await ann();await api('put',`/projects/${pid}/canvas/annotations`,{...a,base_rev:a.rev,conditions:conditions.map(c=>({color:'#37866a',fill:'#37866a',hatch:'solid',multiplier:1,buildup:[],work_package_id:'floors',...c})),shapes,
 sheets:[{sheet_id:sheet,units_per_px:file.includes('lighting')?1/18:1/27,scale_origin:{confirmed:true}}],sheet_tabs:[sheet]});await open();
}
const rail=name=>page.locator('[data-tool-rail]').getByRole('button',{name,exact:true});
async function point(x,y,click=true){const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();const p=[b.x+b.width*x/1296,b.y+b.height*y/864];if(click)await page.mouse.click(...p);else await page.mouse.move(...p)}
const area=vs=>Math.abs(vs.reduce((n,p,i)=>{const q=vs[(i+1)%vs.length];return n+p[0]*q[1]-q[0]*p[1]},0))/2*5184*3456/27**2;
const near=(n,e)=>assert(Math.abs(n-e)<.025,`${n} vs ${e}`);
async function run(name,fn){const t=Date.now();let receipt={name,project_id:pid};try{Object.assign(receipt,await fn(),{status:'passed'})}catch(e){receipt.status='failed';receipt.error=e.message;receipt.visible_text=(await page.locator('body').innerText()).slice(-2500)}receipt.ms=Date.now()-t;report.cases.push(receipt);await page.screenshot({path:path.join(shots,`assistance-${name}.png`)}).catch(()=>{});fs.writeFileSync(output,JSON.stringify(report,null,2));console.log(receipt.status,name,JSON.stringify(receipt));await page.keyboard.press('Escape')}
try{
 await project('real-architectural-set.pdf',[{id:'floor',finish_tag:'FLOOR',flooring_type:'carpet_tile'}]);
 await run('room-hover-context-and-linked-cutout',async()=>{
  await rail('One-Click Area').click();await point(480,210,false);await page.locator('[data-manual-preview] path').waitFor({timeout:25000});
  const card=await page.locator('[data-manual-assistance]').innerText();assert.equal((await ann()).shapes.length,0,'hover cannot create takeoff');assert(card.includes('98 SF')&&!card.includes('check the boundary'),'wall geometry agrees with the independently printed room area');
  await page.screenshot({path:path.join(shots,'assistance-room-hover.png')});const frame=await page.locator('[data-presence-stage] > canvas').first().boundingBox();await page.screenshot({path:path.join(shots,'assistance-room-text-fixed.png'),clip:{x:frame.x+frame.width*430/1296,y:frame.y+frame.height*186/864,width:Math.min(450,1800-frame.x-frame.width*430/1296),height:300}});await point(480,210);
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Exclude object',exact:true}).click();await point(450,205);await point(455,212);
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Undo correction',exact:true}).waitFor();
  await page.screenshot({path:path.join(shots,'assistance-cutout-review.png')});await page.keyboard.press('Enter');
  let a=await wait(a=>a.shapes.length===1),s=a.shapes[0];assert.equal(s.verts_norm_holes.length,1,'cutout belongs to the room geometry');
  near(s.computed.area_sf,area(s.verts_norm)-s.verts_norm_holes.reduce((n,h)=>n+area(h),0));
  const expected=s.computed.area_sf;
  const {containedCutout}=await import('../frontend/src/lib/manualAssistance.js');
  const labelBounds=[[1872/5184,872/3456],[1942/5184,872/3456],[1942/5184,946/3456],[1872/5184,946/3456]];
  assert(containedCutout(labelBounds,s.verts_norm),'the whole OFFICE/161/98 SF annotation remains inside the room; the boundary cannot detour around it');await page.keyboard.press('Control+z');await wait(a=>!a.shapes.length);await page.keyboard.press('Control+Shift+z');await wait(a=>a.shapes.length===1);
  await open();s=(await ann()).shapes[0];near(s.computed.area_sf,expected);await api('post',`/projects/${pid}/canvas/commit`,{});
  const model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='FLOOR').measure.area_sf,expected);
  return {card,net_sf:expected,real_hole:true,undo_redo_reload_estimate:true};
 });
 await run('fallback-and-gap-correction',async()=>{
  await rail('One-Click Area').click();await point(585,210,false);await page.locator('[data-manual-preview] path').waitFor({timeout:25000});
  const card=await page.locator('[data-manual-assistance]').innerText();assert(card.includes('140 SF')&&card.includes('measured'),'independent printed-area comparison');
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Close gap',exact:true}).click();await point(548,225);await point(550,225);
  let a=await wait(a=>a.sheets[0].fills_splits?.length===1);assert.equal(a.shapes.length,1,'correction aid is not a takeoff');
  await point(585,210,false);await page.locator('[data-manual-preview] path').waitFor({timeout:25000});
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Undo correction',exact:true}).click();await wait(a=>!a.sheets[0].fills_splits?.length);
  await point(480,210,false);await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click();await page.waitForTimeout(1200);assert.equal(await page.locator('[data-manual-preview]').count(),0,'stale asynchronous preview discarded');
  return {card,gap_saved_and_undone:true,stale_preview_discarded:true};
 });
 await run('room-labels-are-not-walls',async()=>{
  await rail('One-Click Area').click();const rows=[];
  for(const [room,x,y,printed] of [['161',480,210,98],['162',585,210,140],['163',685,220,192],['164',475,335,380],['165',625,394,639],['169',625,630,857]]){
   await page.keyboard.press('Escape');await point(x,y,false);await page.locator('[data-manual-preview] path').waitFor({timeout:25000});
   await page.locator('[data-manual-assistance]').getByText(new RegExp(`Nearby plan label: ${printed} SF`)).waitFor({timeout:25000});const text=await page.locator('[data-manual-assistance]').innerText();assert(text.includes(`${printed} SF`),`room ${room} printed-area evidence`);
   rows.push({room,card:text});
  }
  assert.equal((await ann()).shapes.length,1,'reading six room previews creates no takeoff');return {rooms:rows};
 });
 await run('line-mode-floor-continues-and-split',async()=>{
  await page.evaluate(()=>localStorage.setItem('spline_walls_mode','net'));await open();await rail('One-Click Area').click();
  await point(585,210,false);await page.locator('[data-manual-preview] path').waitFor();const before=await page.locator('[data-manual-assistance]').innerText();assert(before.includes('136.86 SF'));
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Area continues',exact:true}).click();await point(525,197);await point(543,203);
  await wait(a=>a.sheets[0].fills_excludes?.length===1);await point(585,210,false);await page.locator('[data-manual-assistance]').getByText(/139.87 SF/).waitFor();
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Close gap',exact:true}).click();await point(475,196);await point(475,261);await wait(a=>a.sheets[0].fills_splits?.length===1);
  await point(450,225,false);await page.locator('[data-manual-assistance]').getByText(/46.41 SF/).waitFor();
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Undo correction',exact:true}).click();await wait(a=>!a.sheets[0].fills_splits?.length);
  await point(585,210,false);await page.locator('[data-manual-assistance]').getByText(/139.87 SF/).waitFor();
  await page.locator('[data-manual-assistance]').getByRole('button',{name:'Undo correction',exact:true}).click();await wait(a=>!a.sheets[0].fills_excludes?.length);
  assert.equal((await ann()).shapes.length,1,'corrections never create takeoff');await page.evaluate(()=>localStorage.setItem('spline_walls_mode','auto'));await open();
  return {ignored_interior_ink_sf:139.87,split_sf:46.41,corrections_undo:true};
 });
 await run('count-preview-duplicate-and-trace',async()=>{
  await rail('Count').click();await point(500,300,false);await page.locator('[data-manual-preview] circle').waitFor();await point(500,300);await wait(a=>a.shapes.length===2);
  await point(500,300);await page.waitForTimeout(600);assert.equal((await ann()).shapes.length,2);
  await page.keyboard.press('Escape');await rail('Trace line — click a drawn line to review the measured run').click();await point(570,194,false);await page.locator('[data-trace-preview]').waitFor();const blocked=await page.locator('[data-trace-preview] text').textContent();assert(blocked.includes('closest ink'),'hatch/annotation pick must not jump to a nearby tag');await point(570,194);await page.waitForTimeout(500);assert.equal((await ann()).shapes.length,2,'refused ink cannot create a run');await point(440.88,225,false);await page.locator('[data-trace-preview] text').filter({hasText:'LF'}).waitFor();const chip=await page.locator('[data-trace-preview] text').textContent();
  return {duplicate_ignored:true,trace_preview:chip};
 });
 await project('real-architectural-set.pdf',[{id:'tile',finish_tag:'TILE',flooring_type:'ceramic',height_ft:8}]);
 await run('wall-opening-elevation-and-estimate',async()=>{
  await armTool(page,'Surface Area');await point(545,321);await point(704,321);await page.keyboard.press('Enter');
  let a=await wait(a=>a.shapes.length===1);const gross=a.shapes[0].computed.area_sf;
  await page.locator('button[name="wall-elevations"]').click();const panel=page.locator('[data-wall-panel]');await panel.locator('[data-wall-svg] svg').waitFor();
  await panel.locator('[name="wall-add-opening"]').click();await panel.locator('[name="wall-add-ok"]').click();
  a=await wait(a=>a.shapes[0].wall?.openings?.length===1);const net=a.shapes[0].computed.area_sf;near(net,gross-21);
  await api('post',`/projects/${pid}/canvas/commit`,{});let model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='TILE').measure.wall_sf,net);
  await panel.getByTitle('Close',{exact:true}).click();
  await page.locator('button[name="tile-layout"]').click();await page.locator('[name="tile-opt-in"]').click();await page.getByRole('textbox',{name:'tile width in',exact:true}).fill('12');await page.getByRole('textbox',{name:'tile height in',exact:true}).fill('12');await page.keyboard.press('Tab');await page.locator('[data-tile-result]').waitFor({timeout:25000});
  await api('post',`/projects/${pid}/canvas/commit`,{});model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='TILE').measure.wall_sf,net);
  return {gross_sf:gross,door_sf:21,net_sf:net,layout_off_and_on:true};
 });
 await open();
 await run('pin-controls-at-laptop-width',async()=>{
  await page.setViewportSize({width:1366,height:768});await page.getByRole('button',{name:'Pin',exact:true}).click();await point(444,198);await point(504,258);
  const pin=page.getByRole('region',{name:'Pinned reference',exact:true});await pin.waitFor();const zoom=pin.getByRole('button',{name:'Zoom pin in',exact:true});
  assert(await zoom.evaluate(e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}),'pin button receives the pointer');
  await zoom.click();await pin.getByRole('button',{name:'Close pin',exact:true}).click();await page.setViewportSize({width:1800,height:1100});return {unobstructed:true};
 });
 await run('real-tag-finish-schedule-import',async()=>{
  await page.goto(base+`/projects/${pid}/canvas?sheet=${encodeURIComponent(sheet+'#3')}`);await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});await page.waitForTimeout(900);
  await page.getByTitle(/^More —/).click();await page.getByRole('button',{name:'Import from schedule',exact:true}).click();await point(899,646);await point(1160,690);
  const heading=page.getByText(/^Import from schedule — \d+ finish/);await heading.waitFor();const text=await heading.innerText();
  await page.getByRole('button',{name:/^Create \d+ condition/}).click();await wait(a=>a.conditions.some(c=>c.finish_tag==='EPX-1'));return {review:text,tag:'EPX-1',imported:true};
 });
 await project('real-architectural-set.pdf',[{id:'first',finish_tag:'FIRST',flooring_type:'carpet_tile'},{id:'second',finish_tag:'SECOND',flooring_type:'ceramic'},{id:'target',finish_tag:'TRANS',flooring_type:'transition'}]);
 await run('linked-transition-repeat-compact-estimate',async()=>{
  const angle=page.getByTitle(/^45°\/90° angle guides/);if((await angle.innerText()).includes('✓'))await angle.click();
  const activate=async tag=>{await page.keyboard.press('Escape');await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click()};
  await activate('FIRST');await rail('Rectangle').click();await point(545,321);await point(625,452);await wait(a=>a.shapes.length===1);
  await activate('SECOND');await rail('Rectangle').click();await point(625,321);await point(704,452);await wait(a=>a.shapes.length===2);await activate('TRANS');
  await page.setViewportSize({width:1366,height:768});
  const derive=async()=>{await page.getByTitle(/^More —/).click();await page.locator('[data-tool-menu]').getByRole('button',{name:'Derive transitions',exact:true}).click()};
  await derive();let a=await wait(a=>a.shapes.length===3);const link=a.shapes.find(s=>s.condition_id==='target');await derive();await page.waitForTimeout(700);a=await ann();assert.equal(a.shapes.length,3);assert.equal(a.shapes.at(-1).id,link.id);
  const keep=page.locator('[name="keep-all-suggestions"]');if(await keep.count())await keep.click();await page.waitForTimeout(500);
  await api('post',`/projects/${pid}/canvas/commit`,{});const model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='TRANS').measure.perimeter_lf,link.computed.perimeter_lf);
  return {lf:link.computed.perimeter_lf,repeated_shape_count:a.shapes.length,compact_access:true,estimate_once:true};
 });
 await page.setViewportSize({width:1800,height:1100});
 await project('real-architectural-set.pdf',[{id:'floor',finish_tag:'FLOOR',flooring_type:'carpet_tile'},{id:'tile',finish_tag:'TILE',flooring_type:'ceramic',height_ft:8}]);
 await run('physical-zone-and-clipboard-copy',async()=>{
  const second=sheet+'#2',a=await ann();
  await page.goto(base+`/projects/${pid}`);
  await api('put',`/projects/${pid}/canvas/annotations`,{...a,base_rev:a.rev,sheet_group:[sheet,second],sheet_tabs:[sheet,second],sheets:[{sheet_id:sheet,units_per_px:1/27,scale_origin:{confirmed:true}},{sheet_id:second,units_per_px:1/18,scale_origin:{confirmed:true}}],shapes:[
   {id:'room',gid:'public-room',sheet_id:sheet,condition_id:'floor',measure_role:'floor_area',verts_norm:[[.1,.1],[.2,.1],[.2,.2],[.1,.2]],verts_norm_holes:[[[.12,.12],[.14,.12],[.14,.14],[.12,.14]]],stair:{kind:'landing'}},
   {id:'wall',gid:'public-wall',sheet_id:sheet,condition_id:'tile',measure_role:'surface_area',height_ft:8,verts_norm:[[.24,.2],[.28,.2]],wall:{openings:[{id:'door',kind:'door',u_ft:1,width_ft:3,sill_ft:0,head_ft:7}]}}
  ]});
  await page.goto(base+`/projects/${pid}/canvas`);await page.locator('[data-presence-stage][data-render-status=ready] > canvas').nth(1).waitFor({timeout:60000});
  const click=async(x,y,i=0,move=false)=>{const b=await page.locator('[data-presence-stage] > canvas').nth(i).boundingBox();if(move)await page.mouse.move(b.x+b.width*x,b.y+b.height*y);else await page.mouse.click(b.x+b.width*x,b.y+b.height*y)};
  await armTool(page,'Zone check');for(const p of [[.07,.07],[.32,.07],[.32,.25],[.07,.25]])await click(...p);await page.keyboard.press('Enter');
  await page.getByRole('button',{name:/^Copy 2 takeoffs/}).click();await click(.5,.5,1,true);await page.locator('[data-zone-copy-preview] [data-copy-path]').first().waitFor();
  const ghost=await page.locator('[data-zone-copy-preview] [data-copy-path]').first().getAttribute('d');assert.equal((ghost.match(/M/g)||[]).length,2,'zone preview includes the real hole');
  await click(.5,.5,1);let copied=await wait(a=>a.shapes.length===4),room=copied.shapes.find(s=>s.sheet_id===second&&s.condition_id==='floor'),wall=copied.shapes.find(s=>s.sheet_id===second&&s.condition_id==='tile');
  assert.equal(room.verts_norm_holes.length,1);assert.equal(room.stair.kind,'landing');assert.equal(wall.wall.openings.length,1);assert.equal(wall.height_ft,8);near(room.computed.area_sf,235.93);near(wall.computed.area_sf,40.44);
  await page.keyboard.press('Escape');await page.keyboard.press('Control+z');await wait(a=>a.shapes.length===2);await page.keyboard.press('Control+Shift+z');await wait(a=>a.shapes.length===4);
  await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click();await click(.18,.18);await page.keyboard.press('Control+c');await click(.75,.75,1,true);await page.keyboard.press('Control+v');copied=await wait(a=>a.shapes.length===5);near(copied.shapes.at(-1).computed.area_sf,235.93);
  await api('post',`/projects/${pid}/canvas/commit`,{});const model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='FLOOR').measure.area_sf,235.93*3);
  return {different_scales:true,room_sf:room.computed.area_sf,wall_net_sf:wall.computed.area_sf,holes_stairs_openings_preserved:true,ghost_matches_holes:true,atomic_undo_redo:true,estimate_once:true};
 });
 await project('real-lighting.pdf',[{id:'lights',finish_tag:'LIGHT',flooring_type:'carpet_tile',measure_kind:'count',trade:'electrical'}]);
 await run('electrical-symbol-preview-review-commit',async()=>{
  await armTool(page,'Symbol sweep');await point(793,501,false);await page.locator('[data-manual-preview] rect').waitFor();
  assert.equal((await ann()).shapes.length,0);await point(793,501);const commit=page.getByRole('button',{name:/^Commit \d/}).first();await commit.waitFor({timeout:25000});
  const review=(await page.locator('body').innerText()).slice(-1800);assert(!review.includes('Searching the sheet for matching symbols…'));
  await commit.click();let a=await wait(a=>a.shapes.length>0);const n=a.shapes.length;assert(n>1);
  await page.keyboard.press('Control+z');await wait(a=>!a.shapes.length);await page.keyboard.press('Control+Shift+z');await wait(a=>a.shapes.length===n);
  return {accepted_count:n,review,undo_redo:true,note:'Real electrical linework; this checks review/persistence, not a certified fixture census.'};
 });
 await project('real-architectural-set.pdf',[{id:'floor',finish_tag:'FLOOR',flooring_type:'carpet_tile'}]);
 await run('stalled-painted-tracer-recovers',async()=>{
  const held=[];await page.route('**/canvas/trace-fills',route=>{held.push(route)});
  try{
   await rail('One-Click Area').click();const started=Date.now();await point(480,210,false);await page.locator('[data-manual-assistance]').getByText(/97.70 SF/).waitFor({timeout:40000});
   const ms=Date.now()-started;assert(ms>=19000&&ms<35000,'a stalled painted request yields to the independent line tracer');
   await page.keyboard.press('Escape');await page.unroute('**/canvas/trace-fills');for(const route of held)await route.abort().catch(()=>{});
   await point(585,210,false);await page.locator('[data-manual-preview] path').waitFor({timeout:25000});assert.equal((await ann()).shapes.length,0);
   return {fallback_ms:ms,subsequent_hover_recovers:true,no_quantities_created:true};
  }finally{await page.unroute('**/canvas/trace-fills');for(const route of held)await route.abort().catch(()=>{})}
 });
 report.completed=true;
}finally{report.passed=report.completed&&report.cases.every(c=>c.status==='passed')&&!report.errors.length;fs.writeFileSync(output,JSON.stringify(report,null,2));await browser.close()}
if(!report.passed)process.exitCode=1;
