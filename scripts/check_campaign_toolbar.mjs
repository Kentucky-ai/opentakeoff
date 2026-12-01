// Real signed-in canvas acceptance against the isolated campaign server. No response mocks.
import fs from 'node:fs';import path from 'node:path';import {fileURLToPath} from 'node:url';import {createRequire} from 'node:module';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const require=createRequire(path.join(root,'frontend/package.json'));const {chromium}=require('@playwright/test');
const [configPath,project,sheet]=process.argv.slice(2);
if(!configPath||!project||!sheet)throw Error('Usage: node scripts/check_campaign_toolbar.mjs browser.json project sheet');
const cfg=JSON.parse(fs.readFileSync(configPath));
if(!/^http:\/\/(127\.0\.0\.1|localhost):[0-9]+$/.test(cfg.base)||cfg.user!=='Campaign Estimator')throw Error('Use the isolated local fictional campaign server');
fs.mkdirSync(cfg.output,{recursive:true,mode:0o700});const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
const context=await browser.newContext();await context.addCookies([{name:'spline_session',value:cfg.cookie,url:cfg.base}]);
const page=await context.newPage();const results=[];
try{
await page.route('**/*',route=>route.request().url().startsWith(cfg.base)||route.request().url().startsWith('blob:')?route.continue():route.abort());
for(const width of [1400,600]){
await page.setViewportSize({width,height:900});await page.goto(cfg.base+'/projects/'+encodeURIComponent(project)+'/canvas?sheet='+encodeURIComponent(sheet),{waitUntil:'domcontentloaded'});
await page.locator('select[data-tour="canvas-scale"]').waitFor({timeout:45000});await page.keyboard.press('Escape');
await page.locator('[data-presence-stage][data-render-status="ready"]').waitFor({state:'attached',timeout:90000});
const scale=page.locator('select[data-tour="canvas-scale"]');
await scale.selectOption({label:'3/32" = 1\'-0"'});
if(!(await scale.inputValue()).includes('3/32'))throw Error('Sheet scale did not persist');
for(const label of ['Draft','Regions','Axes']){
const trigger=page.locator('summary').filter({hasText:new RegExp('^'+label+'$')});await trigger.scrollIntoViewIfNeeded();await trigger.click();const menu=page.getByRole('region',{name:label+' menu',exact:true});await menu.waitFor();const box=await menu.boundingBox();if(!box||box.x<0||box.x+box.width>width+1||box.y<0||box.y+box.height>901)throw Error(label+' clipped '+JSON.stringify(box));
if(label==='Regions'){
await menu.getByRole('button',{name:'Add region',exact:true}).click();
await menu.getByLabel('Region 1 name',{exact:true}).fill('browser-check');
if(await menu.getByLabel('Region 1 name',{exact:true}).inputValue()!=='browser-check')throw Error('Region input did not update');
await menu.getByRole('button',{name:'Remove region',exact:true}).click();
}else if(label==='Axes'){
const field=menu.getByLabel('Axis Known horizontal length (ft)',{exact:true});await field.fill('123');if(await field.inputValue()!=='123')throw Error('Axis input did not update');await field.fill('');
}else{
const button=menu.getByRole('button').first();if(await button.isDisabled())throw Error('Draft control disabled');await button.click();
}
await page.screenshot({path:path.join(cfg.output,'toolbar-'+width+'-'+label+'.png')});results.push({width,label,visible:true,bounds:box});await page.keyboard.press('Escape');}
}
console.log(JSON.stringify({passed:results}));
}catch(e){await page.screenshot({path:path.join(cfg.output,'toolbar-failure.png')});console.log(JSON.stringify({error:e.message,body:(await page.locator('body').innerText()).slice(0,1500)}));process.exitCode=1;}finally{await browser.close();}
