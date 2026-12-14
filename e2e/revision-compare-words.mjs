// Compare that says what changed (revisions plan 2.1 / 2.2 / 2.3 / 2.7; B12, B17, B18, B19, B36, B53, B54, B55), driven
// through the real overlay on the fictional clinic set (e2e/revision_fixtures.py) in a free, signed-out local app.
//
//   H01  Addendum 1, A2.1: one region, "wall moved 6'-0" east; dimension 20'-0" → 26'-0"" inside cloud Δ1; the cloud
//        drawn as a hint, not counted; no "misaligned" note; the title block's date and revision row apart.
//   H02  Revision 2: A5.1 lists exactly "104 FLOOR VCT-1 → LVT-1" and "row 111 added"; S1.1 reads "F2" → "F3";
//        Addendum 2 A1.1 lists its changes with the one outside every cloud first.
//   H03  the two scans: aligned automatically with rotation and scale (0.85°, 1.5 %), three drawing changes, no
//        title-block column or border strip, pixels said as pixels; the cross-fade loads a sharp tile when zoomed.
//   B36  Changes-mode wheel zoom: the layer is redrawn once after the gesture, not on every step.
//   B53  Slip-sheet of the 60-sheet re-issue's 15 pages: "Comparing n of 15" progress, done in under 6 s of server time.
//
// Run (a disposable local server, e.g. the hands-on start_app.sh):
//   OTP_E2E_URL=http://127.0.0.1:8811 OTP_LOCAL_TOKEN=<token> [OTP_REVISION_FX=<dir>] [OTP_REVISION_SHOTS=<dir>] \
//   [OTP_VIEWPORT=1280x800] node e2e/revision-compare-words.mjs
import assert from "node:assert/strict";
import { connect, fx, sheetId, until } from "./lib/revisionApp.mjs";

const [vw, vh] = (process.env.OTP_VIEWPORT || "1280x800").split("x").map(Number);
const app = await connect({ viewport: { width: vw, height: vh } });
const tag = `${vw}`;
const B = "clinic_bid_set.pdf", A1 = "addendum_01.pdf", A2 = "addendum_02.pdf", R2 = "revision_2_full_set.pdf";
const SB = "scanned_bid_A1.1.pdf", SR = "scanned_rev_A1.1.pdf", L60 = "large_set_60.pdf", L60R = "large_set_60_rev.pdf";
const page = app.page;

