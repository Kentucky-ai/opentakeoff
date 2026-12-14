// The revisions UI package (plan 0.7, 1.4, 1.6, 1.7, 3.3, 3.4, 3.5 and the leftovers), driven through the real UI on the
// fictional clinic set (e2e/revision_fixtures.py) in a free, signed-out local app. Nothing here asks the Plan Indexer.
//
//   0.7 / 1.7  plural-correct record summary ("1 document page"); the Compare overlay is a modal dialog (aria-modal,
//              Escape closes it, the dock's Compare opens it, regions reachable with Tab); the gallery says "Add 1" and "paired by
//              hand", and never lists the addendum's narrative page.
//   1.4        Compare from the record ("Compare 1 changed sheet"), the picker row and the Plan set card; a two-point
//              alignment kept with the project is used by Compare ("kept with the project") and warned about before a
//              carry when it is bad; "Use the frame" forgets it; a misaligned pair never says "nothing changed inside".
//   3.4        Revision 2 A5.1: "104 FLOOR VCT-1 → LVT-1 — 416 SF of VCT-1 in room 104" → Re-tag moves the takeoff to a new
//              LVT-1 condition. Addendum 3 A6.1: door 112B added, 106 HW-3 → HW-5, "+1 door · HW-2 +1 · HW-3 −1 · HW-5 +1";
//              the plumbing fixture schedule is named, and its rows are the Plan Indexer's (the paid card).
//   1.6 / 3.3  the Proposal's bid-day checklist; "Addendum 1 acknowledged and included." once acknowledged and priced.
//
// Run (a disposable local server, e.g. the hands-on start_app.sh):
//   OTP_E2E_URL=http://127.0.0.1:8851 OTP_LOCAL_TOKEN=<token> [OTP_REVISION_FX=<dir>] [OTP_REVISION_SHOTS=<dir>] \
//   [OTP_VIEWPORT=1280x800] [OTP_THEME=dark] node e2e/revision-ui.mjs
import assert from "node:assert/strict";
import { connect, fx, sheetId, until } from "./lib/revisionApp.mjs";

const [vw, vh] = (process.env.OTP_VIEWPORT || "1280x800").split("x").map(Number);
const theme = process.env.OTP_THEME === "dark" ? "dark" : "light";
const app = await connect({ viewport: { width: vw, height: vh }, theme });
const tag = `${vw}-${theme}`;
const page = app.page;
const B = "clinic_bid_set.pdf", A1 = "addendum_01.pdf", R2 = "revision_2_full_set.pdf", DB = "door_schedule_bid.pdf", DA = "door_schedule_add3.pdf";
// Addendum 1 A2.1: page_pt = (700, 480) + 9·(x − 60, y)
let ann;
const a21 = (x, y) => [(700 + 9 * (x - 60)) / 2592, (480 + 9 * y) / 1728];

// Documents › Addenda read afresh (a hash-only navigation keeps the mounted panel and its old list)
async function addendaAfresh(pid) {
  await page.goto(`${app.base}/`);
  await app.openAddenda(pid);
}

async function openCompareFromRecord(rec) {
  const card = page.locator(`[data-addendum="${rec.id}"]`);
  await card.locator("[data-compare-record]").click();
  const ov = page.getByRole("dialog", { name: "Compare revisions" });
  await ov.locator("[data-testid=rv-headline]").waitFor({ timeout: 120000 });
  return ov;
}

