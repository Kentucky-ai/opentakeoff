// Real local multipart transport, interrupted requests and loss of the final acknowledgement.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8020';
const uploadKiBps = Number(process.env.OTP_UPLOAD_KIBPS || 2048);
assert(uploadKiBps >= 64 && uploadKiBps <= 2048);
const artifact = uploadKiBps === 128 ? "large-upload-slow" : "large-upload";
assert(['127.0.0.1', 'localhost'].includes(new URL(base).hostname));
const browser = await chromium.launch({headless:true, executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium', args:['--no-sandbox']});
const context = await browser.newContext({storageState:path.join(root,'session.json'), viewport:{width:390,height:844}});
const page = await context.newPage(); page.setDefaultTimeout(20000);
const coverage = [], calls = [], errors = []; let created = [], failing = true, lost = false;
page.on('pageerror', e => errors.push(e.message));
page.on('response', async r => { if (r.url() === base + '/api/projects' && r.request().method() === 'POST' && r.ok()) created.push((await r.json()).id); });
try {
  await page.goto(base + '/projects/new?form=full');
  await page.getByLabel('Project name', {exact:true}).fill('Fictional large interrupted upload');
  const chooser = page.waitForEvent('filechooser');
  await page.getByRole('button',{name:'Add plan files',exact:true}).focus();
  await page.keyboard.press('Space');
  await (await chooser).setFiles(path.join(root,'fictional-large.pdf'));
  coverage.push({case:'mobile keyboard file picker',status:'passed'});
  await page.route('**/upload-chunk', async route => {
    const body = route.request().postDataBuffer().toString('latin1');
    const field = name => body.match(new RegExp('name="'+name+'"\\r\\n\\r\\n([^\\r]+)'))?.[1];
    const index = Number(field('index')), total = Number(field('total'));
    calls.push({index,total,uid:field('upload_id')});
    if (failing && index === 1) return route.abort('internetdisconnected');
    // Add a slow response to exercise pending controls separately from transfer speed.
    await new Promise(resolve => setTimeout(resolve, 150));
    if (index + 1 === total && !lost) {
      lost = true; const response = await route.fetch(); assert(response.ok(), await response.text());
      return route.abort('connectionreset');
    }
    return route.continue();
  });
  const cdp = await context.newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions',{offline:false,latency:100,downloadThroughput:4*1024*1024,uploadThroughput:uploadKiBps*1024});
  await page.getByRole('button',{name:'Create project and upload',exact:true}).press('Enter');
  await page.getByText(/Network error uploading/).waitFor({timeout:360000});
  assert.equal(created.length,1); assert.deepEqual(calls.map(c=>c.index),[0,1,1,1]);
  coverage.push({case:'three interrupted attempts retain the existing project',status:'passed'});
  failing = false;
  await page.getByRole('button',{name:/^(Continue|Retry) upload$/}).press('Enter');
  await page.waitForURL(base+'/projects/'+created[0],{timeout:360000});
  assert.equal(created.length,1); assert.equal(new Set(calls.map(c=>c.uid)).size,1);
  assert.equal(calls.filter(c=>c.index===0).length,1);
  const total = calls[0].total;
  assert.equal(calls.filter(c=>c.index===total-1).length,2);
  const project = await (await context.request.get(base+'/api/projects/'+created[0])).json();
  const record = project.project || project;
  assert.equal(record.source_files.filter(s=>s.name==='fictional-large.pdf').length,1);
  const source = path.join(root,'workspace/projects',created[0],'source/fictional-large.pdf');
  const sha = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  assert.equal(sha(source),sha(path.join(root,'fictional-large.pdf')));
  const sheets = await context.request.get(base+'/api/projects/'+created[0]+'/canvas/sheets');
  assert(sheets.ok(),await sheets.text());
  const listing = await sheets.json();
  fs.writeFileSync(path.join(root,`${artifact}-sheets.json`),JSON.stringify(listing,null,2));
  coverage.push({case:'resume omits confirmed chunks; lost final response recovers without duplicate file',status:'passed',bytes:fs.statSync(source).size,chunks:total,uploadKiBps,latencyMs:100,sha256:sha(source)});
  assert.deepEqual(errors,[]);
  await page.screenshot({path:path.join(root,`${artifact}-mobile.png`),fullPage:true});
  console.log(JSON.stringify(coverage));
} finally {
  fs.writeFileSync(path.join(root,`${artifact}-coverage.json`),JSON.stringify({coverage,calls,errors},null,2));
  await browser.close();
}
