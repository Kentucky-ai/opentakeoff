// Real menu and calibration components in a horizontally clipped toolbar.
import assert from 'node:assert/strict';
import {writeFile,rm} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=fileURLToPath(new URL('../',import.meta.url));
const require=createRequire(path.join(root,'frontend/package.json'));
const {createServer}=await import(require.resolve('vite'));
const {chromium}=require('@playwright/test');
const html=path.join(root,'frontend/.toolbar-check.html'),entry=path.join(root,'frontend/.toolbar-check.jsx');
await writeFile(html,'<div id="root"></div><script type="module" src="/.toolbar-check.jsx"></script>');
await writeFile(entry,`import React from 'react';import{createRoot}from'react-dom/client';
import ToolbarMenu from './src/components/ToolbarMenu.jsx';
import Axes from './src/components/AxisCalibration.jsx';import Regions from './src/components/RegionalCalibration.jsx';
import './src/styles/tokens.css';import './src/styles/app.css';import './src/styles/ui.css';
createRoot(document.getElementById('root')).render(<div data-topbar style={{display:'flex',gap:10,overflowX:'auto',overflowY:'hidden',height:48}}>
<ToolbarMenu label="Draft" width={280}><div style={{height:108}}>Draft controls</div></ToolbarMenu>
<Regions regions={[]} dims={{w:1000,h:800}} onSave={()=>{}}/><Axes dims={{w:1000,h:800}} onSave={()=>{}}/>
<button>View</button><div style={{minWidth:1600}}>Other toolbar controls</div></div>);`);
let server,browser;
try {
 server=await createServer({root:path.join(root,'frontend'),server:{host:'127.0.0.1',port:5195,strictPort:true}});await server.listen();
 browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 for(const width of [1400,600]) {
  await page.setViewportSize({width,height:900});await page.goto('http://127.0.0.1:5195/.toolbar-check.html');
  for(const label of ['Draft','Regions','Axes']) {
   await page.locator('summary').filter({hasText:new RegExp('^'+label+'$')}).click();
   const panel=page.getByRole('region',{name:label+' menu'});await panel.waitFor();
   const visible=await panel.evaluate(el=>{
    const r=el.getBoundingClientRect(),hit=document.elementFromPoint(r.right-2,r.bottom-2);
    return r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth&&(hit===el||el.contains(hit));
   });assert.equal(visible,true,`${label} clipped at width ${width}`);
   await page.keyboard.press('Escape');await panel.waitFor({state:'hidden'});
  }
  const view=await page.getByRole('button',{name:'View',exact:true}).boundingBox();
  assert.ok(view.x>=0&&view.x+view.width<=width,'View is off screen');
 }
 assert.deepEqual(errors,[]);console.log('PASS: Draft, Regions and Axes fully visible at 1400×900 and 600×900; View on screen; Escape closes menus.');
} finally {await browser?.close();await server?.close();await rm(html,{force:true});await rm(entry,{force:true});}
