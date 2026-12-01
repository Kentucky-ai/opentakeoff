// Project-page parity: walk every Project tab as the admin, estimator and owner seat with the Flooring suite on and
// off, and write a fingerprint (every visible control with its disabled state and value, the visible text, the API
// calls, console errors) plus a screenshot per tab. Run it against two builds (e.g. main and a refactor branch) on
// the same synthetic workspace and compare with project-parity-diff.mjs.
//   node e2e/project-parity.mjs <base-url> <label> <out-dir> [project-id]
// Needs OTP_E2E_SEATS_FILE (seats.json from bootstrap.py: first seat an admin, an estimator, an owner seat named
// olive); the project defaults to the built-in demo project (POST /api/demo/reset first). Local URLs only.
import fs from 'node:fs';
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const [base,label,out,pid='demo-tour']=process.argv.slice(2);
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this against a local test tenant.');
fs.mkdirSync(out,{recursive:true});
const seats=JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,'utf8'));
const by=(n)=>seats.find(s=>s.email.startsWith(n+'@'));
const b=await chromium.launch({headless:true,...(process.env.OTP_CHROMIUM_PATH?{executablePath:process.env.OTP_CHROMIUM_PATH}:{})});
const TABS=['scope','estimate','bid','decisions','rfis','rfq','materials','docs','audit','activity'];
const FP=()=>{
  const vis=(e)=>{const r=e.getBoundingClientRect();const cs=getComputedStyle(e);return cs.visibility!=='hidden'&&cs.display!=='none';};
  const items=[...document.querySelectorAll('button, a[href], input, select, textarea, summary, [role=button], [role=tab], [role=switch]')].filter(vis).map(e=>{
    const t=(e.innerText||'').replace(/\s+/g,' ').trim().slice(0,80);
    return [e.tagName.toLowerCase(), e.type||'', e.getAttribute('role')||'', t, e.getAttribute('aria-label')||'', e.getAttribute('placeholder')||'', (e.getAttribute('title')||'').slice(0,80), e.disabled?'DISABLED':'', e.tagName==='A'?e.getAttribute('href'):'', (e.tagName==='INPUT'&&e.type==='checkbox')?String(e.checked):(e.tagName==='INPUT'||e.tagName==='SELECT'||e.tagName==='TEXTAREA')?String(e.value).slice(0,40):''].join('|');
  });
  const text=document.body.innerText.replace(/[ \t]+/g,' ').replace(/\n+/g,'\n');
  return {controls:items, text};
};
const scrub=(s)=>s.replace(/\d{4}-\d\d-\d\dT[\d:.+Z-]+/g,'<ts>').replace(/\b\d+ (seconds?|minutes?|hours?|days?) ago\b/g,'<ago>').replace(/\b(just now|a moment ago)\b/g,'<ago>');
async function login(ctx,name){const r=await ctx.request.post(base+'/api/login',{data:{name:by(name).email,password:by(name).password,accept_terms:true}}); if(r.status()!==200) throw new Error('login '+name+r.status());}
const admin=await b.newContext(); await login(admin,'dana');
const result={};
for (const suite of ['on','off']) {
  const r=await admin.request.put(base+'/api/company/suites',{data:{on:suite==='on'?['flooring']:[]}}); if(r.status()!==200) throw new Error('suites '+r.status());
  for (const seat of (process.env.SEATS||'dana,robin,olive').split(',')) {   // admin, estimator (the project's owner), read-only owner seat
    const ctx=await b.newContext({viewport:{width:1440,height:1100}}); await login(ctx,seat);
    const page=await ctx.newPage(); const errs=[],net=new Set();
    page.on('pageerror',e=>errs.push('pageerror '+e.message.slice(0,200)));
    page.on('console',m=>{if(m.type()==='error'||m.type()==='warning')errs.push(m.type()+' '+scrub(m.text()).slice(0,200));});
    page.on('response',r=>{const u=new URL(r.url()); if(u.pathname.startsWith('/api/')) net.add(r.request().method()+' '+u.pathname.replace(pid,'PID')+' '+r.status());});
    for (const tab of TABS) {
      const key=`${suite}/${seat}/${tab}`;
      await page.goto(`${base}/projects/${pid}#${tab}`); await page.reload(); 
      await page.waitForLoadState('networkidle').catch(()=>{}); await page.waitForTimeout(1500);
      await page.evaluate(()=>document.querySelectorAll('details').forEach(d=>d.open=true)); await page.waitForTimeout(400);
      const fp=await page.evaluate(FP);
      fp.text=scrub(fp.text); fp.controls=fp.controls.map(scrub);
      result[key]=fp;
      await page.screenshot({path:`${out}/${suite}-${seat}-${tab}.png`,fullPage:true}).catch(()=>{});
      if (tab==='estimate') {
        const pb=page.getByRole('button',{name:/^(Price it|Refresh pricing)$/});
        if (await pb.count()) {
          const wasDisabled=await pb.first().isDisabled(); result[key+'+pricebtn']=wasDisabled?'disabled':'enabled';
          if (!wasDisabled) { await pb.first().click(); await page.waitForTimeout(2500); await page.evaluate(()=>document.querySelectorAll('details').forEach(d=>d.open=true)); await page.waitForTimeout(300);
            const f2=await page.evaluate(FP); f2.text=scrub(f2.text); f2.controls=f2.controls.map(scrub); result[key+'+priced']=f2;
            await page.screenshot({path:`${out}/${suite}-${seat}-${tab}-priced.png`,fullPage:true}).catch(()=>{}); }
        } else result[key+'+pricebtn']='absent';
      }
    }
    result[`${suite}/${seat}/_net`]=[...net].sort(); result[`${suite}/${seat}/_errors`]=[...new Set(errs)].sort();
    await ctx.close();
  }
}
fs.writeFileSync(`${out}/fp.json`,JSON.stringify(result,null,1));
console.log(label,'done',Object.keys(result).length);
await b.close();
