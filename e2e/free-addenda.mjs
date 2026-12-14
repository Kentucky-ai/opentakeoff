// The addendum flow, FREE and by hand: no account, no Plan Indexer (owner, 2026-11-21). A signed-out local app, synthetic
// PDFs (e2e/revision-fixtures.py), a real browser, light and dark, at the width you give it (1280 and 1600 are the two
// checked: below ~1450 px the canvas header hides the word "Sheets", so the button is found by its aria-label/test id).
//
//   python e2e/revision-fixtures.py /tmp/rev-fx
//   OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 OTP_LOCAL_TOKEN=<token> ... python backend/local_server.py --port 8765 &   (e2e/README.md)
//   OTP_LOCAL_TOKEN=<token> OTP_E2E_URL=http://127.0.0.1:8765 OTP_REVISION_FIXTURES=/tmp/rev-fx \
//   OTP_E2E_WIDTH=1280 OTP_REVISION_SHOTS=/tmp/free-addenda node e2e/free-addenda.mjs
//
// The session is the local one (the token exchanged at /api/local/session for the cookie): a local app has no
// /api/login (it answered 401 and the script stopped there, audit B46).
//
// Flow: record the addendum (name, date, the file) → pair each page by hand in the two-column picker (A101 → the old A101,
// A103 → a new sheet; A102 is not re-issued, so it is unchanged). Since revisions plan 1.1 the free open-source reader
// reads the printed numbers: A101 arrives SUGGESTED over the old A101 (never linked until a person says so) and A103 as
// a new sheet; Auto-match re-suggests from the same free numbers (no locked card) and keeps the hand decisions → carry the takeoff (kept shapes move, shapes crossing the changes wait as suggestions; the counted area never
// moves) → the superseded banner and Compare → remove the addendum and everything goes back.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant");
const token = (process.env.OTP_LOCAL_TOKEN || "").trim();
const width = Number(process.env.OTP_E2E_WIDTH || 1600);
const fx = process.env.OTP_REVISION_FIXTURES;
const shots = process.env.OTP_REVISION_SHOTS || "";
if (shots) fs.mkdirSync(shots, { recursive: true });

const BID = "clinic_bid_set.pdf", BID2 = `${BID}#2`, ADD = "clinic_addendum_set.pdf", ADD2 = `${ADD}#2`;
const W = 2592, H = 1728, UPP = 1 / 18, SF = (360 / 9) * (300 / 9);
const n = (x, y) => [x / W, y / H];
const rect = (x0, y0, x1, y1) => [n(x0, y0), n(x1, y0), n(x1, y1), n(x0, y1)];
const SHAPES = [
  { id: "r1", sheet_id: BID, label: "R1", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(200, 200, 560, 500) },
  { id: "r2", sheet_id: BID, label: "R2", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(560, 200, 920, 500) },
  { id: "r3", sheet_id: BID, label: "R3", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(200, 500, 560, 800) },
  { id: "r4", sheet_id: BID, label: "R4", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(560, 500, 920, 800) },
  { id: "st", sheet_id: BID2, label: "Stair hall", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(300, 450, 900, 900) },   // A102: not re-issued
];

const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const errors = [];
let pid;

async function session(theme) {
  const ctx = await browser.newContext({ viewport: { width, height: width >= 1600 ? 1100 : 800 }, deviceScaleFactor: 1,
    ...(token ? { extraHTTPHeaders: { "X-OTP-Local-Token": token } } : {}) });
  await ctx.addInitScript((t) => { try { localStorage.setItem("spline.workspace-look.v1", t === "dark" ? "graphite" : "light"); localStorage.setItem("spline_tour_seen", "1"); } catch { /* none */ } }, theme);
  // the local session: the server's token becomes the session cookie (a local app has no /api/login)
  const r = await ctx.request.get(`${base}/api/local/session?token=${encodeURIComponent(token)}&next=%2F`, { maxRedirects: 0 });
  assert.ok([200, 302, 303, 307].includes(r.status()), `local session: ${r.status()}`);
  await ctx.request.post(`${base}/api/account/skip`);                // the first-run sign-in card would cover the canvas
  return ctx;
}
const api = (ctx) => async (method, p, data) => {
  const r = await ctx.request[method](base + p, { timeout: 300000, ...(data ? { data } : {}) });
  return { status: r.status(), json: await r.json().catch(() => null) };
};
const ok = async (res, what) => { assert.equal(res.status, 200, `${what}: ${res.status} ${JSON.stringify(res.json).slice(0, 300)}`); return res.json; };
async function until(fn, what, ms = 60000) {
  const end = Date.now() + ms;
  for (;;) { if (await fn()) return; if (Date.now() > end) throw Error(`timed out waiting for ${what}`); await new Promise((r) => setTimeout(r, 500)); }
}
const counted = (a) => Math.round(a.shapes.filter((s) => s.origin?.reviewed !== false && s.measure_role === "floor_area")
  .reduce((t, s) => t + (s.computed?.area_sf ?? NaN), 0) * 100) / 100;

