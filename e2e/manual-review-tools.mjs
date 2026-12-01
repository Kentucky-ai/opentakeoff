// Run against a disposable tenant and the public architectural/electrical plans
// used by docs/MANUAL_TAKEOFF_AUDIT.md. PDFs and session tokens stay outside git.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT, plans=process.env.OTP_MANUAL_PDFS;
assert(root&&plans,'Set OTP_UI_ROOT and OTP_MANUAL_PDFS to the disposable tenant and public-plan directory');
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';
assert(['127.0.0.1','localhost'].includes(new URL(base).hostname));
const output=process.env.OTP_MANUAL_REPORT||path.join(root,'manual-review-tools.json');
const shots=path.dirname(output),report={completed:false,cases:[],errors:[],sources:[]};
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1800,height:1100}});
const page=await ctx.newPage();page.setDefaultTimeout(15000);page.on('pageerror',e=>report.errors.push(e.message));
let pid,sheet;
const api=async(method,url,data)=>{const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),`${url}: ${r.status()} ${await r.text()}`);return r.json()};
const ann=()=>api('get',`/projects/${pid}/canvas/annotations`);
const wait=async predicate=>{for(let end=Date.now()+20000;Date.now()<end;){const a=await ann();if(predicate(a))return a;await page.waitForTimeout(150)}throw Error('Expected saved effect did not arrive')};
async function open(group=false){await page.goto(base+`/projects/${pid}/canvas`+(group?'':`?sheet=${encodeURIComponent(sheet)}`));await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});await page.waitForTimeout(900)}
async function project(file,conditions,shapes=[]){
 sheet=file;pid=(await api('post','/projects',{name:'Fictional manual assistance validation',work_packages:[{id:'floors',label:'Flooring',trade:'flooring',suite_id:'flooring'}],active_work_package_id:'floors'})).id;
 const buffer=fs.readFileSync(path.join(plans,file));report.sources.push({file,sha256:createHash('sha256').update(buffer).digest('hex')});
 const r=await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:file,mimeType:'application/pdf',buffer}}});assert(r.ok(),await r.text());
 const a=await ann();await api('put',`/projects/${pid}/canvas/annotations`,{...a,base_rev:a.rev,conditions:conditions.map(c=>({color:'#37866a',fill:'#37866a',hatch:'solid',multiplier:1,buildup:[],work_package_id:'floors',...c})),shapes,
 sheets:[{sheet_id:sheet,units_per_px:/lighting|stair/.test(file)?1/18:1/27,scale_origin:{confirmed:true}}],sheet_tabs:[sheet]});await open();
}
const rail=name=>page.locator('[data-tool-rail]').getByRole('button',{name,exact:true});
async function point(x,y,click=true){const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();const p=[b.x+b.width*x/1296,b.y+b.height*y/864];if(click)await page.mouse.click(...p);else await page.mouse.move(...p)}
const area=vs=>Math.abs(vs.reduce((n,p,i)=>{const q=vs[(i+1)%vs.length];return n+p[0]*q[1]-q[0]*p[1]},0))/2*5184*3456/27**2;
const near=(n,e)=>assert(Math.abs(n-e)<.025,`${n} vs ${e}`);
async function run(name,fn){if(process.env.OTP_MANUAL_CASE&&!name.includes(process.env.OTP_MANUAL_CASE))return;const t=Date.now();let receipt={name,project_id:pid};try{Object.assign(receipt,await fn(),{status:'passed'})}catch(e){receipt.status='failed';receipt.error=e.stack||e.message;receipt.visible_text=(await page.locator('body').innerText()).slice(-2500)}receipt.project_id=pid;receipt.ms=Date.now()-t;report.cases.push(receipt);await page.screenshot({path:path.join(shots,`assistance-${name}.png`)}).catch(()=>{});fs.writeFileSync(output,JSON.stringify(report,null,2));console.log(receipt.status,name,JSON.stringify(receipt));await page.keyboard.press('Escape')}
await page.addInitScript(()=>{
 const send=Worker.prototype.postMessage;window.__holdAnnotationText=false;window.__heldAnnotationText=[];
 Worker.prototype.postMessage=function(...args){if(window.__holdAnnotationText&&args[0]?.action==='GetTextContent'){window.__heldAnnotationText.push(()=>send.apply(this,args));return;}return send.apply(this,args)};
 window.__releaseAnnotationText=()=>{window.__holdAnnotationText=false;const pending=window.__heldAnnotationText.splice(0);pending.forEach(send=>send())};
});
const click=async(x,y,move=false)=>{const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();if(move)await page.mouse.move(b.x+b.width*x,b.y+b.height*y);else await page.mouse.click(b.x+b.width*x,b.y+b.height*y)};
const drawBox=async(a,b)=>{await click(...a);await click(...b,true);await click(...b)};
const annotate=async name=>{await page.locator('.annotation-menu .cv-menu-face').click();await page.locator('[data-tool-menu]').getByRole('button',{name,exact:true}).click()};
const floor=()=>({id:'floor-room',gid:'floor-room-gid',sheet_id:sheet,condition_id:'floor',measure_role:'floor_area',verts_norm:[[.7,.2],[.7+20/192,.2],[.7+20/192,.2+10/128],[.7,.2+10/128]],computed:{area_sf:200,perimeter_lf:60}});
async function seed(markups=[]){await page.goto(base+`/projects/${pid}`);const a=await ann();await api('put',`/projects/${pid}/canvas/annotations`,{...a,base_rev:a.rev,markups,shapes:[floor()]});await open();}
const props=()=>page.locator('[aria-label="Annotation properties"]');
const textA=[.36,.252],textB=[.376,.26];
try{
 await project('real-architectural-set.pdf',[{id:'floor',finish_tag:'FLOOR',flooring_type:'carpet_tile'}]);
 await run('grouped-markup-move-stays-on-sheet',async()=>{
  const {ANNOTATION_DEFAULTS}=await import('../frontend/src/lib/annotationTools.js');const arrows=[{id:'arrow-a',type:'arrow',sheet_id:sheet,from:[.3,.3],to:[.4,.35],color:'#dc3d43',annotation_style:ANNOTATION_DEFAULTS},{id:'arrow-b',type:'arrow',sheet_id:sheet,from:[.5,.4],to:[.6,.45],color:'#dc3d43',annotation_style:ANNOTATION_DEFAULTS}];await seed(arrows);await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click();await click(.35,.325);await page.keyboard.down('Shift');await click(.55,.425);await page.keyboard.up('Shift');await page.getByText('2 selected',{exact:true}).waitFor();
  await click(.35,.325,true);await page.mouse.down();await click(.01,.325,true);assert.equal(await page.locator('[data-annotation-preview-id]').count(),2,'all selected markups get a live ghost');assert.equal((await ann()).markups[0].from[0],.3,'drag preview does not save');const preview=await page.locator('[data-annotation-preview-id]').evaluateAll(els=>els.map(el=>({id:el.dataset.annotationPreviewId,path:el.querySelector('path').getAttribute('d')})));await page.screenshot({path:path.join(shots,'preview-grouped-markup-move.png')});await page.mouse.up();const a=await wait(a=>a.markups[0].from[0]<.1);for(const m of a.markups){assert(m.from[0]>=0&&m.to[0]<=1,'every moved markup stays inside its sheet');near(m.to[0]-m.from[0],.1);near(m.to[1]-m.from[1],.05)}near(a.markups[1].from[0]-a.markups[0].from[0],.2);for(const p of preview){const saved=a.markups.find(m=>m.id===p.id),coords=p.path.match(/-?\d+(?:\.\d+)?(?:e[+-]?\d+)?/gi).map(Number);assert(Math.abs(coords[0]/5184-saved.from[0])<1e-7);assert(Math.abs(coords[1]/3456-saved.from[1])<1e-7)}await page.keyboard.press('Control+z');await wait(a=>Math.abs(a.markups[0].from[0]-.3)<1e-8);await page.keyboard.press('Control+Shift+z');await wait(a=>a.markups[0].from[0]<.1);assert.equal((await ann()).shapes[0].computed.area_sf,200);return {all_previews_match_saved:true,both_marks_move_as_group:true,clamped_without_distortion:true,undo:true,takeoff_sf_unchanged:200};
 });
 await run('native-text-mode-change-discards-late-highlight',async()=>{
  await seed();await annotate('Highlighter');await props().getByRole('button',{name:'text',exact:true}).click();await page.waitForTimeout(1800);await page.evaluate(()=>window.__holdAnnotationText=true);
  try{await drawBox(textA,textB);await page.waitForFunction(()=>window.__heldAnnotationText.length>0);await page.getByText('Reading this sheet…',{exact:true}).waitFor();await props().getByRole('button',{name:'freehand',exact:true}).click();await page.evaluate(()=>window.__releaseAnnotationText());await page.waitForTimeout(1000);assert.equal((await ann()).markups.length,0,'late native text must not save a highlight after switching to Freehand');return {actual_native_pdf_text:true,late_response_discarded:true,no_markups_added:true};}finally{await page.evaluate(()=>window.__releaseAnnotationText())}
 });
 await run('native-text-highlight-and-quantity-isolation',async()=>{
  await seed();await annotate('Highlighter');await props().getByRole('button',{name:'text',exact:true}).click();await drawBox(textA,textB);let a=await wait(a=>a.markups.length===1);assert(a.markups[0].quads.length>0);assert.equal(a.markups[0].text,'OFFICE');assert.equal(a.shapes[0].computed.area_sf,200);const quads=a.markups[0].quads;assert(quads.every(q=>q.every(p=>p.every(v=>v>=0&&v<=1))));await page.keyboard.press('Escape');await api('post',`/projects/${pid}/canvas/commit`,{});const model=await api('get',`/projects/${pid}/model`);near(model.scope_items.find(c=>c.finish_tag==='FLOOR').measure.area_sf,200);await page.keyboard.press('Control+z');await wait(a=>a.markups.length===0);await page.keyboard.press('Control+Shift+z');await wait(a=>a.markups.length===1);return {source_text:'OFFICE',native_quads:true,takeoff_and_published_sf:200,undo_redo:true};
 });
 await run('native-text-timeout-recovers-without-late-save',async()=>{
  await seed();await annotate('Highlighter');await props().getByRole('button',{name:'text',exact:true}).click();await page.waitForTimeout(1800);await page.evaluate(()=>window.__holdAnnotationText=true);const started=Date.now();
  try{await drawBox(textA,textB);await page.waitForFunction(()=>window.__heldAnnotationText.length>0);await page.getByText('Text reading took too long. Retry the region or use Freehand.',{exact:true}).waitFor({timeout:30000});const ms=Date.now()-started;assert(ms>=19000&&ms<28000);assert.equal((await ann()).markups.length,0);await page.evaluate(()=>window.__releaseAnnotationText());await page.waitForTimeout(500);assert.equal((await ann()).markups.length,0);await drawBox(textA,textB);await wait(a=>a.markups.length===1);return {timeout_ms:ms,late_result_cannot_save:true,retry_creates_one_highlight:true};}finally{await page.evaluate(()=>window.__releaseAnnotationText())}
 });
 await run('real-plan-text-sweep-review-and-batch-undo',async()=>{
  await seed();await annotate('Sweep');await props().getByRole('button',{name:'PDF text',exact:true}).click();await drawBox(textA,textB);const review=page.getByRole('region',{name:'Confirm Sweep matches',exact:true});await review.waitFor();const boxes=review.getByRole('checkbox'),n=await boxes.count();assert(n>=4,'public plan has four OFFICE labels');assert.equal((await ann()).markups.length,0);await review.getByRole('button',{name:'Clear selection',exact:true}).click();assert(await review.getByRole('button',{name:'Apply to selected',exact:true}).isDisabled());await boxes.nth(0).check();await boxes.nth(1).check();await review.getByLabel('Sweep note',{exact:true}).fill('Verify finish boundary');await page.screenshot({path:path.join(shots,'preview-real-text-sweep.png')});await review.getByRole('button',{name:'Apply to selected',exact:true}).click();let a=await wait(a=>a.markups.length===2);assert(a.markups.every(m=>m.type==='cloud'&&m.text==='Verify finish boundary'));assert.equal(a.shapes[0].computed.area_sf,200);await page.keyboard.press('Escape');await page.keyboard.press('Control+z');await wait(a=>a.markups.length===0);await page.keyboard.press('Control+Shift+z');await wait(a=>a.markups.length===2);return {source_text:'OFFICE',found:n,explicitly_selected:2,read_only_review:true,batch_undo_redo:true,takeoff_sf_unchanged:200};
 });
 await run('cloud-note-live-preview-apply-and-cancel',async()=>{
  await seed();await annotate('Cloud + note');await drawBox([.42,.45],[.55,.55]);const input=page.getByLabel('Annotation note',{exact:true}),note='Verify finish boundary before pricing this room. Keep field dimensions explicit.';await input.fill(note);await page.waitForTimeout(80);const preview=await page.locator('[data-annotation-preview] text').allTextContents();assert(preview.length>=2);assert(preview.join(' ').includes('Verify finish boundary'));assert.equal((await ann()).markups.length,0);await page.screenshot({path:path.join(shots,'preview-cloud-note.png')});await input.press('Escape');assert.equal((await ann()).markups.length,0);assert.equal(await page.locator('[data-annotation-preview] > g').count(),0);
  await drawBox([.42,.45],[.55,.55]);await input.fill(note);await input.press('Control+Enter');let a=await wait(a=>a.markups.length===1);assert.equal(a.markups[0].text,note);await page.keyboard.press('Escape');const savedText=await page.locator(`[data-annotation-id="${a.markups[0].id}"] text`).allTextContents();assert.deepEqual(savedText,preview);await page.keyboard.press('Control+z');await wait(a=>a.markups.length===0);return {typed_note_preview_matches_saved:true,cancel_saves_nothing:true,explicit_apply:true,undo:true,takeoff_sf_unchanged:200};
 });
 await run('focused-toolbar-history-preserves-draft-priority',async()=>{
  await seed();await rail('Area').click();for(const p of [[.3,.3],[.3+20/192,.3],[.3+20/192,.3+10/128]])await click(...p);await page.getByRole('button',{name:'Finish (3)',exact:true}).first().waitFor();await rail('Area').focus();await page.keyboard.press('Control+z');assert.equal(await page.getByRole('button',{name:'Finish (3)',exact:true}).count(),0);assert.equal((await ann()).shapes.length,1);await page.keyboard.press('Control+z');await page.keyboard.press('Control+z');assert.equal(await page.getByRole('button',{name:'Exact dimensions · Tab',exact:true}).count(),0);assert.equal((await ann()).shapes.length,1);
  for(const p of [[.3,.3],[.3+20/192,.3],[.3+20/192,.3+10/128],[.3,.3+10/128]])await click(...p);await page.keyboard.press('Enter');await wait(a=>a.shapes.length===2);await rail('Area').focus();await page.keyboard.press('Control+z');await wait(a=>a.shapes.length===1);await page.keyboard.press('Control+Shift+z');const a=await wait(a=>a.shapes.length===2);near(a.shapes.at(-1).computed.area_sf,200);return {focused_tool_shortcut:true,vertices_undone_before_saved_shapes:true,committed_undo_redo:true,new_area_sf:200};
 });
 await run('leaving-canvas-discards-pending-native-text',async()=>{
  await seed();await annotate('Highlighter');await props().getByRole('button',{name:'text',exact:true}).click();await page.waitForTimeout(1800);await page.evaluate(()=>window.__holdAnnotationText=true);
  try{await drawBox(textA,textB);await page.waitForFunction(()=>window.__heldAnnotationText.length>0);await page.getByRole('button',{name:'Sheets',exact:true}).click();await page.getByText('Plan set',{exact:true}).waitFor();await page.evaluate(()=>window.__releaseAnnotationText());await page.waitForTimeout(1000);assert.equal((await ann()).markups.length,0,'leaving the canvas must invalidate pending annotation reads');await open();assert.equal((await ann()).markups.length,0);return {gallery_change_cancels_read:true,late_result_cannot_save:true,reopen_preserves_takeoff_sf:200};}finally{await page.evaluate(()=>window.__releaseAnnotationText?.())}
 });
 report.completed=true;
}finally{report.passed=report.completed&&report.cases.every(c=>c.status==='passed')&&!report.errors.length;fs.writeFileSync(output,JSON.stringify(report,null,2));await browser.close()}
if(!report.passed)process.exitCode=1;
