// Voided sheets, free and signed out (coordinator decision 2026-11-21): void a sheet from the sheet bar → the banner, the
// canvas totals and the priced bid drop by exactly that sheet's takeoff, the takeoff stays (greyed, read-only) →
// restore brings every figure back to the cent. Fictional synthetic PDFs (e2e/revision-fixtures.py).
//   python e2e/revision-fixtures.py /tmp/rev-fx
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_SEATS_FILE=<tenant>/seats.json OTP_REVISION_FIXTURES=/tmp/rev-fx node e2e/voided-sheet.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant");
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
const fx = process.env.OTP_REVISION_FIXTURES;
const BID = "clinic_bid_set.pdf", BID2 = `${BID}#2`;
const W = 2592, H = 1728, UPP = 1 / 18;
const n = (x, y) => [x / W, y / H];
const rect = (x0, y0, x1, y1) => [n(x0, y0), n(x1, y0), n(x1, y1), n(x0, y1)];
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
const ctx = await browser.newContext({ viewport: { width: 1600, height: 1100 } });
const login = await ctx.request.post(`${base}/api/login`, { data: { name: seats[0].email, password: seats[0].password, accept_terms: true } });
assert.equal(login.status(), 200);
await ctx.request.post(`${base}/api/account/skip`);
const call = async (m, p, data) => { const r = await ctx.request[m](base + p, { timeout: 300000, ...(data ? { data } : {}) }); return { status: r.status(), json: await r.json().catch(() => null) }; };
const ok = async (res, w) => { assert.equal(res.status, 200, `${w}: ${res.status} ${JSON.stringify(res.json).slice(0, 300)}`); return res.json; };
const errors = [];
try {
  await ok(await call("put", "/api/library/costbook/items/fxcpt", { name: "Fictional carpet", unit: "sf", unit_cost: 3.25 }), "costbook");
  const pid = (await ok(await call("post", "/api/projects", { name: "Voided sheet" }), "project")).id;
  const up = await ctx.request.post(`${base}/api/projects/${pid}/upload`, { timeout: 300000, multipart: { files: { name: BID, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(fx, BID)) } } });
  assert.equal(up.status(), 200, await up.text());
  const ann = await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  const stamp = { actor: "e2e", confirmed: true, ts: new Date().toISOString() };
  await ok(await call("put", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev,
    sheets: [BID, BID2].map((sheet_id) => ({ sheet_id, units_per_px: UPP, scale_label: "1/8\" = 1'-0\"", scale_origin: stamp })),
    conditions: [{ id: "cpt", name: "CPT-1", finish_tag: "CPT-1", measure_kind: "area", buildup: [{ key: "c", item: "Fictional carpet", role: "finish", basis: "area_sf", unit: "sf", coverage: 1, cost_item_ref: "fxcpt", cost_category: "material" }] }],
    shapes: [{ id: "r1", sheet_id: BID, label: "R1", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(200, 200, 560, 500) },
             { id: "st", sheet_id: BID2, label: "Stair hall", measure_role: "floor_area", condition_id: "cpt", verts_norm: rect(300, 450, 900, 900) }]
      .map((s) => ({ ...s, origin: { method: "human", reviewed: true } })), markups: [] }), "seed");
  const bid = async () => { await ok(await call("post", `/api/projects/${pid}/canvas/commit`), "commit"); return (await ok(await call("post", `/api/projects/${pid}/priced-estimate`), "price")); };
  const total = async () => { const p = await bid(); return { bid: p.totals.bid_total, qty: p.lines.find((l) => l.finish_tag === "CPT-1").qty, ext: p.lines.find((l) => l.finish_tag === "CPT-1").extended }; };
  const full = await total();
  const stairSf = (600 / 9) * (450 / 9);                                  // 3,333.33
  assert.ok(full.qty > stairSf, `full quantity ${full.qty}`);

  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(BID2)}`);
  // Void sheet lives in the top bar's ⋯ menu, under Sheet (canvas first, 2026-12-09): open the menu, read the item's word
  const more = page.locator('[data-topbar] [aria-label="More"]');
  const voidItem = page.locator('[data-tool-menu] [data-item="void-sheet"]');
  const voidWord = async () => { await more.click(); const t = await voidItem.innerText(); await page.keyboard.press("Escape"); return t; };
  const clickVoid = async () => { await more.click(); await voidItem.click(); };
  await more.waitFor({ timeout: 90000 });
  const rail = () => page.locator(".cv-cond-row").first().innerText();
  await page.waitForFunction(() => /3,333 SF/.test(document.querySelector(".cv-cond-row")?.innerText || ""), null, { timeout: 60000 });   // the canvas total, before
  await clickVoid();
  await page.getByRole("button", { name: "Void sheet" }).last().click().catch(() => {});   // the confirm dialog
  await page.locator("[data-voided-sheet]").waitFor({ timeout: 30000 });
  assert.match(await page.locator("[data-voided-sheet]").innerText(), /Voided sheet.*not counted/s);
  assert.equal(await page.locator("[data-voided-canvas]").count(), 1, "the sheet is greyed");
  assert.match(await voidWord(), /Restore sheet/);
  await page.waitForFunction(() => !/3,333 SF/.test(document.querySelector(".cv-cond-row")?.innerText || ""), null, { timeout: 30000 });   // gone from the canvas total at once
  assert.doesNotMatch(await rail(), /3,333/);
  const voided = await total();
  assert.equal(Math.round((full.qty - voided.qty)), Math.round(stairSf), "the quantity dropped by the stair hall's SF");
  assert.ok(voided.bid < full.bid && Math.round((full.ext - voided.ext) * 100) / 100 === Math.round((full.qty - voided.qty) * 3.25 * 100) / 100, "the line dropped by exactly those square feet at $3.25");
  const a = await ok(await call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  assert.ok(a.shapes.some((s) => s.id === "st" && s.sheet_id === BID2), "the takeoff stays on the voided sheet");
  // the Estimate tab says so, with a review link
  await page.goto(`${base}/projects/${pid}#estimate`);
  await page.locator("[data-voided-estimate-note]").waitFor({ timeout: 60000 });
  assert.match(await page.locator("[data-voided-estimate-note]").innerText(), /1 item on voided sheets, not counted/);
  // restore: every figure back to the cent
  await page.goto(`${base}/projects/${pid}/canvas?sheet=${encodeURIComponent(BID2)}`);
  await more.waitFor({ timeout: 90000 });
  await clickVoid();
  await page.locator("[data-voided-sheet]").waitFor({ state: "detached", timeout: 30000 });
  assert.match(await voidWord(), /Void sheet/);
  assert.equal(await page.locator("[data-voided-sheet]").count(), 0);
  await page.waitForFunction(() => /3,333 SF/.test(document.querySelector(".cv-cond-row")?.innerText || ""), null, { timeout: 30000 });   // and back
  const back = await total();
  assert.deepEqual(back, full, "restore puts the bid back to the cent");
  assert.deepEqual(errors, [], errors.join(" | "));
  console.log(`voided-sheet: ok; full ${full.bid}, voided ${voided.bid}, restored ${back.bid}`);
} finally { await browser.close(); }
