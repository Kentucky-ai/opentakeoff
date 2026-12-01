// Every sheet of a set uses its OWN printed scale (an earlier bug gave sheets the next page's scale). Needs an app whose
// account has the Plan Indexer (the service indexes the set and offers each sheet's printed scale), or none: without it the
// open-source scale reader offers each sheet's printed scale for free (os_reading.py):
//   python e2e/scale-set-pdf.py /tmp/scale-set.pdf
//   (start the app on port 8766)
//   OTP_E2E_URL=http://127.0.0.1:8766 OTP_E2E_SET_PDF=/tmp/scale-set.pdf node e2e/scale-sheets.mjs
// Four sheets side by side; the first measure click on each opens "Set the scale" with that sheet's printed scale; "Use ..."
// lands each on its own sheet, to the exact feet per pixel. The two sheets with no readable scale offer none (never a guess).
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
import { armTool } from "./canvasTools.mjs";

const base = process.env.OTP_E2E_URL;
assert(base && ["127.0.0.1", "localhost"].includes(new URL(base).hostname), "Use a disposable local server");
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH, args: ["--no-sandbox"] });
const errors = [];
const condition = [{ id: "line", finish_tag: "LINE-1", trade: "general", measure_kind: "linear", thickness_in: 6, multiplier: 1,
  color: "#8855bb", fill: "#558866", hatch: "solid", buildup: [] }];
const EXPECT = [["set.pdf", '1/8" = 1\'-0"', 1 / 18], ["set.pdf#2", '1/4" = 1\'-0"', 1 / 36], ["set.pdf#3", "1\" = 20'", 20 / 144], ["set.pdf#4", "1:100", 100 / 12 / 144]];
try {
  const context = await browser.newContext({ viewport: { width: 1800, height: 1100 } });
  const page = await context.newPage();
  page.on("pageerror", e => errors.push(e.message));
  const req = async (method, route, options) => {
    const r = await context.request[method](base + route, options);
    assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`);
    return r.json();
  };
  const id = (await req("post", "/api/projects", { data: { name: "Scale per sheet" } })).id;
  await req("post", `/api/projects/${id}/upload`, { multipart: { files: { name: "set.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(process.env.OTP_E2E_SET_PDF) } } });
  for (let i = 0; ; i++) {
    if ((await req("get", `/api/projects/${id}/plan-index`)).state === "ready") break;
    assert(i < 90, "the set did not finish indexing");
    await new Promise(r => setTimeout(r, 2000));
  }
  const keys = EXPECT.map(e => e[0]);
  const v = await req("get", `/api/projects/${id}/canvas/annotations`);
  await req("put", `/api/projects/${id}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions: condition, shapes: [], markups: [], sheets: [], sheet_tabs: keys, sheet_group: keys } });
  await page.goto(`${base}/projects/${id}/canvas`);
  await page.locator("[data-tool-rail]").waitFor();
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(6000);
  const canvases = page.locator("[data-presence-stage] > canvas"), panels = [];
  for (let j = 0; j < await canvases.count(); j++) {
    const bb = await canvases.nth(j).boundingBox();
    if (bb && bb.width > 50 && !panels.some(o => Math.abs(o.x - bb.x) < 4 && Math.abs(o.y - bb.y) < 4)) panels.push(bb);
  }
  assert.equal(panels.length, 4, "four sheets side by side");
  for (const [i, [key, label]] of EXPECT.entries()) {
    await page.keyboard.press("Escape");
    if (i === 0) await page.locator('[title^="LINE-1 — press"], [title^="LINE-1 · click activates"]').first().click();
    await armTool(page, "Linear");
    const b = panels[i];
    // low on the sheet: the card sits over the top of the drawing
    await page.mouse.click(b.x + b.width * 0.3, b.y + b.height * 0.9);
    await page.mouse.click(b.x + b.width * 0.6, b.y + b.height * 0.9);
    const use = page.getByRole("dialog", { name: /^Set the scale for/ }).getByRole("button", { name: /^Use / });
    await use.waitFor();
    assert((await use.innerText()).startsWith(`Use ${label}`), `${key}: offered "${await use.innerText()}", printed ${label}`);
    await use.click();
    await page.waitForTimeout(1200);
  }
  await page.waitForTimeout(2000);
  const sheets = (await req("get", `/api/projects/${id}/canvas/annotations`)).sheets;
  for (const [key, label, upp] of EXPECT) {
    const s = sheets.find(x => x.sheet_id === key);
    assert(s, `${key} has no scale entry`);
    assert(Math.abs(s.units_per_px / upp - 1) < 1e-9, `${key}: ${s.units_per_px} vs ${upp} (${label})`);
    assert.equal(s.scale_origin.selected_label, label, `${key} took another sheet's scale`);
  }
  assert.equal(sheets.length, 4, "only the four scaled sheets were touched");
  // the two sheets with no readable scale offer none
  for (const key of ["set.pdf#5", "set.pdf#6"]) {
    const r = await req("get", `/api/projects/${id}/canvas/plan-scale?sheet_id=${encodeURIComponent(key)}`);
    assert.equal(r.suggestion ?? null, null, `${key} offered ${JSON.stringify(r.suggestion)}`);
  }
  // NOT TO SCALE: the sheet that says so (and prints no scale) warns when a scale is set on it, and still lets you proceed;
  // the unlabelled sheet does not
  for (const [key, flagged] of [["set.pdf#5", true], ["set.pdf#6", false]]) {
    const w = await req("get", `/api/projects/${id}/canvas/annotations`);
    await req("put", `/api/projects/${id}/canvas/annotations`, { data: { ...w, base_rev: w.rev, shapes: [], sheet_tabs: [key], sheet_group: [key] } });
    await page.goto(`${base}/projects/${id}/canvas`);
    await page.locator("[data-tool-rail]").waitFor();
    await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(3000);
    await page.locator('[title^="LINE-1 — press"], [title^="LINE-1 · click activates"]').first().click();
    await armTool(page, "Linear");
    const box = await page.locator("[data-presence-stage] > canvas").first().boundingBox();
    await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.9);
    await page.mouse.click(box.x + box.width * 0.6, box.y + box.height * 0.9);
    const card = page.getByRole("dialog", { name: /^Set the scale for/ });
    await card.waitFor();
    assert.equal(await card.locator("[data-not-to-scale]").count(), flagged ? 1 : 0, `${key}: not-to-scale note`);
    await card.getByLabel("Standard scale").selectOption({ label: "1/4\" = 1'-0\"" });
    await page.getByText(flagged ? /^Scale set for .*This sheet is marked not to scale — measurements may be wrong\./ : /^Scale set for /).waitFor();
    let set;
    for (let i = 0; i < 40 && !(set?.units_per_px > 0); i++) {      // the canvas saves on a short delay
      await page.waitForTimeout(250);
      set = (await req("get", `/api/projects/${id}/canvas/annotations`)).sheets.find(x => x.sheet_id === key);
    }
    assert(set?.units_per_px > 0, `${key}: the person can still set a scale`);
  }
  assert.deepEqual(errors, []);
  console.log("PASS each of four sheets took its own printed scale (1/8\", 1/4\", 1\" = 20', 1:100); the NTS and unlabelled sheets offer none; the NTS sheet warns and can still be scaled");
} finally { await browser.close(); }
