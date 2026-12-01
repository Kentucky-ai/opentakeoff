// The canvas at laptop widths (walkthrough #46, #16, #36): at 1024, 1280 and 1440 px, dark and light,
// the top bar fits without scrolling or clipping a control, the tool row fits, the side launchers sit on
// their dock instead of the drawing, the fitted sheet starts right under the Sheets row, and every toolbar
// dropdown or popover opens fully on screen and actually painted there (elementFromPoint at its corners
// lands inside it, so an ancestor's overflow clip fails the check). Also opens the gallery's selection
// bar. Needs a project with at least two plan sheets: OTP_UI_ROOT holds session.json and project-id
// (the ui-* convention). OTP_E2E_SCREENSHOTS, when set, receives one PNG per width x theme x view.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { chromium } from 'playwright';
const root = process.env.OTP_UI_ROOT; assert(root, 'Set OTP_UI_ROOT');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Local disposable tenant only');
const shots = process.env.OTP_E2E_SCREENSHOTS || '';
const pid = fs.readFileSync(path.join(root, 'project-id'), 'utf8').trim();
const H = 820;
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || undefined, channel: process.env.OTP_CHROMIUM_PATH ? undefined : 'chrome', args: ['--no-sandbox'] });
const report = { layout: [], popups: [], errors: [] };

async function openCanvas(page) {
  await page.goto(base + `/projects/${pid}/canvas`);
  await page.locator('[data-sheetkey], [data-topbar]').first().waitFor({ timeout: 30000 });
  await page.waitForTimeout(1500);
  if (await page.locator('[data-sheetkey]').count() && !(await page.locator('[data-sheet-row]').count())) {
    // a card click opens its sheet; its corner checkbox ("Select …") selects it (2026-11-20)
    const cards = page.locator('[data-sheetkey] .sg-check');
    await cards.nth(0).click(); await cards.nth(1).click();
    await page.getByRole('button', { name: 'Open all selected (2)', exact: true }).click();
  }
  await page.locator('[data-topbar]').waitFor({ timeout: 30000 });
  await page.waitForTimeout(5000);
}
async function probe(page, sel, w, theme, name) {
  const loc = page.locator(sel).first();
  if (!(await loc.count())) return;
  const r = await loc.evaluate((el) => {
    const b = el.getBoundingClientRect();
    const pts = [[b.left + 6, b.top + 6], [b.right - 6, b.top + 6], [b.left + 6, b.bottom - 6], [b.right - 6, b.bottom - 6], [(b.left + b.right) / 2, (b.top + b.bottom) / 2]];
    return { box: [b.left, b.top, b.right, b.bottom].map(Math.round), hits: pts.map(([x, y]) => { const e = document.elementFromPoint(x, y); return !!e && (el === e || el.contains(e)); }) };
  });
  const [l, t, rr, bb] = r.box;
  report.popups.push({ w, theme, name, ...r, ok: l >= 0 && t >= 0 && rr <= w + 1 && bb <= H + 1 && r.hits.every(Boolean) });
}
async function closeMenus(page) {
  await page.keyboard.press('Escape');
  if (await page.locator('[data-tool-menu]').count()) await page.evaluate(() => document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })));
  await page.waitForTimeout(120);
}

