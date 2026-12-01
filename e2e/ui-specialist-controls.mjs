// Local PDF checks for volume, stairs and tile controls; no paid services.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';import {armTool,headerMenuItem} from './canvasTools.mjs';
const root=process.env.OTP_UI_ROOT;assert(root);const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8014';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1366,height:900}});const page=await ctx.newPage();page.setDefaultTimeout(12000);
const coverage=[],errors=[];page.on('pageerror',e=>errors.push(e.message));let pid;
async function api(method,url,data){const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),await r.text());return r.json()}
const read=()=>api('get',`/projects/${pid}/canvas/annotations`);
// Autosend may attach document evidence while a read-only view is open.
const measurements=shapes=>shapes.map(({text_spans,vector_segs_norm,...shape})=>shape);
async function wait(fn){for(let i=0;i<180;i++){const x=await read();if(fn(x))return x;await page.waitForTimeout(150)}assert.fail('Saved result did not arrive')}
async function hit(loc,label){const control=label||await loc.getAttribute('aria-label')||await loc.getAttribute('name')||await loc.innerText();await loc.click();coverage.push({control,status:'clicked'})}
async function click(x,y){const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();assert(b);await page.mouse.click(b.x+b.width*x/900,b.y+b.height*y/600)}
async function open(){await page.goto(base+`/projects/${pid}/canvas`);await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});await page.waitForTimeout(900)}
async function rect(){await hit(page.locator('[data-tool-rail]').getByRole('button',{name:'Rectangle',exact:true}));await click(100,220);await click(190,310);return wait(a=>a.shapes.length===1)}
async function seed(cond){await page.goto(base+`/projects/${pid}`);const old=await read();await api('put',`/projects/${pid}/canvas/annotations`,{...old,base_rev:old.rev,conditions:[cond],shapes:[]});await open()}
async function run(name,fn){if(process.env.OTP_UI_CASE&&!name.includes(process.env.OTP_UI_CASE))return;console.log('START',name);try{await fn();coverage.push({case:name,status:'passed'});console.log('PASS',name);await page.screenshot({path:path.join(root,`specialist-${name.split(' ')[0]}.png`)})}catch(e){await page.screenshot({path:path.join(root,'specialist-failure.png')});console.error((await page.locator('body').innerText()).slice(-2500));coverage.push({case:name,status:'failed',error:e.message});throw e}finally{fs.writeFileSync(path.join(root,process.env.OTP_UI_CASE?'specialist-selected-coverage.json':'specialist-coverage.json'),JSON.stringify({coverage,errors},null,2))}}
try{
 // stairs, tile, roll, surround and wall tools are Flooring's: the project bids Flooring beside General (owner rule 2026-10-31)
 pid=(await api('post','/projects',{name:'Fictional specialist UI checks',work_packages:[{id:'general',label:'General',trade:'general',suite_id:null},{id:'floors',label:'Flooring',trade:'flooring',suite_id:'flooring'}],active_work_package_id:'floors'})).id;
 const upload=await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:'room-plan-set.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf',import.meta.url))}}});assert(upload.ok(),await upload.text());
 await api('put',`/projects/${pid}/canvas/annotations`,{base_rev:0,units:'imperial',conditions:[{id:'empty',finish_tag:'START',flooring_type:'carpet_tile'}],shapes:[],markups:[],sheets:[{sheet_id:'room-plan-set.pdf',units_per_px:1/18}],sheet_tabs:['room-plan-set.pdf']});
 await run('volume creation depth and saved math',async()=>{
  await open();await hit(page.getByRole('button',{name:'Add a condition',exact:true}));const d=page.getByRole('dialog',{name:'Add a condition'});
  await d.getByLabel(/^Condition type/).selectOption('generic');await d.getByLabel(/^Trade name/).fill('concrete');await hit(d.getByRole('radiogroup',{name:'Measure'}).getByRole('radio',{name:/^Volume/}));await d.getByLabel(/^Depth \(ft\)/).fill('0.5');await d.getByLabel('New condition tag',{exact:true}).fill('SLAB-UI');await hit(d.getByRole('button',{name:'Create',exact:true}));
  let a=await rect();assert(Math.abs(a.shapes[0].computed.area_sf-100)<0.1);console.log('VOLUME',JSON.stringify(a.shapes[0].computed));
  const depth=page.getByLabel('Condition parameter depth_ft',{exact:true});await depth.fill('1');await depth.press('Tab');coverage.push({control:'Condition parameter depth_ft',status:'changed'});a=await wait(x=>x.conditions.find(c=>c.finish_tag==='SLAB-UI')?.params.depth_ft===1);
  const c=a.conditions.find(c=>c.finish_tag==='SLAB-UI');assert.equal(c.measure_kind,'volume');assert.equal(a.shapes[0].condition_id,c.id);await page.reload();/* the rail lists the active suite's conditions; All lists every trade's */await page.locator('[data-cond-scope]').getByRole('button',{name:'All',exact:true}).click();await page.locator('.cv-cond-row').filter({hasText:'SLAB-UI'}).getByRole('button').first().click();await page.getByLabel('Condition parameter depth_ft').waitFor();assert.equal(await page.getByLabel('Condition parameter depth_ft').inputValue(),'1');
  let model;for(let i=0;i<200;i++){const response=await ctx.request.get(base+`/api/projects/${pid}/model`);model=response.ok()?await response.json():{};if(model.scope_items?.some(x=>x.finish_tag==='SLAB-UI'&&Math.abs(x.measure?.volume_cy-100/27)<0.001))break;await page.waitForTimeout(150)}
  const item=model.scope_items?.find(x=>x.finish_tag==='SLAB-UI');assert(item);assert(Math.abs(item.measure.volume_cy-100/27)<0.001);assert.equal(item.measure.params.depth_ft,1);
 });
 await run('stairs flight landing note and option controls',async()=>{
  await seed({id:'stairs',finish_tag:'STAIR-UI',flooring_type:'stairs',color:'#558866',fill:'#558866',multiplier:1});await rect();await hit(page.locator('[data-tool-rail] button').first(),'Select');await click(145,265);const card=page.locator('[data-stair-card]');await card.waitFor();
  for(const [label,value]of[['treads','12'],['tread_in','11'],['risers','13'],['riser_in','7']]){await card.getByLabel(label,{exact:true}).fill(value);coverage.push({control:'stair '+label,status:'changed'})}
  await card.getByLabel(/^left side/i).selectOption('open');await card.getByLabel('skirts',{exact:true}).check();await card.getByLabel('Hollywood',{exact:true}).check();await card.getByLabel('nosing at top landing',{exact:true}).uncheck();
  let a=await wait(x=>x.shapes[0]?.stair?.treads===12&&x.shapes[0]?.stair?.risers===13&&x.shapes[0]?.stair?.top_nosing===false);assert.equal(a.shapes[0].computed.stair.nosing_count,12);assert(a.shapes[0].computed.stair.stair_sf>0);
  await hit(card.getByRole('button',{name:'Read plan note',exact:true}));await card.getByText('no stair note inside the rectangle — type the counts',{exact:true}).waitFor();assert.equal((await read()).shapes[0].stair.treads,12);
  await card.getByLabel('stair kind',{exact:true}).selectOption('landing');a=await wait(x=>x.shapes[0]?.computed?.stair?.kind==='landing');assert(Math.abs(a.shapes[0].computed.stair.landing_sf-100)<0.1);
  await card.getByLabel('stair kind',{exact:true}).selectOption('flight');await wait(x=>x.shapes[0]?.stair?.kind==='flight');
 });
 await run('tile layout options on off and persistence',async()=>{
  await seed({id:'tile',finish_tag:'TILE-UI',flooring_type:'ceramic',color:'#558866',fill:'#558866',multiplier:1});await rect();await hit(page.locator('button[name="tile-layout"]'));const panel=page.locator('[data-tile-panel]');await panel.waitFor();await hit(panel.locator('button[name="tile-opt-in"]'));await panel.locator('[data-tile-setup]').waitFor();await panel.getByText('Enter a positive tile width and height to calculate the layout.',{exact:true}).waitFor();const unsized=await wait(x=>x.conditions[0].tile_setup?.enabled===true);assert.equal(unsized.conditions[0].tile_setup.skus.length,0);
  for(const [label,value]of[['tile width in','12'],['tile height in','24']]){await panel.getByLabel(label,{exact:true}).fill(value);await panel.getByLabel(label,{exact:true}).press('Tab');coverage.push({control:label,status:'changed'})}
  for(const [label,value]of[['joint','0.25'],['orientation','vertical'],['edge strategy','start_full'],['reuse scope','none'],['corner mode','reset']]){await panel.getByLabel(label,{exact:true}).selectOption(value);coverage.push({control:label,status:'changed'})}
  let a=await wait(x=>x.conditions[0].tile_setup?.wall_corner_mode==='reset');assert.equal(a.conditions[0].tile_setup.reuse.scope,'none');await panel.locator('[data-tile-result]').waitFor();assert.equal(await panel.locator('[data-tile-error]').count(),0);
  await hit(panel.getByTitle('Close',{exact:true}));await page.reload();await page.locator('[data-tool-rail]').waitFor();await hit(page.locator('button[name="tile-layout"]'));await panel.getByLabel('corner mode',{exact:true}).waitFor();assert.equal(await panel.getByLabel('corner mode',{exact:true}).inputValue(),'reset');await hit(panel.locator('button[name="tile-opt-out"]'));await wait(x=>x.conditions[0].tile_setup?.enabled===false);await panel.locator('button[name="tile-opt-in"]').waitFor();
 });
 await run('roll cut reorder reset and persistence',async()=>{
  await seed({id:'roll',finish_tag:'ROLL-UI',flooring_type:'carpet',color:'#558866',fill:'#558866',multiplier:1,roll_setup:{roll_width_ft:12,roll_length_ft:0,seam_allowance_in:2,wall_overage_in:3,doorway_overage_in:1,direction:'auto',price_unit:'sy',one_piece_to_roll_width:true}});await rect();
  await hit(page.locator('[data-tool-rail]').getByRole('button',{name:'Rectangle',exact:true}));await click(230,220);await click(300,310);await wait(a=>a.shapes.length===2);
  await hit(page.getByTitle("Roll layout — to-scale diagram + every cut's dimensions",{exact:true}));
  const panel=page.getByText('Roll layout',{exact:true}).locator('..').locator('..');await panel.locator('[data-roll-plan-net]').waitFor();
  await hit(panel.getByRole('button',{name:'Reorder',exact:true}));await hit(panel.getByTitle('Move later on the roll',{exact:true}).first());
  await wait(a=>a.shapes.some(s=>Object.values(s.roll_layout?.lanes||{}).some(l=>l.seq!==undefined)));
  await hit(panel.getByRole('button',{name:'Reset',exact:true}));await wait(a=>a.shapes.every(s=>Object.values(s.roll_layout?.lanes||{}).every(l=>l.seq===undefined)));
  await hit(panel.getByTitle('Close',{exact:true}));await page.reload();await page.locator('[data-tool-rail]').waitFor();await hit(page.getByTitle("Roll layout — to-scale diagram + every cut's dimensions",{exact:true}));await panel.locator('[data-roll-plan-net]').waitFor();await hit(panel.getByTitle('Close',{exact:true}));
 });
 await run('3D camera layers export and return preserve takeoffs',async()=>{
  await seed({id:'floor3d',finish_tag:'3D-UI',flooring_type:'carpet_tile',color:'#558866',fill:'#558866',multiplier:1});await rect();const before=measurements((await read()).shapes);
  await hit(page.locator('button[name="view-3d"]'));const view=page.locator('[data-view3d]');await view.waitFor();await view.locator('canvas').waitFor();
  for(const name of ['Orbit','Sheet','Plan','All'])await hit(view.getByRole('button',{name,exact:true}));
  const boxes=view.getByRole('checkbox');for(let i=0;i<await boxes.count();i++){const b=boxes.nth(i);await b.uncheck();await b.check();coverage.push({control:'3D layer '+i,status:'toggled'})}
  const downloaded=page.waitForEvent('download');await hit(view.getByRole('button',{name:'Export PNG',exact:true}));const d=await downloaded;await d.saveAs(path.join(root,'specialist-3d.png'));assert(fs.statSync(path.join(root,'specialist-3d.png')).size>1000);
  await hit(view.getByTitle('Close (Esc)',{exact:true}));await view.waitFor({state:'hidden'});assert.deepEqual(measurements((await read()).shapes),before);
 });
 await run('surround builder fields print apply and cancel',async()=>{
  await seed({id:'surround',finish_tag:'SURROUND-UI',flooring_type:'ceramic',height_ft:8,color:'#558866',fill:'#558866',multiplier:1});
  await armTool(page,'Surface Area');coverage.push({control:'Wall area (More tools)',status:'clicked'});await click(100,220);await click(190,220);await page.keyboard.press('Enter');await wait(a=>a.shapes.length===1);
  await hit(page.locator('[data-tool-rail] button').first(),'Select');await click(145,220);await hit(page.locator('button[name="open-surround-builder"]'));const panel=page.locator('[data-surround-builder]');await panel.waitFor();
  const named=name=>panel.locator(`[name="surround-${name}"]`);const fill=async(name,value)=>{await named(name).fill(value);await named(name).press('Tab');coverage.push({control:'surround '+name,status:'changed'})};
  await hit(named('kind-shower'));await fill('fixture-label','Fictional shower');await fill('fixture-length','5');await fill('fixture-depth','3');await fill('fixture-source','Fictional A-101');
  await hit(named('step-2'));for(const [field,value]of[['back','5'],['left','3'],['right','3'],['base','0'],['top','7']])await fill(field,value);await named('topkind').selectOption('ceiling');
  await hit(named('step-3'));await hit(named('add-niche'));await panel.locator('[data-niche-row]').waitFor();
  await hit(named('step-4'));await hit(named('add-bench'));await hit(named('add-curb'));
  await hit(named('step-5'));const system=await named('wp').locator('option').nth(1).getAttribute('value');await named('wp').selectOption(system);
  const opened=ctx.waitForEvent('page');await hit(named('print'));const sheet=await opened;await sheet.waitForLoadState();assert((await sheet.locator('body').innerText()).includes('SURROUND-UI'));await sheet.pdf({path:path.join(root,'specialist-surround.pdf'),printBackground:true});await sheet.close();assert(fs.readFileSync(path.join(root,'specialist-surround.pdf')).subarray(0,5).equals(Buffer.from('%PDF-')));
  await hit(named('apply'));await panel.waitFor({state:'hidden'});const saved=await wait(a=>a.shapes[0]?.wall?.surround?.fixture?.label==='Fictional shower');const spec=saved.shapes[0].wall.surround;assert.equal(spec.kind,'shower');assert.equal(spec.back_ft,5);assert.equal(spec.left_ft,3);assert.equal(spec.top_aff_ft,7);assert.equal(spec.niches.length,1);assert.equal(spec.benches.length,1);assert(spec.curb);assert(saved.shapes[0].computed.area_sf>0);
  await hit(page.locator('button[name="open-surround-builder"]'));await fill('fixture-label','Discarded draft');await hit(panel.getByRole('button',{name:'Cancel',exact:true}));await panel.waitFor({state:'hidden'});assert.deepEqual(measurements((await read()).shapes),measurements(saved.shapes));
 });
 await run('wall elevations features ends print and split undo',async()=>{
  await seed({id:'wall',finish_tag:'WALL-UI',flooring_type:'ceramic',height_ft:8,color:'#558866',fill:'#558866',multiplier:1});await armTool(page,'Surface Area');coverage.push({control:'Wall area (More tools)',status:'clicked'});await click(100,220);await click(190,220);await page.keyboard.press('Enter');await wait(a=>a.shapes.length===1);
  await hit(page.locator('button[name="wall-elevations"]'));const panel=page.locator('[data-wall-panel]');await panel.locator('[data-wall-svg] svg').waitFor();
  await panel.getByLabel('start end',{exact:true}).selectOption('jamb');await panel.getByLabel('end end',{exact:true}).selectOption('butt');await panel.getByLabel('flip corners',{exact:true}).check();await wait(a=>a.shapes[0]?.wall?.flip_face===true);
  for(const [kind,key]of[['opening','openings'],['niche','niches'],['bench','benches'],['curb','curbs']]){
   await hit(panel.locator(`[name="wall-add-${kind}"]`));const form=panel.locator(`[data-wall-form="${kind}"]`);await hit(form.getByRole('button',{name:'Cancel',exact:true}));await hit(panel.locator(`[name="wall-add-${kind}"]`));await hit(panel.locator('[name="wall-add-ok"]'));await wait(a=>a.shapes[0]?.wall?.[key]?.length===1);await hit(panel.getByRole('button',{name:'remove',exact:true}).last());await wait(a=>!a.shapes[0]?.wall?.[key]?.length);
  }
  const opened=ctx.waitForEvent('page');await hit(panel.locator('[name="wall-print"]'));const sheet=await opened;await sheet.waitForLoadState();assert((await sheet.locator('body').innerText()).includes('WALL-UI'));await sheet.pdf({path:path.join(root,'specialist-wall.pdf'),printBackground:true});await sheet.close();
  const split=panel.locator('[name="stack-split-at"]').first();await split.fill('4');await hit(panel.locator('[name="stack-split"]').first());let a=await wait(x=>x.shapes.length===2);assert(Math.abs(a.shapes.reduce((n,x)=>n+x.computed.area_sf,0)-80)<.1);await page.keyboard.press('Control+z');a=await wait(x=>x.shapes.length===1);assert(Math.abs(a.shapes[0].computed.area_sf-80)<.1);await hit(panel.getByTitle('Close',{exact:true}));
 });
 await run('takeoff JSON import review retry and invalid file recovery',async()=>{
  await seed({id:'import',finish_tag:'IMPORT-UI',flooring_type:'carpet_tile',color:'#558866',fill:'#558866',multiplier:1});
  const doc={schema:'opentakeoff.takeoff_canvas.v1',conditions:[{id:'source',finish_tag:' import-ui '}],shapes:[{id:'fictional-imported-shape',condition_id:'source',sheet_id:'room-plan-set.pdf',measure_role:'floor_area',verts_norm:[[.1,.1],[.2,.1],[.2,.25],[.1,.25]],computed:{area_sf:99999}}]};
  const upload=async content=>{const choosing=page.waitForEvent('filechooser');await headerMenuItem(page,'Import takeoff');coverage.push({control:'Import takeoff (JSON)',status:'clicked'});await(await choosing).setFiles({name:'fictional-takeoff.json',mimeType:'application/json',buffer:Buffer.from(content)})};
  await upload(JSON.stringify(doc));let a=await wait(x=>x.shapes.length===1);assert.equal(a.conditions.length,1);assert.equal(a.shapes[0].condition_id,'import');assert(Math.abs(a.shapes[0].computed.area_sf-100)<.1);assert.equal(a.shapes[0].origin.reviewed,false);
  await hit(page.locator('button[name="keep-suggestions"]'));await wait(x=>x.shapes[0]?.origin?.reviewed===true);await upload(JSON.stringify(doc));await page.getByText(/Nothing imported.*already here/).waitFor();assert.equal((await read()).shapes.length,1);
  await upload('{broken');await page.getByText("Couldn't import takeoff: that file is not valid JSON.",{exact:true}).waitFor();assert.equal((await read()).shapes.length,1);await page.reload();await page.locator('[data-tool-rail]').waitFor();assert.equal((await read()).shapes[0].origin.reviewed,true);
 });
 assert.deepEqual(errors,[]);
}finally{await browser.close()}
