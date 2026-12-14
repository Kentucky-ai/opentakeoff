// Carrying takeoff across revisions, in a real browser, free and signed out (research plan 0.4, 0.5, 0.8, 1.8, 2.4,
// 2.5, 2.6, 2.8) on the fictional Maple Street Clinic set (e2e/revision_fixtures.py; ground truth in ground_truth.json).
//
// What it pins, each against the fixture's ground truth:
//  * re-fit (2.6): Addendum 1 moves the 104/105 wall 6 ft east; the carried 104 and 105 follow it (416 SF and 224 SF
//    within 1 %, state "re-fitted"), 108 moves unchanged; the Slip-sheet says so in words; Check after revision reads
//    "416 SF (was 320)"; the Delta ledger is per condition with fit chips;
//  * no false double counts and no "AI draft" after the carry (0.4); the Revisions compare "Before Addendum 1" →
//    current shows no change while nothing is kept (0.5); the carried scale is confirmed (0.8): the Scale chip is not
//    amber and the canvas saves its quantities;
//  * Ctrl+Z on the canvas takes a carry back exactly (the record and pairing stay), Ctrl+Y carries again (1.8);
//  * chains (2.4): Addendum 2 re-issues A2.1 again; the carry reaches 104/105 still counting on the bid sheet and
//    no suggestion is left on the superseded Addendum 1 page; 109 splits (270 SF) and the new room 111 (270 SF) is
//    proposed;
//  * possible new items (2.5, B15): Addendum 2 E1.1 adds 4 type A and 2 type B fixtures nobody counted: "6 possible new
//    items" and no check mark on FIX-A / FIX-B;
//  * the whole-addendum compare report (2.8): 3 changed sheets and 1 new sheet, tiles kept on the record after reload.
//
// Run (e2e/README.md "Revisions and addenda"):
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_LOCAL_TOKEN=<token> [OTP_E2E_WIDTH=1280 OTP_E2E_HEIGHT=800]
//   [OTP_REVISION_FX=<dir from e2e/revision_fixtures.py>] [OTP_REVISION_SHOTS=<dir>] node e2e/revision-carry.mjs
import assert from "node:assert/strict";
import { connect, fx, sheetId, until, UPP_EIGHTH } from "./lib/revisionApp.mjs";

const W = Number(process.env.OTP_E2E_WIDTH || 1280), H = Number(process.env.OTP_E2E_HEIGHT || 800);
const BID = "clinic_bid_set.pdf", ADD1 = "addendum_01.pdf", ADD2 = "addendum_02.pdf";
const PW = 2592, PH = 1728;
const a1 = (x, y) => [(600 + 9 * x) / PW, (520 + 9 * y) / PH];          // A1.1 / E1.1 world feet → page fraction
const a2 = (x, y) => [(700 + 9 * (x - 60)) / PW, (480 + 9 * y) / PH];   // A2.1 world feet → page fraction
const rect = (f, x0, y0, x1, y1) => [f(x0, y0), f(x1, y0), f(x1, y1), f(x0, y1)];
const near = (a, b, pct = 1) => a != null && Math.abs(a - b) <= (b * pct) / 100;
const A21 = sheetId(BID, 3), A11 = sheetId(BID, 2), E11 = sheetId(BID, 5);
const ADD1_A21 = sheetId(ADD1, 2), ADD2_A21 = sheetId(ADD2, 2), ADD2_A11 = sheetId(ADD2, 3), ADD2_E11 = sheetId(ADD2, 4), ADD2_A22 = sheetId(ADD2, 5);

const app = await connect({ viewport: { width: W, height: H } });
const page = app.page;
const t0 = Date.now();
const step = (s) => console.log(`  ${((Date.now() - t0) / 1000).toFixed(1)}s  ${s}`);
const ann = (pid) => app.ok("get", `/api/projects/${pid}/canvas/annotations`);
const sug = (a, id) => a.shapes.find((s) => s.origin?.reviewed === false && s.origin?.replaces_shape_id === id);
const counted = (a) => Math.round(a.shapes.filter((s) => s.origin?.reviewed !== false && s.measure_role === "floor_area")
  .reduce((t, s) => t + (s.computed?.area_sf || 0), 0) * 100) / 100;

