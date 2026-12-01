// Scale on odd pages, measured against lengths drawn to known size (hand arithmetic, no production measuring code):
// a 40 ft and a 20 ft run drawn at 1/4" = 1'-0" on plain, turned (90 / 270), UserUnit 2, mediabox-offset, cropped and
// cropped + offset + turned pages, and a 20 m run at 1:100 on an A1 sheet. Each is scaled through the Scale chip's Standard
// scale list, drawn with the Linear tool, and must read 40.00 / 20.00 LF (20 m = 65.62 LF), in the saved annotations and in
// the estimate after a commit. Calibrating from the known length through the Calibrate card must land on the same scale,
// and a length the card cannot read says so. A scale changed after takeoff re-measures the saved takeoff.
//   python e2e/scale-geometry-pdfs.py /tmp/scale-geometry
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF_DIR=/tmp/scale-geometry node e2e/scale-geometry.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { armCalibrate, armTool } from "./canvasTools.mjs";
import { pickStandardScale } from "./scalePicker.mjs";

const base = process.env.OTP_E2E_URL;
assert(base && ["127.0.0.1", "localhost"].includes(new URL(base).hostname), "Use a disposable local server");
const dir = process.env.OTP_E2E_PDF_DIR;
assert(dir, "Set OTP_E2E_PDF_DIR (python e2e/scale-geometry-pdfs.py <dir>)");
const expect = JSON.parse(fs.readFileSync(path.join(dir, "expect.json"), "utf8"));
const only = process.argv.slice(2);
const names = only.length ? only : Object.keys(expect);
const M_PER_FT = 0.3048;
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH, args: ["--no-sandbox"] });
const errors = [];
const condition = [{ id: "line", finish_tag: "LINE-1", trade: "general", measure_kind: "linear", thickness_in: 6, multiplier: 1,
  color: "#8855bb", fill: "#558866", hatch: "solid", buildup: [] }];
let context, page;
const req = async (method, route, options) => {
  const r = await context.request[method](base + route, options);
  assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`);
  return r.json();
};
async function open(name) {
  const file = `${name}.pdf`;
  const id = (await req("post", "/api/projects", { data: { name: `Scale geometry ${name}` } })).id;
  await req("post", `/api/projects/${id}/upload`, { multipart: { files: { name: file, mimeType: "application/pdf", buffer: fs.readFileSync(path.join(dir, file)) } } });
  const v = await req("get", `/api/projects/${id}/canvas/annotations`);
  await req("put", `/api/projects/${id}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions: condition, shapes: [], markups: [], sheet_tabs: [file], sheets: [{ sheet_id: file }] } });
  await page.goto(`${base}/projects/${id}/canvas`);
  await page.locator("[data-tool-rail]").waitFor();
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
  await page.getByRole("button", { name: "Fit sheet to view", exact: true }).click().catch(() => {});
  await page.waitForTimeout(500);
  return { id, file };
}
const ann = id => req("get", `/api/projects/${id}/canvas/annotations`);
async function until(id, ok, label) {
  const end = Date.now() + 20000;
  for (;;) { const a = await ann(id); if (ok(a)) return a; if (Date.now() > end) throw Error(`timed out: ${label}`); await page.waitForTimeout(200); }
}
const stage = () => page.locator("[data-presence-stage] > canvas").first().boundingBox();
async function drawRun(id, points) {
  await page.keyboard.press("Escape");
  await page.locator('[title^="LINE-1 — press"], [title^="LINE-1 · click activates"]').first().click();
  await armTool(page, "Linear");
  const before = (await ann(id)).shapes.length, box = await stage();
  for (const [x, y] of points) await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
  await page.keyboard.press("Enter");
  const a = await until(id, v => v.shapes.length === before + 1, "the run is saved");
  return a.shapes.at(-1).computed.perimeter_lf;
}

