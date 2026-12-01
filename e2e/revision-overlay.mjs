// Revision overlay + slip-sheet on a REAL revised plan pair (revisions P1, docs/design/REVISION_OVERLAY.md).
//
// The pair: University of Oregon "942 Olive Street" architectural bid set (Merryman Barnes Architects, issued
// 2015-09-25) and its Bid Addendum #1 re-issue (2015-10-09), published by the University for bidding at
// https://pages.uoregon.edu/moxoby/942Olive/. Unchanged bytes, pinned by SHA-256 below; the files are not committed.
// The addendum's narrative names the A1.1 changes this check expects to see: plan change at the phone booths (H114),
// at mechanical 104B / electrical 104C and the exterior door vestibule beside Flex Space 104, new detail call-outs
// to sheet A7.1, and a note about guardrails at the ramps.
//
// Flow (a disposable local files-mode tenant, e2e/bootstrap.py; no model calls): upload both sets, record the
// addendum, link A1.1 (page 5) over the bid set's A1.1 by hand (no sheet number reads on most of this set's title
// blocks), seed a takeoff on the bid set's A1.1, then in the browser: Compare from the dock, the changes view, a
// region, the cross-fade, a two-point align, the slip-sheet, and the "Check after revision" list.
//
// Run: OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_SEATS_FILE=<tenant>/seats.json \
//      [OTP_REVISION_PAIR_DIR=<dir with the two PDFs>] [OTP_REVISION_SHOTS=<dir>] node e2e/revision-overlay.mjs
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant");
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
const shots = process.env.OTP_REVISION_SHOTS || "";
if (shots) fs.mkdirSync(shots, { recursive: true });

const SRC = "https://pages.uoregon.edu/moxoby/942Olive/";
const BID = { name: "942Olive Arch Bid Set 09.25.2015.pdf", url: `${SRC}942Olive%20Arch%20Bid%20Set%2009.25.2015.pdf`,
  sha256: "befcfe7c2103ef477d36ce3faeb0cf4e895ebf1edc6ff5b250c7d47e4d9e745c" };
const ADD = { name: "942OliveArchBidSetRev1_Arch10092015.pdf", url: `${SRC}Addendum1/942OliveArchBidSetRev1_Arch10092015.pdf`,
  sha256: "f1321bd50662835c8b8f17f8368c69e434663ada545df7d28b87ec34bd864547" };

async function source(doc) {
  const dir = process.env.OTP_REVISION_PAIR_DIR;
  const local = dir && [doc.name, path.basename(new URL(doc.url).pathname)].map((n) => path.join(dir, decodeURIComponent(n))).find((p) => fs.existsSync(p));
  const bytes = local ? fs.readFileSync(local) : Buffer.from(await (await fetch(doc.url)).arrayBuffer());
  const got = crypto.createHash("sha256").update(bytes).digest("hex");
  assert.equal(got, doc.sha256, `${doc.name}: not the published bytes`);
  return bytes;
}

const A11 = 5;                                  // A1.1 PLAN is page 5 of both sets
const bidKey = `${BID.name}#${A11}`, addKey = `${ADD.name}#${A11}`;
// shapes on the bid set's A1.1, page fractions; two cross Addendum 1's changes, three do not
const rect = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const SHAPES = [
  { id: "phone-booths", condition_id: "cpt", measure_role: "floor_area", label: "H114", verts_norm: rect(0.33, 0.44, 0.40, 0.51) },
  { id: "lab-106", condition_id: "cpt", measure_role: "floor_area", label: "106", verts_norm: rect(0.205, 0.29, 0.29, 0.42) },
  { id: "office-east", condition_id: "lvt", measure_role: "floor_area", verts_norm: rect(0.66, 0.29, 0.77, 0.42) },
  { id: "vestibule-base", condition_id: "base", measure_role: "linear", verts_norm: [[0.40, 0.70], [0.50, 0.70]] },
  { id: "lab-data", condition_id: "data", measure_role: "count", verts_norm: [[0.25, 0.35]] },
];
const UPP = 1 / 18;                              // 1/8" = 1'-0" on the 22×34 sheet: 9 pt per foot, 2 canvas px per pt