try {
  // ── a bid set with takeoff on A2.1, A1.1 and E1.1 (fictional), scaled 1/8" and confirmed ──────────────────────
  const pid = await app.createProject("Maple Street Clinic — carry", [fx(BID)]);
  const base = await ann(pid);
  const shapes = [
    { id: "r104", sheet_id: A21, label: "104", measure_role: "floor_area", condition_id: "vct", verts_norm: rect(a2, 60, 0, 80, 16) },
    { id: "r105", sheet_id: A21, label: "105", measure_role: "floor_area", condition_id: "vct", verts_norm: rect(a2, 80, 0, 100, 16) },
    { id: "r108", sheet_id: A21, label: "108", measure_role: "floor_area", condition_id: "vct", verts_norm: rect(a2, 60, 22, 90, 40) },
    { id: "r109", sheet_id: A11, label: "109", measure_role: "floor_area", condition_id: "vct", verts_norm: rect(a1, 90, 22, 120, 40) },
    ...[[22.5, 11], [7.5, 5], [94, 27]].map(([x, y], i) => ({ id: `fa${i}`, sheet_id: E11, measure_role: "count", condition_id: "fixa", verts_norm: [a1(x, y)] })),
    ...[[5, 19], [15, 19]].map(([x, y], i) => ({ id: `fb${i}`, sheet_id: E11, measure_role: "count", condition_id: "fixb", verts_norm: [a1(x, y)] })),
  ].map((s) => ({ ...s, origin: { method: "human", reviewed: true } }));
  await app.ok("put", `/api/projects/${pid}/canvas/annotations`, { ...base, base_rev: base.rev,
    sheets: [A21, A11, E11].map((sheet_id) => ({ sheet_id, units_per_px: UPP_EIGHTH, scale_label: "1/8\" = 1'-0\"",
      scale_origin: { actor: "Local estimator", confirmed: true, method: "standard_select", ts: new Date().toISOString() } })),
    conditions: [{ id: "vct", name: "VCT-1", finish_tag: "VCT-1", measure_role: "floor_area" },
      { id: "fixa", name: "FIX-A", finish_tag: "FIX-A", measure_role: "count" }, { id: "fixb", name: "FIX-B", finish_tag: "FIX-B", measure_role: "count" }],
    shapes });
  const before = counted(await ann(pid));
  assert.ok(near(before, 320 + 320 + 540 + 540, 0.1), `bid takeoff ${before}`);
  step(`project ${pid}: ${before} SF of VCT-1 on the bid set`);

  // ── Addendum 1: record (UI), pair (API — the picker is free-addenda.mjs), carry in the Addenda panel ──────────
  await app.upload(pid, [fx(ADD1)]);
  await app.openAddenda(pid);
  const rec1 = await app.recordUI(pid, { number: 1, date: "2026-11-16", files: [ADD1] });
  await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: ADD1_A21, revises: A21 });
  await app.openAddenda(pid);
  await page.locator(`[data-addendum="${rec1.id}"]`).getByRole("button", { name: "Carry takeoffs forward" }).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60000 });
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg.getByTestId("carry-summary").waitFor({ timeout: 120000 });
  const summary = await dlg.getByTestId("carry-summary").innerText();
  assert.match(summary, /1 moved unchanged · 2 re-fitted/, summary);
  await app.shot("carry-add1-refitted");
  await dlg.getByRole("button", { name: "Done" }).click();
  let a = await ann(pid);
  assert.equal(sug(a, "r104").origin.refit.state, "refit");
  assert.ok(near(sug(a, "r104").computed.area_sf, 416) && near(sug(a, "r105").computed.area_sf, 224),
    `104 ${sug(a, "r104").computed.area_sf} / 105 ${sug(a, "r105").computed.area_sf} (truth 416 / 224)`);
  assert.equal(a.shapes.find((s) => s.id === "r108").sheet_id, ADD1_A21, "108 moved unchanged");
  assert.equal(counted(a), before, "nothing counts differently until a suggestion is kept");
  assert.equal(a.sheets.find((s) => s.sheet_id === ADD1_A21).scale_origin.confirmed, true, "the person's carry confirmed the scale (B03)");
  step(`Addendum 1 carried: ${summary}`);

  // ── the canvas: Compare › Check after revision and Delta ledger; no double counts, no AI draft, scale chip ──────
  await app.openSheet(pid, ADD1_A21);
  await page.waitForTimeout(2500);
  assert.equal(await page.locator('[data-tour="canvas-scale"]').getAttribute("data-confirmed"), "true", "the Scale chip is not amber");
  // B57: with "Review N" in the bar, the bar still fits: nothing scrolls off, the notifications stay on screen
  const bar = await page.locator("[data-topbar]").first().evaluate((el) => ({ sw: el.scrollWidth, cw: el.clientWidth, right: el.getBoundingClientRect().right }));
  assert.ok(bar.sw <= bar.cw + 1 && bar.right <= W + 1, `the canvas top bar overflows: ${JSON.stringify(bar)}`);
  assert.equal(await page.getByText(/possible double count/i).count(), 0, "no double-count chip after a carry (B20)");
  assert.ok(!(await page.content()).includes("AI draft"), "no AI draft label (B20)");
  await page.locator(".cv-dock-btn", { hasText: "Compare" }).click();
  const overlay = page.getByRole("dialog", { name: "Compare revisions" });
  await overlay.waitFor();
  await overlay.locator('[data-fit="refit"]').first().waitFor({ timeout: 90000 });
  const checkRows = await overlay.locator('li[data-fit="refit"]').allInnerTexts();
  assert.ok(checkRows.some((t) => /416 SF \(was 320\)/.test(t)) && checkRows.some((t) => /224 SF \(was 320\)/.test(t)), checkRows.join(" | "));
  // 104 and 105 still count on the bid A2.1 (their suggestions wait): Compare offers to carry the 2 the slip-sheet would (B52)
  await until(async () => /Moves\s+2\s+takeoffs/.test(await overlay.innerText()), "Compare counts what the slip-sheet carries (B52)", 60000);
  await app.shot("compare-check-after-revision");
  await overlay.getByTestId("rv-ledger-tab").click();
  const ledger = overlay.getByTestId("rv-ledger");
  await ledger.locator('tr[data-condition="VCT-1"]').waitFor({ timeout: 30000 });
  assert.ok(await ledger.locator('.rvo-fit[data-fit="refit"]').count() >= 2, "fit chips on the ledger lines");
  await app.shot("ledger-per-condition");
  await overlay.getByRole("button", { name: /Close/ }).first().click().catch(() => page.keyboard.press("Escape"));

  // ── 0.5: Revisions "Before Addendum 1" vs current: no change while nothing is kept (B11) ───────────────────────
  await page.getByRole("button", { name: "More", exact: true }).first().click();
  await page.getByRole("menuitem", { name: /^Revisions/ }).first().click();
  const row = page.locator("tr", { hasText: "Before Addendum 1" }).first();
  await row.waitFor({ timeout: 30000 });
  await row.getByRole("button", { name: "Compare with current" }).click();
  await page.getByText(/Identical takeoffs/).waitFor({ timeout: 30000 });
  await app.shot("revisions-before-addendum-identical");
  await page.getByRole("button", { name: "✕ Close" }).first().click();
  step("canvas: re-fit shown, no double counts, Revisions identical");

  // ── 1.8: a carry from the canvas is one Ctrl+Z ───────────────────────────────────────────────────────────────
  const snapshot = await ann(pid);
  const geom = (d) => JSON.stringify(d.shapes.map((s) => [s.id, s.sheet_id, s.verts_norm, s.computed?.area_sf ?? null]).sort());
  // undo the Addenda-panel carry through the API (its dialog is gone), then carry from the canvas's Compare
  await app.ok("post", `/api/projects/${pid}/canvas/slip-sheet/undo`, { carry_id: a.slip_sheets?.at(-1)?.carry_id
    || a.shapes.find((s) => s.origin?.carried)?.origin.carried.carry_id });
  const bare = await ann(pid);
  assert.equal(bare.shapes.filter((s) => s.origin?.reviewed === false).length, 0);
  await app.openSheet(pid, ADD1_A21);
  await page.waitForTimeout(2500);
  await page.locator(".cv-dock-btn", { hasText: "Compare" }).click();
  await overlay.waitFor();
  await overlay.getByRole("button", { name: "Slip-sheet…" }).click();
  const dlg2 = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg2.locator("table").waitFor({ timeout: 60000 });
  await dlg2.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg2.getByTestId("carry-summary").waitFor({ timeout: 120000 });
  await page.waitForTimeout(1500);
  // the carry's own summary says the scale was carried: no "Scale changed" warning follows it (verify-a, H01-11)
  assert.equal(await page.getByText(/^Scale changed — no takeoff on this sheet moved/).count(), 0, "no Scale changed toast after a carry");
  await dlg2.getByRole("button", { name: "Done" }).click();
  await until(async () => (await ann(pid)).shapes.some((s) => s.origin?.reviewed === false), "the canvas carry", 30000);
  await overlay.getByRole("button", { name: /Close/ }).first().click().catch(() => page.keyboard.press("Escape"));
  await page.waitForTimeout(1500);
  await page.locator("canvas").first().click({ position: { x: 20, y: 20 } }).catch(() => {});
  await page.keyboard.press("Control+z");
  await until(async () => !(await ann(pid)).shapes.some((s) => s.origin?.reviewed === false), "Ctrl+Z takes the carry back", 30000);
  assert.equal(geom(await ann(pid)), geom(bare), "geometry is exactly what it was before the carry");
  assert.ok((await app.ok("get", `/api/projects/${pid}/addenda`)).addenda.find((r) => r.id === rec1.id).pages.some((p) => p.revises === A21),
    "the record and its pairing stay");
  await page.getByText(/Undid the carry/).first().waitFor({ timeout: 15000 });
  await page.waitForTimeout(6000);                    // the open canvas folds the undo in and saves: nothing comes back
  assert.equal((await ann(pid)).shapes.filter((s) => s.origin?.reviewed === false).length, 0, "the canvas did not save the suggestions back");
  await app.shot("ctrl-z-undid-the-carry");
  await page.keyboard.press("Control+y");
  await until(async () => (await ann(pid)).shapes.some((s) => s.origin?.reviewed === false), "Ctrl+Y carries again", 60000);
  void snapshot;
  step("Ctrl+Z / Ctrl+Y take the carry back and redo it");

  // ── 2.4: Addendum 2 re-issues A2.1 again: the chain carry, the split, the new room ──────────────────────────
  await app.upload(pid, [fx(ADD2)]);
  await app.openAddenda(pid);
  const rec2 = await app.recordUI(pid, { number: 2, date: "2026-11-30", files: [ADD2] });
  for (const [inc, rev] of [[ADD2_A21, ADD1_A21], [ADD2_A11, A11], [ADD2_E11, E11]]) {
    await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: inc, revises: rev });
  }
  await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: ADD2_A22, mark_new: true });
  await app.openAddenda(pid);
  await page.locator(`[data-addendum="${rec2.id}"]`).getByRole("button", { name: "Carry takeoffs forward" }).click();
  const dlg3 = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg3.locator("table").waitFor({ timeout: 60000 });
  await dlg3.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg3.getByTestId("carry-summary").waitFor({ timeout: 180000 });
  const summary2 = await dlg3.getByTestId("carry-summary").innerText();
  await app.shot("carry-add2-chain-split");
  await dlg3.getByRole("button", { name: "Done" }).click();
  a = await ann(pid);
  const pend = a.shapes.filter((s) => s.origin?.reviewed === false);
  assert.ok(!pend.some((s) => [ADD1_A21, A21].includes(s.sheet_id)), "no suggestion left on a superseded page (B05)");
  assert.ok(near(sug(a, "r104").computed.area_sf, 416) && sug(a, "r104").sheet_id === ADD2_A21, "104 reached Addendum 2's A2.1");
  assert.ok(near(sug(a, "r109").computed.area_sf, 270), `109 split: ${sug(a, "r109").computed.area_sf} (truth 270)`);
  const r111 = pend.find((s) => s.origin?.refit?.state === "new");
  assert.ok(r111 && r111.label === "111" && near(r111.computed.area_sf, 270), "the new room 111 is proposed at 270 SF");
  assert.match(summary2, /1 new room/, summary2);
  step(`Addendum 2 carried: ${summary2}`);

  // ── possible new items on E1.1 (B15) ──────────────────────────────────────────────────────────────────────
  await app.openSheet(pid, ADD2_E11);
  await page.waitForTimeout(2500);
  await page.locator(".cv-dock-btn", { hasText: "Compare" }).click();
  await overlay.waitFor();
  await overlay.getByTestId("rv-ledger-tab").click();
  await overlay.getByTestId("rv-possible-new").first().waitFor({ timeout: 90000 });
  const pn = (await overlay.getByTestId("rv-possible-new").allInnerTexts()).join(" | ");
  const nums = [...pn.matchAll(/(\d+) possible new items?/g)].reduce((t, m) => t + Number(m[1]), 0);
  assert.equal(nums, 6, `6 possible new items (4 type A, 2 type B): ${pn}`);
  for (const c of ["FIX-A", "FIX-B"]) {
    assert.equal((await overlay.locator(`tr[data-condition="${c}"] td`).last().innerText()).trim(), "⚠", `${c} has no check mark`);
  }
  await app.shot("ledger-possible-new-items");
  await overlay.getByRole("button", { name: /Close/ }).first().click().catch(() => page.keyboard.press("Escape"));

  // ── 2.8: the whole-addendum compare report, kept on the record ─────────────────────────────────────────────
  await app.openAddenda(pid);
  const card = page.locator(`[data-addendum="${rec2.id}"]`).getByTestId("addendum-compare-report");
  await card.scrollIntoViewIfNeeded();
  await card.getByTestId("addendum-compare-run").click();
  await card.getByTestId("addendum-compare-summary").waitFor({ timeout: 180000 });
  assert.match(await card.getByTestId("addendum-compare-summary").innerText(), /3 of 3 sheets changed.*1 new sheet\b/s);
  await card.scrollIntoViewIfNeeded();
  await app.shot("compare-report-tiles");
  await page.reload();
  await app.openAddenda(pid);
  const tiles = page.locator(`[data-addendum="${rec2.id}"] .adr-tile`);
  await tiles.first().waitFor({ timeout: 30000 });
  assert.equal(await tiles.count(), 3, "three saved tiles after a reload");
  const dl = page.waitForEvent("download", { timeout: 120000 });
  await page.locator(`[data-addendum="${rec2.id}"]`).getByTestId("addendum-compare-pdf").click();
  const file = await dl;
  assert.match(file.suggestedFilename(), /compare report\.pdf$/);
  await page.locator(`[data-addendum="${rec2.id}"] .adr-tiles`).scrollIntoViewIfNeeded();
  await app.shot("compare-report-tiles-after-reload");
  step("compare report: 3 changed + 1 new, tiles kept, PDF exported");

  app.clean([/favicon/]);
  console.log(`revision-carry: ok at ${W}x${H} (project ${pid}) in ${((Date.now() - t0) / 1000).toFixed(1)} s; shots in ${app.shots || "(none)"}`);
} finally {
  await app.close();
}
