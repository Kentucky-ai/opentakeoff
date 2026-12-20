// UX sweep 20: a local copy is console-clean, and the tab/top bar name the project.
// Fictional data only. Needs a local-mode server (OTP_LOCAL=1) and a plan PDF:
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
//   python e2e/integration-plan.py /tmp/A101.pdf
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf node e2e/ux-console-clean.mjs
// Asserts: no console error and no HTTP >= 400 on the project pages, the canvas, the command palette and the shortcuts
// overlay; the browser tab reads "<project> · OpenTakeoff"; on a phone the canvas top bar's groups do not overlap.
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const pdf = process.env.OTP_E2E_PDF; assert(pdf, 'Set OTP_E2E_PDF');
const NAME = `Console Check ${Date.now() % 100000}`;

const browser = await chromium.launch(process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {});
const problems = [];
async function open(viewport) {
  const page = await (await browser.newContext({ viewport })).newPage();
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console error ${page.url()} ${m.text().slice(0, 160)}`); });
  page.on('pageerror', (e) => problems.push(`page error ${e.message.slice(0, 160)}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  await page.goto(base + '/projects/new?form=full');
  const skip = page.getByRole('button', { name: 'Continue without an account' });
  if (await skip.count()) await skip.click();
  return page;
}

// a brand-new workspace opens on company setup for its admin (Shell.jsx first run): set the company up through the UI,
// the steps of integration-journey A01, so the dashboard check below reads Projects. A set-up workspace skips this.
const first = await open({ width: 1366, height: 850 });
await first.goto(base + '/', { waitUntil: 'networkidle' });
const cont = first.getByRole('button', { name: 'Continue without an account' });
if (await cont.isVisible().catch(() => false)) await cont.click();
if (/\/setup\/company/.test(first.url())) {
  await first.getByLabel('Company name').fill('Fictional Console Check Co');
  await first.getByText('United States', { exact: true }).click();
  await first.getByRole('button', { name: /Save and continue/ }).click();
  await first.waitForURL(/\/setup\/trades/);
  await first.getByText('Flooring', { exact: true }).first().click();
  await first.getByText('Subcontractor', { exact: true }).click();
  await first.getByRole('button', { name: /Save and continue/ }).click();
  await first.waitForURL(/\/setup\/cost_data/);
}
await first.close();

const page = await open({ width: 1366, height: 850 });
await page.getByLabel('Project name').fill(NAME);
await page.locator('input[type=file]').first().setInputFiles(pdf);
await page.getByRole('button', { name: /^Create project/ }).click();
await page.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && u.pathname !== '/projects/new');
const id = new URL(page.url()).pathname.split('/')[2];
for (const tab of ['overview', 'documents', 'estimate', 'proposal', 'questions', 'purchasing', 'settings']) {
  await page.goto(`${base}/projects/${id}#${tab}`); await page.waitForTimeout(1500);
  assert.equal(await page.title(), `${NAME} · OpenTakeoff`, `tab title on ${tab}`);
  assert.match(await page.locator('[data-topbar], header, .ot-topbar').first().innerText(), new RegExp(NAME), `top bar names the project on ${tab}`);
}
await page.goto(`${base}/projects/${id}/canvas`); await page.waitForTimeout(3000);
assert.equal(await page.title(), `${NAME} · OpenTakeoff`, 'canvas tab title');
await page.keyboard.press('Control+k'); await page.waitForTimeout(1200);   // the palette asks for the project's lines and scope
assert(await page.getByRole('dialog').count(), 'the command palette opened');
await page.keyboard.press('Escape');
await page.keyboard.press('?'); await page.waitForTimeout(500);
await page.keyboard.press('Escape');
await page.goto(base + '/'); await page.waitForTimeout(800);
assert.equal(await page.title(), 'Projects · OpenTakeoff');

const phone = await open({ width: 390, height: 800 });
await phone.goto(`${base}/projects/${id}/canvas`); await phone.waitForTimeout(3000);
const rects = await phone.evaluate(() => [...document.querySelector('[data-topbar]').children].map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }));
for (let i = 1; i < rects.length; i++) assert(rects[i][0] >= rects[i - 1][1] - 1, `top bar groups overlap on a phone: ${JSON.stringify(rects)}`);
const end = await phone.evaluate(() => { const e = document.querySelector('[data-bar-end]'); return e ? getComputedStyle(e).position : 'static'; });
assert.equal(end, 'static', 'the bell/More cluster is not pinned over the scale chip on a phone');

// the phone canvas at 390x844: nothing is clipped out of reach. The bottom tool row stays inside the screen and scrolls, every
// tool (and each top-bar control) can be brought fully on screen, the title shows (ellipsised), the page itself never scrolls sideways.
await phone.setViewportSize({ width: 390, height: 844 });
await phone.waitForTimeout(500);
assert(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the phone canvas page does not scroll sideways');
const title = await phone.locator('.cv-bar-project b').first().boundingBox();
assert(title && title.width > 20 && title.x >= 0 && title.x + title.width <= 390, `the project title shows on a phone ${JSON.stringify(title)}`);
const row = await phone.locator('.cv-float-tools .annotation-tool-row').boundingBox();
assert(row.x >= 0 && row.x + row.width <= 390, `the bottom tool row stays inside the screen ${JSON.stringify(row)}`);
for (const [label, sel] of [['tool row', '.cv-float-tools .annotation-tool-row button'], ['top bar', '[data-topbar] button']]) {
  const buttons = phone.locator(sel);
  const n = await buttons.count(); assert(n >= 6, `${label} has its buttons (${n})`);
  for (let i = 0; i < n; i++) {
    const b = buttons.nth(i);
    if (!(await b.isVisible())) continue;
    await b.evaluate((el) => el.scrollIntoView({ inline: 'center', block: 'nearest' }));
    const r = await b.boundingBox();
    const name = await b.evaluate((el) => el.getAttribute('aria-label') || el.title || el.innerText);
    assert(r.x >= -0.5 && r.x + r.width <= 390.5, `${label} button "${name}" is reachable at 390 wide ${JSON.stringify(r)}`);
  }
}
const statusScroll = await phone.evaluate(() => { const e = document.querySelector('.cv-status'); return e ? getComputedStyle(e).overflowX : 'none'; });
assert.notEqual(statusScroll, 'hidden', 'the status bar (Trade / Label) scrolls instead of clipping');

await browser.close();
assert.deepEqual(problems, [], 'console/network problems:\n' + problems.join('\n'));
console.log('ux console clean ok');
