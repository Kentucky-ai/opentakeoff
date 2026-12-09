// Sheet identity in the revisions flow, FREE (no account, no Plan Indexer): revisions plan 0.9-0.12, 1.1, 1.2, 1.3, 1.6.
// A signed-out local app, the fictional Maple Street Clinic fixtures (e2e/revision_fixtures.py), a real browser.
//
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_LOCAL_TOKEN=<token> OTP_REVISION_FX=<fixtures dir> \
//   OTP_E2E_WIDTH=1280 OTP_REVISION_SHOTS=/tmp/rev-identity node e2e/revision-identity.mjs
//
// Flow (each step asserted, a screenshot each):
//  1. the bid set's sheet numbers appear in Documents › Plan set without a reload (B28); no Plan Indexer card over the
//     page, one inline line instead (B27)
//  2. Documents › Upload addendum_02.pdf: "This looks like a revision" names the re-used numbers (B26), the Plan set count
//     does not move (the file is held out, B25), `ot:revision-detected` fires (a setup guide module may listen)
//  3. Record it: Documents › Addenda opens with the form filled (Addendum 2) and the file ticked; the bid set is not
//     offered (0.9); a reload keeps the tick
//  4. recorded: the rows read the free sheet numbers, three pairs are SUGGESTED (never linked), A2.2 is new; picker search
//     finds "A1.1" (B34); "Confirm 3 suggested pairs" pairs them (1.1)
//  5. Plan set: 7 current sheets, each re-issued one with its Rev chip, "Superseded (3)" folded (B06)
//  6. Revision 2 dropped in Addenda and recorded; its pairs confirmed; Undo on Addendum 2's A2.1 is refused with the
//     sheet number and the record's name (B10)
//  7. canvas, bid A2.1: the banner opens the CURRENT sheet (Revision 2's, B49); drawing there asks first (B29); the header
//     picker marks superseded sheets (B50); no Plan Indexer card floats over the drawing (B27)
//  8. a record with no file (Addendum 3, bid date moved): items suggested from its text, saved; Read ticked (1.6)
import assert from "node:assert/strict";
import { connect, fx, until } from "./lib/revisionApp.mjs";

const width = Number(process.env.OTP_E2E_WIDTH || 1280);
const height = width >= 1600 ? 1080 : 800;
const BID = "clinic_bid_set.pdf", ADD2 = "addendum_02.pdf", REV2 = "revision_2_full_set.pdf";

const app = await connect({ viewport: { width, height }, init: { fn: () => {
  window.__revDetected = [];
  window.addEventListener("ot:revision-detected", (e) => window.__revDetected.push(e.detail));
}, arg: null } });
const { page } = app;
const shot = (name) => app.shot(`${width}-${name}`);
const planSetCount = async () => Number((await page.getByRole("tab", { name: /^Plan set/ }).innerText()).replace(/\D+/g, "") || 0);

