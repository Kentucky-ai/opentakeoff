// Real browser controls and native save transactions in a disposable local tenant.
// No model/provider calls, customer drawings or vendor prices.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { chromium } from 'playwright';
import { openQuantities } from './canvasTools.mjs';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8012';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output = process.env.OTP_E2E_EVIDENCE;
if (output) fs.mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium',
  args: ['--no-sandbox'], headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
const page = await context.newPage(), errors = [];
page.on('pageerror', e => errors.push(e.message));
const forbiddenRequests = [];
page.on('request', r => { if (/anthropic|cerebras|openai|\/assistant\/(chat|stream)/i.test(r.url())) forbiddenRequests.push(r.url()); });
let project;
async function json(response) { assert(response.ok(), await response.text()); return response.json(); }
const setting = () => context.request.get(base+'/api/learning/settings').then(json);
const records = () => context.request.get(base+'/api/learning/export').then(json);
async function edit(id) {
  const state = await context.request.get(base+`/api/projects/${project}/state`).then(json);
  await context.request.post(base+`/api/projects/${project}/ops`, {data:{base_seq:state.seq, ops:[{
    kind:'shape', id, op:'create', client_op_id:id,
    fields:{id, kind:'count', sheet_id:'A101.pdf', condition_id:'c1', measure_role:'count', verts_norm:[[0.25,0.25]], label:'Private fixture label', cost:999},
  }]}}).then(json);
}
try {
  await context.request.post(base+'/api/login', { data:{name:seats[0].email,password:seats[0].password,accept_terms:true} }).then(json);
  const initial = await setting();
  if (initial.revision) await context.request.patch(base+'/api/learning/settings', {data:{state:'REVOKED',revision:initial.revision}}).then(json);
  project = (await context.request.post(base+'/api/projects', {data:{name:'Fictional learning browser fixture'}}).then(json)).id;
  const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
  await context.request.post(base+`/api/projects/${project}/upload`, {multipart:{files:{name:'A101.pdf',mimeType:'application/pdf',buffer:pdf}}}).then(json);
  await context.request.put(base+`/api/projects/${project}/canvas/annotations`, {data:{base_rev:0,conditions:[{
    id:'c1',finish_tag:'LVT-1',flooring_type:'lvt',surface:'floor',color:'#55aa88',
    buildup:[{key:'b1',role:'finish',item:'Fictional finish',unit:'sf',waste_pct:0.05}],
  }],shapes:[],sheets:[{sheet_id:'A101.pdf',units_per_px:1}],sheet_tabs:['A101.pdf'],units:'imperial'}}).then(json);
  await page.goto(base+'/settings#account');
  await page.getByRole('heading',{name:'Private workflow learning'}).waitFor();
  const company = page.getByLabel('Allow employees to opt in individually');
  if (!(await company.isChecked())) {
    await company.check(); await page.getByRole('button',{name:'Save company permission',exact:true}).click();
  }
  const enable = page.getByRole('button',{name:'Enable private learning',exact:true});
  await enable.waitFor(); assert(await enable.isDisabled());
  await page.getByLabel('I agree to the private action recording described above.').check(); await enable.click();
  await page.getByRole('button',{name:'Pause learning',exact:true}).waitFor();
  assert.equal((await setting()).state,'ENABLED');
  await edit('before-teach');
  assert.equal((await records()).events.length,1);
  assert.equal((await records()).events[0].teaching_session_id,null);
  assert(!JSON.stringify(await records()).includes('Private fixture label'));
  if(output) await page.screenshot({path:path.join(output,'private-learning-settings.png'),fullPage:true});
  await page.goto(base+`/projects/${project}/canvas`);
  await page.getByRole('button',{name:'Teach workflow',exact:true}).click();
  await page.getByText('Recording demonstration',{exact:false}).waitFor();
  const materials = page.getByLabel('Materials for LVT-1');
  if (!(await materials.isVisible())) await openQuantities(page);
  await materials.click();
  await Promise.all([
    page.waitForResponse(r => r.url().endsWith('/ops') && r.status()===200),
    page.locator('input[name="finish-waste-pct"]').fill('8'),
  ]);
  await page.getByRole('button',{name:'Save demonstration draft',exact:true}).click();
  await page.getByText('Demonstration draft saved',{exact:false}).waitFor();
  const after = await records();
  assert.equal(after.events.length,2); assert(after.events[1].teaching_session_id);
  assert.equal(after.sessions[0].state,'FINISHED_DRAFT');
  if(output) await page.screenshot({path:path.join(output,'demonstration-draft.png')});
  await page.goto(base+'/settings#account');
  await page.getByRole('button',{name:'Pause learning',exact:true}).click();
  await page.getByRole('button',{name:'Enable private learning',exact:true}).waitFor();
  await edit('while-paused'); assert.equal((await records()).events.length,2);
  const download = page.waitForEvent('download');
  await page.getByRole('button',{name:'Export my records',exact:true}).click();
  assert.equal((await download).suggestedFilename(),'my-learning-records.json');
  await page.setViewportSize({width:390,height:844});
  const closeNav = page.getByRole('button',{name:'Close navigation',exact:true});
  if ((await page.locator('#ot-sidebar').getAttribute('class'))?.split(' ').includes('is-open')) await closeNav.click();
  await page.waitForFunction(() => document.querySelector('#ot-sidebar').getBoundingClientRect().right <= 0);
  await page.getByRole('heading',{name:'Private workflow learning',exact:true}).evaluate(el => el.scrollIntoView({block:'start'}));
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const bounds = await page.locator('section').filter({has:page.getByRole('heading',{name:'Private workflow learning',exact:true})}).boundingBox();
  assert(bounds.x>=0 && bounds.x+bounds.width<=390);
  if(output) await page.screenshot({path:path.join(output,'learning-mobile.png'),fullPage:true});
  await page.getByRole('button',{name:'Delete my records and turn off',exact:true}).click();
  await page.getByRole('button',{name:'Confirm deletion',exact:true}).click();
  // (current copy; the revoke still deletes the demonstrations: teaching_sessions with the events, backend/learning_events.py)
  await page.getByText('Your private learning records were deleted. Learning is off.',{exact:true}).waitFor();
  assert.deepEqual((await records()).events,[]);
  assert.equal((await setting()).state,'REVOKED');
  assert.deepEqual(errors,[]); assert.deepEqual(forbiddenRequests,[]);
  console.log('PASS: company permission, explicit consent, Teach-off capture, bounded demonstration draft, pause, export, deletion, mobile layout; no model/analytics requests.');
} catch(error) {
  if(output) await page.screenshot({path:path.join(output,'failure.png'),fullPage:true});
  throw error;
} finally {
  if(project) await context.request.delete(base+`/api/projects/${project}`);
  await browser.close();
}
