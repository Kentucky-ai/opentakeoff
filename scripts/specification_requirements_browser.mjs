// Actual review component and browser, using fictional API responses only.
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,writeFile,symlink,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from '../frontend/node_modules/vite/dist/node/index.js';
import react from '../frontend/node_modules/@vitejs/plugin-react/dist/index.js';
import {chromium} from '../frontend/node_modules/playwright/index.mjs';
const repo=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const root=await mkdtemp(join(tmpdir(),'otp-requirements-')),output=process.argv[2]||join(tmpdir(),'otp-requirement-evidence');
await mkdir(output,{recursive:true});await symlink(join(repo,'frontend/node_modules'),join(root,'node_modules'));
await writeFile(join(root,'index.html'),'<html><body><div id="root"></div><script type="module" src="/main.jsx"></script></body></html>');
await writeFile(join(root,'main.jsx'),`
import React from 'react';import {createRoot} from 'react-dom/client';
import Review from ${JSON.stringify(join(repo,'frontend/src/components/SpecificationRequirements.jsx'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/tokens.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/app.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/premiumApp.css'))};
createRoot(document.getElementById('root')).render(<main style={{maxWidth:800,margin:'24px auto',padding:24}}><h1>Specification requirements</h1><p>Fictional review control · Electrical</p><Review projectId="fictional" canEdit={!new URLSearchParams(location.search).has('readonly')}/></main>);`);
let server,browser;
try {
  server=await createServer({configFile:false,root,plugins:[react()],server:{host:'127.0.0.1',port:0,fs:{allow:[repo,root]}}});await server.listen();
  browser=await chromium.launch({headless:true,args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:1000,height:1000}}),errors=[],posted=[];
  page.on('pageerror',e=>errors.push(e.message));
  const id='spec-requirement-'+'a'.repeat(64),url=`http://127.0.0.1:${server.httpServer.address().port}`;
  let row={id,interpretation:'Provide copper conductors except where aluminum is scheduled.',category:'material',state:'proposed',recorded_state:'proposed',revision:1,can_use:false,source_context_complete:true,
    warnings:[],review:null,spans:[{quote:'A. Provide copper conductors.\n1. Except where aluminum is scheduled.\nLiteral <b>source</b>.',source_name:'manual.pdf',page_ordinals:[7],source_url:'/api/projects/fictional/specifications/source?source_sha256='+'b'.repeat(64)+'#page=7'}]};
  let loseResponse=true,stale=false;
  await page.route('**/api/**',async route=>{
    const request=route.request(),path=new URL(request.url()).pathname;let result;
    if(path.endsWith('/review')){
      const body=request.postDataJSON();posted.push(body);
      if(loseResponse){loseResponse=false;await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Temporary response failure'})});return;}
      row={...row,state:body.decision,recorded_state:body.decision,revision:2,can_use:body.decision==='accepted',review:{...body,actor:{by:'Fictional reviewer'}}};result=row;
    }else if(path.endsWith('/requirements'))result={requirements:[row],total:1,next_offset:null};
    else result=stale?{...row,state:'needs_review',can_use:false,spans:[],reason:'Source evidence or work-package scope changed'}:row;
    await route.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto(url);await page.getByRole('button',{name:/material · proposed/}).click();
  const accept=page.getByRole('button',{name:'Accept interpretation'});await accept.waitFor();assert(await accept.isDisabled());
  await page.getByRole('textbox',{name:'Review reason'}).fill('Checked the source and retained its scheduled exception.');
  assert(await accept.isDisabled());await page.getByRole('checkbox').check();
  await page.screenshot({path:join(output,'requirement-review.png'),fullPage:true});
  assert.equal(await page.locator('blockquote b').count(),0);
  await accept.click();await page.getByText('Temporary response failure',{exact:true}).waitFor();
  await accept.click();await page.getByText('Review state: accepted. This interpretation is not automatically verified.').waitFor();
  assert.deepEqual(posted[0],posted[1]);assert.equal(posted[0].base_revision,1);assert(posted[0].checked_original);
  await page.screenshot({path:join(output,'requirement-accepted.png'),fullPage:true});
  stale=true;await page.getByRole('button',{name:'Reload requirement'}).click();
  await page.getByText('Source evidence or work-package scope changed').waitFor();assert(await accept.isDisabled());
  assert.equal(await page.locator('blockquote').count(),0);
  await page.goto(url+'/?readonly');await page.getByRole('button',{name:/material · accepted/}).click();
  await page.getByText('Source evidence or work-package scope changed').waitFor();
  assert.equal(await page.getByRole('button',{name:'Accept interpretation'}).count(),0);assert.deepEqual(errors,[]);
  const receipt={browser:'chromium',mode:'fictional_component_control',human_review:true,source_check_required:true,exact_retry:true,inert_quotes:true,stale_source_withheld:true,read_only:true,script_errors:0};
  await writeFile(join(output,'requirement-ui-receipt.json'),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt));
}finally{await browser?.close();await server?.close();await rm(root,{recursive:true,force:true});}
