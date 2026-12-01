// Exercise the real shared picker with deterministic HTTP responses; no AI calls.
import assert from 'node:assert/strict';
import { writeFile, rm, mkdir } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
const root = fileURLToPath(new URL('../', import.meta.url));
const require = createRequire(path.join(root, 'frontend/package.json'));
const { createServer } = await import(require.resolve('vite'));
const { chromium } = require('@playwright/test');
const harness = path.join(root, 'frontend/.selected-reading-check.html');
const entry = path.join(root, 'frontend/.selected-reading-check.jsx');
const output = process.env.SELECTED_READING_EVIDENCE || '/tmp/selected-reading-browser';
await mkdir(output, { recursive: true });
await writeFile(harness, '<html><div id="root"></div><script type="module" src="/.selected-reading-check.jsx"></script></html>');
await writeFile(entry, `import React from 'react'; import {createRoot} from 'react-dom/client';
import SheetPicker from './src/components/assistant/SheetPicker.jsx';
import AddConditionDialog from './src/components/AddConditionDialog.jsx';
import {conditionInput} from './src/lib/projectPackages.js';
import './src/styles/fonts.css'; import './src/styles/tokens.css'; import './src/styles/app.css'; import './src/styles/ui.css'; import './src/styles/premiumWorkspace.css'; import './src/styles/premiumApp.css'; import './src/components/assistant/assistant.css';
const condition = new URLSearchParams(location.search).has('condition');
const capabilities={work_packages:[{id:'electrical',trade:'electrical'}],active_work_package_id:'electrical'};
createRoot(document.getElementById('root')).render(condition ? <AddConditionDialog allowFlooring={true} defaultTrade="electrical" workPackageId="electrical" onClose={()=>{}} onCreate={(tag,scope,input)=>{window.condition={tag,input:conditionInput(capabilities,input)};}}/> : <SheetPicker projectId="fixture" purpose="read" onClose={()=>{}} onConfirm={rows=>{window.picked=rows;}}/>);`);
let server, browser;
try {
  server = await createServer({ root: path.join(root, 'frontend'), server: { host: '127.0.0.1', port: 5193, strictPort: true } });
  await server.listen();
  browser = await chromium.launch({ executablePath: '/usr/bin/chromium', headless: true, args: ['--no-sandbox'] });
  const page = await browser.newPage({ viewport: { width: 1152, height: 900 } });
  const previews = [], errors = [];
  page.on('pageerror', error=>errors.push(error.message));
  await page.route('**/api/**', async route=>{
    const req = route.request(), url = new URL(req.url());
    const reply = body=>route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
    if(url.pathname.endsWith('/canvas/sheets')) return reply({sheets:[{name:'plans.pdf',pages:51}]});
    if(url.pathname.endsWith('/plan-index')) return reply({sheets:Array.from({length:51},(_,i)=>({sheet_id:i?`plans.pdf#${i+1}`:'plans.pdf',sheet_no:`S-${i+1}`,title:'Drawing page'}))});
    if(url.pathname.endsWith('/parse-suggestions')) return reply({sheets:['plans.pdf#2','plans.pdf#8','plans.pdf#51'],status:'ready',profile:'general'});
    if(url.pathname.endsWith('/takeoff-sheets/preview')) {
      const sheets=req.postDataJSON().sheets;previews.push(sheets);
      return reply({metered:true,estimated_credits:0.024,credits_remaining:0.025});
    }
    if(url.pathname.endsWith('/parse-estimate')) return reply({pages:url.searchParams.getAll('sheets').length,estimated_credits:url.searchParams.getAll('sheets').length * .008,profile:'general'});
    return route.fulfill({status:404,body:''});
  });
  await page.goto('http://127.0.0.1:5193/.selected-reading-check.html');
  await page.getByRole('heading',{name:'Pick the pages to read'}).waitFor();
  const confirm=page.getByRole('button',{name:'Read 3 pages',exact:true});
  await confirm.waitFor();
  await page.waitForFunction(()=>document.querySelector('[data-testid="pick-preview"]')?.textContent.includes('About 0.024 credits'));
  assert.equal(await confirm.isEnabled(),true);
  assert.deepEqual(previews.at(-1),['plans.pdf#2','plans.pdf#8','plans.pdf#51']);
  await page.getByRole('button',{name:'S-3 Drawing page',exact:false}).click();
  await page.waitForFunction(()=>document.querySelector('[data-testid="pick-preview"]')?.textContent.includes("That's more than you have left"));
  assert.equal(await page.getByRole('button',{name:'Read 4 pages',exact:true}).isDisabled(),true);
  await page.getByRole('button',{name:'S-3 Drawing page',exact:false}).click();
  await page.waitForFunction(()=>document.querySelector('[data-testid="pick-preview"]')?.textContent.includes('About') && !document.querySelector('[data-testid="pick-preview"]')?.textContent.includes("That's more than you have left"));
  await confirm.click();
  assert.deepEqual(await page.evaluate(()=>window.picked.map(x=>x.sheet_id)),['plans.pdf#2','plans.pdf#8','plans.pdf#51']);
  await page.screenshot({path:path.join(output,'picker.png'),fullPage:true});
  await page.goto('http://127.0.0.1:5193/.selected-reading-check.html?condition=1');
  await page.getByRole('textbox',{name:'New condition tag'}).fill('LVT-1');
  await page.getByRole('button',{name:'Create',exact:true}).click();
  assert.deepEqual(await page.evaluate(()=>window.condition),{tag:'LVT-1',input:null});
  await page.getByRole('combobox',{name:'Condition type'}).selectOption('generic');
  await page.getByRole('button',{name:'Create',exact:true}).click();
  assert.equal(await page.evaluate(()=>window.condition.input.trade),'electrical');
  assert.deepEqual(errors,[]);
  console.log('PASS: all 51 pages visible, 3 suggested, allowance and cost shown, over-limit disabled, exact selection confirmed; an opened Flooring condition preserves its explicit suite choice on an electrical project.');
} finally {
  await browser?.close(); await server?.close();
  await rm(harness,{force:true}); await rm(entry,{force:true});
}
