// Keyboard-only estimate (a11y pass 2): a new company from the first-run welcome to the proposal preview, with no mouse. Every
// step is Tab / Shift+Tab / arrows / Space / Enter / Esc / typing, so each assertion is a thing a keyboard or screen-reader
// person hits. Regression checks for what the pass fixed:
//   a skip link is the first Tab stop · the welcome dialog takes focus, keeps Tab inside it and Esc closes it · a new page puts
//   focus on its heading · every page has one h1 · the project stage tabs are one Tab stop with arrow keys · the first
//   estimate line leaves focus in the next Add line row (it used to drop to <body>) · Esc from that row returns to Add line ·
//   the proposal preview dialog traps Tab and returns focus · single-key canvas shortcuts can be switched off (WCAG 2.1.4)
//   · every focus ring is at least 3:1 against its surface (WCAG 1.4.11), light and dark.
// Needs a FRESH local-mode workspace (the welcome dialog is shown once) and a plan PDF (python e2e/integration-plan.py /tmp/A101.pdf):
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf OTP_E2E_CHROMIUM=/opt/pw-browsers/chromium node e2e/a11y-keyboard.mjs
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const pdf = process.env.OTP_E2E_PDF; assert(pdf, 'Set OTP_E2E_PDF');
const launch = process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {};

const active = (p) => p.evaluate(() => {
  const e = document.activeElement; if (!e || e === document.body) return null;
  return { tag: e.tagName.toLowerCase(), role: e.getAttribute('role'), id: e.id, cls: String(e.className),
    name: (e.getAttribute('aria-label') || e.labels?.[0]?.innerText || e.innerText || e.value || e.placeholder || e.title || '').replace(/\s+/g, ' ').trim() };
});
// Tab (or Shift+Tab) until the focused thing's accessible name matches: what a keyboard person does
async function tabTo(p, re, { max = 140, back = false } = {}) {
  for (let i = 0; i < max; i++) { const a = await active(p); if (a && re.test(a.name)) return a; await p.keyboard.press(back ? 'Shift+Tab' : 'Tab'); }
  assert.fail(`${re} not reached in ${max} Tab presses; focus is on ${JSON.stringify(await active(p))}`);
}
const ringOf = () => {
  const e = document.activeElement; if (!e || e === document.body) return null;
  if (e.type === 'date' && !e.matches(':focus-visible')) return null;   // focus is on the browser's own calendar button inside the field
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const q = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return { r: q[0], g: q[1], b: q[2], a: q.length > 3 ? q[3] : 1 }; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const over = (t, bt) => ({ r: t.r * t.a + bt.r * (1 - t.a), g: t.g * t.a + bt.g * (1 - t.a), b: t.b * t.a + bt.b * (1 - t.a), a: 1 });
  const bgOf = (el) => { const st = []; for (let x = el; x; x = x.parentElement) { const c = parse(getComputedStyle(x).backgroundColor); if (c && c.a > 0) { st.push(c); if (c.a >= 1) break; } } let acc = { r: 255, g: 255, b: 255, a: 1 }; for (let i = st.length - 1; i >= 0; i--) acc = over(st[i], acc); return acc; };
  const cs = getComputedStyle(e); let ring = null;
  if (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) ring = parse(cs.outlineColor);
  if (!ring && cs.boxShadow && cs.boxShadow !== 'none') { const m = cs.boxShadow.match(/rgba?\([^)]+\)/); if (m) ring = parse(m[0]); }
  const name = (e.getAttribute('aria-label') || e.innerText || e.id || e.tagName).replace(/\s+/g, ' ').slice(0, 40);
  if (!ring) return { name, ring: 'NONE' };
  const bg = bgOf(e.parentElement || e);
  return { name, ratio: Math.round(ratio(over(ring, bg), bg) * 100) / 100 };
};

const browser = await chromium.launch(launch);
const ctx = await browser.newContext({ viewport: { width: 1366, height: 850 } });
const p = await ctx.newPage();
let chooser = null; p.on('filechooser', (c) => { chooser = c; });

