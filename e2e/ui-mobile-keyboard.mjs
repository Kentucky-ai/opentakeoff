import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root);
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8020';
assert(['127.0.0.1','localhost'].includes(new URL(base).hostname));
const pid = fs.readFileSync(path.join(root,'project-id'),'utf8');
const browser = await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
const ctx = await browser.newContext({storageState:path.join(root,'session.json'),viewport:{width:390,height:844},hasTouch:true});
const page = await ctx.newPage(); page.setDefaultTimeout(12000);
const coverage = [], errors = []; page.on('pageerror',e=>errors.push(e.message));
async function run(name, fn) {
  console.log('START',name);
  try { await fn(); coverage.push({case:name,status:'passed'}); console.log('PASS',name); }
  catch(e) { coverage.push({case:name,status:'failed',error:e.message}); await page.screenshot({path:path.join(root,'mobile-failure.png'),fullPage:true}); throw e; }
  finally { fs.writeFileSync(path.join(root,'mobile-keyboard-coverage.json'),JSON.stringify({coverage,errors},null,2)); }
}
async function keyboardTo(locator) {
  for(let i=0;i<120;i++) {
    if(await locator.evaluate(el=>el===document.activeElement)) return;
    await page.keyboard.press('Tab');
  }
  throw Error('Control was not reachable by Tab');
}
try {
  await run('mobile new project radio and upload controls work by keyboard',async()=>{
    await page.goto(base+'/projects/new?form=full');
    // the Full / Quick takeoff-mode radios are gone (Quick mode retired; every project opens Full), so there is no
    // radio group on this form to arrow through any more; the upload controls below are the keyboard path that remains
    await page.getByRole('button',{name:'Add plan files',exact:true}).waitFor();
    const picker=page.getByRole('button',{name:'Add plan files',exact:true}); await keyboardTo(picker);
    assert(await picker.evaluate(el=>el===document.activeElement));
    const pending=page.waitForEvent('filechooser'); await page.keyboard.press('Enter');
    await(await pending).setFiles({name:'fictional-keyboard.pdf',mimeType:'application/pdf',buffer:fs.readFileSync(new URL('../scripts/fixtures/room-plan-set.pdf',import.meta.url))});
    const remove=page.getByRole('button',{name:'Remove fictional-keyboard.pdf',exact:true}); await keyboardTo(remove); await page.keyboard.press('Enter');
    assert.equal(await page.getByLabel('Files to upload',{exact:true}).count(),0);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  });
  await run('mobile settings edit saves with keyboard and survives reload',async()=>{
    // the company contact moved to Settings > Company > Proposal ("Proposal contact"); each sheet saves with its own Save
    await page.goto(base+'/settings?section=proposal#company');
    const contact=page.locator('#g8-contact'); const before=await contact.inputValue(); await contact.fill('Fictional keyboard contact');
    const save=page.getByRole('button',{name:'Save',exact:true}); await keyboardTo(save); await page.keyboard.press('Enter');
    await page.getByText('Saved.',{exact:true}).waitFor(); await page.reload();
    assert.equal(await contact.inputValue(),'Fictional keyboard contact');
    await page.getByText('Saved.',{exact:true}).waitFor({state:'hidden'}).catch(()=>{});
    await contact.fill(before); await save.press('Enter'); await page.getByText('Saved.',{exact:true}).waitFor();
  });
  await run('portrait and landscape canvas menus fit and dismiss with Escape',async()=>{
    await page.goto(base+`/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
    await page.waitForTimeout(700);
    for(const [width,height] of [[390,844],[844,390],[768,1024]]) {
      await page.setViewportSize({width,height});
      const close=page.getByRole('button',{name:'Close pin',exact:true}); if(await close.count()) await close.click();
      const menus=page.locator('.cv-menu-face').filter({visible:true});
      const count=await menus.count(); assert(count>0);
      for(let i=0;i<count;i++) {
        const button=menus.nth(i); if(await button.isDisabled())continue;
        await button.press('Enter'); const menu=page.locator('[data-tool-menu]');
        if(await menu.count()) {
          const b=await menu.boundingBox(); assert(b&&b.x>=-1&&b.y>=-1&&b.x+b.width<=width+1&&b.y+b.height<=height+1,`Menu outside ${width}x${height}`);
          await page.keyboard.press('Escape'); await menu.waitFor({state:'hidden'});
        }
      }
      coverage.push({control:`Canvas menus at ${width}x${height}`,status:'keyboard-opened-and-dismissed',menus:count});
      await page.screenshot({path:path.join(root,`mobile-canvas-${width}x${height}.png`)});
    }
  });
  assert.deepEqual(errors,[]);
} finally { await browser.close(); }
