// The money path of an addendum, FREE and through the real UI (research plan 0.1, 0.2, 0.6, 3.1-3.3, 3.5; bugs B01,
// B07, B21-B24, B58, B60). A signed-out local app, fictional sheets (e2e/addenda-money-fixtures.py), a real browser.
//
//   python e2e/addenda-money-fixtures.py /tmp/addenda-money-fx
//   any signed-out local app (OTP_LOCAL=1; e2e/README.md "The local token")
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_LOCAL_TOKEN=<token> OTP_ADDENDA_MONEY_FIXTURES=/tmp/addenda-money-fx \
//   OTP_ADDENDA_MONEY_SHOTS=/tmp/addenda-money-shots [OTP_E2E_VIEWPORT=1280x800] node e2e/addenda-money.mjs
//
// Flow (H06's money path, project C): price VCT-1 on 104 and SV-1 on 105 → record Addendum 1 (Documents › Addenda)
// → it is NOT acknowledged on the proposal → redraw the rooms on the addendum's A2.1 → "Change since Addendum 1" reads
// "416 SF", "+96 SF", "$3.25" with the money split → Acknowledge (the proposal prints "Addendum No. 1 dated Nov 16,
// 2026" once) → Mark priced → bid sent and awarded with no amount (the award is the bid) → the addendum offers no change
// order (bid #1 already includes it) and "Create from takeoff change" says "Nothing changed since bid #1." → an ASI after
// award: the Architect prompt, a change order from its window with the G701 figures and the sheet on its lines.
// Then: deleting an acknowledged record removes its proposal line; an addendum recorded on an empty estimate says so;
// the table's headers in Spanish and German.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const pw = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const chromium = pw.chromium || pw.default.chromium;
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant");
const token = process.env.OTP_LOCAL_TOKEN || "";
const fx = process.env.OTP_ADDENDA_MONEY_FIXTURES;
assert.ok(fx && fs.existsSync(path.join(fx, "clinic_bid_set.pdf")), "run e2e/addenda-money-fixtures.py first");
const shots = process.env.OTP_ADDENDA_MONEY_SHOTS || "";
if (shots) fs.mkdirSync(shots, { recursive: true });
const [vw, vh] = (process.env.OTP_E2E_VIEWPORT || "1280x800").split("x").map(Number);

const BID = "clinic_bid_set.pdf", A21 = `${BID}#2`, ADD = "addendum_01.pdf", ADD21 = `${ADD}#2`, ASI = "asi_01.pdf", ASI21 = `${ASI}#2`;
const W = 2592, H = 1728;
const f = (x, y) => [(700 + 9 * (x - 60)) / W, (480 + 9 * y) / H];
const rect = (x0, y0, x1, y1) => [f(x0, y0), f(x1, y0), f(x1, y1), f(x0, y1)];
const SCALE = (sheet_id) => ({ sheet_id, units_per_px: 1 / 18, scale_label: "1/8\" = 1'-0\"", scale_origin: { actor: "e2e", confirmed: true, ts: new Date().toISOString() } });
const room = (id, sheet_id, condition_id, box, label) => ({ id, sheet_id, condition_id, measure_role: "floor_area", label, verts_norm: rect(...box), origin: { method: "human", reviewed: true } });
const CONDITIONS = [{ id: "c-vct", finish_tag: "VCT-1", name: "Vinyl composition tile", kind: "area", color: "#3366cc" },
  { id: "c-sv", finish_tag: "SV-1", name: "Sheet vinyl", kind: "area", color: "#cc6633" }];

const browser = await chromium.launch();
const problems = [];
let shotN = 0;

