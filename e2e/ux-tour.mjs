// UX sweep 20: the user tour at desktop and phone width. Every step's callout is fully on screen and never covers the
// element it points at. Fictional data only; needs a local-mode server (OTP_LOCAL=1):
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
//   OTP_E2E_CHROMIUM=/opt/pw-browsers/chromium OTP_E2E_URL=http://127.0.0.1:8765 node e2e/ux-tour.mjs
import assert from 'node:assert/strict';
import { chromium } from 'playwright';

const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8765';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'loopback only');
const browser = await chromium.launch(process.env.OTP_E2E_CHROMIUM ? { executablePath: process.env.OTP_E2E_CHROMIUM } : {});

for (const [label, viewport] of [['desktop', { width: 1366, height: 850 }], ['phone', { width: 390, height: 844 }]]) {
  const page = await (await browser.newContext({ viewport })).newPage();
  await page.goto(base + '/'); await page.waitForTimeout(1200);
  const skip = page.getByRole('button', { name: 'Continue without an account' });
  if (await skip.count()) await skip.click();
  if (label === 'phone') { await page.getByRole('button', { name: 'Open navigation' }).click(); await page.waitForTimeout(400); }
  await page.getByText('Take the tour').first().dispatchEvent('click');
  await page.waitForTimeout(900);
  assert.equal(await page.locator('.ot-toast:has-text("New here?")').count(), 0, `${label}: the tour offer is gone once the tour runs`);
  let steps = 0;
  for (; steps < 12; steps++) {
    const card = page.locator('[data-tour-card]');
    assert(await card.count(), `${label}: a callout for step ${steps + 1}`);
    const box = await card.boundingBox();
    assert(box.x >= 0 && box.y >= 0 && box.x + box.width <= viewport.width && box.y + box.height <= viewport.height,
      `${label} step ${steps + 1}: the callout is on screen ${JSON.stringify(box)}`);
    const spot = page.locator('[data-tour-spot]');
    if (await spot.count()) {
      const s = await spot.boundingBox();
      const overlap = Math.min(box.x + box.width, s.x + s.width) - Math.max(box.x, s.x) > 1 && Math.min(box.y + box.height, s.y + s.height) - Math.max(box.y, s.y) > 1;
      assert(!overlap, `${label} step ${steps + 1}: the callout covers its target ${JSON.stringify([box, s])}`);
    }
    const next = page.getByRole('button', { name: /^(Next|Done)/ }).first();
    const last = /^Done/.test(await next.innerText());
    await next.click(); await page.waitForTimeout(700);
    if (last) { steps++; break; }
  }
  assert(steps >= 3, `${label}: the tour has steps`);
  assert.equal(await page.locator('[data-tour-card]').count(), 0, `${label}: Done closes the tour`);
  await page.close();
}
await browser.close();
console.log('ux tour ok (desktop + phone)');
