// Bounded Chromium PDF fallback. HTML arrives on stdin; the browser never opens
// a workspace file and every non-data request is refused, including navigation.
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'frontend/package.json'));
const {chromium}=require('playwright-core');
const [executablePath,output]=process.argv.slice(2);
let html='';for await(const chunk of process.stdin)html+=chunk;
let browser;
try{
  browser=await chromium.launch({executablePath,headless:true,timeout:10000,args:['--no-sandbox']});
  const context=await browser.newContext({javaScriptEnabled:false,serviceWorkers:'block'});
  await context.route('**/*',route=>route.request().url().startsWith('data:')?route.continue():route.abort());
  const page=await context.newPage();page.setDefaultTimeout(10000);
  await page.setContent(html,{waitUntil:'load',timeout:10000});
  await page.pdf({path:output,printBackground:true,preferCSSPageSize:true,timeout:10000});
}catch{
  process.stderr.write('Chromium PDF rendering failed.\n');process.exitCode=1;
}finally{
  if(browser)await browser.close();
}
