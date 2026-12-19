// The free geometry tools, with NO account and NO Plan Indexer (the owner's rule): Symbol sweep (one sheet, every sheet,
// already-counted left out, "count them again", a scan, a 3,000-symbol sheet is in the unit suites), area / cut / linear
// with rise and drop legs / wall area with its own height, line trace, One-click, Zone check, markups, Copy text, live
// {{qty}} in a note. Every number is checked against what was drawn, by hand. Every /api request is recorded: none may
// be answered 402 (no free tool calls a paid route).
//
//   python e2e/geometry-plan.py /tmp/geo
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_DIR=/tmp/geo node e2e/geometry-free-tools.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
const dir = process.env.OTP_E2E_DIR || "/tmp/geo";
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(dir, "evidence");
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base }).catch(() => {});
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [], refused = [], failed = [], routes = new Set();
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (!r.url().startsWith(base + "/api/")) return;
  const k = `${r.request().method()} ${r.url().replace(base, "").split("?")[0].replace(/\/[0-9a-f-]{8,}(?=\/|$)/g, "/:id")}`;
  routes.add(k);
  if (r.status() === 402) refused.push(k);
  else if (r.status() >= 400) failed.push(`${r.status()} ${k}`);   // local mode: opening a canvas and using the free tools asks for nothing that is refused
});
const api = async (method, url, data) => {
  const r = await context.request[method](base + "/api" + url, data ? { data } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const shot = (name) => page.screenshot({ path: path.join(evidence, `${name}.png`) });
const log = [];
const step = async (name, fn) => {
  try { const got = await fn(); log.push({ step: name, ok: true, ...(got || {}) }); console.log("ok  ", name, got ? JSON.stringify(got) : ""); }
  catch (e) { await shot(`${name}-FAILED`).catch(() => {}); log.push({ step: name, ok: false, error: e.message }); console.log("FAIL", name, e.message); throw e; }
};

const cond = (id, tag, o = {}) => ({ id, finish_tag: tag, color: "#37866a", fill: "#37866a", hatch: "solid", multiplier: 1, buildup: [], work_package_id: "general", trade: "general", ...o });
async function newProject(name, pdf, conditions, sheets) {
  const pid = (await api("post", "/projects", { name })).id;
  const r = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: path.basename(pdf), mimeType: "application/pdf", buffer: fs.readFileSync(pdf) } } });
  assert(r.ok(), await r.text());
  const a = await api("get", `/projects/${pid}/canvas/annotations`);
  await api("put", `/projects/${pid}/canvas/annotations`, { ...a, base_rev: a.rev, conditions, sheets: sheets.map((id) => ({ sheet_id: id, units_per_px: 1 / (id.startsWith("rooms") ? 18 : 9), scale_origin: { confirmed: true } })), sheet_tabs: sheets });
  return pid;
}
const ann = (pid) => api("get", `/projects/${pid}/canvas/annotations`);
async function open(pid, sheet) {
  await page.goto(base + `/projects/${pid}/canvas?sheet=${encodeURIComponent(sheet)}`);
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(1200);
}
let PG = { w: 1728, h: 2592 };
const at = async (x, y) => { const b = await page.locator("[data-presence-stage] > canvas").first().boundingBox(); return [b.x + (b.width * x) / PG.w, b.y + (b.height * y) / PG.h]; };
const click = async (x, y) => page.mouse.click(...(await at(x, y)));
const move = async (x, y) => page.mouse.move(...(await at(x, y)));
const rail = (n) => page.locator("[data-tool-rail]").getByRole("button", { name: n, exact: true });
const tray = async (label) => {
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "More tools" }).first().click();
  await page.locator("#cv-tool-tray").getByRole("button", { name: label, exact: true }).first().click();
};
const activate = async (tag) => { await page.keyboard.press("Escape"); await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); };
const waitAnn = async (pid, pred, what) => { for (let i = 0; i < 100; i++) { const a = await ann(pid); if (pred(a)) return a; await page.waitForTimeout(200); } throw new Error("never saved: " + what); };
const near = (a, b, tol, what) => assert(Math.abs(a - b) <= tol, `${what}: ${a} vs ${b} (±${tol})`);