try {
  for (const theme of ['dark', 'light']) {
    const context = await browser.newContext({ viewport: { width: 1440, height: H }, colorScheme: theme, storageState: path.join(root, 'session.json') });
    for (const w of [1024, 1280, 1440]) {
      const page = await context.newPage();
      page.on('pageerror', (e) => report.errors.push(`${w} ${theme}: ${e.message}`));
      await page.setViewportSize({ width: w, height: H });
      await openCanvas(page);
      if (shots) await page.screenshot({ path: path.join(shots, `canvas-${w}-${theme}.png`) });
      const l = await page.evaluate(() => {
        const bar = document.querySelector('[data-topbar]'), br = bar.getBoundingClientRect();
        const end = bar.querySelector('[data-bar-end]').getBoundingClientRect();
        const vis = (e) => e.checkVisibility() && e.getBoundingClientRect().width > 0;
        const clipped = [...bar.querySelectorAll('button, a, select, .cv-cap')].filter(vis).filter((e) => !e.closest('[data-bar-end]'))
          .filter((e) => { const r = e.getBoundingClientRect(); return r.right > br.right + 1 || r.left < br.left - 1 || r.right > end.left + 1; })
          .map((e) => (e.innerText || e.title || '').trim().slice(0, 28));
        const row = document.querySelector('[data-tool-rail]');
        const stage = document.querySelector('[data-presence-canvas]').getBoundingClientRect();
        const paper = document.querySelector('[data-presence-stage]').getBoundingClientRect();
        const overStage = [...document.querySelectorAll('#otp-right-rail > *')].filter(vis)
          .filter((e) => { const r = e.getBoundingClientRect(); return Math.min(r.right, stage.right) - Math.max(r.left, stage.left) > 0; }).map((e) => e.getAttribute('aria-label'));
        return { topbarOverflow: bar.scrollWidth - bar.clientWidth, clipped, toolRowOverflow: row.scrollWidth - row.clientWidth, overStage, gapAboveSheet: Math.round(paper.top - stage.top) };
      });
      report.layout.push({ w, theme, ...l });
      assert.equal(l.topbarOverflow, 0, `${w} ${theme}: the top bar scrolls`);
      assert.deepEqual(l.clipped, [], `${w} ${theme}: clipped top-bar controls`);
      assert.equal(l.toolRowOverflow, 0, `${w} ${theme}: the tool row scrolls`);
      assert.deepEqual(l.overStage, [], `${w} ${theme}: launchers over the drawing`);
      assert(l.gapAboveSheet <= 24, `${w} ${theme}: ${l.gapAboveSheet}px band above the fitted sheet`);
      const faces = await page.locator('.cv-menu-face').evaluateAll((es) => es.map((e, i) => ({ i, title: e.title, ok: e.checkVisibility() && e.getBoundingClientRect().width > 0 && !e.disabled })));
      for (const f of faces.filter((x) => x.ok)) {
        await page.locator('.cv-menu-face').nth(f.i).click({ timeout: 5000 });
        await page.waitForTimeout(200);
        await probe(page, '[data-tool-menu]', w, theme, f.title.slice(0, 40));
        if (shots && f.title.startsWith('More')) await page.screenshot({ path: path.join(shots, `more-${w}-${theme}.png`) });
        await closeMenus(page);
      }
      const bell = page.locator('[aria-label^="Notifications"]').first();
      if (await bell.isVisible()) { await bell.click(); await page.waitForTimeout(250); await probe(page, '.ot-notification-panel', w, theme, 'Notifications panel'); await page.keyboard.press('Escape'); }
      const fill = page.locator('button[title^="One-Click fill sensitivity"]').first();
      if (await fill.count() && await fill.isVisible()) { await fill.click(); await page.waitForTimeout(250); await probe(page, '[data-fill-popover]', w, theme, 'Fill popover'); await fill.click(); }
      await page.getByTitle(/^Plan set — every sheet as a picture/).click();   // was "Plan set — the visual gallery"
      await page.locator('[data-selection-bar]').waitFor();
      await page.locator('[data-sheetkey] .sg-check').nth(0).click(); await page.locator('[data-sheetkey] .sg-check').nth(1).click();
      assert.equal((await page.locator('[data-selection-bar] .ssb-count').innerText()).trim(), '2 selected');
      assert(await page.getByRole('button', { name: 'Open all selected (2)', exact: true }).isEnabled());
      assert(await page.getByRole('button', { name: 'Group (max 4): 2 sheets', exact: true }).isEnabled());
      if (shots) await page.screenshot({ path: path.join(shots, `gallery-${w}-${theme}.png`) });
      await page.keyboard.press('Escape');
      await page.close();
    }
    await context.close();
  }
  const bad = report.popups.filter((p) => !p.ok);
  assert.deepEqual(bad, [], 'dropdowns or popovers off screen or clipped');
  assert.deepEqual(report.errors, []);
  console.log('canvas narrow: layout', report.layout.length, 'popups', report.popups.length, 'all on screen');
} finally {
  if (shots) fs.writeFileSync(path.join(shots, 'report.json'), JSON.stringify(report, null, 1));
  await browser.close();
}
