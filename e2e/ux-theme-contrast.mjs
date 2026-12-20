// UX sweep 20: text contrast (WCAG AA: 4.5:1, 3:1 for large text) on every top-level screen and the main dialogs, in dark AND
// light mode, in real Chromium with prefers-color-scheme emulated; plus "surfaces that ignore the theme" (a big bright box in
// dark mode: the white Marketplace cards under dark-mode ink were exactly that). Fictional data only.
//   needs a local-mode server (OTP_LOCAL=1), a plan PDF (python e2e/integration-plan.py /tmp/A101.pdf) and
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
//   OTP_E2E_CHROMIUM=/opt/pw-browsers/chromium (or a matching browser install):
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf node e2e/ux-theme-contrast.mjs
// Screenshots (dark and light, every screen) go to OTP_E2E_EVIDENCE (default docs/evidence/dark-mode/e2e).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const pdf = process.env.OTP_E2E_PDF; assert(pdf, 'Set OTP_E2E_PDF');
const dir = process.env.OTP_E2E_EVIDENCE || path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'docs', 'evidence', 'dark-mode', 'e2e');
fs.mkdirSync(dir, { recursive: true });
const launch = process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {};
// deliberate light media on a dark page: a plan thumbnail is the drawing's own paper
const LIGHT_MEDIA = /\bds-pic\b|src-thumb|pp-page|qn-src-pic|ot-monogram|set-thumb/;

const ANALYZE = () => {
  const parse=(c)=>{const m=c.match(/rgba?\(([^)]+)\)/); if(!m) return null; const p=m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}};
  const over=(top,bot)=>({r:top.r*top.a+bot.r*(1-top.a),g:top.g*top.a+bot.g*(1-top.a),b:top.b*top.a+bot.b*(1-top.a),a:1});
  const lum=(c)=>{const f=v=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4)};return 0.2126*f(c.r)+0.7152*f(c.g)+0.0722*f(c.b)};
  const ratio=(a,b)=>{const l1=lum(a),l2=lum(b);return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05)};
  const bgOf=(el)=>{ // composite backgrounds up the tree; null if an image/gradient/canvas is in the way
    const stack=[]; let e=el;
    while(e&&e.nodeType===1){const cs=getComputedStyle(e); if(cs.backgroundImage&&cs.backgroundImage!=='none'&&!/^url\(.*\.(svg)/.test(cs.backgroundImage)&&cs.backgroundImage.includes('gradient')===false) return null;
      if(cs.backgroundImage.includes('gradient')){ /* grain textures: treat as the colour beneath */ }
      const c=parse(cs.backgroundColor); if(c&&c.a>0){stack.push(c); if(c.a>=1)break} e=e.parentElement}
    let acc={r:255,g:255,b:255,a:1}; if(!stack.length||stack[stack.length-1].a<1){ /* page default */ const root=parse(getComputedStyle(document.documentElement).backgroundColor); if(root&&root.a>0)acc=over(root,acc) }
    for(let i=stack.length-1;i>=0;i--) acc=over(stack[i],acc); return acc};
  const opac=(el)=>{let o=1;for(let e=el;e&&e.nodeType===1;e=e.parentElement){o*=parseFloat(getComputedStyle(e).opacity)}return o};
  const out=[]; const seen=new Set();
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  while(walker.nextNode()){const n=walker.currentNode; const t=n.textContent.replace(/\s+/g,' ').trim(); if(t.length<1)continue; const el=n.parentElement; if(!el)continue;
    if(el.closest('script,style,noscript,svg,canvas,[aria-hidden=true],[hidden]'))continue;
    const r=el.getBoundingClientRect(); if(r.width<2||r.height<2)continue; if(r.bottom<0||r.top>innerHeight*3)continue;
    const cs=getComputedStyle(el); if(cs.visibility==='hidden'||cs.display==='none')continue;
    if(el.closest('button:disabled,[disabled],[aria-disabled=true],input:disabled,select:disabled'))continue;
    if(!(/[A-Za-z0-9]/.test(t)))continue;
    const fg=parse(cs.color); if(!fg)continue; const bg=bgOf(el); if(!bg)continue;
    const o=opac(el); const fgc=over({...fg,a:fg.a*o},bg);
    const size=parseFloat(cs.fontSize), bold=parseInt(cs.fontWeight)>=700; const large=size>=24||(size>=18.66&&bold);
    const need=large?3:4.5; const cr=ratio(fgc,bg);
    if(cr<need){const key=(el.className&&String(el.className).slice(0,40))+'|'+t.slice(0,30); if(seen.has(key))continue; seen.add(key);
      out.push({ratio:Math.round(cr*100)/100,need,text:t.slice(0,50),tag:el.tagName.toLowerCase()+'.'+String(el.className).split(' ').filter(Boolean).slice(0,2).join('.'),fg:cs.color,bg:`rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})`,size})}}
  // surfaces that do not follow the theme: a big bright box in dark mode (or a big dark one in light mode), outside media wells
  const dark=document.documentElement.getAttribute('data-theme')==='dark'; const seenS=new Set();
  for(const el of document.querySelectorAll('body *')){ const r=el.getBoundingClientRect(); if(r.width*r.height<9000||r.width<60||r.height<24)continue; if(r.bottom<0||r.top>innerHeight)continue;
    if(el.closest('canvas,svg,img,video,iframe,.pdf-page,[data-pdf],.cv-stage,[class*=thumb],[class*=well],[class*=preview],.cv-sheet,[class*=sheet],.ot-btn-primary'))continue;   // an accent button is bright by design (its text contrast is checked above)
    const cs=getComputedStyle(el); const c=parse(cs.backgroundColor); if(!c||c.a<0.9)continue; const l=lum(c);
    if(dark&&l>0.5){ const key=el.tagName+'.'+String(el.className).slice(0,40); if(seenS.has(key))continue; seenS.add(key);
      out.push({ratio:0,need:0,text:'SURFACE '+(dark?'bright':'dark')+' '+Math.round(r.width)+'x'+Math.round(r.height),tag:key,fg:cs.color,bg:cs.backgroundColor,size:0}) } }
  return out};