async function openAddenda(page) {
  await page.goto(`${base}/projects/${pid}/canvas`);
  // the canvas first opens its sheet (it leaves the gallery a click made before then): wait for the sheet to be drawn
  await page.locator("canvas").first().waitFor({ timeout: 90000 });
  await page.waitForTimeout(1500);
  // the Sheets button by its stable label and test id: its word is hidden below a ~1450 px header (canvas.css)
  const sheets = page.getByTestId("canvas-sheets");
  assert.equal(await sheets.getAttribute("aria-label"), "Sheets");
  const addenda = page.getByRole("button", { name: /Addenda/ }).first();
  for (let i = 0; i < 3 && !(await addenda.isVisible().catch(() => false)); i++) {
    await sheets.click();
    await addenda.waitFor({ timeout: 20000 }).catch(() => {});
  }
  await addenda.click({ timeout: 60000 });
  await page.getByText("Record an addendum").waitFor({ timeout: 60000 });
}

try {
  const light = await session("light");
  const call = api(light);
  assert.equal((await ok(await call("get", "/api/account"), "account")).state, "signed_out", "the free flow runs signed out");
  pid = (await ok(await call("post", "/api/projects", { name: "Clinic — free addendum" }), "project")).id;
  for (const f of [BID, ADD]) {
    const r = await light.request.post(`${base}/api/projects/${pid}/upload`, { timeout: 300000,
      multipart: { files: { name: f, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(fx, f)) } } });
    assert.equal(r.status(), 200, await r.text());
  }
  const ann = await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  await ok(await call("put", `/api/projects/${pid}/canvas/annotations`, {
    ...ann, base_rev: ann.rev,
    sheets: [BID, BID2].map((sheet_id) => ({ sheet_id, units_per_px: UPP, scale_label: "1/8\" = 1'-0\"", scale_origin: { actor: "e2e", confirmed: true, ts: new Date().toISOString() } })),
    conditions: [{ id: "cpt", name: "CPT-1", finish_tag: "CPT-1", measure_role: "floor_area" }],
    shapes: SHAPES.map((s) => ({ ...s, origin: { method: "human", reviewed: true } })), markups: [],
  }), "seed");
  const before = counted(await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations"));
  assert.equal(before, Math.round((4 * SF + (600 / 9) * (450 / 9)) * 100) / 100, `counted area before: ${before}`);   // 4 rooms + the stair hall: 8 666.67 SF

  // ── 1. record the addendum, free ─────────────────────────────────────────────────────────────────────────
  const page = await light.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await openAddenda(page);
  const files = page.getByText("Files this addendum delivered:").locator("..");
  await files.locator("label", { hasText: ADD }).locator("input").check();
  await page.locator('input[name="addendum-number"]').fill("1");
  await page.locator('input[name="addendum-date"]').fill("2026-02-03");
  await page.getByRole("button", { name: "Record addendum" }).click();
  const picker = page.locator("[data-sheet-picker]");
  await picker.waitFor({ timeout: 120000 });
  assert.equal(await page.locator("[data-addendum] [data-locked-feature], [data-addendum] [data-paid-feature-locked], [data-addendum] [data-auto-match-locked]").count(), 0, "no locked card in the addendum flow before Auto-match is pressed");
  // these synthetic sheets print no title-block number the free reader finds, so both pages wait to be paired (on sheets
  // it can read, e2e/revision-identity.mjs pins the suggested pairs); either way nothing is linked by itself
  assert.match(await picker.locator("[data-picker-summary]").innerText(), /2 pages · .*left to pair/);
  assert.equal(await picker.locator('[data-status="linked"]').count(), 0, "nothing links by itself");
  await page.screenshot({ path: path.join(shots || ".", "free-1-recorded-light.png") });

  // ── 2. pair by hand: A101 → the old A101; A103 → a new sheet; A102 is not re-issued ─────────────────────────
  await picker.locator(`[data-page="${ADD}"] .slp-pick`).click();
  await picker.locator(`[data-target="${BID}"] .slp-pick`).click();
  await picker.locator(`[data-page="${ADD}"][data-status="linked"]`).waitFor();
  // A103: the free number already said it is new; otherwise the person marks it
  if (!(await picker.locator(`[data-page="${ADD2}"][data-status="new"]`).count())) {
    await picker.locator(`[data-page="${ADD2}"] .slp-pick`).click();
    await picker.locator(`[data-page="${ADD2}"]`).getByRole("button", { name: "New sheet" }).click();
    await picker.locator(`[data-page="${ADD2}"][data-status="new"]`).waitFor();
  }
  assert.match(await picker.locator("[data-picker-summary]").innerText(), /1 paired · 1 new sheet · all decided/);
  assert.equal(await picker.locator(`[data-target="${BID2}"]`).getAttribute("class").then((c) => /is-taken|is-current/.test(c)), false, "A102 stays unchanged");
  await page.screenshot({ path: path.join(shots || ".", "free-2-paired-light.png") });
  // the picker is the one place to pair: the table is a closed "Details" disclosure that keeps Side by side and Unlink
  const details = page.locator("[data-addendum-details]");
  assert.equal(await details.evaluate((d) => d.open), false, "Details is closed by default");
  assert.equal(await details.locator("table").isVisible(), false);
  await details.locator("summary").click();
  await details.getByRole("button", { name: "Side by side" }).waitFor();
  await details.getByRole("button", { name: "Unlink" }).waitFor();
  await page.screenshot({ path: path.join(shots || ".", "free-2b-details-open-light.png") });
  await details.locator("summary").click();
  assert.equal(await picker.getByRole("button", { name: "Side by side" }).count(), 1, "the picker also offers Side by side on a paired page");

  // ── 3. Auto-match without the Plan Indexer re-suggests from the free numbers (plan 1.1): no locked card, and the
  //       hand decisions are kept ─────────────────────────────────────────────────────────────────────────────
  await page.getByRole("button", { name: "Auto-match sheets" }).click();
  await until(async () => (await call("get", `/api/projects/${pid}/addenda`)).json.addenda[0].rematched_at, "rematch");
  assert.equal(await page.locator("[data-auto-match-locked]").count(), 0, "no locked card: the numbers are read free");
  assert.equal(await picker.count(), 1, "the picker is still there");
  assert.equal(await picker.locator(`[data-page="${ADD}"][data-status="linked"]`).count(), 1, "the hand pairing survived");
  await page.screenshot({ path: path.join(shots || ".", "free-3-auto-match-free-light.png") });

  const rec = (await ok(await call("get", `/api/projects/${pid}/addenda`), "addenda")).addenda[0];
  assert.ok(rec.baseline?.id, "the Before-addendum snapshot is banked");
  const revs = await ok(await call("get", `/api/projects/${pid}/canvas/revisions`), "revisions");
  assert.ok(JSON.stringify(revs).includes("Before Addendum 1"), "…and listed in Revisions");

  // ── 4. carry the takeoff, free ─────────────────────────────────────────────────────────────────────────
  await page.locator(`[data-addendum="${rec.id}"]`).getByRole("button", { name: "Carry takeoffs forward" }).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60000 });
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg.getByRole("status").waitFor({ timeout: 120000 });
  await dlg.getByRole("button", { name: "Done" }).click();
  let a = await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  const sheetOf = (id) => a.shapes.find((s) => s.id === id)?.sheet_id;
  assert.equal(sheetOf("r1"), ADD, "R1 moved onto the re-issued A101");
  for (const id of ["r2", "r3", "r4"]) {
    assert.equal(sheetOf(id), BID, `${id} stays and keeps counting`);
    assert.ok(a.shapes.some((s) => s.origin?.replaces_shape_id === id && s.origin.reviewed === false), `${id} waits as a suggestion`);
  }
  assert.equal(sheetOf("st"), BID2, "the stair hall on the unchanged A102 is not touched");
  assert.equal(counted(a), before, "the counted area did not move by a hundredth");
  await page.screenshot({ path: path.join(shots || ".", "free-4-carried-light.png") });

  // ── 5. the superseded sheet says so; Compare works ───────────────────────────────────────────────────────
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(BID)}`);
  const banner = page.locator("[data-superseded-sheet]");
  await banner.waitFor({ timeout: 60000 });
  assert.match(await banner.innerText(), /Superseded by .*Addendum 1.*takeoff here still counts/s);
  await banner.getByRole("button", { name: "Open the new sheet" }).click();
  const compareBtn = page.locator(".cv-dock-btn", { hasText: "Compare" });
  await compareBtn.waitFor({ timeout: 60000 });
  await compareBtn.click();
  const overlay = page.getByRole("dialog", { name: "Compare revisions" });
  await overlay.waitFor();
  const regionList = overlay.locator(".rvo-list").first();
  await regionList.locator("button").first().waitFor({ timeout: 90000 });
  // the fixture's true drawing changes (e2e/revision-fixtures.py): C1 the moved wall, C2 the door, C3 the delta triangle
  // (unlabelled: one small object), C4 the retyped dimension 40'-0" → 41'-0" — 4. The re-issue's own "ADDENDUM 1" note
  // sits in the title block, which plan 2.1 diffs apart as sheet issue info (it was the fifth row before that).
  const rows = await regionList.locator("button").allInnerTexts();
  assert.equal(rows.length, 4, `the four changes: ${rows.join(" | ")}`);
  // worded since plan 2.2: "dimension 40'-0" → 41'-0"" (it read “40'-0"” → “41'-0"” before)
  assert.ok(rows.some((t) => /40'-0"”? → “?41'-0"/.test(t)), `the retyped dimension is listed: ${rows.join(" | ")}`);
  assert.ok(!rows.some((t) => /ADDENDUM 1/.test(t)), `the issue text is not a drawing change: ${rows.join(" | ")}`);
  await page.screenshot({ path: path.join(shots || ".", "free-5-compare-light.png") });

  // ── 6. dark ─────────────────────────────────────────────────────────────────────────────────────────────
  const dark = await session("dark");
  const dpage = await dark.newPage();
  dpage.on("pageerror", (e) => errors.push(e.message));
  await openAddenda(dpage);
  assert.equal(await dpage.evaluate(() => document.documentElement.getAttribute("data-theme")), "dark");
  await dpage.locator("[data-sheet-picker]").waitFor({ timeout: 60000 });
  await dpage.screenshot({ path: path.join(shots || ".", "free-6-paired-dark.png") });
  await dpage.getByRole("button", { name: "Auto-match sheets" }).click();
  await dpage.locator(`[data-sheet-picker] [data-page="${ADD}"][data-status="linked"]`).waitFor({ timeout: 30000 });
  assert.equal(await dpage.locator("[data-auto-match-locked]").count(), 0);
  await dpage.screenshot({ path: path.join(shots || ".", "free-7-auto-match-free-dark.png") });

  // ── 7. undo: remove the addendum, everything goes back ──────────────────────────────────────────────────
  await dpage.locator(`[data-addendum="${rec.id}"]`).getByRole("button", { name: "Delete record" }).click();
  await dpage.locator(`[data-addendum="${rec.id}"]`).getByRole("button", { name: "Really delete the record?" }).click();
  await dpage.locator("[data-undo-msg]").waitFor({ timeout: 60000 });
  assert.match(await dpage.locator("[data-undo-msg]").innerText(), /1 takeoff.*3 review flags cleared/s);
  await dpage.screenshot({ path: path.join(shots || ".", "free-8-removed-dark.png") });
  a = await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  for (const s of SHAPES) assert.equal(a.shapes.find((x) => x.id === s.id)?.sheet_id, s.sheet_id, `${s.id} is back on ${s.sheet_id}`);
  assert.equal(a.shapes.length, SHAPES.length, "no review flags left");
  assert.equal(counted(a), before);
  const lin = (await ok(await call("get", `/api/projects/${pid}/canvas/sheets`), "sheets")).page_revisions || {};
  assert.ok(!lin[BID]?.superseded_by, "the bid sheet is no longer superseded");
  assert.deepEqual(errors, [], `page errors: ${errors.join(" | ")}`);
  console.log(`free-addenda: ok (project ${pid}); counted area ${before} SF throughout; shots in ${shots || "."}`);
} finally {
  await browser.close();
}
