// Revisions on a fictional pair with KNOWN changes (e2e/revision-fixtures.py), in a real browser, numbers to the cent.
//
// What it pins (the real-pair check, e2e/revision-overlay.mjs, cannot: nobody knows what 942 Olive "should" give):
//  * the compare finds exactly the three linework changes (wall moved, door added, delta triangle) and nothing on the
//    rooms the extended wall runs bound, though the re-issue is plotted offset with every wall split (CAD re-export);
//  * the carry moves the untouched takeoff exactly (areas identical to the cent) and turns what crosses a change into
//    pencil suggestions; the sum of what counts never changes by a hundredth, through the carry, Keep, Undo and a reload;
//  * the carried scale is confirmed (same drawing scale), so the saved quantities survive the canvas's own save;
//  * a half-size re-plot aligned by two points clicked a hair off compares clean.
//
// Run: python e2e/revision-fixtures.py /tmp/rev-fx && OTP_E2E_URL=http://127.0.0.1:8003 OTP_E2E_SEATS_FILE=<tenant>/seats.json \
//      OTP_REVISION_FIXTURES=/tmp/rev-fx [OTP_REVISION_SHOTS=<dir>] node e2e/revision-known-changes.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant");
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
const fx = process.env.OTP_REVISION_FIXTURES;
const shots = process.env.OTP_REVISION_SHOTS || "";
if (shots) fs.mkdirSync(shots, { recursive: true });

const W = 2592, H = 1728, UPP = 1 / 18;                // 9 pt per foot, 2 canvas px per pt
const BID = "clinic_bid.pdf", ADD = "clinic_addendum1.pdf", REPLOT = "clinic_replot_half.pdf";
const n = (x, y) => [x / W, y / H];
const rect = (x0, y0, x1, y1) => [n(x0, y0), n(x1, y0), n(x1, y1), n(x0, y1)];
const SF = (360 / 9) * (300 / 9);                        // every room: 40 ft x 33.333 ft = 1333.33 SF
const SHAPES = [
  { id: "r1", label: "R1", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(200, 200, 560, 500) },
  { id: "r2", label: "R2", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(560, 200, 920, 500) },   // east edge on the moved wall
  { id: "r3", label: "R3", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(200, 500, 560, 800) },
  { id: "r4", label: "R4", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(560, 500, 920, 800) },   // west edge on the new door
  { id: "run", measure_role: "linear", condition_id: "base", verts_norm: [n(200, 810), n(560, 810)] },
  { id: "dat", measure_role: "count", condition_id: "dat", verts_norm: [n(380, 350)] },
];

const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
const errors = [];
let pid;
const call = async (method, p, data) => {
  const r = await ctx.request[method](base + p, { timeout: 300000, ...(data ? { data } : {}) });
  assert.equal(r.status(), 200, `${method} ${p}: ${await r.text()}`);
  return r.json();
};
const shot = async (page, name) => { if (shots) await page.screenshot({ path: path.join(shots, `${name}.png`) }); };
const counting = (ann) => ann.shapes.filter((s) => s.origin?.reviewed !== false && s.measure_role === "floor_area");
const sumSf = (ann) => Math.round(counting(ann).reduce((t, s) => t + (s.computed?.area_sf ?? NaN), 0) * 100) / 100;
const inside = (r, x0, y0, x1, y1) => r.bounds_norm[0] >= x0 / W - 0.002 && r.bounds_norm[2] <= x1 / W + 0.002 && r.bounds_norm[1] >= y0 / H - 0.002 && r.bounds_norm[3] <= y1 / H + 0.002;

