// Library UX before/after evidence against a disposable local tenant (run e2e/ui-setup.mjs first).
// Clicks through every Library section at 1400x900 and records, per switch: layout shift
// (PerformanceObserver 'layout-shift', all entries and the web-vitals subset without recent
// input), how often the page height changes while the section settles (each one is a visible
// jump: hero removed, loading text swapped for content), /api/library/costbook requests and
// the scroll position the new section opens at (the previous one is left scrolled down).
// Works on both the dropdown (before) and the side list (after). Fictional data only.
//   OTP_UI_ROOT=<tenant> OTP_E2E_URL=http://127.0.0.1:8131 OTP_EVIDENCE_OUT=<dir> OTP_EVIDENCE_LABEL=before node e2e/library-ux-evidence.mjs
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root);const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8131';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const out=process.env.OTP_EVIDENCE_OUT||path.join(root,'library-ux');const label=process.env.OTP_EVIDENCE_LABEL||'run';fs.mkdirSync(out,{recursive:true});
// The current Library index (lib/libraryNav.js): nine numbered sections and the setup checklist; Taxes live in Pricing
// rules and the document templates are tabs inside Templates.
const SECTIONS=[['setup','Setup checklist'],['cost_items','Items'],['labor_crews','Labor'],['equipment','Equipment'],['assembly','Assemblies'],['conditions','Conditions'],['cost_codes','Cost codes'],['imports','Price lists & imports'],['pricing','Pricing rules'],['templates','Templates'],['bidsheets','Bid sheets',true],['estimate','Estimate',true],['proposal','Proposal',true],['rfi','RFI',true],['letterhead','Letterhead',true]];
const SHOTS={setup:'setup',cost_items:'cost-items',labor_crews:'labor-crews',assembly:'assemblies',proposal:'proposal'};
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1400,height:900}});
await ctx.addInitScript(()=>{window.__shifts=[];window.__startSample=()=>{const s=[];let on=true;const tick=()=>{if(!on)return;s.push(Math.round(document.querySelector('.ot-page')?.getBoundingClientRect().height||0));requestAnimationFrame(tick)};tick();window.__stopSample=()=>{on=false;return s}};new PerformanceObserver(list=>{for(const e of list.getEntries())window.__shifts.push({value:e.value,recent:e.hadRecentInput,t:e.startTime})}).observe({type:'layout-shift',buffered:true})});
const page=await ctx.newPage();page.setDefaultTimeout(15000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
let costbook=0,setupCalls=0;page.on('request',r=>{const p=new URL(r.url()).pathname;if(p==='/api/library/costbook')costbook++;if(p==='/api/library/estimating-setup')setupCalls++});
// A few fictional rates so tables are not all empty (idempotent ids).
for(const [id,name,cost] of [['f0000000000000000000000000000001','Fictional carpet tile',3.1],['f0000000000000000000000000000002','Fictional LVT plank',4.25],['f0000000000000000000000000000003','Fictional adhesive',0.4]]){const r=await ctx.request.put(`${base}/api/library/costbook/items/${id}`,{data:{name,unit:'sf',category:'material',unit_cost:cost,taxable:true,aliases:[]}});assert(r.ok(),await r.text())}
async function settle(){await page.waitForLoadState('networkidle',{timeout:2500}).catch(()=>{});await page.waitForTimeout(700)}
const esc=t=>t.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
async function open(key,name,templateTab){
 if(templateTab){
  if(!(await page.getByRole('tablist',{name:'Templates'}).count()))await open('templates','Templates');
  await page.getByRole('tablist',{name:'Templates'}).getByRole('tab',{name:new RegExp('^'+esc(name))}).click();
 }else{
  const link=page.locator('nav[aria-label="Library"] a').filter({hasText:new RegExp('^\\s*(\\d\\d)?\\s*'+esc(name))}).first();
  if(await link.count()&&await link.isVisible())await link.click();else await page.getByLabel('Library section',{exact:true}).selectOption(key);
 }
 await page.waitForURL(u=>new URL(u).searchParams.get('tab')===key);
}
const rows=[];
try{
 // Fresh loads of the landing view: layout shift and how often the setup progress is fetched.
 const loads=[];for(let i=0;i<3;i++){setupCalls=0;costbook=0;await page.goto(base+'/library');await settle();loads.push({layout_shift:+(await page.evaluate(()=>window.__shifts.reduce((a,s)=>a+s.value,0))).toFixed(4),estimating_setup_requests:setupCalls,costbook_requests:costbook})}
 if(SHOTS.setup)await page.screenshot({path:path.join(out,`${label}-setup-landing.png`)});
 await page.evaluate(()=>{window.__shifts=[]});
 for(const [key,name,templateTab] of [...SECTIONS.slice(1),SECTIONS[0]]){
  // Leave the previous section scrolled down, as a user reading it would.
  await page.evaluate(()=>{const c=document.querySelector('.ot-content');if(c)c.scrollTop=c.scrollHeight;window.__shifts=[];window.__startSample()});
  costbook=0;const t0=Date.now();await open(key,name,templateTab);await settle();
  const r=await page.evaluate(()=>({all:window.__shifts.reduce((a,s)=>a+s.value,0),vitals:window.__shifts.filter(s=>!s.recent).reduce((a,s)=>a+s.value,0),count:window.__shifts.length,scroll:document.querySelector('.ot-content')?.scrollTop??null,heights:window.__stopSample()}));
  const reflows=r.heights.filter((h,i)=>i&&Math.abs(h-r.heights[i-1])>8).length;
  rows.push({section:key,costbook_requests:costbook,layout_shift_all:+r.all.toFixed(4),layout_shift_vitals:+r.vitals.toFixed(4),shift_entries:r.count,content_height_changes:reflows,scroll_top_after:Math.round(r.scroll),ms:Date.now()-t0});
  if(SHOTS[key]){await page.mouse.move(1,899);await page.waitForTimeout(300);await page.evaluate(()=>{const c=document.querySelector('.ot-content');if(c)c.scrollTop=0});await page.screenshot({path:path.join(out,`${label}-${SHOTS[key]}.png`)})}
 }
 const sum=k=>+rows.reduce((a,r)=>a+r[k],0).toFixed(4);
 const result={label,base,viewport:'1400x900',initial_loads:loads,switches:rows,totals:{layout_shift_all:sum('layout_shift_all'),layout_shift_vitals:sum('layout_shift_vitals'),costbook_requests:rows.reduce((a,r)=>a+r.costbook_requests,0),content_height_changes:rows.reduce((a,r)=>a+r.content_height_changes,0),max_switch_shift:Math.max(...rows.map(r=>r.layout_shift_all))},errors};
 fs.writeFileSync(path.join(out,`${label}-metrics.json`),JSON.stringify(result,null,2));console.log(JSON.stringify(result.totals),JSON.stringify(loads));console.table(rows);
}finally{await browser.close()}