const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
const errors = [];
let pid;
async function call(method, p, data) {
  const r = await ctx.request[method](base + p, data ? { data } : {});
  assert.equal(r.status(), 200, `${method} ${p}: ${await r.text()}`);
  return r.json();
}
const shot = async (page, name) => { if (shots) await page.screenshot({ path: path.join(shots, `${name}.png`) }); };

try {
  await call("post", "/api/login", { name: seats[0].email, password: seats[0].password, accept_terms: true });
  pid = (await call("post", "/api/projects", { name: "942 Olive — Addendum 1 revision check" })).id;
  for (const doc of [BID, ADD]) {
    const r = await ctx.request.post(`${base}/api/projects/${pid}/upload`, { multipart: { files: { name: doc.name, mimeType: "application/pdf", buffer: await source(doc) } } });
    assert.equal(r.status(), 200, await r.text());
  }
  // the uploads queued the Plan Indexer's read of both sets: recording the addendum matches its pages by the sheet
  // numbers that read gives, so wait for it as a person waits for the index (two large sets: minutes, not seconds)
  for (const end = Date.now() + 15 * 60000; ; await new Promise((r) => setTimeout(r, 2000))) {
    const idx = await call("get", `/api/projects/${pid}/plan-index`);
    if (idx.state === "ready") break;
    assert.ok(Date.now() < end, `the plan index finished (${idx.state})`);
    assert.notEqual(idx.state, "locked", "the tenant has the Plan Indexer");
  }
  await call("post", `/api/projects/${pid}/addenda`, { files: [ADD.name], kind: "addendum", number: "1", date: "2015-10-09" });
  await call("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: addKey, revises: bidKey });

  const ann = await call("get", `/api/projects/${pid}/canvas/annotations`);
  await call("put", `/api/projects/${pid}/canvas/annotations`, {
    ...ann, base_rev: ann.rev, sheet_tabs: [addKey],
    sheets: [{ sheet_id: bidKey, units_per_px: UPP, scale_label: "1/8\" = 1'-0\"" }],
    conditions: [{ id: "cpt", name: "CPT-1", finish_tag: "CPT-1", measure_role: "floor_area" },
      { id: "lvt", name: "LVT-1", finish_tag: "LVT-1", measure_role: "floor_area" },
      { id: "base", name: "RB-1 base", finish_tag: "RB-1", measure_role: "linear" },
      { id: "data", name: "Data outlets", finish_tag: "DATA", measure_role: "count" }],
    shapes: SHAPES.map((s) => ({ ...s, sheet_id: bidKey, origin: { method: "human", reviewed: true } })),
    markups: [
      { id: "cloud-booths", sheet_id: bidKey, type: "cloud", rect: [[0.335, 0.445], [0.395, 0.505]], text: "confirm booth layout" },
      { id: "note-lab", sheet_id: bidKey, type: "text", at: [0.24, 0.32], text: "existing VCT to remain" },
    ],
  });

  // the compare the Assistant reads (compare_sheets) — the regions sit on the addendum's changes
  const cmp = await call("get", `/api/projects/${pid}/canvas/sheet-compare?${new URLSearchParams({ base: bidKey, incoming: addKey })}`);
  assert.equal(cmp.method, "vector");
  assert.equal(cmp.alignment.method, "auto_frame");
  const inside = (r, x, y) => r.bounds_norm[0] <= x && x <= r.bounds_norm[2] && r.bounds_norm[1] <= y && y <= r.bounds_norm[3];
  assert.ok(cmp.regions.some((r) => inside(r, 0.36, 0.47)), "phone booths H114 changed");
  assert.ok(cmp.regions.some((r) => inside(r, 0.45, 0.70)), "vestibule by Flex Space 104 changed");
  assert.ok(cmp.regions.some((r) => inside(r, 0.55, 0.48)), "104B / 104C changed");
  assert.deepEqual(cmp.hits.map((h) => h.shape_id).sort(), ["phone-booths", "vestibule-base"]);
  console.log(`  ok  compare: ${cmp.regions.length} regions, ${cmp.stats.removed_count} lines removed / ${cmp.stats.added_count} added, hits ${cmp.hits.map((h) => h.shape_id)}`);

  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(addKey)}`);
  const compareBtn = page.locator(".cv-dock-btn", { hasText: "Compare" });
  await compareBtn.waitFor({ timeout: 60000 });
  await page.waitForTimeout(1500);
  await shot(page, "01-canvas-dock-compare");
  await compareBtn.click();
  const overlay = page.getByRole("dialog", { name: "Compare revisions" });
  await overlay.waitFor();
  await overlay.locator(".rvo-list button .rvo-kind-modified").first().waitFor({ timeout: 90000 });
  await page.waitForTimeout(800);
  await shot(page, "02-changes-red-cobalt-grey");
  // colours: the legend reads the theme tokens
  const legend = await overlay.locator(".rvo-legend i").evaluateAll((els) => els.map((e) => getComputedStyle(e).backgroundColor));
  assert.equal(new Set(legend).size, 3);

  // the region with the phone booths, zoomed
  const regionButtons = overlay.locator(".rvo-list").first().locator("button");
  const n = await regionButtons.count();
  let picked = -1;
  for (let i = 0; i < n; i++) if ((await regionButtons.nth(i).textContent()).includes("takeoff")) { picked = i; break; }
  assert.ok(picked >= 0, "a region lists the takeoffs it crosses");
  await regionButtons.nth(picked).click();
  await page.waitForTimeout(800);
  await shot(page, "03-region-zoom-with-hit-takeoff");

  // cross-fade
  await overlay.getByRole("button", { name: "Cross-fade" }).click();
  await overlay.locator('img[alt="new sheet"]').waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll(".rvo-paper img")].every((i) => i.complete && i.naturalWidth > 0), null, { timeout: 60000 });
  await overlay.getByLabel("Cross-fade between the earlier and the new sheet").fill("50");
  await page.waitForTimeout(500);
  await shot(page, "04-cross-fade");
  await overlay.getByRole("button", { name: "Changes" }).click();

  // two-point align: the same two places on both sheets (the incoming page is plotted 12.5 canvas px right)
  await overlay.getByRole("button", { name: "Align by 2 points" }).click();
  const off = 12.475 / (2448 * 2);
  const pts = [[0.2, 0.3], [0.2 + off, 0.3 - 0.48 / 3168], [0.8, 0.7], [0.8 + off, 0.7 - 0.48 / 3168]];
  for (const [i, [fx, fy]] of pts.entries()) {
    const paper = overlay.locator('[data-testid="rv-paper"]');
    await paper.locator("img").waitFor();
    await page.waitForFunction(() => document.querySelector('[data-testid="rv-paper"] img')?.complete, null, { timeout: 60000 });
    const box = await paper.boundingBox();
    if (i === 1) await shot(page, "05-align-pick-new-sheet");
    await page.mouse.click(box.x + fx * box.width, box.y + fy * box.height);
  }
  await overlay.getByText(/By your two points · scale/).waitFor({ timeout: 90000 });
  const scaleText = await overlay.getByText(/By your two points · scale/).textContent();
  const sc = Number(scaleText.match(/scale ([\d.]+)/)[1]);
  assert.ok(Math.abs(sc - 1) < 0.01, `two-point scale ${sc}`);
  await overlay.locator(".rvo-list button .rvo-kind-modified").first().waitFor({ timeout: 90000 });
  await shot(page, "06-aligned-by-two-points");
  await overlay.getByRole("button", { name: "Use the frame" }).click();
  await overlay.getByText(/By the drawing frame/).waitFor({ timeout: 90000 });

  // slip-sheet: the addendum's A1.1 is paired with the bid set's by the addendum link
  await overlay.getByRole("button", { name: "Slip-sheet…" }).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60000 });
  const sel = dlg.getByLabel(new RegExp(`Earlier sheet for .*`)).nth(A11 - 1);
  assert.equal(await sel.inputValue(), bidKey);
  await shot(page, "07-slip-sheet-pairs");
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg.getByRole("status").waitFor({ timeout: 120000 });
  await shot(page, "08-slip-sheet-result");
  const statusText = await dlg.getByRole("status").textContent();
  assert.match(statusText, /3\s*takeoffs moved/);
  assert.match(statusText, /2\s*cross changed linework/);
  assert.match(statusText, /2 markups moved with them; 1 on changed linework are flagged/);
  // the arrival toast names the person's check, not an OpenTakeoff suggestion
  await page.getByText("2 takeoffs need a check after the revision").first().waitFor({ timeout: 30000 });
  assert.equal(await page.getByText(/OpenTakeoff suggested/).count(), 0);
  await dlg.getByRole("button", { name: "Done" }).click();

  const after = await call("get", `/api/projects/${pid}/canvas/annotations`);
  const by = Object.fromEntries(after.shapes.map((s) => [s.id, s]));
  for (const id of ["lab-106", "office-east", "lab-data"]) assert.equal(by[id].sheet_id, addKey, `${id} moved`);
  for (const id of ["phone-booths", "vestibule-base"]) {
    assert.equal(by[id].sheet_id, bidKey, `${id} stays and keeps counting`);
    const sug = after.shapes.find((s) => s.origin?.replaces_shape_id === id);
    assert.ok(sug && sug.sheet_id === addKey && sug.origin.reviewed === false && sug.origin.flagged_for_revision, `${id} suggested`);
  }
  const mk = Object.fromEntries(after.markups.map((m) => [m.id, m]));
  assert.equal(mk["note-lab"].sheet_id, addKey);
  assert.ok(mk["cloud-booths"].sheet_id === addKey && mk["cloud-booths"].carried.flagged_for_revision, "cloud flagged");
  assert.ok(!mk["note-lab"].carried.flagged_for_revision, "note moved clean");
  const rec = after.sheets.find((s) => s.sheet_id === addKey);
  // the seeded base scale is confirmed and the addendum's A1.1 lies on it at scale 1, so the scale carries confirmed
  // (an unconfirmed one would blank every carried area in the estimate until it was confirmed again)
  assert.equal(rec.scale_origin.confirmed, true, "the carried scale is the confirmed base scale");
  assert.equal(rec.scale_origin.method, "slip_sheet");

  // the review list, then one item on the canvas
  await overlay.locator("h3", { hasText: "Check after revision" }).locator(".rvo-n").filter({ hasText: "3" }).waitFor({ timeout: 30000 });
  await shot(page, "09-check-after-revision-list");
  await overlay.getByRole("button", { name: "Checked" }).click();
  await overlay.locator("h3", { hasText: "Check after revision" }).locator(".rvo-n").filter({ hasText: "2" }).waitFor({ timeout: 10000 });
  await overlay.locator("li button", { hasText: "CPT-1" }).last().click();
  await overlay.waitFor({ state: "detached" });
  await page.waitForTimeout(2500);
  await shot(page, "10-canvas-flagged-suggestion");
  // the open canvas's own saves keep the carried scale (it adopts a server-set scale on a sheet it had none on)
  await page.waitForTimeout(6000);
  const later = await call("get", `/api/projects/${pid}/canvas/annotations`);
  assert.ok(Math.abs(later.sheets.find((s) => s.sheet_id === addKey).units_per_px - UPP) < 1e-9, "carried scale survives the canvas save");
  assert.ok(later.markups.find((m) => m.id === "cloud-booths").carried.checked, "the markup check is saved");
  for (const id of ["lab-106", "office-east"]) {   // moved areas keep their measured quantity once the canvas has saved
    const sh = later.shapes.find((x) => x.id === id);
    assert.ok(sh.computed?.area_sf > 0 && !sh.quantity_status, `${id} keeps its area_sf after the carry (${JSON.stringify(sh.quantity_status)})`);
  }
  assert.deepEqual(errors, [], `page errors: ${errors.join(" | ")}`);
  console.log(`revision-overlay: ok (project ${pid})`);
} finally {
  await browser.close();
}
