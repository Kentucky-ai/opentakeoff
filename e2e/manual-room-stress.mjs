// Actual hover/click behavior on the external public-plan corpus produced by
// the room-stress eval (kept with the Plan Indexer's evals). No customer PDFs or credentials in git.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT,input=process.env.OTP_ROOM_CORPUS,output=process.env.OTP_MANUAL_REPORT;
assert(root&&input&&output,'Set OTP_UI_ROOT, OTP_ROOM_CORPUS and OTP_MANUAL_REPORT');
const corpus=JSON.parse(fs.readFileSync(input)),base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1800,height:1100}}),page=await ctx.newPage();page.setDefaultTimeout(30000);
const report={completed:false,errors:[],sheets:[]};page.on('pageerror',e=>report.errors.push(e.message));
const api=async(method,url,data)=>{const r=await ctx.request[method](base+'/api'+url,{data});assert(r.ok(),url+': '+await r.text());return r.json()};
try{
 for(const [i,s]of corpus.sheets.entries()){
  const file=`room-stress-${i}.pdf`,buffer=fs.readFileSync(path.join(path.dirname(input),file));
  const pid=(await api('post','/projects',{name:'Fictional public-plan room stress test',work_packages:[{id:'floors',label:'Flooring',trade:'flooring',suite_id:'flooring'}],active_work_package_id:'floors'})).id;
  const upload=await ctx.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:file,mimeType:'application/pdf',buffer}}});assert(upload.ok(),await upload.text());
  const a=await api('get',`/projects/${pid}/canvas/annotations`);
  await api('put',`/projects/${pid}/canvas/annotations`,{...a,base_rev:a.rev,conditions:[{id:'floor',finish_tag:'TEST FLOOR',flooring_type:'carpet_tile',work_package_id:'floors',color:'#37866a',fill:'#37866a',multiplier:1,buildup:[]}],shapes:[],sheet_tabs:[file],sheets:[{sheet_id:file,units_per_px:1/s.pixels_per_foot,scale_origin:{confirmed:true}}]});
  const sheet={name:s.name,source_sha256:s.sha256,source_page:s.page,project_id:pid,modes:[]};report.sheets.push(sheet);
  for(const mode of ['auto','net']){
   await page.goto(base);await page.evaluate(mode=>localStorage.setItem('spline_walls_mode',mode),mode);
   await page.goto(base+`/projects/${pid}/canvas?sheet=${file}`);await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:90000});await page.waitForTimeout(900);
   await page.locator('[data-tool-rail]').getByRole('button',{name:'One-Click Area',exact:true}).click();
   const results={mode,rooms:[]};sheet.modes.push(results);
   for(const room of s.rooms){
    await page.keyboard.press('Escape');const b=await page.locator('[data-presence-stage] > canvas').first().boundingBox();const p=[b.x+b.width*room.seed[0],b.y+b.height*room.seed[1]],started=Date.now();
    await page.mouse.move(...p);const card=page.locator('[data-manual-assistance]');await card.waitFor({timeout:90000});const text=await card.innerText();
    const measured=Number(text.match(/(?:^|\n)([\d,.]+) SF/)?.[1]?.replaceAll(',',''))||null;
    const error=measured===null?null:(measured-room.printed_sf)/room.printed_sf;
    const reviewed=/check the boundary|Boundary includes|No closed boundary|couldn't|Point inside|Trace with Area|inspect every edge/i.test(text);
    // An accepted proposal is the same outline/quantity the person just saw.
    await page.mouse.click(...p);await page.waitForTimeout(80);
    if(measured!==null){const staged=Number((await card.innerText()).match(/(?:^|\n)([\d,.]+) SF/)?.[1]?.replaceAll(',',''));assert.equal(staged,measured,'click stages exactly the hover quantity');}
    const after=await api('get',`/projects/${pid}/canvas/annotations`);assert.equal(after.shapes.length,0,'hover/staging must never create quantities');
    results.rooms.push({id:room.id,printed_sf:room.printed_sf,measured_sf:measured,error_fraction:error,status:measured===null?'refused':Math.abs(measured-room.printed_sf)<=Math.max(2,room.printed_sf*.05)?'within_5pct':'review',review_visible:reviewed,card:text,ms:Date.now()-started});
    fs.writeFileSync(output,JSON.stringify(report,null,2));
   }
   console.log(sheet.name,mode,results.rooms.length,'rooms',results.rooms.filter(r=>r.status==='within_5pct').length,'within 5%');
   await page.screenshot({path:output+`.${i}.${mode}.png`});
  }
 }
 report.completed=true;
}finally{const rows=report.sheets.flatMap(s=>s.modes.flatMap(m=>m.rooms));report.summary={hover_click_pairs:rows.length,within_5pct:rows.filter(r=>r.status==='within_5pct').length,review:rows.filter(r=>r.status==='review').length,refused:rows.filter(r=>r.status==='refused').length,unflagged_discrepancies:rows.filter(r=>r.status==='review'&&!r.review_visible).length};fs.writeFileSync(output,JSON.stringify(report,null,2));await browser.close()}
assert(report.completed&&!report.errors.length);assert.equal(report.summary.unflagged_discrepancies,0,'large source-area differences must stay visible for review');console.log(report.summary);