// ---- the welcome dialog -------------------------------------------------------------------------------------------------
await p.goto(base + '/'); await p.waitForTimeout(3000);
assert(await p.getByTestId('first-run').count(), 'needs a fresh workspace: the welcome dialog is shown once');
{
  const a = await active(p);
  assert(a && (await p.evaluate(() => !!document.activeElement.closest('[role=dialog][aria-modal=true]'))), `the welcome dialog takes focus when it opens (focus is on ${JSON.stringify(a)})`);
  const seen = new Set();
  for (let i = 0; i < 8; i++) { await p.keyboard.press('Tab'); assert(await p.evaluate(() => !!document.activeElement.closest('[role=dialog]')), 'Tab stays inside the welcome dialog'); seen.add((await active(p)).name); }
  assert(seen.has('Continue without an account') && seen.size === 3, `three stops, cycling: ${[...seen]}`);
  await p.keyboard.press('Shift+Tab'); assert(await p.evaluate(() => !!document.activeElement.closest('[role=dialog]')), 'Shift+Tab stays inside it too');
  await tabTo(p, /Continue without an account/); await p.keyboard.press('Enter');
  await p.getByTestId('first-run').waitFor({ state: 'detached' });
}

// ---- the skip link and a page's heading ------------------------------------------------------------------------------------
await p.goto(base + '/about'); await p.waitForTimeout(1500);
{ await p.keyboard.press('Tab'); const a = await active(p); assert.equal(a?.name, 'Skip to main content', 'a skip link is the first Tab stop');
  assert(await p.evaluate(() => { const r = document.activeElement.getBoundingClientRect(); return r.width > 20 && r.left >= 0 && r.top >= 0; }), 'the skip link is visible while focused');
  await p.keyboard.press('Enter'); assert.equal((await active(p))?.id, 'ot-main', 'the skip link moves focus to the main region'); }
await p.goto(base + '/setup/company'); await p.waitForTimeout(1500);

// ---- company setup, keyboard only ----------------------------------------------------------------------------------------
await tabTo(p, /Company name/); await p.keyboard.type('Pass Two Drywall LLC');
await tabTo(p, /United States/); await p.keyboard.press('Space');
await tabTo(p, /Save and continue/); await p.keyboard.press('Enter'); await p.waitForTimeout(1200);
assert.equal((await active(p))?.tag, 'h1', 'a new setup step puts focus on its heading');
await tabTo(p, /Drywall & framing/); await p.keyboard.press('Space');
await tabTo(p, /^Subcontractor/); await p.keyboard.press('Space');
await tabTo(p, /Save and continue/); await p.keyboard.press('Enter'); await p.waitForTimeout(1200);
// cost data: a radio group is one Tab stop, arrows choose (Skip for now is the third)
await tabTo(p, /^Drop in the files you have/); await p.keyboard.press('ArrowDown'); await p.keyboard.press('ArrowDown');
assert(/^Skip for now/.test((await active(p)).name), 'arrow keys move through a radio group');
await tabTo(p, /^Continue/); await p.keyboard.press('Enter'); await p.waitForTimeout(1200);

// ---- a project with its plan ---------------------------------------------------------------------------------------------
await p.goto(base + '/projects/new?form=full'); await p.waitForTimeout(1500);
assert.equal((await active(p))?.id, 'np-name', 'New project starts in its name field');
await p.keyboard.type('Keyboard Bid One');
await tabTo(p, /^Add plan files/); await p.keyboard.press('Enter'); await p.waitForTimeout(800);
assert(chooser, 'Enter on the plan drop zone opens the file chooser'); await chooser.setFiles(pdf); await p.waitForTimeout(800);
assert.equal((await active(p)).name, 'Add plan files, 1 added', 'the drop zone says how many files it holds');
await tabTo(p, /^Create project/); await p.keyboard.press('Enter');
await p.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && u.pathname !== '/projects/new', { timeout: 30000 }); await p.waitForTimeout(2500);
{ const a = await active(p); assert.equal(a?.tag, 'h1', `a new page puts focus on its heading (focus is on ${JSON.stringify(a)})`); assert.equal(a.name, 'Keyboard Bid One'); }

