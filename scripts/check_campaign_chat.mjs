// Send one actual UI turn against the guarded fictional campaign server.
// No model/HTTP stubs. Provider budget enforcement belongs to the server.
import fs from 'node:fs';import path from 'node:path';import {fileURLToPath} from 'node:url';import {createRequire} from 'node:module';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire(path.join(root,'frontend/package.json'));const {chromium}=require('@playwright/test');
const [configPath,project,sheet,promptPath,label='chat-check',mode]=process.argv.slice(2);
if(!configPath||!project||!sheet||!promptPath||!/^[a-z0-9-]+$/.test(label)||mode&&mode!=='--new-chat')throw Error('Usage: browser.json project sheet prompt.txt label [--new-chat]');
const cfg=JSON.parse(fs.readFileSync(configPath));
const budget=()=>{const row=JSON.parse(fs.readFileSync(cfg.ledger||path.join(path.dirname(configPath),'spend.json')));return {spent_usd:row.spent_usd,calls:row.calls,held_usd:Object.values(row.pending||{}).reduce((sum,hold)=>sum+hold.usd,0)};};
if(!/^http:\/\/(127\.0\.0\.1|localhost):[0-9]+$/.test(cfg.base)||cfg.user!=='Campaign Estimator'||cfg.live!==true)throw Error('Requires guarded live fictional campaign server');
fs.mkdirSync(cfg.output,{recursive:true,mode:0o700});
const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1400,height:1000}});await context.addCookies([{name:'spline_session',value:cfg.cookie,url:cfg.base}]);
const page=await context.newPage();const started=Date.now();
try{
 await page.route('**/*',route=>route.request().url().startsWith(cfg.base)||route.request().url().startsWith('blob:')?route.continue():route.abort());
 await page.goto(cfg.base+'/projects/'+encodeURIComponent(project)+'/canvas?sheet='+encodeURIComponent(sheet),{waitUntil:'domcontentloaded'});
 await page.locator('[data-presence-stage][data-render-status="ready"]').waitFor({state:'attached',timeout:90000});
 await page.waitForFunction(async({url,sheet})=>{
   const response=await fetch(url,{credentials:'same-origin'});if(!response.ok)return false;
   const data=await response.json(),canonical=value=>value.replace(/#1$/,'');
   return (data.sheets||[]).some(row=>canonical(row.sheet_id)===canonical(sheet));
 },{url:cfg.base+'/api/projects/'+encodeURIComponent(project)+'/canvas/annotations',sheet},{timeout:20000,polling:500});
 await page.keyboard.press('Escape');
 const launcher=page.getByRole('button',{name:/^Open Assistant/});if(await launcher.count())await launcher.click();
 if(mode==='--new-chat')await page.getByRole('button',{name:'New chat',exact:true}).click();
 const composer=page.getByRole('textbox',{name:'Message the assistant'});await composer.waitFor();
 await composer.fill(fs.readFileSync(promptPath,'utf8'));
 const before=budget();
 const responsePromise=page.waitForResponse(response=>response.url().endsWith('/api/assistant/stream')&&response.request().method()==='POST',{timeout:30000});
 await page.getByRole('button',{name:'Send',exact:true}).click();
 const response=await responsePromise;
 if(!response.ok())throw Error('Assistant stream HTTP '+response.status());
 await page.getByRole('button',{name:'Stop',exact:true}).waitFor({state:'hidden',timeout:300000});
 await response.finished();const stream=await response.text();
 fs.writeFileSync(path.join(cfg.output,label+'.sse'),stream,{mode:0o600});
 const events=stream.split('\n').filter(line=>line.startsWith('data: ')).map(line=>{try{return JSON.parse(line.slice(6));}catch{return {};}});
 const error=events.find(event=>event.kind==='error');
 if(error)throw Error('Assistant stream error: '+(error.code||'error')+' '+(error.message||''));
 if(!events.some(event=>event.kind==='final'))throw Error('Assistant stream ended without a final event');
 const reopened=page.getByRole('button',{name:/^Open Assistant/});if(await reopened.count())await reopened.click();
 await page.screenshot({path:path.join(cfg.output,label+'-assistant.png'),fullPage:true});
 const panel=page.getByRole('complementary',{name:'Assistant',exact:true});
 const text=await panel.innerText();fs.writeFileSync(path.join(cfg.output,label+'.txt'),text,{mode:0o600});
 await page.getByRole('button',{name:'Collapse the assistant',exact:true}).click();
 const fit=page.getByRole('button',{name:'fit',exact:true});if(await fit.count())await fit.click();
 await page.mouse.move(10,10);
 await page.screenshot({path:path.join(cfg.output,label+'.png'),fullPage:true});
 const after=budget();
 // Other UI turns may run concurrently. The census joins usage by run_id;
 // a global ledger delta is an interval observation, not this turn's cost.
 const result={label,status:response.status(),seconds:(Date.now()-started)/1000,stream_bytes:stream.length,event_kinds:[...new Set(events.map(event=>event.kind).filter(Boolean))],screenshot:label+'.png',budget_before:before,budget_after:after,ledger_interval_usd:after.spent_usd-before.spent_usd};
 fs.writeFileSync(path.join(cfg.output,label+'.json'),JSON.stringify(result,null,2)+'\n');console.log(JSON.stringify(result));
}catch(error){await page.screenshot({path:path.join(cfg.output,label+'-failure.png')});console.log(JSON.stringify({label,error:error.message,seconds:(Date.now()-started)/1000}));process.exitCode=1;}
finally{await browser.close();}