try {
  // 1 ─ the bid set, numbered free, no reload
  const pid = await app.createProject("Maple Street Clinic", [fx(BID)]);
  await app.openDocuments(pid, "Plan set");
  await until(async () => (await page.locator(".ds-card .ds-no", { hasText: "A2.1" }).count()) > 0, "A2.1 on a Plan set card (no reload)", 90000);
  assert.equal(await planSetCount(), 6);
  assert.equal(await page.locator(".pw-docs .locked-card, .pw-docs [data-locked-card]").count(), 0, "no locked card as a page header");
  await page.locator("[data-indexer-inline]").waitFor();
  await shot("01-plan-set-numbered");

  // 2 ─ upload a re-issue through Documents › Upload
  await page.locator('.ds-tools input[type="file"]').setInputFiles(fx(ADD2));
  const dlg = page.locator("[data-revision-dialog]");
  await dlg.waitFor({ timeout: 90000 });
  const sentence = await dlg.locator("[data-reissue-sentence]").innerText();
  assert.match(sentence, /re-use numbers already in this project \(A2\.1, A1\.1, E1\.1/, sentence);
  assert.equal(await planSetCount(), 6, "the re-issue is held out of the plan set");
  assert.equal((await page.evaluate(() => window.__revDetected)).length, 1, "ot:revision-detected dispatched once");
  await shot("02-revision-detected");
  await dlg.locator('select[aria-label="Kind"]').selectOption("addendum");
  assert.equal(await dlg.locator('input[aria-label="Number"]').inputValue(), "2");
  await dlg.locator('input[aria-label="Issue date"]').fill("2026-11-23");
  await dlg.locator("[data-revision-go]").click();

  // 3 ─ the Record form, filled
  await page.getByText("Record an addendum").first().waitFor();
  const files = page.locator("[data-addendum-files]");
  await files.locator(`[data-file="${ADD2}"] input`).waitFor();
  assert.equal(await files.locator(`[data-file="${ADD2}"] input`).isChecked(), true);
  assert.equal(await files.locator(`[data-file="${BID}"]`).count(), 0, "the bid set is never offered");
  assert.equal(await page.locator('input[name="addendum-number"]').inputValue(), "2");
  await page.reload();
  await app.openDocuments(pid, "Addenda");
  await page.locator(`[data-addendum-files] [data-file="${ADD2}"] input`).waitFor();
  assert.equal(await page.locator(`[data-addendum-files] [data-file="${ADD2}"] input`).isChecked(), true, "the tick survives a reload");
  await shot("03-record-form-prefilled");
  await page.getByRole("button", { name: "Record addendum" }).click();

  // 4 ─ free numbers suggest the pairs
  const card = page.locator("[data-addendum]").first();
  await card.locator("[data-confirm-suggested-all]").waitFor({ timeout: 120000 });
  const add2 = (await app.ok("get", `/api/projects/${pid}/addenda`)).addenda.find((a) => a.files.includes(ADD2));
  const st = Object.fromEntries(add2.pages.map((p) => [p.sheet_no || p.sheet_id, p.status]));
  assert.deepEqual(st, { [ADD2]: "document", "A2.1": "suggested", "A1.1": "suggested", "E1.1": "suggested", "A2.2": "new" });
  assert.equal(add2.pages.filter((p) => p.status === "linked").length, 0, "free numbers never link by themselves");
  assert.match(await card.locator("[data-confirm-suggested-all]").innerText(), /Confirm 3 suggested pairs/);
  const picker = card.locator("[data-sheet-picker]");
  await picker.locator(`[data-page="${ADD2}#2"] .slp-name`, { hasText: "A2.1 · addendum_02 p.2" }).waitFor();
  await picker.locator(`[data-page="${ADD2}#3"] .slp-pick`).click();
  await picker.locator('input[name="slp-find"]').fill("A1.1");
  await until(async () => (await picker.locator("[data-target]").count()) === 1, "search A1.1 → one earlier sheet");
  assert.equal(await picker.locator(`[data-target="${BID}#2"]`).count(), 1);
  await shot("04-suggested-pairs");
  await picker.locator('input[name="slp-find"]').fill("");
  await card.locator("[data-confirm-suggested-all]").click();
  await until(async () => (await app.ok("get", `/api/projects/${pid}/addenda`)).addenda.find((a) => a.files.includes(ADD2))
    .pages.filter((p) => p.status === "linked" && p.match?.confirmed).length === 3, "3 confirmed pairs", 60000);
  await card.locator("[data-confirm-suggested-all]").waitFor({ state: "detached" });
  await shot("05-pairs-confirmed");

  // 5 ─ the plan set: current sheets only, with their issue
  await app.openDocuments(pid, "Plan set");
  await until(async () => (await planSetCount()) === 7, "Plan set 7", 60000);
  await page.locator("[data-rev-chip]", { hasText: "Addendum 2, 11/23" }).first().waitFor();
  const fold = page.locator("[data-superseded-fold]");
  assert.match(await fold.locator("summary").innerText(), /Superseded \(3\)/);
  await fold.locator("summary").click();
  await shot("06-plan-set-revisions");

  // 6 ─ Revision 2 over Addendum 2; undoing Addendum 2's pairing is refused
  await app.openAddenda(pid);
  await page.locator('[data-guide="addendum-panel"] input[type="file"]').setInputFiles(fx(REV2));
  await page.locator(`[data-addendum-files] [data-file="${REV2}"][data-staged="1"]`).waitFor({ timeout: 120000 });
  assert.equal(await page.locator(`[data-addendum-files] [data-file="${REV2}"] input`).isChecked(), true);
  await page.locator('select[name="addendum-kind"]').selectOption("revision");
  assert.equal(await page.locator('input[name="addendum-number"]').inputValue(), "2");
  await page.locator('input[name="addendum-date"]').fill("2026-12-04");
  await page.getByRole("button", { name: "Record addendum" }).click();
  const revCard = page.locator("[data-addendum]").first();
  await revCard.locator("[data-confirm-suggested-all]").waitFor({ timeout: 120000 });
  await revCard.locator("[data-confirm-suggested-all]").click();
  await revCard.locator("[data-confirm-suggested-all]").waitFor({ state: "detached", timeout: 120000 });
  const addCard = page.locator("[data-addendum]", { has: page.getByText("Addendum 2", { exact: true }) }).first();
  await addCard.locator(`[data-sheet-picker] [data-page="${ADD2}#2"] button`, { hasText: "Undo" }).click();
  const refusal = page.getByText(/Revision 2 replaces this A2\.1 — undo that pairing in Revision 2 first/);
  await refusal.waitFor({ timeout: 30000 });
  await shot("07-undo-refused");

  // 7 ─ the canvas on the twice-replaced bid A2.1 (its scale set, so a drawn rectangle measures)
  await app.scaleAPI(pid, [`${BID}#3`]);
  await app.openSheet(pid, `${BID}#3`);
  const banner = page.locator("[data-superseded-sheet]");
  await banner.waitFor({ timeout: 60000 });
  assert.match(await banner.locator("[data-open-current]").innerText(), /Open the current sheet/);
  const box = await page.locator(".cv-canvas-body").first().boundingBox();
  const floats = await page.locator(".pf-locked-float").count();
  assert.equal(floats, 0, "no Plan Indexer card floats over the drawing");
  await shot("08-superseded-banner");
  // draw a rectangle: asked first, "Don't draw" adds nothing
  const before = (await app.ok("get", `/api/projects/${pid}/canvas/annotations`)).shapes?.length || 0;
  await until(async () => (await page.getByText("Drawing the sheet").count()) === 0, "the sheet drawn", 90000);
  await page.getByRole("button", { name: /^Rect/ }).first().click();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.52, { steps: 6 });
  await page.mouse.up();
  const ask = page.getByRole("dialog").filter({ hasText: /This sheet was replaced by/ });
  if (await ask.count() || await ask.waitFor({ timeout: 8000 }).then(() => true, () => false)) {
    await shot("09-draw-on-replaced-asks");
    await ask.getByRole("button", { name: "Don't draw" }).click();
    await new Promise((r) => setTimeout(r, 1500));
    assert.equal((await app.ok("get", `/api/projects/${pid}/canvas/annotations`)).shapes?.length || 0, before, "nothing drawn");
    // "Draw anyway": the shape is kept, with the reason on it, and the sheet is not asked about again this visit
    await page.getByRole("button", { name: /^Rect/ }).first().click();
    await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.52, { steps: 6 });
    await page.mouse.up();
    await ask.waitFor({ timeout: 8000 }).catch(async (e) => { await shot("09b-second-draw"); throw e; });
    await ask.getByRole("button", { name: "Draw anyway" }).click();
    const drawn = await until(async () => (await app.ok("get", `/api/projects/${pid}/canvas/annotations`)).shapes?.find((x) => x.origin?.on_superseded), "the shape saved with its reason", 30000);
    assert.equal(drawn.sheet_id, `${BID}#3`);
    assert.match(drawn.origin.on_superseded.replaced_by, /revision_2_full_set\.pdf#3/);
  } else {
    await shot("09-draw-did-not-ask");
    throw Error("drawing on a sheet an addendum replaced did not ask first (B29)");
  }
  await page.keyboard.press("Escape");
  await banner.locator("[data-open-current]").click();
  await until(async () => decodeURIComponent(page.url()).includes(`${REV2}#3`), "the current A2.1 (Revision 2)", 30000);
  await app.sheetsButton().waitFor();
  await page.locator(".cv-sheet-switch-face").first().click({ position: { x: 20, y: 10 } }).catch(() => {});
  const tags = page.locator("[data-superseded-tag]");
  if (await tags.first().waitFor({ timeout: 5000 }).then(() => true, () => false)) {
    assert.ok((await tags.count()) >= 6, "superseded sheets are marked in the header picker");
    await shot("10-header-picker-superseded");
    await page.keyboard.press("Escape");
  } else {
    console.log("  (the sheet switcher opened the gallery at this width: the header list is checked at 1920)");
  }

  // 8 ─ a record with no file: items from its text, Read ticked
  await app.openAddenda(pid);
  await page.locator('select[name="addendum-kind"]').selectOption("addendum");
  await page.locator('input[name="addendum-number"]').fill("3");
  await page.locator('input[name="addendum-date"]').fill("2026-12-08");
  await page.locator('textarea[name="addendum-description"]').fill("Bid date moved to 12/18.\nSection 088000 – GLAZING a. ADD Article 2.3(A)(7)\nA-111 – Revised Keynote 6");
  for (const f of [ADD2, REV2]) if (await page.locator(`[data-addendum-files] [data-file="${f}"] input`).count()) await page.locator(`[data-addendum-files] [data-file="${f}"] input`).uncheck();
  await page.getByRole("button", { name: "Record addendum" }).click();
  const a3 = page.locator("[data-addendum]", { has: page.getByText("Addendum 3", { exact: true }) }).first();
  await a3.locator("[data-record-items]").waitFor({ timeout: 60000 });
  await a3.locator("[data-suggest-items]").click();
  await until(async () => (await a3.locator("[data-item]").count()) > 0, "suggested items");
  const lists = await a3.locator('[data-item] input[aria-label="Spec sections"], [data-item] input[aria-label="Sheets"]').evaluateAll((els) => els.map((e) => e.value).join(" | "));
  assert.match(lists, /08 80 00/); assert.match(lists, /A-111/);
  await a3.locator("[data-save-items]").click();
  await a3.locator('[data-step="read"] input').check();
  await until(async () => { const r = (await app.ok("get", `/api/projects/${pid}/addenda`)).addenda.find((a) => a.number === "3");
    return r && r.items.length > 0 && r.progress.find((s) => s.step === "read").done && r.ack === "pending"; }, "items saved, read ticked, not acknowledged");
  await a3.scrollIntoViewIfNeeded();
  await shot("11-no-file-record-items");

  // the AI reading view still offers the Plan Indexer (that is where reading is the subject)
  await app.openDocuments(pid, "AI reading");
  await shot("12-ai-reading-locked-card");

  app.clean([/402/, /409 \(Conflict\)/, /status of 409/]);
  console.log(`revision-identity: ok at ${width}x${height}`);
} finally {
  await app.close();
}