// stage tabs: one Tab stop, arrows move, Enter chooses
{ await tabTo(p, /^Overview/); assert.equal(await p.evaluate(() => [...document.querySelectorAll('[role=tab]')].filter((t) => t.tabIndex === 0).length), 1, 'the stage tabs are one Tab stop');
  await p.keyboard.press('ArrowRight'); await p.keyboard.press('ArrowRight'); assert.equal((await active(p)).name, 'Estimate');
  await p.keyboard.press('Enter'); await p.waitForTimeout(1500); assert(p.url().endsWith('#estimate'));
  const linked = await p.evaluate(() => { const t = document.querySelector('[role=tab][aria-selected=true]'); const panel = document.querySelector('[role=tabpanel]'); return { ctl: t?.getAttribute('aria-controls'), panel: panel?.id, by: panel?.getAttribute('aria-labelledby'), tab: t?.id }; });
  assert(linked.ctl && linked.ctl === linked.panel && linked.by === linked.tab, `the selected stage tab controls the stage panel, which is labelled by it: ${JSON.stringify(linked)}`); }

// ---- the estimate: first line, then more ---------------------------------------------------------------------------------
await tabTo(p, /^Add a line/); await p.keyboard.press('Enter'); await p.waitForTimeout(800);
assert.equal((await active(p)).id, 'eg-add-name');
await p.keyboard.type('Drywall 5/8 sheet'); await p.keyboard.press('Tab'); await p.keyboard.type('100'); await p.keyboard.press('Tab'); await p.keyboard.type('SHT'); await p.keyboard.press('Tab'); await p.keyboard.type('12.50');
await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
assert.equal((await active(p))?.id, 'eg-add-name', 'after the FIRST line, focus is in the next Add line row (it used to fall to <body>)');
assert.match(await p.locator('main').innerText(), /Drywall 5\/8 sheet[\s\S]*\$1,250\.00/, 'the line is priced to the cent: 100 × 12.50');
await p.keyboard.press('Escape'); await p.waitForTimeout(500);
assert.match((await active(p))?.name || '', /Add line/, 'Esc from the Add line row returns focus to the Add line button');

// ---- radio groups built from buttons: one Tab stop, arrows choose (Add a condition on the canvas) -------------------------------------
await p.goto(`${base}/projects/${new URL(p.url()).pathname.split('/')[2]}/canvas`); await p.waitForTimeout(4500);
await tabTo(p, /^Add a condition/); await p.keyboard.press('Enter'); await p.waitForTimeout(700);
await p.keyboard.type('R-1');
{ const stops = await p.evaluate(() => [...document.querySelectorAll('[role=dialog] [role=radiogroup]')].map((g) => [...g.querySelectorAll('[role=radio]')].filter((r) => r.tabIndex === 0).length));
  assert.deepEqual(stops, [1, 1], `each radio group (measure, colour) is one Tab stop, got ${stops}`);
  await tabTo(p, /^AREA/i, { back: true }); await p.keyboard.press('ArrowRight'); await p.keyboard.press('ArrowRight');
  assert.match((await active(p)).name, /^COUNT/i, 'arrow keys move through the measure choice');
  assert.equal(await p.evaluate(() => document.activeElement.getAttribute('aria-checked')), 'true', 'and choose it');
  let n = 0; for (let i = 0; i < 12; i++) { await p.keyboard.press('Tab'); n++; if (/^Create$/.test((await active(p))?.name || '')) break; }
  assert(n <= 6, `Create is ${n} Tab stops from the measure choice (was 18)`);
  await p.keyboard.press('Escape'); }
await p.goto(`${base}/projects/${new URL(p.url()).pathname.split('/')[2]}#estimate`); await p.waitForTimeout(2500);