try {
  await call("post", "/api/login", { name: seats[0].email, password: seats[0].password, accept_terms: true });
  await call("post", "/api/account/skip");                       // the first-run sign-in card would cover the canvas
  pid = (await call("post", "/api/projects", { name: "Clinic — Addendum 1, known changes" })).id;
  for (const f of [BID, ADD, REPLOT]) {
    const r = await ctx.request.post(`${base}/api/projects/${pid}/upload`, { timeout: 300000,
      multipart: { files: { name: f, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(fx, f)) } } });
    assert.equal(r.status(), 200, await r.text());
  }
  await call("post", `/api/projects/${pid}/addenda`, { files: [ADD], kind: "addendum", number: "1", date: "2026-01-02" });
  await call("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: ADD, revises: BID });
  const ann = await call("get", `/api/projects/${pid}/canvas/annotations`);
  await call("put", `/api/projects/${pid}/canvas/annotations`, {
    ...ann, base_rev: ann.rev, sheet_tabs: [ADD],
    sheets: [{ sheet_id: BID, units_per_px: UPP, scale_label: "1/8\" = 1'-0\"" }],
    conditions: [{ id: "cpt", name: "CPT-1", finish_tag: "CPT-1", measure_role: "floor_area" },
      { id: "base", name: "RB-1", finish_tag: "RB-1", measure_role: "linear" }, { id: "dat", name: "DATA", finish_tag: "DATA", measure_role: "count" }],
    shapes: SHAPES.map((s) => ({ ...s, sheet_id: BID, origin: { method: "human", reviewed: true } })),
    markups: [{ id: "cloud-r1", sheet_id: BID, type: "cloud", rect: [n(210, 210), n(550, 490)], text: "unchanged room" },
      { id: "note-ext", sheet_id: BID, type: "text", at: n(1000, 350), text: "new east bay" }],
  });
  const before = sumSf(await call("get", `/api/projects/${pid}/canvas/annotations`));
  assert.equal(before, Math.round(4 * SF * 100) / 100, `four rooms of ${SF.toFixed(2)} SF (${before})`);

  // ── the compare: the three changes, nothing else ─────────────────────────────────────────────────────────
  const cmp = await call("get", `/api/projects/${pid}/canvas/sheet-compare?${new URLSearchParams({ base: BID, incoming: ADD })}`);
  assert.equal(cmp.method, "vector");
  assert.equal(cmp.regions.length, 3, `regions: ${cmp.regions.map((r) => r.bounds.map(Math.round))}`);
  const by = (f) => cmp.regions.find(f);
  assert.ok(by((r) => inside(r, 920, 200, 1010, 500)), "the moved east wall, from the old wall to the new one only");
  assert.ok(by((r) => inside(r, 560, 640, 596, 676)), "the door");
  assert.ok(by((r) => inside(r, 1030, 312, 1050, 330)), "the delta triangle");
  // r2's east edge is on the moved wall; r3 and r4 share the partition the door was cut in; r1 touches nothing
  assert.deepEqual(cmp.hits.map((h) => h.shape_id).sort(), ["r2", "r3", "r4"], "only the rooms whose edge is on a change");
  console.log(`  ok  compare: 3 regions, hits ${cmp.hits.map((h) => h.shape_id)}; alignment ${cmp.alignment.method} ${cmp.alignment.dx.toFixed(1)}, ${cmp.alignment.dy.toFixed(1)}`);

  // ── a half-size re-plot, two points clicked a hair off ───────────────────────────────────────────────────
  const rp = await call("get", `/api/projects/${pid}/canvas/sheet-compare?${new URLSearchParams({
    base: BID, incoming: REPLOT, dx: 3, dy: -2.5, scale: 1.9963, rotation: 0.09, align_method: "manual_two_point" })}`);
  assert.ok(Math.abs(rp.alignment.scale - 2) < 0.001 && Math.abs(rp.alignment.rotation) < 0.01, JSON.stringify(rp.alignment));
  assert.equal(rp.regions.length, 3, "the re-plot shows the same three changes once aligned");
  const bad = await call("get", `/api/projects/${pid}/canvas/sheet-compare?${new URLSearchParams({ base: BID, incoming: REPLOT })}`);
  assert.ok(bad.notes.some((t) => /misaligned/.test(t)), "unaligned, the half-size re-plot is called misaligned");

  // ── the browser: Compare, slip-sheet ─────────────────────────────────────────────────────────────────────
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(ADD)}`);
  const compareBtn = page.locator(".cv-dock-btn", { hasText: "Compare" });
  await compareBtn.waitFor({ timeout: 60000 });
  await page.waitForTimeout(1500);
  await compareBtn.click();
  const overlay = page.getByRole("dialog", { name: "Compare revisions" });
  await overlay.waitFor();
  await overlay.locator(".rvo-list button .rvo-kind-modified, .rvo-list button .rvo-kind-added").first().waitFor({ timeout: 90000 });
  assert.equal(await overlay.locator(".rvo-list").first().locator("button").count(), 3, "three regions listed");
  await shot(page, "01-three-known-changes");
  await overlay.getByRole("button", { name: "Slip-sheet…" }).click();
  const dlg = page.getByRole("dialog", { name: "Slip-sheet" });
  await dlg.locator("table").waitFor({ timeout: 60000 });
  await dlg.getByRole("button", { name: "Carry takeoffs forward" }).click();
  await dlg.getByRole("status").waitFor({ timeout: 120000 });
  await shot(page, "02-carried");
  await dlg.getByRole("button", { name: "Done" }).click();

  let a = await call("get", `/api/projects/${pid}/canvas/annotations`);
  const sheetOf = (id) => a.shapes.find((s) => s.id === id)?.sheet_id;
  for (const id of ["r1", "run", "dat"]) assert.equal(sheetOf(id), ADD, `${id} moved onto the addendum sheet`);
  for (const id of ["r2", "r3", "r4"]) {
    assert.equal(sheetOf(id), BID, `${id} stays on the bid sheet and keeps counting`);
    assert.ok(a.shapes.some((s) => s.origin?.replaces_shape_id === id && s.origin.reviewed === false && s.sheet_id === ADD), `${id} suggested`);
  }
  assert.equal(sumSf(a), before, "what counts is exactly what counted");
  const r1 = a.shapes.find((s) => s.id === "r1");
  const dxn = -cmp.alignment.dx / (W * 2), dyn = -cmp.alignment.dy / (H * 2);       // the carry's shift, in page fractions
  SHAPES[0].verts_norm.forEach((p, i) => {
    assert.ok(Math.abs(r1.verts_norm[i][0] - (p[0] + dxn)) < 2e-6 && Math.abs(r1.verts_norm[i][1] - (p[1] + dyn)) < 2e-6, "r1 moved by exactly the alignment");
  });
  const mk = Object.fromEntries(a.markups.map((m) => [m.id, m]));
  assert.ok(!mk["cloud-r1"].carried.flagged_for_revision, "the cloud on the unchanged room is carried clean");
  assert.ok(mk["note-ext"].carried.flagged_for_revision, "the note on the moved wall's new bay is flagged");
  assert.equal(a.sheets.find((s) => s.sheet_id === ADD).scale_origin.confirmed, true);

  // the open canvas saves; the saved quantities stay (a confirmed carried scale)
  await page.waitForTimeout(8000);
  a = await call("get", `/api/projects/${pid}/canvas/annotations`);
  assert.equal(sumSf(a), before, "the canvas's own save keeps every carried area");

  // the superseded bid sheet stays open, says so, and its takeoff still counts (the originals that are waiting on a Keep)
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(BID)}`);
  const banner = page.locator("[data-superseded-sheet]");
  await banner.waitFor({ timeout: 60000 });
  assert.match(await banner.innerText(), /Superseded by .*Addendum 1.*takeoff here still counts \(3 shapes on this sheet\)/s);
  await banner.getByRole("button", { name: "Open the new sheet" }).click();
  await page.waitForFunction(() => !document.querySelector("[data-superseded-sheet]"), null, { timeout: 30000 });

  // ── Keep, Undo, reload ───────────────────────────────────────────────────────────────────────────────────
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(ADD)}`);
  await page.waitForTimeout(5000);
  await page.getByRole("button", { name: /Review 3 flagged/ }).click();
  await page.getByRole("button", { name: /^Keep/ }).first().click();
  await page.waitForTimeout(4000);
  a = await call("get", `/api/projects/${pid}/canvas/annotations`);
  assert.equal(counting(a).length, 4, "kept: one suggestion became takeoff, its original retired");
  assert.equal(sumSf(a), before, "Keep changes no quantity (the same room)");
  await page.keyboard.press("Control+z");
  await page.waitForTimeout(4000);
  a = await call("get", `/api/projects/${pid}/canvas/annotations`);
  assert.equal(counting(a).length, 4);
  assert.equal(a.shapes.filter((s) => s.origin?.reviewed === false).length, 3, "undo: all three suggestions pending again");
  assert.equal(sumSf(a), before, "Undo brings the original back, counted once");
  await page.reload();
  await page.waitForTimeout(5000);
  a = await call("get", `/api/projects/${pid}/canvas/annotations`);
  assert.equal(sumSf(a), before, "after a reload");
  assert.equal(a.shapes.filter((s) => s.origin?.reviewed === false).length, 3);
  await shot(page, "03-after-undo-and-reload");
  assert.deepEqual(errors, [], `page errors: ${errors.join(" | ")}`);
  console.log(`revision-known-changes: ok (project ${pid}); counted area ${before} SF throughout`);
} finally {
  await browser.close();
}
