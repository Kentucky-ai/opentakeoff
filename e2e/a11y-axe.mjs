// Accessibility sweep: axe-core (WCAG 2.1 A/AA) on every top-level screen and main dialog, light and dark, in real Chromium.
// Fictional data only. Needs a local-mode server, a plan PDF (python e2e/integration-plan.py /tmp/A101.pdf) and axe-core
// resolvable from this directory (npm i --no-save axe-core) or OTP_AXE_PATH=/path/to/axe.min.js:
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf node e2e/a11y-axe.mjs
// OTP_AXE_REPORT=/path/report.json writes every violation (the run fails on any serious/critical one not in KNOWN).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const pdf = process.env.OTP_E2E_PDF; assert(pdf, 'Set OTP_E2E_PDF');
const req = createRequire(import.meta.url);
const axePath = process.env.OTP_AXE_PATH || req.resolve('axe-core/axe.min.js');
const axeSrc = fs.readFileSync(axePath, 'utf8');
const launch = process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {};
const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
const report = [];
const browser = await chromium.launch(launch);
let pid = '';
for (const scheme of ['light', 'dark']) {
  const ctx = await browser.newContext({ viewport: { width: 1366, height: 850 }, colorScheme: scheme });
  const p = await ctx.newPage();
  await p.addInitScript(axeSrc);
  const scan = async (name) => {
    await p.waitForTimeout(900);
    await p.evaluate(axeSrc).catch(() => {});
    const r = await p.evaluate((tags) => window.axe.run(document, { runOnly: { type: 'tag', values: tags } }), TAGS);
    for (const v of r.violations) report.push({ scheme, screen: name, id: v.id, impact: v.impact, help: v.help, count: v.nodes.length, nodes: v.nodes.slice(0, 4).map((n) => ({ target: n.target.join(' '), html: n.html.slice(0, 160), why: (n.any[0] || n.all[0] || n.none[0] || {}).message })) });
  };
  await p.goto(base + '/'); await p.waitForTimeout(1200);
  const fr = p.getByTestId('first-run');
  if (await fr.count()) { await scan('00-first-run'); await p.getByRole('button', { name: 'Continue without an account' }).click(); await fr.waitFor({ state: 'detached' }); }
  if (!pid) {
    await p.goto(base + '/projects/new?form=full'); await p.getByLabel('Project name').fill(`Axe Check ${Date.now() % 100000}`);
    await p.locator('input[type=file]').first().setInputFiles(pdf);
    await p.getByRole('button', { name: /^Create project/ }).click();
    await p.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && u.pathname !== '/projects/new');
    pid = new URL(p.url()).pathname.split('/')[2];
  }
  const screens = [['01-projects', '/'], ['02-bids', '/bids'], ['03-new-project', '/projects/new'], ['04-library', '/library'], ['05-marketplace', '/marketplace'], ['06-inbox', '/inbox'],
    ['07-team', '/dashboard'], ['09-settings', '/settings'], ['12-contacts', '/settings#contacts'], ['13-setup-company', '/setup'], ['14-setup-trades', '/setup/trades'],
    ['21-setup-team', '/setup/team'], ['23-guide', '/guide'], ['24-about', '/about'],
    ...['cost_data', 'import', 'conditions', 'labor', 'markups', 'proposal', 'first_bid'].map((k, i) => [`${15 + i}-setup-${k}`, `/setup/${k}`])];
  for (const t of ['overview', 'documents', 'estimate', 'proposal', 'proposal/send', 'questions', 'purchasing', 'settings']) screens.push([`30-project-${t.replace('/', '-')}`, `/projects/${pid}#${t}`]);
  for (const [name, url] of screens) { await p.goto(base + url); await p.waitForTimeout(1200); await scan(name); }
  // the estimate with a priced line, its Add line row open, and the proposal preview dialog
  await p.goto(`${base}/projects/${pid}#estimate`); await p.waitForTimeout(1500);
  if (await p.getByRole('button', { name: 'Add a line' }).count()) {
    await p.getByRole('button', { name: 'Add a line' }).first().click(); await p.locator('#eg-add-name').fill('Drywall 5/8 sheet');
    await p.keyboard.press('Tab'); await p.keyboard.type('100'); await p.keyboard.press('Tab'); await p.keyboard.type('SHT'); await p.keyboard.press('Tab'); await p.keyboard.type('12.50'); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
  }
  await scan('31-estimate-add-line-row'); await p.keyboard.press('Escape'); await scan('32-estimate-with-line');
  await p.goto(`${base}/projects/${pid}#proposal`); await p.waitForTimeout(1500);
  await p.locator('button:has-text("Compose")').first().click().catch(() => {});
  const full = p.getByRole('button', { name: 'Full preview' }).first();
  await full.waitFor({ timeout: 20000 }).catch(async (e) => { await p.screenshot({ path: '/tmp/ax/axefail.png' }); throw e; }); await full.click(); await p.waitForTimeout(1200); await scan('33-proposal-preview-dialog'); await p.keyboard.press('Escape');
  await p.goto(`${base}/projects/${pid}/canvas`); await p.waitForTimeout(3500); await scan('40-canvas');
  await p.getByRole('button', { name: 'Add a condition' }).first().click(); await scan('41-canvas-add-condition'); await p.keyboard.press('Escape');
  await p.getByRole('button', { name: /^Assistant/ }).first().click(); await scan('42-canvas-assistant');
  await p.getByRole('button', { name: /^Schedules/ }).first().click(); await scan('43-canvas-schedules');
  await p.keyboard.press('Control+k'); await scan('44-command-palette'); await p.keyboard.press('Escape');
  await p.keyboard.press('?'); await scan('45-shortcuts'); await p.keyboard.press('Escape');
  await ctx.close();
}
await browser.close();
if (process.env.OTP_AXE_REPORT) fs.writeFileSync(process.env.OTP_AXE_REPORT, JSON.stringify(report, null, 1));
const bad = report.filter((v) => v.impact === 'serious' || v.impact === 'critical');
const line = (v) => `${v.scheme}/${v.screen}: ${v.id} (${v.impact}) x${v.count} ${v.nodes[0]?.target} :: ${v.nodes[0]?.why || v.help}`;
console.log(`${report.length} axe violations (${bad.length} serious/critical)`);
assert.deepEqual(bad.map(line), [], 'serious/critical accessibility violations');
console.log('a11y axe ok (WCAG 2.1 A/AA, light and dark, every screen and main dialog)');
