// Disposable local tenant only. Native edits, then local fake-clock SQL adjustment
// to exercise separate work windows without waiting half an hour in a browser.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8013';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
assert(process.env.DATABASE_URL?.includes('@127.0.0.1:55439/learning_pr1b'));
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE));
const output = process.env.OTP_E2E_EVIDENCE;
if (output) fs.mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
const page = await context.newPage(), errors = [], forbidden = [], projects = [];
page.on('pageerror', e => errors.push(e.message));
page.on('request', r => { if (/anthropic|cerebras|openai|\/assistant\/(chat|stream)/i.test(r.url())) forbidden.push(r.url()); });
async function json(response) { assert(response.ok(), await response.text()); return response.json(); }
const settings = () => context.request.get(base+'/api/learning/settings').then(json);
async function op(pid, id, operation, fields) {
  const state = await context.request.get(base+`/api/projects/${pid}/state`).then(json);
  await context.request.post(base+`/api/projects/${pid}/ops`, { data: { base_seq: state.seq,
    ops: [{ kind: 'condition', id, op: operation, fields, client_op_id: crypto.randomUUID() }] } }).then(json);
}
async function seed(suffix) {
  for (let i = 0; i < 3; i++) {
    const pid = projects[i === 2 ? 1 : 0], id = `pattern-fixture-${i}-${suffix}`;
    await op(pid, id, 'create', { id, trade: 'flooring', finish_tag: 'Fictional initial finish', buildup: [{key:'fictional-product', waste_pct:.05}] });
    await op(pid, id, 'update', { finish_tag: 'Fictional revised finish' });
    await op(pid, id, 'update', { buildup: [{key:'fictional-product', waste_pct:.08}] });
  }
  execFileSync(process.env.OTP_E2E_PYTHON, ['-c', `
import db, learning_patterns
with db.transaction() as conn:
    for index in range(3):
        conn.execute("UPDATE learning_events SET occurred_at=clock_timestamp()-interval '1 hour'+%s*interval '11 minutes' WHERE entity_id=%s",
                     (index, 'pattern-fixture-'+str(index)+'-${suffix}'))
    conn.execute("UPDATE learning_settings SET analysis_after=NULL")
learning_patterns.maintenance()
`], { cwd: path.resolve('backend'), env: process.env, stdio: 'pipe' });
}
try {
  await context.request.post(base+'/api/login', {data:{name:seats[0].email,password:seats[0].password,accept_terms:true}}).then(json);
  let state = await settings();
  if (state.revision) await context.request.patch(base+'/api/learning/settings', {data:{state:'REVOKED',revision:state.revision}}).then(json);
  for (let i=0; i<2; i++) projects.push((await context.request.post(base+'/api/projects', {data:{name:`Fictional pattern plan ${i}`}}).then(json)).id);
  state = await settings();
  if (!state.company_enabled) await context.request.put(base+'/api/company/learning', {data:{enabled:true,retention_days:30,revision:state.policy_revision}}).then(json);
  await page.goto(base+'/settings#account');
  await page.getByLabel('I agree to the private action recording described above.').check();
  await page.getByRole('button',{name:'Enable private learning',exact:true}).click();
  const toggle = page.getByLabel('Suggest repeated work patterns from my private action records');
  await page.route('**/api/learning/suggestions', route => route.fulfill({status:503,contentType:'application/json',
    body:JSON.stringify({detail:'Fixture: suggestion save failed'})}));
  await toggle.check();
  await page.getByText('Fixture: suggestion save failed',{exact:true}).waitFor();
  assert.equal(await toggle.isChecked(),false);
  await page.unroute('**/api/learning/suggestions');
  await toggle.check();
  await page.getByText('Suggestion preference saved.',{exact:true}).waitFor();
  await seed('save');
  await page.reload();
  const card = page.getByRole('article',{name:'Private pattern suggestion'});
  await card.getByRole('heading',{name:'Repeated condition edits'}).waitFor();
  assert((await card.innerText()).includes('8%, confirm before future use'));
  await card.getByText('Review supporting work (3 windows, 2 projects)',{exact:true}).click();
  assert.equal(await card.getByRole('link').count(),3);
  if(output) await page.screenshot({path:path.join(output,'pattern-evidence.png'),fullPage:true});
  await card.getByRole('button',{name:'Save private draft',exact:true}).click();
  await page.getByRole('heading',{name:'Saved private pattern draft'}).waitFor();
  const exported = await context.request.get(base+'/api/learning/export').then(json);
  assert.equal(exported.patterns[0].state,'SAVED_DRAFT');
  assert.equal(exported.patterns[0].executable,false);
  await page.setViewportSize({width:390,height:844});
  if((await page.locator('#ot-sidebar').getAttribute('class'))?.split(' ').includes('is-open')) await page.getByRole('button',{name:'Close navigation',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#ot-sidebar').getBoundingClientRect().right<=0);
  await card.scrollIntoViewIfNeeded();
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(output) await page.screenshot({path:path.join(output,'pattern-mobile.png'),fullPage:true});
  await page.getByRole('button',{name:'Delete my records and turn off',exact:true}).click();
  await page.getByRole('button',{name:'Confirm deletion',exact:true}).click();
  await page.getByText('No pattern suggestions yet.',{exact:true}).waitFor();
  assert.equal((await context.request.get(base+'/api/learning/patterns').then(json)).patterns.length,0);
  await page.getByLabel('I agree to the private action recording described above.').check();
  await page.getByRole('button',{name:'Enable private learning',exact:true}).click();
  await toggle.check(); await page.getByText('Suggestion preference saved.',{exact:true}).waitFor();
  await seed('dismiss'); await page.reload();
  await card.getByRole('button',{name:'Dismiss suggestion',exact:true}).click();
  await page.getByText('No pattern suggestions yet.',{exact:true}).waitFor();
  await page.reload();
  await page.getByText('No pattern suggestions yet.',{exact:true}).waitFor();
  await toggle.uncheck(); await page.getByText('Suggestion preference saved.',{exact:true}).waitFor();
  assert.equal((await settings()).suggestions_enabled,false);
  assert.deepEqual(errors,[]); assert.deepEqual(forbidden,[]);
  console.log('PASS: native Teach-off patterns, separate opt-in, evidence links, private draft/export, 390px layout, deletion, dismissal persistence and mute; zero model/analytics requests.');
} catch (error) {
  if(output) await page.screenshot({path:path.join(output,'failure.png'),fullPage:true});
  throw error;
} finally {
  for(const id of projects) await context.request.delete(base+`/api/projects/${id}`);
  await browser.close();
}
