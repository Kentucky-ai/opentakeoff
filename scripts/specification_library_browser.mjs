// Real Chromium component control; API data is fictional and no provider is called.
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, symlink, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer } from '../frontend/node_modules/vite/dist/node/index.js';
import react from '../frontend/node_modules/@vitejs/plugin-react/dist/index.js';
import { chromium } from '../frontend/node_modules/playwright/index.mjs';

const repo=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const root=await mkdtemp(join(tmpdir(),'otp-spec-library-'));
const output=process.argv[2]||join(tmpdir(),'otp-spec-library-evidence');
await mkdir(output,{recursive:true});
await symlink(join(repo,'frontend/node_modules'),join(root,'node_modules'));
await writeFile(join(root,'index.html'),'<html><body><div id="root"></div><script type="module" src="/main.jsx"></script></body></html>');
await writeFile(join(root,'main.jsx'),`
import React from 'react'; import {createRoot} from 'react-dom/client';
import Library from ${JSON.stringify(join(repo,'frontend/src/components/SpecificationLibrary.jsx'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/tokens.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/app.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/premiumApp.css'))};
import ${JSON.stringify(join(repo,'frontend/src/styles/project.css'))};

// A real one-page PDF: an upload the app cannot open is refused, so stand-in bytes no longer pass.
function minimalPdf(label) {
  const text = 'BT /F1 12 Tf 36 36 Td (' + label + ') Tj ET';
  const objs = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    '<< /Length ' + text.length + ' >>\nstream\n' + text + '\nendstream', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let pdf = '%PDF-1.4\n';
  const offsets = objs.map((o, i) => { const at = pdf.length; pdf += (i + 1) + ' 0 obj\n' + o + '\nendobj\n'; return at; });
  const xref = pdf.length;
  pdf += 'xref\n0 ' + (objs.length + 1) + '\n0000000000 65535 f \n' + offsets.map((o) => String(o).padStart(10, '0') + ' 00000 n \n').join('');
  pdf += 'trailer\n<< /Size ' + (objs.length + 1) + ' /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n';
  return Buffer.from(pdf, 'latin1');
}

const readonly=new URLSearchParams(location.search).has('readonly');
createRoot(document.getElementById('root')).render(<main style={{maxWidth:1000,margin:'0 auto'}}><h1>Project specifications</h1><p>Fictional browser control · all trades</p><Library projectId="fictional" canEdit={!readonly}/></main>);`);
let server,browser;
try {
  server=await createServer({configFile:false,root,plugins:[react()],server:{host:'127.0.0.1',port:0,fs:{allow:[repo,root]}}});
  await server.listen();
  const base=`http://127.0.0.1:${server.httpServer.address().port}`;
  browser=await chromium.launch({headless:true,args:['--no-sandbox'],timeout:15000});
  const page=await browser.newPage({viewport:{width:1100,height:1000}}),errors=[],requests=[];
  page.on('pageerror',error=>errors.push(error.message));
  const sha='a'.repeat(64),generation_id='generation-'+'b'.repeat(64),clause_id='clause-'+'c'.repeat(64);
  let source={name:'manual.pdf',source_sha256:sha,role:'unknown',role_origin:'filename_hint',role_version:0,indexed:true,generation_id,
    coverage:{source_read_complete:false,unread_or_partial_pages_total:1,quality_review_required_pages_total:2}};
  let stale=false,posted,indexed,uploaded=false;
  const clause={clause_id,text:'A. Provide copper conductors.\n1. Except where aluminum is scheduled.\nLiteral <script>window.injected=true</script>.',citations:[{page_ordinal:7}],quality_flags:['ocr_text_unverified']};
  await page.route('**/api/**',async route=>{
    const request=route.request(),url=new URL(request.url());requests.push({path:url.pathname,method:request.method()});let result;
    if(url.pathname.endsWith('/upload-chunk')){
      assert.match(request.postData(),/name="document_type"\r\n\r\nspecification/);
      uploaded=true;source={...source,role:'specification',role_origin:'upload',intake:{state:'queued',message:'Local indexing queued'}};
      result={done:true,added:1,source_files:[]};
    }
    else if(url.pathname.endsWith('/coverage'))result={generation_id,summary:source.coverage,pages:[{page_ordinal:7,status:'partial',route:'both',quality_flags:['ocr_text_unverified'],errors:['docling:timeout']}],next_offset:null};
    else if(url.pathname.endsWith('/requirements'))result={requirements:[],total:0,next_offset:null};
    else if(url.pathname.endsWith('/source-role')){
      posted=request.postDataJSON();source={...source,role:posted.role,role_origin:'human',role_version:1};result=source;
    } else if(url.pathname.endsWith('/index')){indexed=request.postDataJSON();result={state:'queued',paid_model_work:false};}
    else if(url.pathname.endsWith('/status'))result={state:'idle'};
    else if(url.pathname.endsWith('/sections'))result={generation_id:stale?'generation-'+'f'.repeat(64):generation_id,sections:[{section_id:'section-'+'d'.repeat(64),number:'26 05 19',title:'CONDUCTORS',clause_count:3}],unclassified_clause_count:1,next_offset:url.searchParams.get('offset')==='0'?40:null};
    else if(url.pathname.endsWith('/section')){
      const offset=Number(url.searchParams.get('offset'));
      result={generation_id,clauses:offset===0?[clause]:offset===1?[]:[{...clause,text:'Final source passage.'}],next_offset:offset===0?1:offset===1?1:null,blocked_clause_id:offset===1?clause_id:null,omitted_due_to_budget:offset===1,external_context_omitted:true};
    } else if(url.pathname.endsWith('/clause')){
      const offset=Number(url.searchParams.get('offset'));
      result={generation_id,clause:{...clause,text:offset===0?'First portion.':'Final portion.'},offset,end_offset:offset===0?14:28,text_length:28,next_offset:offset===0?14:null};
    } else result={sources:Number(url.searchParams.get('offset'))===20?[{...source,name:'another.pdf'}]:[source],total:21,next_offset:Number(url.searchParams.get('offset'))===20?null:20};
    await route.fulfill({contentType:'application/json',body:JSON.stringify(result)});
  });
  await page.goto(base);await page.getByText('Specification library · document types and indexed text',{exact:true}).click();
  await page.getByLabel('Document type for manual.pdf').selectOption('specification');
  await page.getByRole('button',{name:'Save type',exact:true}).click();
  await page.getByText('Confirmed by a project editor').waitFor();
  assert.equal(posted.role,'specification');assert.equal(posted.source_sha256,sha);assert.equal(posted.base_version,0);assert(posted.operation_id);
  await page.getByRole('button',{name:'Browse indexed text'}).click();
  await page.getByRole('button',{name:/26 05 19 CONDUCTORS/}).click();
  await page.getByText('Literal <script>window.injected=true</script>.',{exact:false}).waitFor();
  assert.equal(await page.evaluate(()=>window.injected),undefined);
  assert.equal(await page.getByRole('link',{name:'PDF page 7'}).getAttribute('href'),`/api/projects/fictional/specifications/source?source_sha256=${sha}#page=7`);
  await page.screenshot({path:join(output,'library-source.png'),fullPage:true});
  await page.getByRole('button',{name:'Next text',exact:true}).click();
  await page.getByRole('button',{name:'Read long passage'}).click();
  await page.getByText('First portion.',{exact:true}).waitFor();
  assert(await page.getByRole('button',{name:'Next text',exact:true}).isDisabled());
  await page.getByRole('button',{name:'Next passage part'}).click();
  await page.getByText('Final portion.',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Move past this passage'}).click();
  await page.getByText('Final source passage.',{exact:true}).waitFor();
  await page.getByRole('button',{name:/Unclassified text/}).click();
  await page.getByRole('heading',{name:'Unclassified text'}).waitFor();
  await page.getByRole('button',{name:'Next sections'}).click();
  await page.waitForFunction(() => [...document.querySelectorAll('button')].some(b => b.textContent === 'Next sections' && b.disabled));
  assert(await page.getByRole('button',{name:'Next sections'}).isDisabled());
  await page.getByRole('button',{name:'Previous sections'}).click();
  await page.getByRole('button',{name:'Next documents'}).click();
  await page.getByLabel('Document type for another.pdf').waitFor();
  await page.getByRole('button',{name:'Previous documents'}).click();
  await page.getByLabel('Document type for manual.pdf').waitFor();
  await page.getByRole('button',{name:'Recheck index'}).click();
  await page.getByText('Specification indexing queued',{exact:true}).waitFor();assert.equal(indexed.source_sha256,sha);
  stale=true;
  await page.getByRole('button',{name:'Browse indexed text'}).click();
  await page.getByText('The source index changed. Refresh documents before continuing.').waitFor();
  await page.locator('input[type=file]').setInputFiles({name:'manual.pdf',mimeType:'application/pdf',buffer:minimalPdf('fictional browser upload')});
  await page.getByText('Saved. Local indexing is queued; watch each source below.').waitFor();
  await page.getByText('Selected at upload').waitFor();assert(uploaded);
  source={...source,intake:{state:'error',message:'Fixture worker interrupted'}};
  await page.getByRole('button',{name:'Refresh documents'}).click();
  await page.getByText('Indexing stopped',{exact:false}).waitFor();
  await page.getByRole('button',{name:'Retry indexing'}).click();assert.equal(indexed.source_sha256,sha);
  await page.getByRole('button',{name:'Review page coverage'}).click();
  await page.getByText('docling:timeout',{exact:false}).waitFor();
  await page.screenshot({path:join(output,'library-upload-retry.png'),fullPage:true});
  source={...source,intake:undefined};
  await page.goto(base+'/?readonly');await page.getByText('Specification library · document types and indexed text',{exact:true}).click();
  assert(await page.getByLabel('Document type for manual.pdf').isDisabled());
  assert.equal(await page.getByRole('button',{name:'Save type',exact:true}).count(),0);
  assert.equal(await page.getByRole('button',{name:'Recheck index',exact:true}).count(),0);
  await page.setViewportSize({width:390,height:844});await page.goto(base);
  await page.getByText('Specification library · document types and indexed text',{exact:true}).click();
  await page.getByRole('button',{name:'Upload specifications',exact:true}).waitFor();
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:join(output,'library-upload-mobile.png'),fullPage:true});
  assert.deepEqual(errors,[]);
  assert(requests.every(row=>row.path.startsWith('/api/projects/fictional/specifications') || row.path==='/api/projects/fictional/upload-chunk'));
  const receipt={browser:'chromium',mode:'fictional_component_control',classification:true,explicit_spec_upload:true,source_status:true,failed_page_visibility:true,retry_index:true,exact_source_link:true,inert_text:true,unclassified_text:true,document_pagination:true,section_pagination:true,long_passage_continuation:true,index_request:true,stale_generation_refused:true,read_only:true,script_errors:0};
  await writeFile(join(output,'library-ui-receipt.json'),JSON.stringify(receipt,null,2)+'\n');
  console.log(JSON.stringify(receipt));
} finally {await browser?.close();await server?.close();await rm(root,{recursive:true,force:true});}