try {
  const pid = await app.createProject(`Maple Street Clinic — revisions UI ${tag}`, [fx(B), fx(DB)]);
  await app.upload(pid, [fx(A1), fx(R2), fx(DA)]);
  await app.scaleAPI(pid, [sheetId(B, 2), sheetId(B, 3), sheetId(A1, 2)]);

  // ── Addendum 1, recorded and paired in the UI ──
  await app.openAddenda(pid);
  const add1 = await app.recordUI(pid, { number: 1, date: "2026-11-16", files: [A1] });
  await page.locator(`[data-addendum="${add1.id}"] [data-sheet-picker]`).waitFor();
  await app.pairUI(sheetId(A1, 2), sheetId(B, 3));
  const card1 = page.locator(`[data-addendum="${add1.id}"]`);
  const summary = await card1.locator("[data-summary]").innerText();
  assert.doesNotMatch(summary, /\b1 (pages|document pages|supersede nothing)\b/, summary);
  assert.match(summary, /1 document page\b/, summary);
  assert.match(await card1.locator("[data-compare-record]").innerText(), /Compare 1 changed sheet$/);
  assert.equal(await card1.locator("[data-compare-pair]").count(), 1, "Compare on the paired picker row");
  await app.shot(`${tag}-01-addendum-1-paired`);

  // ── a draw on the replaced bid A2.1 with no condition picked, then "Don't draw": nothing saved, no empty "Area 1" ──
  await app.openSheet(pid, sheetId(B, 3));
  await page.locator("[data-superseded-sheet]").first().waitFor({ timeout: 90000 });   // the lineage is known
  await page.waitForTimeout(1500);
  await page.getByRole("button", { name: /^Rect/ }).first().click();
  const cbox = await page.locator("canvas").first().boundingBox();
  const cx = cbox.x + cbox.width * 0.45, cy = cbox.y + cbox.height * 0.45;
  await page.mouse.move(cx, cy); await page.mouse.down(); await page.mouse.move(cx + 120, cy + 80, { steps: 6 }); await page.mouse.up();
  const ask = page.getByRole("dialog").filter({ hasText: "Draw here?" });
  await ask.waitFor({ timeout: 30000 });
  await ask.getByRole("button", { name: "Don't draw" }).click();
  await page.getByText("No conditions yet").first().waitFor({ timeout: 20000 });
  await app.shot(`${tag}-01b-dont-draw-no-empty-condition`);
  await page.waitForTimeout(2500);
  ann = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
  assert.deepEqual([(ann.conditions || []).length, (ann.shapes || []).length], [0, 0], "nothing saved after Don't draw");
  await app.openAddenda(pid);

  // the takeoff in room 104 on the current A2.1 (Addendum 1): 416 SF of VCT-1
  ann = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
  await app.ok("put", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev,
    conditions: [{ id: "vct", name: "VCT-1", finish_tag: "VCT-1", measure_role: "floor_area" }],
    shapes: [{ id: "exam104", sheet_id: sheetId(A1, 2), condition_id: "vct", measure_role: "floor_area",
      verts_norm: [a21(60, 0), a21(86, 0), a21(86, 16), a21(60, 16)], origin: { method: "human", reviewed: true } }] });

  // ── Compare from the record: a modal dialog, Escape closes it, the dock's Compare button opens it ──
  let ov = await openCompareFromRecord(add1);
  assert.equal(await ov.getAttribute("aria-modal"), "true");
  assert.equal(await ov.locator("[role=tabpanel]#rvo-panel-regions").count(), 1, "the Changes tab is a tabpanel");
  assert.ok(await ov.locator("[data-region]").first().getAttribute("tabindex") === "0", "a region box takes focus");
  assert.ok(await page.evaluate(() => !!document.activeElement?.closest(".rvo-root")), "focus moved into the dialog");
  await app.shot(`${tag}-02-compare-from-record`);
  await page.keyboard.press("Escape");
  await ov.waitFor({ state: "detached" });
  await page.locator("[data-guide=revision-compare]").first().click();   // Shift+C stays Count (the shortcuts sheet)
  ov = page.getByRole("dialog", { name: "Compare revisions" });
  await ov.locator("[data-testid=rv-headline]").waitFor({ timeout: 120000 });
  await page.keyboard.press("Escape");
  await ov.waitFor({ state: "detached" });

  // ── the gallery: "Add 1", "paired by hand", no narrative page ──
  await app.sheetsButton().click();
  const chip = page.locator('[data-chip="page-rev"]').first();
  await chip.waitFor({ timeout: 60000 });
  assert.equal((await chip.innerText()).trim(), "Add 1");
  assert.match(await chip.getAttribute("title"), /paired by hand/);
  const sheetsList = await app.ok("get", `/api/projects/${pid}/canvas/sheets`);
  assert.equal(sheetsList.page_revisions[A1]?.status, "document", "the narrative page is a document page");
  assert.equal(await page.locator(`[title="${A1}"], [data-sheet-key="${A1}"]`).count(), 0, "no gallery card for the narrative");
  await app.shot(`${tag}-03-gallery-add1`);

  // ── Plan set card Compare (Documents) ──
  await app.openDocuments(pid, "Plan set");
  const cardCompare = page.locator("[data-compare-card]").first();
  await cardCompare.waitFor({ timeout: 90000 });
  await cardCompare.scrollIntoViewIfNeeded();
  await app.shot(`${tag}-04-plan-set-compare`);

  // ── Revision 2 (A5.1) and Addendum 3 (A6.1): schedule changes ──
  const r2 = (await app.ok("post", `/api/projects/${pid}/addenda`, { files: [R2], kind: "revision", number: "2", date: "2027-01-11" })).recorded;
  await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: sheetId(R2, 5), revises: sheetId(B, 4) });
  const a3 = (await app.ok("post", `/api/projects/${pid}/addenda`, { files: [DA], kind: "addendum", number: "3", date: "2026-12-07" })).recorded;
  await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: DA, revises: DB });
  await addendaAfresh(pid);
  const card2 = page.locator(`[data-addendum="${r2.id}"] [data-schedule-changes]`);
  const row104 = card2.locator('[data-schedule-row="104 FLOOR"]');
  await row104.waitFor({ timeout: 180000 });
  assert.match(await row104.innerText(), /104 FLOOR VCT-1 → LVT-1 — 416 SF of VCT-1 in room 104/);
  assert.match(await card2.locator('[data-schedule-row="111"]').innerText(), /Row 111 added · .*FLOOR SC-1/);
  await card2.scrollIntoViewIfNeeded();
  await app.shot(`${tag}-05-rev2-room-finish-change`);
  await row104.locator("[data-retag]").click();
  await card2.locator("[data-retag-note]").waitFor({ timeout: 60000 });
  assert.match(await card2.locator("[data-retag-note]").innerText(), /Moved 416 SF in room 104 from VCT-1 to LVT-1/);
  await until(async () => (await card2.locator("[data-retag]").count()) === 0, "the re-tag done", 60000);
  assert.match(await row104.innerText(), /no VCT-1 takeoff left in room 104/);
  ann = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
  const moved = ann.shapes.find((s) => s.id === "exam104");
  assert.equal(ann.conditions.find((c) => c.id === moved.condition_id)?.finish_tag, "LVT-1", "the takeoff is on LVT-1");
  await app.shot(`${tag}-06-rev2-retagged`);

  const card3 = page.locator(`[data-addendum="${a3.id}"] [data-schedule-changes]`);
  await card3.locator('[data-schedule="door"]').waitFor({ timeout: 180000 });
  const doorText = await card3.locator('[data-schedule="door"]').innerText();
  assert.match(doorText, /Door 112B added/);
  assert.match(doorText, /Door 106 HDW SET HW-3 → HW-5/);
  assert.match(doorText, /Door 103 WIDTH 3'-0" → 3'-6"/);
  assert.match(await card3.locator("[data-door-follow]").innerText(), /\+1 door · HW-2 \+1 · HW-3 −1 · HW-5 \+1/);
  assert.match(await card3.locator("[data-schedule-other]").innerText(), /PLUMBING FIXTURE SCHEDULE: 1 row changed/);
  await card3.locator("[data-read-other]").click();
  await card3.locator("[data-schedule-other]").getByText(/Plan Indexer/).last().waitFor({ timeout: 30000 });
  await card3.scrollIntoViewIfNeeded();
  await app.shot(`${tag}-07-add3-door-schedule-paid-other`);

  // ── a bad two-point alignment kept with the project: warned before a carry, said in Compare, forgotten ──
  await app.ok("put", `/api/projects/${pid}/sheet-pairs/alignment`, { base: sheetId(B, 3), incoming: sheetId(A1, 2),
    dx: 900, dy: 500, scale: 1, rotation: 0, method: "manual" });
  await addendaAfresh(pid);
  await page.locator(`[data-addendum="${add1.id}"]`).getByRole("button", { name: "Carry takeoffs forward" }).click();
  const warn = page.locator(`[data-addendum="${add1.id}"] [data-carry-warning]`);
  await warn.waitFor({ timeout: 120000 });
  assert.match(await warn.innerText(), /1 pair may be misaligned/);
  await app.shot(`${tag}-08-carry-warning`);
  await warn.getByRole("button", { name: "Cancel" }).click();
  ov = await openCompareFromRecord(add1);
  await ov.locator("[data-testid=rv-saved-alignment]").waitFor({ timeout: 60000 });
  await ov.locator("[data-testid=rv-misaligned]").waitFor();
  const hints = await ov.locator("[data-hint-text]").allInnerTexts();
  assert.ok(!hints.some((t) => /nothing changed inside/.test(t)), hints.join(" | "));
  await app.shot(`${tag}-09-compare-saved-misaligned`);
  await ov.locator("[data-testid=rv-use-frame]").click();
  await until(async () => (await ov.locator("[data-testid=rv-saved-alignment]").count()) === 0 && (await ov.locator("[data-testid=rv-misaligned]").count()) === 0,
    "the frame alignment again", 120000);
  const proj = await app.ok("get", `/api/projects/${pid}`);
  assert.ok(!(proj.pair_alignments || {})[`${sheetId(B, 3)}|${sheetId(A1, 2)}`], "the alignment is forgotten");
  await page.keyboard.press("Escape");

  // ── the Proposal: bid-day checklist, and the sentence once acknowledged and priced ──
  await page.goto(`${app.base}/projects/${pid}#proposal/compose/addenda`);
  const check = page.locator("[data-bid-day-checklist]");
  await check.waitFor({ timeout: 60000 });
  assert.equal(await check.locator('[data-check="acknowledged"]').getAttribute("data-ok"), "0");
  await check.scrollIntoViewIfNeeded();
  await app.shot(`${tag}-10-bid-day-checklist`);
  for (const r of [add1, a3]) {
    await app.ok("post", `/api/projects/${pid}/addenda/${r.id}/acknowledge`, { acknowledged: true });
    await app.ok("post", `/api/projects/${pid}/addenda/${r.id}/money-state`, { money_state: "no_cost_impact" });
  }
  const html = await (await app.context.request.get(`${app.base}/api/projects/${pid}/proposal?format=html&draft=1`)).text();
  assert.match(html, /Addenda 1 and 3 acknowledged and included\./);
  await page.reload();
  await check.waitFor({ timeout: 60000 });
  assert.equal(await check.locator('[data-check="acknowledged"]').getAttribute("data-ok"), "0", "Revision 2 is still not acknowledged");
  assert.match(await check.locator('[data-check="acknowledged"]').innerText(), /Revision 2/);
  await check.scrollIntoViewIfNeeded();
  await app.shot(`${tag}-11-bid-day-checklist-after`);

  app.clean([/status of 402/, /402 \(Payment Required\)/]);
  console.log(`revision-ui ${tag}: ok`);
} finally {
  await app.close();
}