try {
  await page.goto(base + "/");
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
  const conds = [cond("fx", "FX-1", { measure_kind: "count" }), cond("fl", "FLOOR", { measure_kind: "area", work_package_id: "flooring", trade: "flooring", flooring_type: "carpet_tile" }),
    cond("lf", "BASE", { measure_kind: "linear" }), cond("wl", "WALL", { measure_kind: "area", height_ft: 9, work_package_id: "flooring", trade: "flooring", flooring_type: "ceramic" })];
  const set3 = path.join(dir, "set3.pdf");

  // ── Symbol sweep: a hand count of 72 / 28 / (scan) ──
  const pid = await newProject("Geometry sweep", set3, conds, ["set3.pdf", "set3.pdf#2", "set3.pdf#3"]);
  const sweepFrom = async (sheet, [x, y]) => {
    await open(pid, sheet); await activate("FX-1"); await tray("Count all like this");
    await click(x - 6, y - 6); await page.waitForTimeout(200); await click(x + 22, y + 29);
    const p = page.getByText(/^\d+ found: /).first(); await p.waitFor({ timeout: 90000 });
    return (await p.innerText()).replace(/\n/g, " / ");
  };
  const fxCount = async () => (await ann(pid)).shapes.filter((s) => s.condition_id === "fx").length;
  await step("sweep-one-sheet-matches-the-hand-count", async () => {
    const t = await sweepFrom("set3.pdf", [260, 360]);
    assert.match(t, /^72 found: 72 sure, 0 to check/, "72 symbols, the 3 look-alike circles left out");
    // The sheet search must be reachable even while the toast is visible.
    const hit = await page.evaluate(() => { const b = [...document.querySelectorAll("button")].find((x) => /^All sheets/.test(x.innerText)); if (!b) return "missing"; const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return e === b || b.contains(e) ? "ok" : "covered by " + (e?.closest("[data-tool-rail]") ? "the tool bar" : e?.className); });
    assert.equal(hit, "ok", "the All sheets… button is reachable");
    const keep = await page.evaluate(() => { const b = [...document.querySelectorAll("button")].find((x) => /^Dismiss \d+ matches/.test(x.innerText)); const r = b.getBoundingClientRect(); const e = document.elementFromPoint(r.right - 4, r.y + r.height / 2); return b.contains(e); });
    assert(keep, "the review panel's buttons are not under the panel tabs");
    await shot("sweep-72");
    await page.locator("[data-sweep-next]").click();
    await page.locator('[data-sweep-match="12"]').click();
    const compare = page.locator("[data-sweep-compare] canvas");
    await compare.last().waitFor();
    assert.equal(await compare.count(), 2);
    for (const canvas of await compare.all()) {
      assert(await canvas.evaluate(c => c.getContext("2d").getImageData(0,0,c.width,c.height).data.some(v=>v<128)), "each crop contains ink");
    }
    await page.locator("[data-sweep-picked] button").click();
    assert.match(await page.locator("[data-sweep-commit]").innerText(), /Keep 71/);
    await shot("sweep-compare");
    await page.locator("[data-sweep-picked] button").click();
    await page.locator("[data-sweep-prev]").click();
    await page.getByRole("button", { name: /^Keep 72 as FX-1/ }).click();
    for (let i = 0; i < 50 && (await fxCount()) < 72; i++) await page.waitForTimeout(200);
    assert.equal(await fxCount(), 72, "the seed is one of the 72, not a 73rd");
    return { found: t };
  });
  await step("sweep-skips-the-counted-and-counts-them-again-on-request", async () => {
    const t = await sweepFrom("set3.pdf", [260, 360]);
    assert.match(t, /^72 found: 0 sure, 0 to check, 72 already counted/);
    assert.equal(await fxCount(), 72, "a review alone saves nothing");
    await page.locator("[data-sweep-recount]").click(); await page.waitForTimeout(800);
    await page.getByRole("button", { name: /^Keep 72 as FX-1/ }).click();
    for (let i = 0; i < 50 && (await fxCount()) < 144; i++) await page.waitForTimeout(200);
    assert.equal(await fxCount(), 144, "counted again on purpose");
    await page.keyboard.press("Control+z"); await page.waitForTimeout(1500);
    assert.equal(await fxCount(), 72, "one undo takes the re-count back");
  });
  await step("sweep-on-every-sheet-and-the-scan-says-why", async () => {
    await open(pid, "set3.pdf#2"); await activate("FX-1"); await tray("Count all like this");
    await click(334, 434); await page.waitForTimeout(200); await click(362, 469);
    // sheet 2: 28 symbols
    await page.getByText(/^28 found: /).first().waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: /^Dismiss/ }).click().catch(() => {});
    await page.keyboard.press("Escape");
    await open(pid, "set3.pdf"); await activate("FX-1"); await tray("Count all like this");
    await click(254, 354); await page.waitForTimeout(200); await click(282, 389);
    await page.getByText(/^\d+ found: /).first().waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: /^All sheets/ }).click();
    const rev = page.locator("[data-sweep-all-review]"); await rev.waitFor({ timeout: 120000 });
    await page.waitForFunction(() => /set3 · 3/.test(document.querySelector("[data-sweep-all-review]")?.innerText || ""), null, { timeout: 120000 });
    await page.waitForTimeout(2500);
    const t = (await rev.innerText()).replace(/\n+/g, " | ");
    assert.match(t, /set3 \(seed\) — 71 matches/, "sheet 1: 72 less the seed");
    assert.match(t, /set3 · 2 — 28 matches/, "sheet 2: 28");
    assert.match(t, /72 already counted/);
    assert.match(t, /Keep 28 as FX-1/, "only new markers are in the preview");
    assert.match(t, /set3 · 3 — not searched.*no vector linework/);
    await shot("sweep-all-sheets");
    await rev.locator("[data-set-keep]").click();
    await waitAnn(pid, a=>a.shapes.length===100, "72 + 28");
    await page.keyboard.press("Control+z");
    await waitAnn(pid, a=>a.shapes.length===72, "undo every new marker at once");
    return { review: t.slice(0, 200) };
  });

  await step("sweep-from-a-legend-review-and-correct", async () => {
    await sweepFrom("set3.pdf", [260,360]);
    await page.locator("[data-sweep-legend]").click();
    const rev = page.locator("[data-sweep-all-review]");
    const rows = rev.locator("[data-sweep-sheet]");
    await rows.last().waitFor();
    assert(await rows.first().getByRole("checkbox").isDisabled());
    assert.match(await rows.first().innerText(), /legend/);
    await rows.nth(1).getByRole("button", {name:"Review"}).click();
    await rev.getByLabel("Next placement").click();
    await rev.locator("[data-sweep-compare] canvas").last().waitFor();
    await rev.locator("[data-set-toggle]").click();
    assert.match(await rev.locator("[data-set-keep]").innerText(), /Keep 27 as FX-1/);
    await shot("sweep-legend");
    await rev.locator("[data-set-keep]").click();
    const a = await waitAnn(pid, x=>x.shapes.length===99, "27 new markers");
    assert.equal(a.shapes.filter(s=>s.sheet_id==="set3.pdf#2").length,27);
  });

  await step("sweep-legend-exceptions-and-multi-sheet-undo", async () => {
    const legend = await newProject("Legend checks", path.join(dir,"legend.pdf"), conds,
      ["legend.pdf","legend.pdf#2","legend.pdf#3"]);
    await open(legend,"legend.pdf");
    await activate("FX-1");
    await tray("Count all like this");
    await click(254,354); await page.waitForTimeout(200); await click(282,389);
    await page.locator("[data-sweep-legend]").click();
    const rev = page.locator("[data-sweep-all-review]");
    const keep = rev.locator("[data-set-keep]");
    await keep.waitFor();
    assert.match(await keep.innerText(), /Keep 7 as FX-1/);
    await rev.getByRole("button",{name:"To check",exact:true}).click();
    assert.equal(await rev.locator("[data-sweep-sheet]").count(),1);
    await rev.getByRole("button",{name:"Clear visible"}).click();
    assert.match(await keep.innerText(), /Keep 3 as FX-1/);
    await rev.getByRole("button",{name:"Select visible"}).click();
    await rev.getByRole("button",{name:"To check",exact:true}).click();
    await rev.getByRole("button",{name:"Review"}).first().click();
    await rev.locator("[data-sweep-compare] canvas").last().waitFor();
    await shot("sweep-exception");
    await rev.locator("[data-set-accept]").click();
    assert.match(await keep.innerText(), /Keep 8 as FX-1/);
    await rev.getByRole("button",{name:/Included · reopen/}).click();
    assert.match(await keep.innerText(), /Keep 7 as FX-1/);
    await rev.locator("[data-set-accept]").click();
    await keep.click();
    const a = await waitAnn(legend,x=>x.shapes.length===8,"accepted exception with seven matches");
    assert.equal(a.shapes.filter(s=>s.sheet_id==="legend.pdf#2").length,5);
    assert.equal(a.shapes.filter(s=>s.sheet_id==="legend.pdf#3").length,3);
    await page.keyboard.press("Control+z");
    await waitAnn(legend,x=>!x.shapes.length,"one undo for both sheets");
  });

  if (!process.env.OTP_E2E_SWEEP_ONLY) {
  // ── area, cut, linear with legs, wall area, trace, zone check, qty note, markups, copy text ──
  const pid2 = await newProject("Geometry numbers", set3, conds, ["set3.pdf", "set3.pdf#2", "set3.pdf#3"]);
  await step("linear-legs-area-cut-wall-by-hand", async () => {
    await open(pid2, "set3.pdf");
    await activate("BASE");
    const rise = page.locator('input[aria-label="Condition rise in feet"]').first(), drop = page.locator('input[aria-label="Condition drop in feet"]').first();
    await rise.fill("3"); await rise.press("Tab"); await drop.fill("2"); await drop.press("Tab"); await page.waitForTimeout(500);
    await rail("Linear").click();
    await click(200, 1500); await page.waitForTimeout(150); await click(650, 1500); await page.keyboard.press("Enter");     // 450 pt = 100'
    let a = await waitAnn(pid2, (x) => x.shapes.length >= 1, "the run");
    near(a.shapes[0].computed.perimeter_lf, 105, 0.005, "100' + 3' rise + 2' drop");
    assert.equal(a.shapes[0].computed.plan_lf, 100);
    await activate("FLOOR"); await rail("Area").click();
    for (const [x, y] of [[700, 1500], [1105, 1500], [1105, 1725], [700, 1725]]) { await click(x, y); await page.waitForTimeout(120); }   // 90' x 50'
    await page.keyboard.press("Enter");
    a = await waitAnn(pid2, (x) => x.shapes.length >= 2, "the area");
    near(a.shapes[1].computed.area_sf, 4500, 0.01, "90' x 50'");
    await rail("Cut").click(); await page.getByRole("radio", { name: /^Rectangle cutout/ }).click();
    await click(800, 1560); await page.waitForTimeout(150); await click(845, 1605);                                           // 10' x 10'
    a = await waitAnn(pid2, (x) => x.shapes.some((s) => s.measure_role === "floor_area" && s.computed.area_sf === 4400), "the cut");
    await page.keyboard.press("Escape"); await activate("WALL");
    await page.getByRole("button", { name: "More tools" }).first().click(); await page.locator("#cv-tool-tray").getByRole("button", { name: /^Wall area/ }).first().click();
    await click(200, 1900); await page.waitForTimeout(150); await click(650, 1900); await page.keyboard.press("Enter");       // 100' x 9'
    a = await waitAnn(pid2, (x) => x.shapes.some((s) => s.measure_role === "surface_area"), "the wall");
    near(a.shapes.find((s) => s.measure_role === "surface_area").computed.area_sf, 900, 0.01, "100' of wall x 9'");
    // this wall's own height
    await page.keyboard.press("Escape"); await rail("Select").click(); await click(425, 1900); await page.waitForTimeout(600);
    const h = page.getByLabel("Selected wall height in feet"); await h.fill("4"); await h.press("Tab");
    a = await waitAnn(pid2, (x) => x.shapes.some((s) => s.measure_role === "surface_area" && s.computed.area_sf === 400), "the wall's own 4' height");
    return { linear_lf: 105, area_sf: 4500, net_sf: 4400, wall_sf: 900, wall_own_height_sf: 400 };
  });
  await step("line-trace-measures-the-drawn-run", async () => {
    await activate("BASE"); await page.keyboard.press("Escape");
    await page.keyboard.press("Shift+L");
    await move(700, 300); await page.waitForTimeout(1500);
    await click(700, 300); await page.waitForTimeout(800); await page.keyboard.press("Enter");
    const a = await waitAnn(pid2, (x) => x.shapes.some((s) => s.origin?.method === "traced"), "the traced run");
    const t = a.shapes.find((s) => s.origin?.method === "traced");
    near(t.computed.plan_lf, 712.44, 0.01, "the wall box's outer line: 2 x 1000 pt + 2 x 603 pt = 3206 pt / 4.5");
    near(t.computed.perimeter_lf, 717.44, 0.01, "plus BASE's 3' rise and 2' drop, as for a hand-drawn run");
  });
  await step("zone-check-reads-back-the-numbers-and-saves-nothing", async () => {
    const n0 = (await ann(pid2)).shapes.length;
    await tray("Totals in an area");
    for (const [x, y] of [[150, 1400], [1200, 1400], [1200, 1800], [150, 1800]]) { await click(x, y); await page.waitForTimeout(120); }
    await page.keyboard.press("Enter");
    const panel = page.locator("text=Zone check").first(); await panel.waitFor();
    await page.getByText(/4,400 SF/).last().waitFor({ timeout: 10000 });
    assert.equal((await ann(pid2)).shapes.length, n0, "a check saves no takeoff");
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
  });
  await step("qty-in-a-note-follows-the-count", async () => {
    const pid3 = await newProject("Geometry qty", set3, conds, ["set3.pdf"]);
    await open(pid3, "set3.pdf"); await activate("FX-1"); await tray("Count all like this");
    await click(254, 354); await page.waitForTimeout(200); await click(282, 389);
    await page.getByText(/^\d+ found: /).first().waitFor({ timeout: 90000 });
    await page.getByRole("button", { name: /^Keep 72 as FX-1/ }).click(); await page.waitForTimeout(2500);
    await activate("FX-1"); await tray("Text"); await click(300, 1400); await page.waitForTimeout(400);
    await page.keyboard.type("Install x{{qty}} fixtures"); await page.keyboard.press("Enter"); await page.waitForTimeout(1500);
    const seen = async () => (await page.locator("body").innerText()).split("\n").filter((l) => /^Install x\d+ EA fixtures/.test(l));
    assert.deepEqual(await seen(), ["Install x72 EA fixtures"]);
    await activate("FX-1"); await rail("Count").click(); await click(900, 1500); await page.waitForTimeout(1200);
    assert.deepEqual(await seen(), ["Install x73 EA fixtures"], "one more fixture counted, the note says 73");
    await page.keyboard.press("Control+z"); await page.waitForTimeout(1000);
    assert.deepEqual(await seen(), ["Install x72 EA fixtures"], "undone, 72 again");
    const a = await ann(pid3);
    assert.equal(a.markups.find((m) => m.type === "text").text, "Install x{{qty}} fixtures", "the stored text keeps the template");
  });
  await step("markups-arrow-cloud-callout-text-dimension-highlight-image-survive-a-reload", async () => {
    const pid4 = await newProject("Geometry markups", set3, conds, ["set3.pdf"]);
    await open(pid4, "set3.pdf");
    const dlg = async (text) => {
      await page.waitForTimeout(400);
      const ask = page.locator("[role=dialog],[role=alertdialog]").filter({ has: page.getByRole("button", { name: /^Place (note|cloud|callout)$/ }) });
      if (await ask.count()) { await ask.getByRole("textbox").fill(text); await ask.getByRole("button", { name: /^Place / }).click(); }
      const field = page.getByLabel("Annotation note", { exact: true });
      if (await field.count()) { await field.fill(text); await page.getByRole("button", { name: "Apply note", exact: true }).click(); }
      await page.waitForTimeout(500);
    };
    const types = async () => ((await ann(pid4)).markups || []).map((m) => m.type);
    for (const [tool, pts, note] of [["Arrow", [[800, 1300], [900, 1250]], "arrow note"], ["Cloud", [[300, 1300], [500, 1450]], "cloud note"], ["Callout", [[1000, 1300], [1100, 1350]], "callout note"], ["Dimension", [[200, 1000], [650, 1000]], ""]]) {
      await tray(tool); for (const p of pts) { await click(...p); await page.waitForTimeout(150); } await dlg(note); await page.keyboard.press("Escape");
    }
    await tray("Text"); await click(300, 1600); await page.waitForTimeout(400); await page.keyboard.type("VERIFY BASE"); await page.keyboard.press("Enter"); await page.waitForTimeout(800);
    await tray("Highlight"); const [x1, y1] = await at(300, 1700), [x2, y2] = await at(700, 1700);
    await page.mouse.move(x1, y1); await page.mouse.down(); await page.mouse.move((x1 + x2) / 2, y1 + 2, { steps: 5 }); await page.mouse.move(x2, y2, { steps: 5 }); await page.mouse.up(); await page.waitForTimeout(800);
    await tray("Image"); await click(250, 340); await page.waitForTimeout(150); await click(700, 640); await page.waitForTimeout(1500);
    const want = ["arrow", "cloud", "callout", "dimension", "text", "highlight", "image"];
    for (let i = 0; i < 40 && (await types()).length < 7; i++) await page.waitForTimeout(250);
    assert.deepEqual((await types()).sort(), [...want].sort());
    const dim = (await ann(pid4)).markups.find((m) => m.type === "dimension");
    near(dim.len_ft, 100, 0.01, "the dimension line reads the 100' it spans");
    await page.reload(); await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
    assert.deepEqual((await types()).sort(), [...want].sort(), "all seven after a reload");
    await shot("markups");
  });
  await step("copy-text-from-a-box-and-says-so-on-a-scan", async () => {
    const pid5 = await newProject("Geometry copy", set3, conds, ["set3.pdf", "set3.pdf#3"]);
    await open(pid5, "set3.pdf"); await tray("Copy text");
    await page.getByRole("button", { name: "Copy page text" }).click(); await page.waitForTimeout(1000);
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), "100'-0\"");
    await open(pid5, "set3.pdf#3"); await tray("Copy text");
    await page.getByRole("button", { name: "Copy page text" }).click();
    await page.getByText(/has no text layer/).first().waitFor({ timeout: 10000 });
  });

  await step("snap-on-a-scan-says-there-is-nothing-to-snap-to", async () => {
    const pid7 = await newProject("Geometry snap", set3, conds, ["set3.pdf", "set3.pdf#3"]);
    await open(pid7, "set3.pdf#3");
    await page.keyboard.press("Escape"); await page.getByRole("button", { name: "More tools" }).first().click();
    await page.locator("#cv-tool-tray").getByRole("button", { name: "Snap to lines", exact: true }).first().click();
    await page.getByText(/this sheet is a scan: there are no plan lines to snap to/).first().waitFor({ timeout: 10000 });
    // and on the vector sheet a click 3 pt (0.67') off a wall corner lands on the true crossing of the two wall lines, not on a line end
    await open(pid7, "set3.pdf");
    await page.keyboard.press("Escape"); await page.getByRole("button", { name: "More tools" }).first().click();
    await page.locator("#cv-tool-tray").getByRole("button", { name: "Snap to lines", exact: true }).first().click(); await page.keyboard.press("Escape");
    await page.waitForTimeout(2500);   // the sheet's line index is built after it is drawn
    await activate("BASE"); await rail("Linear").click();
    await click(203, 303); await page.waitForTimeout(150); await click(1197, 303); await page.keyboard.press("Enter");
    const a = await waitAnn(pid7, (x) => x.shapes.length >= 1, "the snapped run");
    const pts = a.shapes[0].verts_norm.map(([x, y]) => [Math.round(x * 1728), Math.round(y * 2592)]);
    assert.deepEqual(pts, [[203, 303], [1200, 303]], "each click moved to where the wall lines cross (the line-end snap alone gave [203,300])");
    await page.keyboard.press("Escape");
  });

  await step("sweep-review-fits-a-phone-and-its-bar-clears-the-tool-bar", async () => {
    const pidP = await newProject("Geometry phone", set3, conds, ["set3.pdf"]);
    await page.setViewportSize({ width: 390, height: 844 });
    await open(pidP, "set3.pdf");
    await page.getByRole("button", { name: /^Conditions/ }).first().click(); await page.waitForTimeout(500);
    await page.locator('[title^="FX-1 — press"]').first().click();
    await page.getByRole("button", { name: /^Conditions/ }).first().click().catch(() => {});
    await tray("Count all like this");
    await click(254, 354); await page.waitForTimeout(200); await click(282, 389);
    await page.getByText(/^72 found: /).first().waitFor({ timeout: 60000 });
    const r = await page.evaluate(() => [...document.querySelectorAll("button")].filter((b) => /^(Keep|Dismiss|All sheets)/.test(b.innerText)).map((b) => { const q = b.getBoundingClientRect(); const e = document.elementFromPoint(q.x + q.width / 2, q.y + q.height / 2); return [b.innerText.trim().slice(0, 12), q.x >= 0 && q.right <= innerWidth, e === b || b.contains(e)]; }));
    assert.equal(r.length, 3);
    for (const [name, on, hit] of r) { assert(on, `${name} is on screen at 390 px`); assert(hit, `${name} is not covered at 390 px`); }
    await page.setViewportSize({ width: 1600, height: 1000 });
  });

  // ── One-click rooms and snapping ──
  PG = { w: 1224, h: 792 };
  const pid6 = await newProject("Geometry rooms", path.join(dir, "rooms.pdf"), [cond("fl", "FLOOR", { measure_kind: "area", work_package_id: "flooring", trade: "flooring", flooring_type: "carpet_tile" })], ["rooms.pdf"]);
  await step("one-click-rooms-are-exact", async () => {
    await open(pid6, "rooms.pdf");
    const got = {};
    for (const [name, [x, y, want]] of Object.entries({ R1: [190, 160, 300], R2: [440, 180, 240], R3: [115, 415, 100], R4: [540, 440, 100] })) {
      await activate("FLOOR"); await tray("Fill a room");
      const before = (await ann(pid6)).shapes.length;
      await move(x, y);
      await page.locator("[data-manual-assistance]").getByText(/SF/).first().waitFor({ timeout: 30000 });
      await click(x, y); await page.keyboard.press("Enter");
      const a = await waitAnn(pid6, (z) => z.shapes.length > before, name);
      near(a.shapes[a.shapes.length - 1].computed.area_sf, want, 0.01, `${name} interior`);
      got[name] = want; await page.keyboard.press("Escape");
    }
    return got;
  });
  }
} finally {
  fs.writeFileSync(path.join(evidence, "geometry-free-tools.json"), JSON.stringify({ log, errors, refused, failed, routes: [...routes].sort() }, null, 2));
  await browser.close();
}
assert.deepEqual(refused, [], "no free geometry tool was answered 402 paid_feature_locked");
assert.deepEqual(failed, [], "no 4xx on any request in local mode");
assert.deepEqual(errors, [], "no page errors");
console.log(JSON.stringify({ ok: true, steps: log.length, routes: routes.size }));