// ---- the proposal: preview dialog ------------------------------------------------------------------------------------------
await tabTo(p, /^Estimate/, { back: true }); await p.keyboard.press('ArrowRight'); await p.keyboard.press('Enter'); await p.waitForTimeout(2000);
assert(p.url().endsWith('#proposal'));
await tabTo(p, /^Full preview/); const opener = await active(p); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
assert.equal(await p.locator('[role=dialog][aria-modal=true]').count(), 1, 'the preview is a modal dialog');
for (let i = 0; i < 6; i++) { await p.keyboard.press('Tab'); assert(await p.evaluate(() => !!document.activeElement.closest('[role=dialog]')), 'Tab stays inside the proposal preview'); }
await p.keyboard.press('Escape'); await p.waitForTimeout(500);
assert.equal((await active(p))?.name, opener.name, 'Esc closes the preview and focus returns to Full preview');
await tabTo(p, /^Continue to Send/, { back: true }); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
assert(p.url().endsWith('#proposal/send'));
assert((await active(p)) !== null, 'moving to Send does not drop focus on <body>');

// ---- every page has one h1 ------------------------------------------------------------------------------------------------
{ const pid = new URL(p.url()).pathname.split('/')[2];
  for (const u of ['/', '/bids', '/projects/new', '/library', '/marketplace', '/inbox', '/dashboard', '/settings', '/setup/company', '/guide', '/about', `/projects/${pid}#overview`, `/projects/${pid}#estimate`, `/projects/${pid}#proposal`]) {
    await p.goto(base + u); await p.waitForTimeout(1500);
    const h1 = await p.evaluate(() => [...document.querySelectorAll('h1')].filter((h) => h.getClientRects().length || h.classList.contains('ot-sr')).length);
    assert.equal(h1, 1, `${u.replace(pid, 'ID')} has exactly one h1 (has ${h1})`);
  }

  // ---- the canvas: single-key shortcuts can be turned off (WCAG 2.1.4) ------------------------------------------------------
  await p.goto(`${base}/projects/${pid}/canvas`); await p.waitForTimeout(5000);
  const tool = () => p.evaluate(() => [...document.querySelectorAll('nav[role=toolbar] button[aria-pressed=true]')].map((b) => b.innerText || b.getAttribute('aria-label')).join(','));
  await p.keyboard.press('a'); await p.waitForTimeout(300); assert.equal(await tool(), 'Area', 'on by default: A picks Area');
  await p.keyboard.press('?'); await p.waitForTimeout(500);
  await tabTo(p, /^Single-key shortcuts/); await p.keyboard.press('Space');
  await p.keyboard.press('Escape'); await p.waitForTimeout(400);
  await p.keyboard.press('v'); await p.waitForTimeout(300); const before = await tool();
  await p.keyboard.press('l'); await p.waitForTimeout(300);
  assert.equal(await tool(), before, 'switched off: L no longer picks Linear');
  await p.keyboard.press('Control+k'); await p.waitForTimeout(400); assert.equal(await p.locator('[role=dialog]').count(), 1, 'Ctrl+K still works with single keys off'); await p.keyboard.press('Escape');
  await p.evaluate(() => localStorage.removeItem('ot_single_key_shortcuts'));
}
await ctx.close();

// ---- focus rings: at least 3:1 against the surface, every Tab stop, light and dark ----------------------------------------------
for (const scheme of ['light', 'dark']) {
  const c2 = await browser.newContext({ viewport: { width: 1366, height: 850 }, colorScheme: scheme }); const q = await c2.newPage();
  await q.goto(base + '/'); await q.waitForTimeout(1500);
  const pid = (await (await q.request.get(base + '/api/projects')).json())[0].id;
  const bad = []; let n = 0;
  for (const u of ['/', '/bids', '/library', '/settings', '/setup/trades', '/setup/markups', `/projects/${pid}#overview`, `/projects/${pid}#estimate`, `/projects/${pid}#proposal`]) {
    await q.goto(base + u); await q.waitForTimeout(1400);
    for (let i = 0; i < 45; i++) {
      await q.keyboard.press('Tab'); await q.waitForTimeout(260);
      const r = await q.evaluate(ringOf); if (!r) continue; n++;
      if (r.ring === 'NONE' || r.ratio < 3) bad.push(`${u.replace(pid, 'ID')}: ${JSON.stringify(r)}`);
    }
  }
  assert.deepEqual(bad, [], `${scheme}: focus rings under 3:1 or missing`);
  console.log(`focus rings ok (${scheme}, ${n} Tab stops)`);
  await c2.close();
}
await browser.close();
console.log('a11y keyboard journey ok');
