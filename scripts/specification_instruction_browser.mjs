// Real component/browser control with fictional API responses; no model/provider.
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, symlink, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from '../frontend/node_modules/vite/dist/node/index.js';
import react from '../frontend/node_modules/@vitejs/plugin-react/dist/index.js';
import { chromium } from '../frontend/node_modules/playwright/index.mjs';

const repo=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const root=await mkdtemp(join(tmpdir(),'otp-spec-instruction-'));
const output=process.argv[2]||join(tmpdir(),'otp-spec-instruction-evidence');
await mkdir(output,{recursive:true});
await symlink(join(repo,'frontend/node_modules'),join(root,'node_modules'));
await writeFile(join(root,'index.html'),'<html><body><div id="root"></div><script type="module" src="/main.jsx"></script></body></html>');
await writeFile(join(root,'main.jsx'),`
import React from 'react'; import {createRoot} from 'react-dom/client';
import Card from ${JSON.stringify(join(repo,'frontend/src/components/assistant/SpecInstructionCard.jsx'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/tokens.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/app.css'))};
import ${JSON.stringify(join(repo,'frontend/src/components/assistant/assistant.css'))};
const stale=new URLSearchParams(location.search).has('stale');
const turn={id:'t_test',specificationEvidence:{id:'spec-evidence-'+ 'd'.repeat(64),project_id:'fictional'},...(stale?{confirmedSpecInstructionId:'spec-instruction-'+ 'a'.repeat(64)}:{})};
createRoot(document.getElementById('root')).render(<main style={{maxWidth:720,padding:24,margin:'0 auto'}}><h1>Specification instruction review</h1><p>Fictional UI control · Electrical work package</p><Card projectId="fictional" conversationId={'c_'+'a'.repeat(16)} turn={turn} busy={false} onContinue={value=>window.lastContinue=value}/></main>);`);
let server,browser;
try {
  server=await createServer({configFile:false,root,plugins:[react()],server:{host:'127.0.0.1',port:0,fs:{allow:[repo,root]}}});
  await server.listen();
  const base=`http://127.0.0.1:${server.httpServer.address().port}`;
  browser=await chromium.launch({headless:true,args:['--no-sandbox'],timeout:15000});
  const page=await browser.newPage({viewport:{width:1000,height:1000}});const errors=[];let posted,revoke;
  page.on('pageerror',e=>errors.push(e.message));
  const spans=[{quote:'A. Provide copper conductors.\n1. Except where aluminum is explicitly scheduled.\nLiteral <b>field</b>.',
    source_name:'fictional-manual.pdf',page_ordinals:[7],source_url:'/api/projects/fictional/specifications/source?source_sha256='+ 'b'.repeat(64)+'#page=7'}];
  const preview={evidence_id:'spec-evidence-'+'d'.repeat(64),work_package_label:'Electrical',spans,warnings:['Governing clauses may require additional review.']};
  let record={id:'spec-instruction-'+'a'.repeat(64),state:'confirmed',can_use:true,revision:1,instruction:'',spans,warnings:preview.warnings};
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url());let result;
    if(url.pathname.endsWith('/preview'))result=preview;
    else if(request.method()==='POST'&&url.pathname.endsWith('/revoke')){revoke=request.postDataJSON();record={...record,state:'revoked',revision:2,can_use:false};result=record;}
    else if(request.method()==='POST'){posted=request.postDataJSON();record={...record,instruction:posted.instruction};result=record;}
    else result={...record,state:'needs_review',can_use:false,spans:[]};
    await route.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto(base);
  await page.getByRole('button',{name:'Review and give an instruction'}).click();
  const submit=page.getByRole('button',{name:'Confirm project instruction'});await submit.waitFor();assert(await submit.isDisabled());
  assert.equal(await page.locator('b').count(),0);
  const instruction='Use the cited copper conductor requirement and retain its scheduled exception.';
  await page.getByRole('textbox',{name:'Your instruction'}).fill(instruction);
  await page.screenshot({path:join(output,'instruction-review.png'),fullPage:true});
  await submit.click();await page.getByRole('button',{name:'Continue with this instruction'}).waitFor();
  assert.equal(posted.evidence_id,preview.evidence_id);assert.equal(posted.instruction,instruction);assert(posted.operation_id);
  await page.getByRole('button',{name:'Continue with this instruction'}).click();
  assert.equal((await page.evaluate(()=>window.lastContinue)).confirmedSpecInstructionId,record.id);
  await page.screenshot({path:join(output,'instruction-confirmed.png'),fullPage:true});
  await page.getByRole('button',{name:'Revoke instruction'}).click();await page.getByText('Revoked. The agent cannot use this instruction.').waitFor();
  assert.equal(revoke.base_revision,1);assert.equal(await page.getByRole('button',{name:'Continue with this instruction'}).count(),0);
  await page.goto(base+'/?stale');await page.getByRole('button',{name:'View saved instruction'}).click();
  await page.getByText('Source or scope changed. Review the current evidence and save a new instruction.').waitFor();
  assert.equal(await page.getByRole('button',{name:'Continue with this instruction'}).count(),0);
  await page.screenshot({path:join(output,'instruction-stale.png'),fullPage:true});
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({browser:'chromium',mode:'fictional_component_control',review:true,exact_instruction:true,continue_reference:true,revoked:true,stale:true,script_errors:errors.length}));
} finally {await browser?.close();await server?.close();await rm(root,{recursive:true,force:true});}
