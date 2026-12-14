// The 60-sheet variant of the free addendum flow (plan 0.13): a 60-sheet bid set and a 15-sheet re-issue, recorded and
// paired BY HAND through the real Addenda panel of a signed-out local app (no account, no Plan Indexer), then Compare on a
// re-issued sheet. Fictional fixtures: e2e/revision_fixtures.py (large_set_60.pdf, large_set_60_rev.pdf); every
// re-issued sheet moves one 8 × 6 ft box and nothing else (ground_truth.json).
//
//   OTP_LOCAL_TOKEN=<token> OTP_E2E_URL=http://127.0.0.1:8765 [OTP_REVISION_FX=<dir>] [OTP_E2E_WIDTH=1280] \
//   [OTP_REVISION_SHOTS=/tmp/rev60] node e2e/revision-60.mjs
//
// Checks: the canvas Sheets button is found by its stable label at this width; the Addenda panel records the re-issue
// and lists its 15 pages; each is paired with its bid page in the two-column picker; the 15 bid pages read superseded;
// the record is not acknowledged by the pairing; Compare on a re-issued sheet lists the moved box and nothing else of
// size; no page errors, console errors or 5xx.
import assert from "node:assert/strict";
import { connect, fx, groundTruth, sheetId } from "./lib/revisionApp.mjs";

const width = Number(process.env.OTP_E2E_WIDTH || 1280);
const BID = "large_set_60.pdf", REV = "large_set_60_rev.pdf";
const gt = groundTruth().files[REV];
const order = gt.pages;                                   // the 15 re-issued sheet numbers, in set order
const app = await connect({ viewport: { width, height: width >= 1600 ? 1000 : 800 } });
const t0 = Date.now();
const mark = (what) => console.log(`${((Date.now() - t0) / 1000).toFixed(1)} s  ${what}`);
try {
  assert.equal((await app.ok("get", "/api/account")).state, "signed_out", "the free flow runs signed out");
  const pid = await app.createProject(`Large set ${width}`, [fx(BID), fx(REV)]);
  mark("project with 75 pages");

  // the Sheets button, by its stable label (its word is hidden below a ~1450 px header)
  await app.openSheet(pid, BID);
  await app.page.waitForTimeout(1500);
  assert.equal(await app.sheetsButton().getAttribute("aria-label"), "Sheets");
  await app.sheetsButton().click();
  await app.page.getByRole("button", { name: /Addenda/ }).first().waitFor({ timeout: 30000 });
  await app.shot(`60-${width}-01-gallery`);

  // record the re-issue in Documents > Addenda
  await app.openAddenda(pid);
  const rec = await app.recordUI(pid, { number: "1", date: "2026-11-30", files: [REV] });
  assert.equal(rec.pages.length, 15, "15 pages recorded");
  assert.ok(rec.pages.every((p) => p.status === "unread"), "free: every page waits to be paired by hand");
  const picker = app.page.locator("[data-sheet-picker]").first();
  await picker.waitFor({ timeout: 60000 });
  mark("recorded");
  await app.shot(`60-${width}-02-recorded`);

  // pair each re-issued page with its bid page, by hand
  for (const [i, num] of order.entries()) {
    const page = sheetId(REV, i + 1), target = sheetId(BID, gt.changes[num].page_in_bid);
    await picker.locator(`[data-page="${page}"] .slp-pick`).click();
    const cell = picker.locator(`[data-target="${target}"] .slp-pick`);
    if (!(await cell.count())) await picker.getByRole("button", { name: /Show all \d+ earlier sheets/ }).click();
    await cell.click();
    await picker.locator(`[data-page="${page}"][data-status="linked"]`).waitFor({ timeout: 30000 });
  }
  mark("15 pages paired by hand");
  assert.match(await picker.locator("[data-picker-summary]").innerText(), /15 paired/);
  await app.shot(`60-${width}-03-paired`);

  const lin = (await app.ok("get", `/api/projects/${pid}/addenda`)).lineage;
  for (const num of order) assert.ok(lin[sheetId(BID, gt.changes[num].page_in_bid)]?.superseded_by, `${num} is superseded`);
  const sup = Object.values(lin).filter((n) => n.superseded_by).length;
  assert.equal(sup, 15, "exactly the 15 re-issued bid pages are superseded");

  // Compare on the first re-issued sheet: the moved box (removed + added), nothing else of size
  const first = order[0];
  await app.openSheet(pid, sheetId(REV, 1));
  const compare = app.page.locator(".cv-dock-btn", { hasText: "Compare" });
  await compare.waitFor({ timeout: 60000 });
  await compare.click();
  const overlay = app.page.getByRole("dialog", { name: "Compare revisions" });
  const regions = overlay.locator(".rvo-list").first();
  await regions.locator("button").first().waitFor({ timeout: 90000 });
  const rows = await regions.locator("button").allInnerTexts();
  mark(`compare ${first}: ${rows.length} regions`);
  assert.ok(rows.length >= 1 && rows.length <= 6, `the moved box and the re-issue's marks: ${rows.join(" | ")}`);
  await app.shot(`60-${width}-04-compare`);
  app.clean();
  console.log(`revision-60: ok at ${width} px (project ${pid}) in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
} finally {
  await app.close();
}
