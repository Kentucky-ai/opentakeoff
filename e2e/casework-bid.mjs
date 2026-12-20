// A casework / millwork sub bids a fictional two-room fit-out end to end in the free local app, signed out:
// company setup, a supplier price list (material + labor per unit) imported to the cent, conditions made from the items,
// markups, a project with its plan, scale + calibration, manual takeoff (linear, rectangle, cut, wall area, count), the
// estimate checked against a hand figure to the cent. Synthetic plan only (e2e/casework-plan.py).
//   python e2e/casework-plan.py /tmp/cw.pdf /tmp/cw-expected.json
//   OTP_E2E_URL=http://127.0.0.1:8770 OTP_E2E_PDF=/tmp/cw.pdf OTP_E2E_EXPECTED=/tmp/cw-expected.json node e2e/casework-bid.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const pw = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const chromium = pw.chromium || pw.default.chromium;
const here = path.dirname(fileURLToPath(import.meta.url));
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8770";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const pdf = process.env.OTP_E2E_PDF;
assert(pdf && fs.existsSync(pdf), "Set OTP_E2E_PDF to the plan from e2e/casework-plan.py");
const exp = JSON.parse(fs.readFileSync(process.env.OTP_E2E_EXPECTED, "utf8"));
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(here, "evidence", "casework-bid");
fs.mkdirSync(evidence, { recursive: true });
const only = (process.env.OTP_E2E_ONLY || "").split(",").filter(Boolean);
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [], failures = [], journal = [], locked402 = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (r.status() >= 500) failures.push(`${r.status()} ${r.request().method()} ${r.url().replace(base, "")}`);
  if (r.url().startsWith(base + "/api/") && r.status() === 402) locked402.push(`${r.request().method()} ${r.url().replace(base, "")}`);
});
let shot = 0;
const snap = async (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });
const api = async (method, url, body) => {
  const r = await context.request[method](base + "/api" + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const near = (a, b, tol, what) => assert(Math.abs(a - b) <= tol, `${what}: ${a} vs ${b} (±${tol})`);
const state = { pid: process.env.OTP_E2E_PID || "" };
async function step(name, fn) {
  if (only.length && !only.some((o) => name.startsWith(o))) return;
  const t = Date.now();
  try {
    const got = await fn();
    await snap(name);
    journal.push({ step: name, ok: true, ms: Date.now() - t, ...(got && typeof got === "object" ? got : {}) });
    console.log("ok  ", name, got ? JSON.stringify(got) : "");
  } catch (e) {
    await snap(`${name}-FAILED`).catch(() => {});
    journal.push({ step: name, ok: false, ms: Date.now() - t, error: e.message });
    console.log("FAIL", name, e.message);
    throw e;
  } finally {
    fs.writeFileSync(path.join(evidence, "journey.json"), JSON.stringify({ base, journal, errors, failures, locked402 }, null, 2));
  }
}
const welcome = async () => {
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
};
const go = async (route) => { await page.goto(base + route, { waitUntil: "networkidle" }); await welcome(); };
const wizardIdle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 120000 });
};
// ── the plan: 1224 x 792 pt, 1/4" = 1'-0" (18 pt per foot), the workroom's corner at (60, 120) pt ──
const PAGE = { w: 1224, h: 792 }, FT = exp.pt_per_ft, [X0, Y0] = exp.ft_origin_pt;
const stage = () => page.locator("[data-presence-stage] > canvas").first();
async function at(xFt, yFt) {
  const b = await stage().boundingBox();
  assert(b, "the sheet is on screen");
  return [b.x + b.width * (X0 + xFt * FT) / PAGE.w, b.y + b.height * (Y0 + yFt * FT) / PAGE.h];
}
const clickFt = async (x, y) => { const [px, py] = await at(x, y); await page.mouse.click(px, py); await page.waitForTimeout(140); };
const ann = () => api("get", `/projects/${state.pid}/canvas/annotations`);
async function waitAnn(predicate, what) {
  for (const end = Date.now() + 25000; Date.now() < end;) {
    const a = await ann();
    if (predicate(a)) return a;
    await page.waitForTimeout(200);
  }
  throw new Error(`saved takeoff never showed: ${what}`);
}
const rail = (label) => page.locator("[data-tool-rail]").getByRole("button", { name: label, exact: true });