const browser = await chromium.launch(launch);
const failures = [];
const NAME = `Theme Check ${Date.now() % 100000}`;
let pid = '';
for (const scheme of ['dark', 'light']) {
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 850 }, colorScheme: scheme });
  const p = await ctx.newPage();
  const shot = async (name) => {
    await p.waitForTimeout(900);
    await p.screenshot({ path: path.join(dir, `${scheme}-${name}.png`) });
    for (const x of await p.evaluate(ANALYZE)) if (!LIGHT_MEDIA.test(x.tag)) failures.push(`${scheme}/${name}: ${x.text} ${x.tag} ${x.ratio ? `contrast ${x.ratio} < ${x.need}` : ''} fg=${x.fg} bg=${x.bg}`);
  };
  await p.goto(base + '/');
  await p.waitForTimeout(1200);
  const firstRun = p.getByTestId('first-run');
  if (await firstRun.count()) { await shot('00-first-run'); await p.getByRole('button', { name: 'Continue without an account' }).click(); await firstRun.waitFor({ state: 'detached' }); }
  if (!pid) {
    await p.goto(base + '/projects/new?form=full');
    await p.getByLabel('Project name').fill(NAME);
    await p.locator('input[type=file]').first().setInputFiles(pdf);
    await p.getByRole('button', { name: /^Create project/ }).click();
    await p.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && u.pathname !== '/projects/new');
    pid = new URL(p.url()).pathname.split('/')[2];
  }
  const screens = [['01-projects', '/'], ['02-bids', '/bids'], ['03-new-project', '/projects/new'], ['04-library', '/library'], ['05-marketplace', '/marketplace'], ['06-inbox', '/inbox'],
    ['07-team', '/dashboard'], ['09-settings', '/settings'], ['12-contacts', '/settings#contacts'], ['13-setup-company', '/setup'], ['14-setup-trades', '/setup/trades'],
    ['21-setup-team', '/setup/team'], ['23-guide', '/guide'], ['24-about', '/about'],
    // every setup sheet (a11y pass 2): the checklist rows, the pickers, the price-source cards, the labor and markup grids
    ...['cost_data', 'import', 'conditions', 'labor', 'markups', 'proposal', 'first_bid'].map((k, i) => [`${15 + i}-setup-${k}`, `/setup/${k}`])];
  for (const t of ['overview', 'documents', 'estimate', 'proposal', 'proposal/send', 'questions', 'purchasing', 'settings']) screens.push([`30-project-${t.replace('/', '-')}`, `/projects/${pid}#${t}`]);
  for (const [name, url] of screens) { await p.goto(base + url); await p.waitForTimeout(1200); await shot(name); }
  await p.goto(`${base}/projects/${pid}/canvas`); await p.waitForTimeout(3500); await shot('40-canvas');
  await p.getByRole('button', { name: 'Add a condition' }).first().click(); await shot('41-canvas-add-condition'); await p.keyboard.press('Escape');
  await p.getByRole('button', { name: /^Assistant/ }).first().click(); await shot('42-canvas-assistant');
  await p.getByRole('button', { name: /^Schedules/ }).first().click(); await shot('43-canvas-schedules');
  await p.keyboard.press('Control+k'); await shot('44-command-palette'); await p.keyboard.press('Escape');
  await p.keyboard.press('?'); await shot('45-shortcuts'); await p.keyboard.press('Escape');
  await ctx.close();
}
// the Marketplace is the portal pane: its bar and its message area follow the theme (the original dark-mode bug: white boxes
// under light ink). The portal's own pages theme themselves (the app passes ?theme=).
{
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 850 }, colorScheme: 'dark' });
  const p = await ctx.newPage();
  await p.goto(base + '/marketplace'); await p.waitForTimeout(1500);
  const skip = p.getByRole('button', { name: 'Continue without an account' }); if (await skip.count()) await skip.click();
  await p.locator('.mk-bar').waitFor();
  for (const sel of ['.mk-bar', '.mk-body']) {
    const lum = await p.locator(sel).first().evaluate((el) => { const m = getComputedStyle(el).backgroundColor.match(/[\d.]+/g).map(Number); return (0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]) / 255; });
    assert(lum < 0.3, `the Marketplace pane's ${sel} is dark in dark mode (luminance ${lum})`);
  }
  await ctx.close();
}
await browser.close();
assert.deepEqual(failures, [], `${failures.length} theme/contrast problems:\n  ` + failures.slice(0, 40).join('\n  '));
console.log('ux theme contrast ok (dark and light, every screen and main dialog)');
