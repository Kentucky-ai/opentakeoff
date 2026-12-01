// Exercise the actual on-screen dashboard and people controls. Local fixtures only.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT; assert(root);
const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8014'; assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const pid=fs.readFileSync(path.join(root,'project-id'),'utf8').trim();
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const context=await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:1366,height:900}});
const page=await context.newPage(),coverage=[],errors=[]; page.setDefaultTimeout(12000);page.on('pageerror',e=>errors.push(e.message));
async function get(route){const r=await context.request.get(base+'/api'+route);assert(r.ok(),await r.text());return r.json()}
async function hit(loc,label){const control=label||await loc.getAttribute('aria-label')||await loc.innerText();await loc.click();coverage.push({control,status:'clicked'})}
async function wait(fn){for(let i=0;i<100;i++){const v=await fn();if(v)return v;await page.waitForTimeout(100)}assert.fail('Expected saved change did not arrive')}
async function run(name,fn){if(process.env.OTP_UI_CASE&&!name.includes(process.env.OTP_UI_CASE))return;console.log('START',name);try{await fn();coverage.push({case:name,status:'passed'});console.log('PASS',name)}catch(e){coverage.push({case:name,status:'failed',error:e.message});await page.screenshot({path:path.join(root,'dashboard-failure.png')});throw e}finally{fs.writeFileSync(path.join(root,'dashboard-coverage.json'),JSON.stringify({coverage,errors},null,2))}}
try{
 await run('manager feedback status reports failures and retries',async()=>{
  const note=`Fictional dashboard check ${Date.now()}`;
  const created=await context.request.post(base+'/api/feedback',{data:{kind:'bug',message:note,page:'/dashboard'}});assert(created.ok());const fid=(await created.json()).id;
  // Team overview (pages/ManagerDashboard.jsx): the "Product feedback" table; each row's status button moves it to the
  // next status (Open → Triaged → Planned → Done → Open). A failed update is a toast with the server's reason.
  await page.goto(base+'/dashboard');const card=page.locator('section.pf-section').filter({has:page.getByRole('heading',{name:/^Product feedback/})});await card.waitFor();const row=card.getByRole('row').filter({hasText:note});
  await page.route(`**/api/feedback/${fid}`,route=>route.fulfill({status:503,json:{detail:'Fictional feedback update failure'}}));
  await hit(row.getByRole('button',{name:'Open',exact:true}));
  await page.getByText('Fictional feedback update failure',{exact:true}).waitFor();
  assert.equal((await get('/feedback')).items.find(x=>x.id===fid).status,'open');
  await page.unroute(`**/api/feedback/${fid}`);
  for(const [from,to]of[['Open','triaged'],['Triaged','planned'],['Planned','done']]){
   await hit(row.getByRole('button',{name:from,exact:true}));await wait(async()=> (await get('/feedback')).items.find(x=>x.id===fid)?.status===to);
  }
  await hit(card.getByRole('button',{name:'Show done',exact:true}));await hit(row.getByRole('button',{name:'Done',exact:true}));await wait(async()=> (await get('/feedback')).items.find(x=>x.id===fid)?.status==='open');
 });
 await run('spend window ignores an older delayed response',async()=>{
  let release,started=false,finished;
  const gate=new Promise(r=>release=r),completed=new Promise(r=>finished=r);
  await page.route('**/api/ai-spend?*',async route=>{
   const days=Number(new URL(route.request().url()).searchParams.get('days'));
   if(days===30){started=true;await gate}
   await route.fulfill({json:{total_cost_usd:days,calls:days,by_model:{},by_project:{}}});if(days===30)finished();
  });
  await page.goto(base+'/dashboard');await page.getByText('$7.00',{exact:true}).waitFor();
  await hit(page.getByRole('button',{name:'30 days',exact:true}));await wait(async()=>started);
  await hit(page.getByRole('button',{name:'7 days',exact:true}));await page.getByText('$7.00',{exact:true}).waitFor();
  release();await completed;await page.waitForTimeout(400);
  assert.equal(await page.getByRole('button',{name:'7 days',exact:true}).getAttribute('aria-pressed'),'true');
  assert.equal(await page.getByText('$30.00',{exact:true}).count(),0,'Stale 30-day cost replaced the selected 7-day result');
  await page.getByText('$7.00',{exact:true}).waitFor();await page.unroute('**/api/ai-spend?*');
 });
 await run('project people add, change role and remove through the panel',async()=>{
  // The people panel (components/ProjectTeam.jsx) exists only with collaboration storage (OTP_COLLAB_STORE dual or
  // postgres, which need DATABASE_URL); a files-mode tenant has no project members to manage.
  if(!(await get(`/projects/${pid}`)).collaboration){coverage.push({control:'Project people',status:'not-run',reason:'needs OTP_COLLAB_STORE=dual|postgres with DATABASE_URL'});console.log('NAMED project people: this tenant has no collaboration storage (OTP_COLLAB_STORE=files); run with dual/postgres and DATABASE_URL');return}
  await page.goto(base+`/projects/${pid}`);await hit(page.locator('summary[data-project-people]'));
  const team=page.locator('.ot-project-team');await team.getByLabel('Person to add',{exact:true}).waitFor();
  const value=await team.getByLabel('Person to add',{exact:true}).locator('option').filter({hasText:'Robin'}).getAttribute('value');
  await team.getByLabel('Person to add',{exact:true}).selectOption(value);await team.getByLabel('Role for new person',{exact:true}).selectOption('reviewer');
  await hit(team.getByRole('button',{name:'Add person',exact:true}));await team.getByLabel('Role for Robin',{exact:true}).waitFor();
  await team.getByLabel('Role for Robin',{exact:true}).selectOption('estimator');await wait(async()=> (await get(`/projects/${pid}/members`)).members.find(x=>x.user_id===value)?.role==='estimator');
  await hit(team.getByRole('button',{name:'Remove Robin',exact:true}));await team.getByRole('button',{name:'Remove Robin',exact:true}).waitFor({state:'hidden'});
  assert(!(await get(`/projects/${pid}/members`)).members.some(x=>x.user_id===value));
 });
 assert.deepEqual(errors,[]);
}finally{await browser.close()}