async function context(lang = "") {
  const ctx = await browser.newContext({ viewport: { width: vw, height: vh }, deviceScaleFactor: 1, extraHTTPHeaders: token ? { "X-OTP-Local-Token": token } : {}, acceptDownloads: true });
  await ctx.addInitScript((l) => { try { localStorage.setItem("spline_tour_seen", "1"); if (l) localStorage.setItem("ot-language", l); } catch { /* none */ } }, lang);
  if (token) await ctx.request.get(`${base}/api/local/session?token=${encodeURIComponent(token)}&next=%2F`, { maxRedirects: 0 }).catch(() => {});
  await ctx.request.post(`${base}/api/account/skip`).catch(() => {});
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text()}`); });
  page.on("pageerror", (e) => problems.push(`pageerror: ${e.message}`));
  page.on("response", (r) => { if (r.url().startsWith(base) && r.status() >= 500) problems.push(`HTTP ${r.status()} ${r.url()}`); });
  return { ctx, page };
}
const { ctx, page } = await context();
async function call(method, p, data, opts = {}) {
  const r = await ctx.request[method](base + p, { timeout: 120000, ...(data !== undefined ? { data } : {}), ...opts });
  const json = await r.json().catch(() => null);
  return { status: r.status(), json };
}
const ok = async (p, what) => { const r = await p; assert.ok(r.status === 200, `${what}: ${r.status} ${JSON.stringify(r.json).slice(0, 300)}`); return r.json; };
async function shot(name, pg = page) { if (shots) await pg.screenshot({ path: path.join(shots, `${String(++shotN).padStart(2, "0")}-${name}-${vw}.png`) }); }
async function upload(pid, file) {
  return ok(call("post", `/api/projects/${pid}/upload`, undefined, { multipart: { files: { name: file, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(fx, file)) } } }), `upload ${file}`);
}
async function takeoff(pid, sheets, shapes, opts = {}) {
  const ann = await ok(call("get", `/api/projects/${pid}/canvas/annotations`), "annotations");
  await ok(call("put", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev, sheets: sheets.map(SCALE), conditions: CONDITIONS, shapes }), "put annotations");
  return ok(call("post", `/api/projects/${pid}/canvas/commit`, opts), "commit");
}
async function priceFinishes(pid) {
  for (const [label, price] of [["VCT-1", 3.25], ["SV-1", 6.10]]) await ok(call("post", `/api/projects/${pid}/edit`, { target: "finish_price", fields: { label, price } }), `price ${label}`);
}
async function fresh(url) { await page.goto(url); await page.reload(); }
async function openAddenda(pid, reload = false) {
  await page.goto(`${base}/projects/${pid}#documents`);
  if (reload) await page.reload();   // after a change made through the API (the page did not make it)
  await page.getByRole("tab", { name: /Addenda/ }).first().click({ timeout: 60000 });
  await page.getByText("Record an addendum").waitFor({ timeout: 60000 });
}
async function recordInUI(pid, file, number, date) {
  await openAddenda(pid);
  await page.locator(".addenda-embedded input[type=file]").first().setInputFiles(path.join(fx, file));
  await page.getByText(`${file}`, { exact: false }).first().waitFor({ timeout: 60000 });
  await page.locator('input[name="addendum-number"]').fill(number);
  await page.locator('input[name="addendum-date"]').fill(date);
  const box = page.locator("label", { hasText: file }).locator("input[type=checkbox]").first();
  if (!(await box.isChecked())) await box.check();
  await page.getByRole("button", { name: "Record addendum" }).click();
  await page.locator(`[data-addendum]`).first().waitFor({ timeout: 60000 });
}
async function openChange(label) {
  const det = page.locator("[data-addendum-money]").filter({ hasText: `Change since ${label}` }).first();
  if (!(await det.evaluate((d) => d.open))) await det.locator("summary").click();
  return det;
}