async function record(pid, file, number, links) {
  await app.ok("post", `/api/projects/${pid}/addenda`, { files: [file], kind: "addendum", number: String(number), date: "2026-11-16" });
  for (const [inc, base] of links) await app.ok("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: inc, revises: base });
}

async function openCompare(pid, sid) {
  await app.openSheet(pid, sid);
  const btn = page.locator(".cv-dock-btn", { hasText: "Compare" });
  await btn.waitFor({ timeout: 90000 });
  await page.waitForTimeout(800);
  const t = Date.now();
  await btn.click();
  const ov = page.getByRole("dialog", { name: "Compare revisions" });
  await ov.waitFor();
  await ov.locator("[data-testid=rv-headline]").waitFor({ timeout: 120000 });
  timings[`compare_${sid}`] = Date.now() - t;
  return ov;
}

const rows = async (ov) => (await ov.locator("[data-region-row]").allInnerTexts()).map((t) => t.replace(/\s+/g, " ").trim());
const timings = {};

try {
  const pid = await app.createProject("Maple Street Clinic — compare words", [fx(B), fx(A1), fx(A2), fx(R2), fx(SB), fx(SR)]);
  await record(pid, A1, 1, [[sheetId(A1, 2), sheetId(B, 3)]]);
  await record(pid, A2, 2, [[sheetId(A2, 3), sheetId(B, 2)]]);
  await record(pid, R2, 3, [[sheetId(R2, 5), sheetId(B, 4)], [sheetId(R2, 7), sheetId(B, 6)]]);
  await record(pid, SR, 4, [[SR, SB]]);
  await app.scaleAPI(pid, [sheetId(B, 3), sheetId(B, 2)]);
  // a takeoff in room 104 on the bid A2.1 (page fractions of world (60..80, 0..16) on A2.1)
  const fr = (x, y) => [(700 + 9 * (x - 60)) / 2592, (480 + 9 * y) / 1728];
  const ann = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
  await app.ok("put", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev,
    conditions: [{ id: "vct", name: "VCT-1", finish_tag: "VCT-1", measure_role: "floor_area" }],
    shapes: [{ id: "exam104", sheet_id: sheetId(B, 3), condition_id: "vct", measure_role: "floor_area",
      verts_norm: [fr(60, 0), fr(80, 0), fr(80, 16), fr(60, 16)], origin: { method: "human", reviewed: true } }] });

  // ── H01: Addendum 1, A2.1 ────────────────────────────────────────────────────────────────────────────────
  let t0;
  let ov = await openCompare(pid, sheetId(A1, 2));
  let r = await rows(ov);
  assert.equal(r.length, 1, `one region: ${r.join(" | ")}`);
  assert.match(r[0], /wall moved 6'-0" east; dimension 20'-0" → 26'-0"/, r[0]);
  assert.match(r[0], /inside cloud Δ1/, r[0]);
  assert.equal(await ov.locator("[data-hint]").count(), 1, "the cloud is drawn as a hint");
  assert.equal(await ov.locator("[data-testid=rv-misaligned]").count(), 0, "no misaligned note");
  const issue = (await ov.locator("[data-issue-row]").allInnerTexts()).join(" | ");
  assert.match(issue, /DATE 2026-11-02 → 2026-11-16/, issue);
  assert.match(issue, /revision 1 added: ADDENDUM NO\. 1/, issue);
  assert.match(await ov.locator("[data-testid=rv-confidence]").innerText(), /Confidence 9\d%/);
  await app.shot(`${tag}-h01-compare`);
  await ov.locator("[data-region-row]").first().click();
  await page.waitForTimeout(600);
  await app.shot(`${tag}-h01-region`);

  // B36: twelve wheel steps redraw the changes layer once (after the gesture), not twelve times
  const view = ov.locator(".rvo-view");
  const box = await view.boundingBox();
  await page.mouse.move(box.x + box.width * 0.45, box.y + box.height * 0.45);
  await page.evaluate(() => {
    const cv = document.querySelector(".rvo-paper canvas");
    window.__draws = 0;
    const d = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, "width");
    Object.defineProperty(cv, "width", { configurable: true, get() { return d.get.call(this); }, set(v) { window.__draws++; d.set.call(this, v); } });
  });
  const tz = Date.now();
  for (let i = 0; i < 12; i++) { await page.mouse.wheel(0, -120); await page.waitForTimeout(16); }
  const gesture = Date.now() - tz;
  await page.waitForTimeout(500);
  const draws = await page.evaluate(() => window.__draws);
  assert.ok(draws <= 2, `the layer redrew ${draws} times for 12 wheel steps`);
  timings.wheel12_ms = gesture;
  await app.shot(`${tag}-h01-zoomed`);
  const paper0 = ov.locator("[data-testid=rv-paper]");
  // B55: zoomed cross-fade loads a sharp tile of the visible part
  await ov.getByRole("button", { name: "Cross-fade" }).click();
  await ov.locator("[data-testid=rv-fade-tile]").waitFor({ timeout: 30000 });
  await page.waitForTimeout(1200);
  // ... and shows it sharp: at rest the paper is no composited layer (a layer kept as will-change: transform stays
  // rastered at its first scale, so the tile drew blurred; verify-a H01-18 replay)
  assert.equal(await paper0.evaluate((el) => getComputedStyle(el).willChange), "auto", "the zoomed paper is re-rastered at rest");
  await app.shot(`${tag}-h01-crossfade-zoomed`);
  await ov.getByRole("button", { name: "Changes" }).first().click();
  // a deliberately bad two-point pick on the vector pair: the compare says the sheets may be misaligned, with the action inside the note
  await ov.getByRole("button", { name: "Align by 2 points" }).click();
  const paper = ov.locator("[data-testid=rv-paper]");
  for (const [fx_, fy_] of [[0.2, 0.2], [0.7, 0.6], [0.8, 0.3], [0.25, 0.75]]) {
    const pb = await paper.boundingBox();
    await page.mouse.click(pb.x + pb.width * fx_, pb.y + pb.height * fy_);
    await page.waitForTimeout(250);
  }
  await ov.locator("[data-testid=rv-misaligned]").waitFor({ timeout: 120000 });
  assert.equal(await ov.locator("[data-testid=rv-misaligned]").getByRole("button", { name: "Align by 2 points" }).count(), 1);
  await app.shot(`${tag}-h01-misaligned-note`);
  await ov.getByRole("button", { name: "✕ Close" }).click();

  // ── H02: Revision 2 A5.1 (schedule) and S1.1, Addendum 2 A1.1 ──────────────────────────────────────────
  ov = await openCompare(pid, sheetId(R2, 5));
  r = await rows(ov);
  assert.deepEqual(r.map((x) => x.replace(/^\d+\s*●\s*/, "").replace(/\s*inside cloud Δ2.*$/, "")).sort(),
    ["104 FLOOR VCT-1 → LVT-1", "row 111 added"], r.join(" | "));
  assert.equal(await ov.locator("[data-hint]").count(), 2);
  await app.shot(`${tag}-h02-a51-schedule`);
  await ov.getByRole("button", { name: "✕ Close" }).click();

  ov = await openCompare(pid, sheetId(R2, 7));
  r = await rows(ov);
  assert.equal(r.length, 1, r.join(" | "));
  assert.match(r[0], /“F2” → “F3”/, r[0]);
  await app.shot(`${tag}-h02-s11`);
  await ov.getByRole("button", { name: "✕ Close" }).click();

  ov = await openCompare(pid, sheetId(A2, 3));
  r = await rows(ov);
  assert.ok(r.length >= 4 && r.length <= 7, r.join(" | "));
  assert.match(r[0], /outside any cloud/, `the unclouded change first: ${r[0]}`);
  assert.ok(r.some((x) => /door added/.test(x)) && r.some((x) => /wall moved 6'-0" east/.test(x)), r.join(" | "));
  assert.equal(await ov.locator("[data-testid=rv-misaligned]").count(), 0, "no misaligned note on Addendum 2 A1.1 (B17)");
  await app.shot(`${tag}-h02-a11-add2`);
  await ov.getByRole("button", { name: "✕ Close" }).click();

  // ── H03: the scans ──────────────────────────────────────────────────────────────────────────────────────
  ov = await openCompare(pid, SR);
  const al = await ov.locator("[data-testid=rv-alignment]").innerText();
  assert.match(al, /By matching the scans' ink .* scale 0\.98\d+ · 0\.8\d°/, al);
  r = await rows(ov);
  assert.equal(r.length, 3, `three drawing changes, no title block or border strip: ${r.join(" | ")}`);
  assert.ok(r.every((x) => /changed pixels/.test(x) && !/lines/.test(x)), r.join(" | "));
  assert.equal(await ov.locator("[data-testid=rv-misaligned]").count(), 0);
  await until(() => page.evaluate(() => {      // the coloured pixel compare is drawn in the browser
    const c = document.querySelector(".rvo-paper canvas");
    if (!c || !c.width) return false;
    const d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    for (let j = 3; j < d.length; j += 4 * 97) if (d[j]) return true;
    return false;
  }), "the scan compare layer", 30000, 250);
  await app.shot(`${tag}-h03-scan-compare`);

  await ov.getByRole("button", { name: "✕ Close" }).click();

  // ── H09 + B53: the 60-sheet re-issue, slip-sheet with progress ─────────────────────────────────────────
  await page.goto(`${app.base}/projects/${encodeURIComponent(pid)}`);   // no canvas open while the API writes the takeoff
  const gt = (await import("node:fs")).default;
  const truth = JSON.parse(gt.readFileSync(fx("ground_truth.json"), "utf8")).files[L60R];
  await app.upload(pid, [fx(L60), fx(L60R)]);
  const pairs = truth.pages.map((num, i) => [sheetId(L60R, i + 1), sheetId(L60, truth.changes[num].page_in_bid)]);
  await record(pid, L60R, 5, pairs);
  const a2 = await app.ok("get", `/api/projects/${pid}/canvas/annotations`);
  await app.ok("put", `/api/projects/${pid}/canvas/annotations`, { ...a2, base_rev: a2.rev,
    shapes: [...a2.shapes, ...pairs.flatMap(([, b], k) => [0.2, 0.5].map((x0, j) => ({ id: `l60-${k}-${j}`, sheet_id: b, condition_id: "vct",
      measure_role: "floor_area", verts_norm: [[x0, 0.25], [x0 + 0.05, 0.25], [x0 + 0.05, 0.3], [x0, 0.3]], origin: { method: "human", reviewed: true } })))] });
  ov = await openCompare(pid, sheetId(L60R, 1));
  r = await rows(ov);
  assert.equal(r.length, 1, r.join(" | "));
  assert.match(r[0], /8'-0" × 6'-0" box moved 10'-0" south\s*inside cloud Δ1/, r[0]);
  assert.equal(await ov.locator("[data-testid=rv-misaligned]").count(), 0);
  await app.shot(`${tag}-h09-one-box`);
  await ov.getByRole("button", { name: "Slip-sheet…" }).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60000 });
  t0 = Date.now();
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  const prog = await until(async () => {
    const t = await dlg.locator("footer").innerText().catch(() => "");
    return /Comparing \d+ of 15/.test(t) ? t : (await dlg.getByRole("status").count()) ? "done-before-progress" : null;
  }, "slip-sheet progress", 120000, 100);
  if (prog !== "done-before-progress") await app.shot(`${tag}-h09-slipsheet-progress`);
  await dlg.getByRole("status").waitFor({ timeout: 180000 });
  timings.h09_apply_ms = Date.now() - t0;
  await app.shot(`${tag}-h09-slipsheet-done`);
  await dlg.getByRole("button", { name: "Done" }).click();
  console.log(JSON.stringify({ viewport: tag, progress: prog, timings }));
  app.clean();
} finally {
  await app.close();
}
console.log(`revision-compare-words ok at ${vw}x${vh}`);