try {
  await step("A01-company", async () => {
    await go("/");
    assert.match(page.url(), /\/setup\/company/, "a new workspace opens on company setup");
    await page.getByLabel("Company name").fill("Ashgrove Casework (fictional)");
    await page.getByText("United States", { exact: true }).click();
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL(/\/setup\/trades/);
    await page.getByText("Subcontractor", { exact: true }).click();
    const labels = await page.locator("main label, main [role=checkbox], main button").allInnerTexts();
    return { trades_page_has: labels.filter((t) => /carp|mill|case|general|Flooring|Paint/i.test(t)).slice(0, 12) };
  });
  await step("A01b-trades", async () => {
    if (!/\/setup\/trades/.test(page.url())) await go("/setup/trades");
    await page.getByText("Casework & millwork", { exact: true }).first().click();
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL(/\/setup\/cost_data/);
  });
  await step("A02-cost-list-import", async () => {
    await page.getByRole("radio", { name: /Drop in the files you have/ }).or(page.getByRole("button", { name: /Drop in the files you have/ })).first().click();
    await page.getByRole("button", { name: /Continue to your files/ }).click();
    await page.waitForURL(/\/setup\/import/);
    await page.getByRole("button", { name: "Map columns yourself" }).click();     // the one-spreadsheet column wizard
    await page.locator('input[aria-label="Price list file"]').setInputFiles(path.join(here, "casework", "pricelist.csv"));
    await wizardIdle();
    await page.getByRole("button", { name: "Check the rows" }).click(); await wizardIdle();
    const dry = page.getByRole("button", { name: "See the dry run" });
    if (await dry.isVisible().catch(() => false)) { await dry.click(); await wizardIdle(); }
    await page.getByRole("button", { name: "Commit import" }).click(); await wizardIdle();
    await page.getByText(/new items — now in your library/).waitFor();
    const items = (await api("get", "/library/costbook")).items;
    const want = { "CW-BASE": [118.4, "lf"], "CW-UPPER": [96.25, "lf"], "CW-TOE": [1.95, "lf"], "CW-SHELF": [24.6, "lf"], "CT-PLAM": [14.8, "sf"],
      "CT-SOLID": [62.3, "sf"], "BS-SOLID": [58, "sf"], "TR-CROWN": [6.45, "lf"], "HW-PULL": [6.85, "ea"], "CT-CUT": [85, "ea"] };
    const got = {};
    for (const [code, [cost, unit]] of Object.entries(want)) {
      const it = items.find((i) => i.code === code && i.category === "material");
      const lab = items.find((i) => i.code === code && i.category === "labor");
      assert(lab, `${code} has its labor twin`);
      assert(it, `${code} imported`);
      assert.deepEqual([it.unit_cost, it.unit], [cost, unit], `${code} to the cent`);
      got[code] = { material: it.unit_cost, labor: lab.unit_cost };
    }
    assert.equal(items.length, 20, "ten rows, each a material item and its labor twin; no section, subtotal or note row became an item");
    return { items: items.length, base: got["CW-BASE"], countertop: got["CT-PLAM"] };
  });
  await step("A03-conditions-labor-markups", async () => {
    await page.getByRole("button", { name: /Next: conditions/ }).click();
    await page.waitForURL(/\/setup\/conditions/);
    await page.getByRole("button", { name: /^Make \d+ conditions/ }).click();
    await page.getByText(/conditions made/).waitFor();
    const lib = (await api("get", "/library/conditions")).conditions;
    await page.getByRole("button", { name: /Continue to Labor/ }).click();
    await page.waitForURL(/\/setup\/labor/);
    await page.getByText("One blended rate", { exact: true }).click();
    await page.getByLabel(/Blended hourly rate/).fill("58.50");
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL(/\/setup\/markups/);
    await page.getByText("Markup", { exact: true }).first().click();
    const set = { waste: "5", labor_margin: "20", material_margin: "12", tax: "6.5", overhead: "8", profit: "6" };
    for (const [k, v] of Object.entries(set)) await page.locator(`#g7-${k}`).fill(v);
    await snap("markups-filled");
    // the waste default moved 0 -> 5: the page offers it to the saved conditions still at the old default (the eight LF / SF ones; counts stay 0)
    await page.getByRole("button", { name: /^(Save and continue|Continue)/ }).last().click();
    const offer = page.getByTestId("waste-offer");
    await offer.waitFor();
    assert.match(await offer.innerText(), /Apply 5% waste to the 8 conditions still at the old default \(0%\)/);
    await offer.getByRole("button", { name: "Apply", exact: true }).click();
    await page.waitForURL(/\/setup\/proposal/);
    const waste = Object.fromEntries((await api("get", "/library/conditions")).conditions.map((c) => [c.tag, c.pricing.waste_pct]));
    assert.deepEqual(waste, { "BS-SOLID": 0.05, "CT-CUT": 0, "CT-PLAM": 0.05, "CT-SOLID": 0.05, "CW-BASE": 0.05, "CW-SHELF": 0.05, "CW-TOE": 0.05, "CW-UPPER": 0.05, "HW-PULL": 0, "TR-CROWN": 0.05 });
    for (const want of [/\/setup\/team/, /\/setup\/first_bid/]) {
      await page.getByRole("button", { name: /^(Save and continue|Continue)/ }).last().click();
      await page.waitForURL(want);
    }
    return { conditions: lib.map((c) => `${c.tag}:${c.measure_kind}`) };
  });
  await step("A04-project-and-plan", async () => {
    await go("/projects/new");
    await page.getByLabel("Project name").fill("Fictional Casework Fit-Out");
    await page.getByLabel(/General contractor/).fill("Sample Builders (fictional)");
    await page.locator("input[type=file]").first().setInputFiles(pdf);
    await page.getByText(path.basename(pdf)).first().waitFor();
    const sent = page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/projects");
    await page.getByRole("button", { name: /^Create project/ }).click();
    const body = JSON.parse((await sent).postData() || "{}");
    await page.waitForURL(/\/projects\/[^/]+#overview/);
    state.pid = decodeURIComponent(new URL(page.url()).pathname.split("/")[2]);
    const rec = await api("get", `/projects/${state.pid}`);
    assert.equal((rec.source_files || []).length, 1, "the plan is on the project");
    return { project: state.pid, packages: (rec.work_packages || []).map((w) => w.trade), active: rec.active_work_package_id };
  });
  const openCanvas = async () => {
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}/canvas`, { waitUntil: "networkidle" });
    await welcome();
    await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(500);
  };
  await step("A05-scale-and-calibrate", async () => {
    await openCanvas();
    await page.keyboard.press("Escape");
    await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
    await page.getByLabel("Standard scale").selectOption({ label: '1/4" = 1\'-0"' });
    await page.keyboard.press("Escape");
    let sheet = (await waitAnn((a) => (a.sheets || []).some((x) => x.units_per_px), "the picked scale")).sheets[0];
    near(sheet.units_per_px, 1 / 36, 1e-6, "1/4\" = 1'-0\" is 1/36 ft per canvas px (2 px per point)");
    await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
    await page.getByRole("menuitem", { name: /^Calibrate from a known length/ }).first().click();
    await clickFt(0, 25); await page.waitForTimeout(200); await clickFt(20, 25);
    await page.getByLabel(/^Known length in feet/).first().fill("20");
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    sheet = (await waitAnn((a) => a.sheets?.[0]?.scale_origin?.via === "calibrate", "the calibration")).sheets[0];
    near(sheet.units_per_px, 20 / 720, 1e-4, "20 ft over 360 pt calibrates to the same scale");
    return { units_per_px: sheet.units_per_px, via: sheet.scale_origin.via };
  });
  await step("A06-conditions-on-the-job", async () => {
    await page.getByText("Add condition", { exact: true }).first().click();
    const dialog = page.getByRole("dialog").first();
    await dialog.getByRole("button", { name: /^Add all \d+/ }).click();
    await dialog.waitFor({ state: "detached" }).catch(() => {});
    const a = await waitAnn((x) => x.conditions.length === 10, "10 conditions on the job");
    state.cond = Object.fromEntries(a.conditions.map((c) => [c.finish_tag, c.id]));
    return { conditions: a.conditions.map((c) => `${c.finish_tag}:${c.measure_kind}`) };
  });
  // ── manual takeoff ──
  if (state.pid && !state.cond) { const a = await ann(); state.cond = Object.fromEntries(a.conditions.map((c) => [c.finish_tag, c.id])); }
  const activate = async (tag) => {
    await page.keyboard.press("Escape");
    await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click();
  };
  const shapesOf = async (tag) => (await ann()).shapes.filter((x) => x.condition_id === state.cond[tag]);
  const lfOf = (sh) => sh.computed.length_lf ?? sh.computed.perimeter_lf ?? sh.computed.lf;
  const draw = async (tag, tool, pts, { close = "Enter" } = {}) => {
    await activate(tag);
    await rail(tool).click();
    const before = (await shapesOf(tag)).length;
    for (const [x, y] of pts) await clickFt(x, y);
    if (close) await page.keyboard.press(close);
    for (const end = Date.now() + 20000; (await shapesOf(tag)).length <= before;) { assert(Date.now() < end, `${tag} ${tool} saved`); await page.waitForTimeout(200); }
    return (await shapesOf(tag)).slice(before);
  };
  const D = exp.depth_top_ft, BX = exp.break_x_ft + 1;
  const takeoff = {};
  const reopen = async () => { if (!page.url().includes("/canvas")) await openCanvas(); };
  await step("A07-linear-casework", async () => {
    await reopen();
    const lf = async (tag, runs) => { let t = 0; for (const pts of runs) { const [sh] = await draw(tag, "Linear", pts); t += lfOf(sh); } return Math.round(t * 100) / 100; };
    takeoff.base = await lf("CW-BASE", [[[1, 2.5], [17, 2.5]], [[2.5, 2.5], [2.5, 10.5]]]);
    takeoff.toe = await lf("CW-TOE", [[[1, 2.5], [17, 2.5]], [[2.5, 2.5], [2.5, 10.5]]]);
    takeoff.upper = await lf("CW-UPPER", [[[3, 1.5], [14, 1.5]]]);
    takeoff.trim = await lf("TR-CROWN", [[[3, 0.5], [3, 1.5], [14, 1.5], [14, 0.5]]]);
    takeoff.shelf = await lf("CW-SHELF", [[[27, 4], [33, 4]], [[27, 9], [33, 9]], [[27, 14], [33, 14]]]);
    near(takeoff.base, exp.base_lf.total, 0.1, "base LF"); near(takeoff.toe, exp.toe_kick_lf, 0.1, "toe kick LF");
    near(takeoff.upper, exp.upper_lf, 0.1, "upper LF"); near(takeoff.trim, exp.trim_lf, 0.1, "crown trim LF");
    near(takeoff.shelf, exp.shelving_lf, 0.1, "shelving LF");
    return { ...takeoff };
  });
  await step("A08-countertops-and-cuts", async () => {
    await reopen();
    const sf = (sh) => sh.computed.area_sf;
    const [a1] = await draw("CT-PLAM", "Rectangle", [[1, 0.5], [17, 0.5 + D]], { close: null });
    const [b1] = await draw("CT-PLAM", "Rectangle", [[0.5, 0.5 + D], [0.5 + D, 10.5]], { close: null });
    const [c1] = await draw("CT-SOLID", "Rectangle", [[BX, 0.5], [BX + 10, 0.5 + D]], { close: null });
    near(sf(a1), exp.countertop_sf["CT-1_A"], 0.05, "CT-1 run A SF");
    near(sf(b1), exp.countertop_sf["CT-1_B"], 0.05, "CT-1 run B SF");
    near(sf(c1), exp.countertop_sf["CT-2_gross"], 0.05, "CT-2 gross SF");
    // sink cutouts: a rectangle cut inside each counter (33" x 22")
    const cut = async (tag, x0, y0) => {
      await activate(tag);
      await rail("Cut").click();
      await page.getByRole("radio", { name: /^Rectangle cutout/ }).click();
      const ids = new Set((await ann()).shapes.map((x) => x.id));
      const holes = (await ann()).shapes.reduce((n, x) => n + (x.verts_norm_holes || []).length, 0);
      await clickFt(x0, y0); await clickFt(x0 + 2.75, y0 + 22 / 12);
      await waitAnn((a) => a.shapes.some((x) => !ids.has(x.id) && x.measure_role === "deduct") || a.shapes.reduce((n, x) => n + (x.verts_norm_holes || []).length, 0) > holes, `${tag} cutout`);
    };
    await cut("CT-PLAM", 8, 0.75);
    await cut("CT-SOLID", BX + 3.5, 0.75);
    const a = await ann();
    const net = (tag) => {
      const own = a.shapes.filter((x) => x.condition_id === state.cond[tag]);
      return own.reduce((t, x) => t + (x.measure_role === "deduct" ? -x.computed.area_sf : x.computed.area_sf), 0);
    };
    takeoff.ct1 = Math.round(net("CT-PLAM") * 10000) / 10000;
    takeoff.ct2 = Math.round(net("CT-SOLID") * 10000) / 10000;
    near(takeoff.ct1, exp.countertop_sf["CT-1_net"], 0.1, "CT-1 net SF");
    near(takeoff.ct2, exp.countertop_sf["CT-2_net"], 0.1, "CT-2 net SF");
    return { ct1_net_sf: takeoff.ct1, ct2_net_sf: takeoff.ct2, shapes_ct1: a.shapes.filter((x) => x.condition_id === state.cond["CT-PLAM"]).map((x) => `${x.measure_role}:${x.computed.area_sf}`) };
  });
  await step("A09-backsplash-wall-area", async () => {
    await reopen();
    await activate("BS-SOLID");
    await page.getByLabel("Condition height in feet").fill('4"');
    await page.keyboard.press("Enter");
    const cond = (await waitAnn((a) => a.conditions.find((c) => c.finish_tag === "BS-SOLID")?.height_ft > 0, "the 4 in height")).conditions.find((c) => c.finish_tag === "BS-SOLID");
    near(cond.height_ft, 4 / 12, 1e-9, "4 in is stored as 1/3 ft");
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "More tools" }).first().click();
    await page.locator("#cv-tool-tray").getByRole("button", { name: /^Wall area/ }).first().click();
    const before = (await shapesOf("BS-SOLID")).length;
    for (const pts of [[[1, 0.5], [17, 0.5]], [[0.5, 0.5 + D], [0.5, 10.5]], [[BX, 0.5], [BX + 10, 0.5]]]) {
      for (const [x, y] of pts) await clickFt(x, y);
      await page.keyboard.press("Enter");
      await page.waitForTimeout(250);
    }
    for (const end = Date.now() + 20000; (await shapesOf("BS-SOLID")).length < before + 3;) { assert(Date.now() < end, "three splash runs saved"); await page.waitForTimeout(200); }
    const mine = await shapesOf("BS-SOLID");
    takeoff.splash_sf = Math.round(mine.reduce((t, x) => t + (x.computed.wall_sf ?? x.computed.area_sf), 0) * 10000) / 10000;
    takeoff.splash_lf = Math.round(mine.reduce((t, x) => t + (x.computed.length_lf ?? x.computed.perimeter_lf ?? 0), 0) * 10000) / 10000;
    near(takeoff.splash_sf, exp.backsplash_sf, 0.05, "backsplash SF");
    return { splash_sf: takeoff.splash_sf, splash_lf: takeoff.splash_lf, computed_keys: Object.keys(mine[0].computed) };
  });
  await step("A10-hardware-counts", async () => {
    await reopen();
    await activate("HW-PULL");
    await rail("Count").click();
    const pulls = [];
    for (let i = 0; i < 12; i++) pulls.push(i < 8 ? [2 + i * 1.3, 2.9] : [1.5, 4 + (i - 8) * 1.8]);
    for (const [x, y] of pulls) await clickFt(x, y);
    await page.keyboard.press("Escape");
    const total = async (tag) => (await shapesOf(tag)).reduce((t, x) => t + (x.computed?.count ?? 1), 0);
    for (const end = Date.now() + 25000; (await total("HW-PULL")) < 12;) { assert(Date.now() < end, "twelve pulls saved"); await page.waitForTimeout(200); }
    await activate("CT-CUT");
    await rail("Count").click();
    await clickFt(9.375, 0.75 + 11 / 12); await clickFt(BX + 4.875, 0.75 + 11 / 12);
    await page.keyboard.press("Escape");
    for (const end = Date.now() + 25000; (await total("CT-CUT")) < 2;) { assert(Date.now() < end, "two cutouts counted"); await page.waitForTimeout(200); }
    takeoff.pulls = await total("HW-PULL"); takeoff.cutouts = await total("CT-CUT");
    assert.equal(takeoff.pulls, exp.pulls); assert.equal(takeoff.cutouts, exp.sink_cutouts);
    return { pulls: takeoff.pulls, cutouts: takeoff.cutouts };
  });
  await step("A10b-condition-waste", async () => {
    await reopen();
    for (const [tag, pct] of [["CT-PLAM", 10], ["CT-SOLID", 10], ["BS-SOLID", 10], ["TR-CROWN", 5]]) {
      await activate(tag);
      const box = page.getByLabel("Condition waste percent");
      await box.fill(String(pct)); await box.press("Enter");
      await waitAnn((x) => { const c = x.conditions.find((y) => y.finish_tag === tag); return (c.buildup || []).some((r) => Math.abs((r.waste_pct ?? 0) - pct / 100) < 1e-9 || Math.abs((r.waste_pct ?? 0) - pct) < 1e-9); }, `${tag} waste ${pct}%`);
    }
    const a = await ann();
    return { waste: Object.fromEntries(a.conditions.map((c) => [c.finish_tag, (c.buildup || []).map((r) => r.waste_pct)])) };
  });
  const priced = () => api("get", `/projects/${state.pid}/priced-estimate?live=1`);
  await step("A11-estimate-dump", async () => {
    await reopen();
    for (const end = Date.now() + 90000; ; await page.waitForTimeout(500)) {
      const r = await context.request.get(`${base}/api/projects/${state.pid}/priced-estimate?live=1`);
      const lines = r.ok() ? (await r.json()).lines || [] : [];
      if (["CW-BASE", "CT-PLAM", "BS-SOLID", "HW-PULL", "CT-CUT", "TR-CROWN", "CW-SHELF", "CW-UPPER", "CT-SOLID", "CW-TOE"].every((t) => lines.some((l) => (l.finish_tag || "") === t))) break;
      assert(Date.now() < end, "the canvas sent its takeoff to the estimate");
    }
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#estimate`, { waitUntil: "networkidle" });
    const est = await priced();
    fs.writeFileSync(path.join(evidence, "priced-estimate.json"), JSON.stringify(est, null, 2));
    return { totals: est.totals, lines: est.lines.map((l) => [l.finish_tag, l.role, l.item, l.qty, l.unit, l.unit_cost, l.cost, l.sell]) };
  });
  const r2 = (v) => Math.round((v + Number.EPSILON) * 100) / 100;
  await step("A12-bid-to-the-cent", async () => {
    // the hand figure: quantities from the plan's own dimensions (casework-plan.py), prices straight from the supplier CSV,
    // every step worked the way company setup describes it (waste on material only; freight on material cost; markups;
    // tax on the marked-up material; overhead on cost; profit on the running total), each line rounded to the cent
    const csv = fs.readFileSync(path.join(here, "casework", "pricelist.csv"), "utf8").split("\n").slice(4).filter(Boolean)
      .map((l) => l.match(/^([^,]+),"?(.*?)"?,(\d[\d.]*),(\d[\d.]*),(\w+),/)).filter(Boolean);
    const price = Object.fromEntries(csv.map((m) => [m[1], { mat: +m[3], lab: +m[4] }]));
    const hand = {
      "CW-BASE": [exp.base_lf.total, 0.05], "CW-TOE": [exp.toe_kick_lf, 0.05], "CW-UPPER": [exp.upper_lf, 0.05], "TR-CROWN": [exp.trim_lf, 0.05],
      "CW-SHELF": [exp.shelving_lf, 0.05], "CT-PLAM": [exp.countertop_sf["CT-1_net"], 0.10], "CT-SOLID": [exp.countertop_sf["CT-2_net"], 0.10],
      "BS-SOLID": [exp.backsplash_sf, 0.10], "HW-PULL": [exp.pulls, 0], "CT-CUT": [exp.sink_cutouts, 0],
    };
    const est = await priced();
    const set = await api("get", "/settings");
    const f = (set.default_freight_rate_pct || 0) / 100;
    const lm = 20 / 100, mm = 12 / 100, tax = 0.065, oh = 0.08, pr = 0.06;      // markups typed at company setup (as markup, not margin)
    let matCost = 0, labCost = 0, matSell = 0, labSell = 0;
    const rows = [];
    for (const [tag, [q, w]] of Object.entries(hand)) {
      const mq = r2(q * (1 + w)), lq = r2(q);
      const mext = r2(mq * price[tag].mat), lext = r2(lq * price[tag].lab);
      const msell = r2(mext * (1 + f) * (1 + mm)), lsell = r2(lext * (1 + lm));
      const ml = est.lines.find((l) => l.finish_tag === tag && l.role !== "labor"), ll = est.lines.find((l) => l.finish_tag === tag && l.role === "labor");
      assert.equal(ml.qty, mq, `${tag} material qty`); assert.equal(ll.qty, lq, `${tag} labor qty`);
      assert.equal(ml.extended, mext, `${tag} material $`); assert.equal(ll.extended, lext, `${tag} labor $`);
      assert.equal(ml.sell, msell, `${tag} material sell`); assert.equal(ll.sell, lsell, `${tag} labor sell`);
      matCost += mext; labCost += lext; matSell += msell; labSell += lsell;
      rows.push({ tag, hand_qty: q, manual_app_qty: lq, material_qty: mq, waste_pct: w * 100, material_unit: price[tag].mat, labor_unit: price[tag].lab, material_cost: mext, labor_cost: lext, material_sell: msell, labor_sell: lsell });
    }
    matCost = r2(matCost); labCost = r2(labCost); matSell = r2(matSell); labSell = r2(labSell);
    const freight = r2(matCost * f), taxAmt = r2(matSell * tax), cost = r2(matCost + freight + labCost);
    const overhead = r2(cost * oh), running = r2(matSell + labSell + taxAmt + overhead), profit = r2(running * pr), bid = r2(running + profit);
    const t = est.totals;
    assert.equal(t.material_cost, matCost, "material cost"); assert.equal(t.labor_cost, labCost, "labor cost");
    assert.equal(t.freight, freight, "freight"); assert.equal(t.material_bid, matSell, "material sell"); assert.equal(t.labor_bid, labSell, "labor sell");
    assert.equal(t.tax, taxAmt, "tax"); assert.equal(t.overhead, overhead, "overhead"); assert.equal(t.profit, profit, "profit");
    assert.equal(t.bid_total, bid, "bid total");
    state.bid = bid;
    fs.writeFileSync(path.join(evidence, "results.json"), JSON.stringify({ takeoff, rows, totals: { material_cost: matCost, freight, labor_cost: labCost, cost, material_sell: matSell, labor_sell: labSell, tax: taxAmt, overhead, profit, bid_total: bid } }, null, 2));
    return { material_cost: matCost, freight, labor_cost: labCost, bid_total: bid };
  });
  await step("A13-merge-keeps-the-bid", async () => {
    // four of the twelve pulls were booked under a twin ("HW-PULL — Alt"). A twin shares its family's one estimate line, so the
    // estimate reads twelve either way: merging the twin back into HW-PULL (Merge into…) must leave the bid exactly where it was,
    // the twin gone and all twelve pulls on HW-PULL; one Undo must bring the twin and its four pulls back
    const bid0 = state.bid;
    assert(bid0, "run A12 first");
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#estimate`, { waitUntil: "networkidle" });
    const twin = await api("post", `/projects/${state.pid}/canvas/duplicate-condition`, { tag: "HW-PULL", variant_label: "Alt" });
    const doc = await ann();
    const pulls = doc.shapes.filter((x) => x.condition_id === state.cond["HW-PULL"]);
    assert.equal(pulls.length, 12);
    for (const x of pulls.slice(0, 4)) x.condition_id = twin.condition_id;
    await api("put", `/projects/${state.pid}/canvas/annotations`, { ...doc, base_rev: doc.rev });
    const lineQty = async () => (await priced()).lines.filter((l) => /pull/i.test(l.item) && l.role !== "labor").map((l) => `${l.finish_tag}:${l.qty}`).sort();
    const split = async (a) => Object.fromEntries(a.conditions.filter((c) => /^HW-PULL/.test(c.finish_tag)).map((c) => [c.finish_tag, a.shapes.filter((x) => x.condition_id === c.id).length]));
    await reopen();
    assert.deepEqual(await split(await ann()), { "HW-PULL": 8, "HW-PULL — Alt": 4 });
    await page.waitForTimeout(4000);                       // the canvas sends the split takeoff
    assert.deepEqual(await lineQty(), ["HW-PULL:12"], "the twin shares its family's line");
    assert.equal((await priced()).totals.bid_total, bid0, "splitting the pulls across a twin does not move the bid");
    await page.getByText("HW-PULL — Alt", { exact: true }).first().click();
    await page.getByRole("button", { name: "Merge into…" }).click();
    const dlg = page.getByRole("dialog", { name: "Merge this condition into another" });
    await dlg.getByLabel("Condition to merge into").selectOption({ label: "HW-PULL" });
    assert.match(await dlg.getByTestId("merge-preview").innerText(), /^4 takeoffs move to HW-PULL/);
    await dlg.getByRole("button", { name: "Merge", exact: true }).click();
    await waitAnn((a) => !a.conditions.some((c) => c.finish_tag === "HW-PULL — Alt"), "the twin is gone");
    assert.deepEqual(await split(await ann()), { "HW-PULL": 12 });
    await page.waitForTimeout(4000);
    const merged = await priced();
    assert.deepEqual(await lineQty(), ["HW-PULL:12"], "twelve pulls on the one line");
    assert.equal(merged.totals.bid_total, bid0, "the bid is exactly where it was: nothing lost, nothing counted twice");
    assert.equal(merged.lines.filter((l) => /pull/i.test(l.item)).length, 2, "one material and one labor line");
    // Undo brings the twin and its four pulls back in one step; redo merges again
    await page.locator("body").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("Control+z");
    await waitAnn((a) => a.conditions.some((c) => c.finish_tag === "HW-PULL — Alt"), "the twin is back");
    assert.deepEqual(await split(await ann()), { "HW-PULL": 8, "HW-PULL — Alt": 4 });
    await page.waitForTimeout(4000);
    assert.equal((await priced()).totals.bid_total, bid0, "and the bid is still the same");
    await page.keyboard.press("Control+Shift+z");
    await waitAnn((a) => !a.conditions.some((c) => c.finish_tag === "HW-PULL — Alt"), "merged again");
    await page.waitForTimeout(4000);
    assert.equal((await priced()).totals.bid_total, bid0);
    assert.deepEqual(await split(await ann()), { "HW-PULL": 12 });
    return { bid_total: bid0, pulls: "8 + 4 -> 12 -> 8 + 4 -> 12" };
  });
} finally {
  await browser.close();
}