try {
  assert.equal((await ok(call("get", "/api/account"), "account")).state, "signed_out", "the money path runs signed out");

  // ── project C: priced before the addendum ──
  const pid = (await ok(call("post", "/api/projects", { name: "Maple Street Clinic — money path" }), "project")).id;
  await upload(pid, BID);
  await takeoff(pid, [A21], [room("s104", A21, "c-vct", [60, 0, 80, 16], "104 EXAM 1"), room("s105", A21, "c-sv", [80, 0, 100, 16], "105 EXAM 2")]);
  await priceFinishes(pid);
  const before = (await ok(call("get", `/api/projects/${pid}/priced-estimate?live=1`), "priced")).totals.bid_total;

  // record Addendum 1 in Documents › Addenda; pairing is by hand (API here: the picker is covered by free-addenda.mjs)
  await recordInUI(pid, ADD, "1", "2026-11-16");
  const recs = (await ok(call("get", `/api/projects/${pid}/addenda`), "addenda")).addenda;
  const a1 = recs[0];
  assert.equal(a1.ack, "pending", "recording never acknowledges");
  assert.deepEqual((await ok(call("get", `/api/projects/${pid}`), "project")).addenda || [], [], "the proposal's list is unchanged");
  await ok(call("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: ADD21, revises: A21 }), "pair A2.1");
  // the rooms redrawn on the addendum's A2.1 (Add 1 moves the wall 6 ft east: 104 = 416 SF, 105 = 224 SF)
  await takeoff(pid, [A21, ADD21], [room("s104b", ADD21, "c-vct", [60, 0, 86, 16], "104 EXAM 1"), room("s105b", ADD21, "c-sv", [86, 0, 100, 16], "105 EXAM 2")]);
  await openAddenda(pid);
  const ack = page.locator("[data-addendum-ack]").first();
  assert.equal(await ack.getAttribute("data-addendum-ack"), "pending");
  assert.match(await ack.innerText(), /Addendum 1 is recorded but not acknowledged on the proposal/);
  let det = await openChange("Addendum 1");
  await det.locator("[data-money-headline]").waitFor({ timeout: 60000 });
  const headline = await det.locator("[data-money-headline]").innerText();
  assert.match(headline, /Addendum 1 · [+−]\$[\d,]+\.\d\d sell/, headline);
  assert.match(headline, /· 2 lines ·/, "the headline counts the rows listed");
  const table = await det.locator("table").first().innerText();
  for (const want of ["416 SF", "+96 SF", "−96 SF", "$3.25", "$6.10", "Material", "A2.1"]) assert.ok(table.includes(want), `${want} in:\n${table}`);
  const heads = await det.locator("thead").first().textContent();
  for (const want of ["Unit price (bid)", "Direct cost change", "Sheets", "Role"]) assert.ok(heads.includes(want), `${want} in ${heads}`);
  assert.doesNotMatch(table, /\d\.\d{3,}/, "no float noise");
  assert.equal(await det.locator("tbody tr").count(), 2);
  await det.scrollIntoViewIfNeeded();
  await shot("change-since-addendum-1");

  // acknowledge: the estimator's act; printed once as the bid form asks
  await ack.getByRole("button", { name: "Acknowledge on proposal" }).click();
  await page.locator('[data-addendum-ack="acknowledged"]').first().waitFor();
  assert.match(await page.locator('[data-addendum-ack="acknowledged"]').first().innerText(), /Addendum No\. 1 dated 2026-11-16/);
  await shot("acknowledged");
  const proposal = await ctx.request.get(`${base}/api/projects/${pid}/proposal?format=html&draft=1`);
  const html = await proposal.text();
  assert.equal(html.split("Addendum No. 1 dated Nov 16, 2026").length - 1, 1, "printed once");
  await page.goto(`${base}/projects/${pid}#proposal/compose/addenda`);
  const tick = page.locator(".pp-addenda input[type=checkbox]").first();
  await tick.waitFor({ timeout: 60000 });
  assert.ok(await tick.isChecked(), "Proposal › Addenda shows it acknowledged");
  await page.locator(".pp-addenda").first().scrollIntoViewIfNeeded();
  await shot("proposal-addenda-acknowledged");

  // mark priced, then the bid goes out and is awarded with no amount
  await openAddenda(pid);
  det = await openChange("Addendum 1");
  await det.getByRole("button", { name: "Mark Addendum 1 priced" }).click();
  await det.getByRole("button", { name: "Reopen pricing" }).waitFor();
  assert.match(await det.locator("[data-money-headline]").innerText(), /priced /);
  await ok(call("post", `/api/projects/${pid}/status`, { status: "submitted" }), "submitted");
  await ok(call("post", `/api/projects/${pid}/accept-bid`, {}), "won, no amount");
  const after = (await ok(call("get", `/api/projects/${pid}/priced-estimate?live=1`), "priced")).totals.bid_total;
  assert.notEqual(before, after);
  await openAddenda(pid, true);
  det = await openChange("Addendum 1");
  await det.locator("[data-bid-includes]").waitFor({ timeout: 60000 });
  assert.equal(await det.getByRole("button", { name: "Create change order" }).count(), 0, "B01: no change order re-billing the bid");
  await det.scrollIntoViewIfNeeded();
  await shot("awarded-bid-includes-addendum");
  // the API refuses it too, and Purchasing's takeoff change says nothing changed (B01, B58)
  const refused = await call("post", `/api/projects/${pid}/change-orders`, { from_takeoff: true, addendum_id: a1.id });
  assert.equal(refused.status, 409);
  assert.match(refused.json.detail.message, /Bid #1 already includes Addendum 1/);
  await fresh(`${base}/projects/${pid}#purchasing/changes`);   // the bid was sent and awarded through the API
  await page.getByRole("button", { name: "Create from takeoff change" }).first().click({ timeout: 60000 });
  await page.getByText("Nothing changed since bid #1.").first().waitFor({ timeout: 30000 });
  const figs = await page.locator(".pu-figs").first().innerText();
  assert.match(figs, new RegExp(`\\$${after.toLocaleString("en-US", { minimumFractionDigits: 2 }).replace(/[.$]/g, "\\$&")}`), `the award is the bid (B60): ${figs}`);
  await shot("purchasing-nothing-changed");
  assert.equal((await ok(call("get", `/api/projects/${pid}/change-orders`), "orders")).orders.length, 0, "no empty draft");

  // ── an ASI after award: the Architect prompt, a change order from its window with the G701 figures ──
  await upload(pid, ASI);
  const asi = (await ok(call("post", `/api/projects/${pid}/addenda`, { files: [ASI], kind: "asi", number: "001", date: "2026-12-02" }), "record ASI")).recorded;
  await ok(call("post", `/api/projects/${pid}/sheet-revisions/link`, { sheet_id: ASI21, revises: ADD21 }), "pair ASI A2.1");
  await takeoff(pid, [A21, ADD21, ASI21], [room("s104b", ASI21, "c-vct", [60, 0, 86, 16], "104 EXAM 1"), room("s105c", ASI21, "c-sv", [86, 0, 93, 16], "105 EXAM 2"),
    room("s105d", ASI21, "c-vct", [93, 0, 100, 16], "105A")], { locked_ok: true });
  await openAddenda(pid, true);
  assert.equal(await page.locator(`[data-addendum="${asi.id}"] [data-addendum-ack]`).count(), 0, "an ASI needs no acknowledgement");
  det = await openChange("ASI 001");
  await det.locator('[data-warning="asi_notify"]').waitFor({ timeout: 60000 });
  await det.getByRole("button", { name: "Create change order" }).click();
  await det.getByRole("status").filter({ hasText: /CO-001 created from ASI 001/ }).waitFor({ timeout: 60000 });
  await det.scrollIntoViewIfNeeded();
  await shot("asi-change-order-created");
  await fresh(`${base}/projects/${pid}#purchasing/changes`);
  await page.getByRole("combobox", { name: "Change order" }).selectOption({ index: 1 });
  const g = page.locator("[data-g701]").first();
  await g.waitFor({ timeout: 30000 });
  assert.match(await g.textContent(), /Original contract sum[\s\S]*\$[\d,]+\.\d\d[\s\S]*New contract sum/);
  assert.ok((await page.locator("[data-line-sheets]").count()) > 0, "each line names its sheet");
  const qty = await page.getByRole("spinbutton", { name: /Change quantity 1/ }).inputValue();
  assert.match(qty, /^-?\d+(\.\d{1,2})?$/, `quantity as people write it: ${qty}`);
  await page.locator("[data-g701]").scrollIntoViewIfNeeded();
  await shot("change-order-g701");
  const doc = await (await ctx.request.get(`${base}/api/projects/${pid}/change-orders/CO-001/document?format=html`)).text();
  assert.match(doc, /The original contract sum was/);
  assert.match(doc, /From ASI 001/);
  assert.doesNotMatch(doc, /\d\.\d{5,}/, "no float noise on the document");

  // ── delete an acknowledged record: its line leaves the proposal (B07) ──
  const pidE = (await ok(call("post", "/api/projects", { name: "Maple Street Clinic — delete" }), "project E")).id;
  await upload(pidE, BID); await upload(pidE, ADD);
  const e1 = (await ok(call("post", `/api/projects/${pidE}/addenda`, { files: [ADD], number: "1", date: "2026-11-16" }), "record E")).recorded;
  await ok(call("post", `/api/projects/${pidE}/addenda/${e1.id}/acknowledge`, { acknowledged: true }), "ack E");
  await openAddenda(pidE);
  const del = page.locator(`[data-addendum="${e1.id}"]`).getByRole("button", { name: "Delete record" });
  await del.click();
  await page.locator(`[data-addendum="${e1.id}"]`).getByRole("button", { name: "Really delete the record?" }).click();
  await page.locator(`[data-addendum="${e1.id}"]`).waitFor({ state: "detached", timeout: 30000 });
  assert.deepEqual((await ok(call("get", `/api/projects/${pidE}`), "project E")).addenda || [], []);
  const htmlE = await (await ctx.request.get(`${base}/api/projects/${pidE}/proposal?format=html&draft=1`)).text();
  assert.doesNotMatch(htmlE, /Addendum No\. 1/);

  // ── an empty estimate when the addendum arrived: totals, not a change (B22) ──
  const pidD = (await ok(call("post", "/api/projects", { name: "Maple Street Clinic — empty estimate" }), "project D")).id;
  await upload(pidD, BID); await upload(pidD, ADD);
  await ok(call("post", `/api/projects/${pidD}/addenda`, { files: [ADD], number: "1", date: "2026-11-16" }), "record D");
  await takeoff(pidD, [ADD21], [room("d104", ADD21, "c-vct", [60, 0, 86, 16], "104 EXAM 1"), room("d105", ADD21, "c-sv", [86, 0, 100, 16], "105 EXAM 2")]);
  await priceFinishes(pidD);
  await openAddenda(pidD);
  det = await openChange("Addendum 1");
  await det.locator("[data-empty-baseline]").waitFor({ timeout: 60000 });
  assert.match(await det.locator("[data-empty-baseline]").innerText(), /No priced estimate existed when Addendum 1 was recorded; showing totals, not changes/);
  assert.equal(await det.locator("table").count(), 0);
  await shot("empty-estimate-baseline");

  // ── project B: the bid went out BEFORE the addendum — reprice from the addendum, tagged; summary and Overview ──
  const pidB = (await ok(call("post", "/api/projects", { name: "Maple Street Clinic — repriced" }), "project B")).id;
  await upload(pidB, BID); await upload(pidB, ADD);
  await takeoff(pidB, [A21], [room("b104", A21, "c-vct", [60, 0, 80, 16], "104 EXAM 1"), room("b105", A21, "c-sv", [80, 0, 100, 16], "105 EXAM 2")]);
  await priceFinishes(pidB);
  await ok(call("post", `/api/projects/${pidB}/status`, { status: "submitted" }), "B submitted");
  const b1 = (await ok(call("post", `/api/projects/${pidB}/addenda`, { files: [ADD], number: "1", date: "2026-11-16" }), "record B")).recorded;
  await ok(call("post", `/api/projects/${pidB}/sheet-revisions/link`, { sheet_id: ADD21, revises: A21 }), "pair B");
  await takeoff(pidB, [A21, ADD21], [room("b104b", ADD21, "c-vct", [60, 0, 86, 16], "104 EXAM 1"), room("b105b", ADD21, "c-sv", [86, 0, 100, 16], "105 EXAM 2")], { locked_ok: true });
  await ok(call("post", `/api/projects/${pidB}/edit`, { target: "sub_quote_add", id: "sq-e2e-1", fields: { package: "Resilient flooring", vendor: "Example Flooring (fictional)", amount: 1200, addenda: "No addenda received" }, locked_ok: true }), "sub quote");
  await openAddenda(pidB, true);
  det = await openChange("Addendum 1");
  await det.getByRole("button", { name: "Reprice bid from this addendum" }).click();
  await det.getByRole("button", { name: "Save repriced bid" }).click();
  await det.getByRole("status").filter({ hasText: /Bid #2 saved from Addendum 1/ }).waitFor({ timeout: 60000 });
  const versions = (await ok(call("get", `/api/projects/${pidB}/estimate-versions`), "versions")).versions;
  assert.ok(versions.some((v) => v.ref === "bid:2" && v.addendum_id === b1.id), "the freeze is tagged with the addendum");
  await det.scrollIntoViewIfNeeded();
  await shot("repriced-from-addendum");
  const summary = page.locator("[data-addenda-money-summary]");
  await summary.scrollIntoViewIfNeeded();
  assert.match(await summary.locator("[data-reconciliation]").innerText(), /= now \$[\d,]+\.\d\d/);
  await shot("addenda-money-summary");
  await page.goto(`${base}/projects/${pidB}#overview`);
  const dash = page.locator(`[data-dashboard-addendum="${b1.id}"]`);
  await dash.waitFor({ timeout: 60000 });
  await dash.filter({ hasText: /−\$[\d,]+\.\d\d/ }).waitFor({ timeout: 30000 });   // its price impact, from the money view
  assert.match(await dash.innerText(), /Addendum 1[\s\S]*1 sheet · all paired · −\$[\d,]+\.\d\d/);
  assert.match(await dash.innerText(), /not acknowledged/);
  await dash.scrollIntoViewIfNeeded();
  await shot("overview-addendum-row");
  await page.goto(`${base}/projects/${pidB}#estimate`);
  await page.locator(".pw-estimate, [data-tour], body").first().waitFor();
  await page.getByRole("button", { name: /More|⋯|Estimate actions/ }).last().click({ timeout: 60000 });
  await page.getByRole("menuitem", { name: /Bid settings/ }).click();
  const lag = page.locator("[data-addenda-lag]").first();
  await lag.waitFor({ timeout: 60000 });
  assert.match(await lag.innerText(), /Addendum 1 not confirmed/);
  await lag.scrollIntoViewIfNeeded();
  await shot("sub-quote-addenda-lag");

  // ── the table in Spanish and German ──
  for (const [lang, want] of [["es", /Precio unitario \(oferta\)/], ["de", /Einheitspreis \(Angebot\)/]]) {
    const l = await context(lang);
    await l.page.goto(`${base}/projects/${pid}#documents`);
    await l.page.locator("[role=tab]").filter({ hasText: /Adend|Nachträge|Addenda/ }).first().click({ timeout: 60000 });
    // the record's label is said in the reader's language ("Adenda 1", "Nachtrag 1"; it was English in every language)
    const d = l.page.locator("[data-addendum-money]").filter({ hasText: { es: "Adenda 1", de: "Nachtrag 1" }[lang] }).first();
    await d.locator("summary").click({ timeout: 60000 });
    await d.locator("table").first().waitFor({ timeout: 60000 });
    const head = await d.locator("thead").first().textContent();
    assert.match(head, want, `${lang}: ${head}`);
    await d.scrollIntoViewIfNeeded();
    await shot(`change-since-${lang}`, l.page);
    await l.ctx.close();
  }
  // the one refusal asked for on purpose (Create from takeoff change: 409 "Nothing changed since bid #1.") is logged by
  // the browser as a failed resource; nothing else may be
  const expected409 = problems.filter((p) => /status of 409/.test(p));
  assert.ok(expected409.length <= 1, `unexpected 409s: ${expected409.join("; ")}`);
  assert.deepEqual(problems.filter((p) => !/status of 409/.test(p)), [], "no console errors, no server errors");
  console.log(`addenda money e2e (${vw}x${vh}): ok`);
} finally {
  await browser.close();
}