try {
  for (const name of names) {
    const metric = name === "metric", e = expect[name];
    // a fresh browser context per plan: the unit system (ft or m) is remembered per browser
    context = await browser.newContext({ viewport: { width: 1800, height: 1100 } });
    await context.addInitScript(() => localStorage.removeItem("spline_draw_style"));
    if (metric) await context.addInitScript(() => localStorage.setItem("spline_units", "metric"));
    page = await context.newPage();
    page.on("pageerror", e => errors.push(e.message));
    const { id, file } = await open(name);
    if (name === "plain") {
      // the first measure click on an unscaled sheet opens "Set the scale" under the armed tool's own bar; the card must be
      // on top of it, all of it (the Linear tool's Straight / Curve bar covered its title, Use button and Standard scale list)
      await page.locator('[title^="LINE-1 — press"], [title^="LINE-1 · click activates"]').first().click();
      await armTool(page, "Linear");
      const b = await stage();
      await page.mouse.click(b.x + b.width * 0.3, b.y + b.height * 0.5);
      await page.mouse.click(b.x + b.width * 0.5, b.y + b.height * 0.5);
      const card = page.getByRole("dialog", { name: /^Set the scale for/ });
      await card.waitFor();
      const covered = await card.evaluate(el => [...el.querySelectorAll("b, select, button")].filter(n => {
        const r = n.getBoundingClientRect();
        const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return !(top && (top === n || n.contains(top) || top.contains(n)));
      }).map(n => n.textContent.trim().slice(0, 30) || n.tagName));
      assert.deepEqual(covered, [], "the Set the scale card is covered by");
      await page.keyboard.press("Escape");
      assert.equal((await ann(id)).shapes.length, 0, "nothing is saved on an unscaled sheet");
    }
    await pickStandardScale(page, metric ? "1:100" : "1/4\" = 1'-0\"");
    const a = await until(id, v => v.sheets.find(s => s.sheet_id === file)?.units_per_px > 0, "the scale is saved");
    const upp = a.sheets.find(s => s.sheet_id === file).units_per_px;
    const expectedUpp = metric ? 100 / 12 / 144 : 1 / 36;
    assert(Math.abs(upp / expectedUpp - 1) < 1e-9, `${name}: scale ${upp} vs ${expectedUpp}`);
    const got = await drawRun(id, e.hline);
    assert(Math.abs(got - e.hft) < 0.011, `${name}: the long run reads ${got} LF, drawn to ${e.hft}`);
    if (e.vline) {
      const v = await drawRun(id, e.vline);
      assert(Math.abs(v - e.vft) < 0.011, `${name}: the short run reads ${v} LF, drawn to ${e.vft}`);
    }
    await req("post", `/api/projects/${id}/canvas/commit`, { data: {} });
    const model = await req("get", `/api/projects/${id}/model`);
    const total = e.hft + (e.vft || 0);
    assert(Math.abs(model.scope_items[0].measure.perimeter_lf - total) < 0.02, `${name}: estimate ${model.scope_items[0].measure.perimeter_lf} vs ${total}`);
    assert.equal((await req("get", `/api/projects/${id}/canvas/quantity-check`)).status, "passed");
    // calibrating from the long run's known length lands on the scale the standard pick gave
    await armCalibrate(page);
    const box = await stage();
    for (const [x, y] of e.hline) await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
    const card = page.getByRole("dialog", { name: "Calibrate the scale" });
    const apply = card.getByRole("button", { name: "Apply", exact: true });
    const length = page.getByLabel(/Known length/i).first();
    if (name === "plain") {
      // a double click is two clicks on one spot, not a reference: refused before a length is typed, and the scale stays put
      await page.getByRole("button", { name: "Pick again", exact: true }).click();
      const spot = [e.hline[0][0], e.hline[0][1] + 0.1];
      await page.mouse.click(box.x + box.width * spot[0], box.y + box.height * spot[1]);
      await page.mouse.click(box.x + box.width * spot[0] + 0.3, box.y + box.height * spot[1]);
      await page.locator("[data-calibration-refused]").waitFor();
      await page.getByLabel(/Known length/i).first().fill("40");
      assert.equal(await apply.isEnabled(), false);
      await page.getByRole("button", { name: "Pick again", exact: true }).click();
      for (const [x, y] of e.hline) await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
    }
    await length.fill("abc");
    await page.locator("[data-calibration-unreadable]").waitFor();
    assert.equal(await apply.isEnabled(), false);
    await length.fill(metric ? "20" : "40'-0\"");
    assert.equal(await page.locator("[data-calibration-unreadable]").count(), 0);
    await apply.click();
    const cal = await until(id, v => v.sheets.find(s => s.sheet_id === file)?.scale_origin?.via === "calibrate", "the calibration is saved");
    const calUpp = cal.sheets.find(s => s.sheet_id === file).units_per_px;
    assert(Math.abs(calUpp / expectedUpp - 1) < 0.003, `${name}: calibrated ${calUpp} vs ${expectedUpp}`);
    console.log(`PASS ${name}: ${got} LF${e.vline ? " + 20.00 LF" : ""}, estimate ${model.scope_items[0].measure.perimeter_lf}, calibration within 0.3 %`);
    if (name === "plain") {
      // the scale changed after takeoff: the saved takeoff is re-measured (1/8" doubles the feet per pixel)
      await pickStandardScale(page, "1/8\" = 1'-0\"");
      const re = await until(id, v => v.shapes[0].computed.perimeter_lf > e.hft + 1, "re-measured");
      assert(Math.abs(re.shapes[0].computed.perimeter_lf - 2 * e.hft) < 0.02, `rescale: ${re.shapes[0].computed.perimeter_lf}`);
      console.log(`PASS rescale: ${re.shapes[0].computed.perimeter_lf} LF at 1/8" after ${e.hft} LF at 1/4"`);
    }
    await context.close();
  }
  if (!only.length || only.includes("plain")) {
    // a sheet with a viewport scale: a new sheet scale re-measures nothing inside the viewport, and the canvas says so
    context = await browser.newContext({ viewport: { width: 1800, height: 1100 } });
    page = await context.newPage();
    page.on("pageerror", e => errors.push(e.message));
    const id = (await req("post", "/api/projects", { data: { name: "Scale geometry viewport" } })).id;
    await req("post", `/api/projects/${id}/upload`, { multipart: { files: { name: "plain.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(path.join(dir, "plain.pdf")) } } });
    const v = await req("get", `/api/projects/${id}/canvas/annotations`), e = expect.plain;
    const upp = 1 / 36;
    await req("put", `/api/projects/${id}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions: condition, markups: [],
      sheets: [{ sheet_id: "plain.pdf", units_per_px: upp, scale_origin: { confirmed: true, actor: "human" },
        calibration_regions: [{ schema_version: "opentakeoff.calibration_region.v1", id: "plan", bounds_norm: [0, 0, 1, 1], units_per_px: upp, confirmed: true }] }],
      shapes: [{ id: "r1", sheet_id: "plain.pdf", condition_id: "line", measure_role: "linear", verts_norm: e.hline, computed: {} }],
      sheet_tabs: ["plain.pdf"], sheet_group: ["plain.pdf"] } });
    await page.goto(`${base}/projects/${id}/canvas`);
    await page.locator("[data-tool-rail]").waitFor();
    await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(1500);
    await pickStandardScale(page, "1/8\" = 1'-0\"");
    await page.getByText(/^Scale changed — no takeoff on this sheet moved/).waitFor();
    const a = await ann(id);
    assert.equal(a.shapes[0].computed.perimeter_lf, 40, "the viewport still measures at its own scale");
    console.log("PASS viewport sheet: a new sheet scale moved nothing inside the viewport, and the canvas says so");
    await context.close();
  }
  assert.deepEqual(errors, []);
} finally { await browser.close(); }
