// Local-only seed for the UI audit. First run e2e/bootstrap.py and start the
// backend against that disposable workspace. Never use a customer tenant.
import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {chromium} from 'playwright';
const root=process.env.OTP_UI_ROOT;assert(root,'Set OTP_UI_ROOT to the bootstrap directory');const base=process.env.OTP_E2E_URL||'http://127.0.0.1:8003';assert(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const seat=JSON.parse(fs.readFileSync(path.join(root,'seats.json')))[0];
const browser=await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
try{
 const context=await browser.newContext();const page=await context.newPage();await page.goto(base);await page.getByLabel('Work email').fill(seat.email);await page.getByLabel('Password',{exact:true}).fill(seat.password);const terms=page.getByRole('checkbox');if(await terms.count())await terms.check();await page.getByRole('button',{name:'Sign in',exact:true}).click();await page.getByRole('link',{name:'Projects',exact:true}).first().waitFor();await context.storageState({path:path.join(root,'session.json')});fs.chmodSync(path.join(root,'session.json'),0o600);
 const response=await context.request.post(base+'/api/projects',{data:{name:'Fictional UI coverage project'}});assert(response.ok(),await response.text());const pid=(await response.json()).id;fs.writeFileSync(path.join(root,'project-id'),pid);
 const uploaded=await context.request.post(base+`/api/projects/${pid}/upload`,{multipart:{files:{name:'room-plan-set.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf',import.meta.url))}}});assert(uploaded.ok(),await uploaded.text());
 const condition={id:'ui-floor',finish_tag:'CPT-1',flooring_type:'carpet_tile',color:'#558866',fill:'#558866',hatch:'solid',multiplier:1,buildup:[{key:'ui-material',item:'Fictional material',role:'finish',unit:'sf',basis:'area_sf',unit_cost:2,waste_pct:0.1},{key:'ui-labor',item:'Fictional labor',role:'labor',unit:'sf',basis:'area_sf',unit_cost:1.5}]};
 const seeded=await context.request.put(base+`/api/projects/${pid}/canvas/annotations`,{data:{base_rev:0,units:'imperial',conditions:[condition],shapes:[],markups:[],sheets:[{sheet_id:'room-plan-set.pdf',units_per_px:1/18}],sheet_tabs:['room-plan-set.pdf']}});assert(seeded.ok(),await seeded.text());
 fs.writeFileSync(path.join(root,'logo.png'),Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aNioAAAAASUVORK5CYII=','base64'));
 console.log('Prepared fictional PDF project and private browser session in',root);
}finally{await browser.close()}
