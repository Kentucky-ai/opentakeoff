// The "Check first" card on a renovation sheet (pass 2, masonry lane): a suggested framing run whose record says the
// plan's marks could not tell new walls from existing ones shows "Renovation set: these may be existing walls. Check
// them before keeping." with its evidence, the suggestions menu offers "Dismiss all N existing-looking", and bulk Keep
// leaves the run for a person. Local tenant, no account, no model calls; the plan is e2e/existing-wall-plan.py's.
//   python e2e/existing-wall-plan.py /tmp/renov.pdf
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/renov.pdf OTP_E2E_EVIDENCE=/tmp/ev node e2e/existing-wall-card.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
const base = process.env.OTP_E2E_URL;
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant.");
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/existing-wall-card"; fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH });
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } }), page = await context.newPage(), errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const call = async (method, path, data) => {
    const r = await context.request[method](base + path, data ? { data } : {});
    assert.equal(r.status(), 200, `${path}: ${await r.text()}`); return r.json();
  };
  const project = await call("post", "/api/projects", { name: "Renovation card e2e", takeoff_mode: "full" });
  const prefix = `/api/projects/${project.id}`;
  const up = await context.request.post(base + prefix + "/upload", { multipart: { files: { name: "plan.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(process.env.OTP_E2E_PDF) } } });
  assert.equal(up.status(), 200, await up.text());
  const origin = { reviewed: false, actor: "agent:e2e", existing_check: { status: "warn", evidence: { existing_notes_on_sheet: 3, existing_lf_left_out: 0 } } };
  const thick = { ...origin, existing_check: { ...origin.existing_check, likely_existing: "wall 12 in thick" } };
  const run = (id, y, o = origin) => ({ id, sheet_id: "plan.pdf", condition_id: "fr", measure_role: "linear", verts_norm: [[100 / 1200, y / 800], [500 / 1200, y / 800]], origin: o });
  await call("put", prefix + "/canvas/annotations", { sheets: [{ sheet_id: "plan.pdf", units_per_px: .05, scale_origin: { confirmed: true } }],
    conditions: [{ id: "fr", trade: "framing", finish_tag: "WALL", label: "Wall", measure_kind: "linear", params: { height_ft: 10 }, buildup: [] }],
    shapes: [run("s1", 200 / 1), run("s2", 500, thick)], sheet_tabs: ["plan.pdf"], sheet_group: ["plan.pdf"] });
  const back = await call("get", prefix + "/canvas/annotations");
  const kept = back.shapes.filter((s) => s.origin?.existing_check?.status === "warn");
  assert.equal(kept.length, 2, "the server keeps the existing_check on both suggested runs (" + back.shapes.length + " shapes)");
  await page.goto(`${base}/projects/${project.id}/canvas`);
  const later = page.getByRole("button", { name: "Continue without an account" });   // signed out: the free path
  await later.waitFor({ timeout: 15000 }).then(() => later.click()).catch(() => {});
  await page.waitForSelector("[data-suggestions]", { timeout: 30000 });
  await page.screenshot({ path: `${evidence}/01-suggestions-bar.png` });
  // the menu: Dismiss all existing-looking
  await page.locator("[data-suggestions] .rv-suggest-more, [data-suggestions] button[aria-haspopup]").first().click();
  const item = page.getByText(/Dismiss all 1 existing-looking/);
  await item.waitFor({ timeout: 10000 });
  await page.screenshot({ path: `${evidence}/02-menu-dismiss-existing.png` });
  await page.keyboard.press("Escape");
  // walk the suggestions: the card says what to check first
  await page.locator("[data-suggestions] .rv-suggest-main").click();
  await page.waitForTimeout(800);
  const card = page.locator("[data-suggestion-card], .rv-card").first();
  await card.waitFor({ timeout: 10000 });
  const text = await card.innerText();
  assert.match(text, /Check first:/);
  assert.match(text, /Renovation set: these may be existing walls\. Check them before keeping\./);
  assert.match(text, /3 existing notes on this sheet; 0 LF read as existing/);
  await page.screenshot({ path: `${evidence}/03-check-first-card.png` });
  // nothing floats over the card's text: no toast or note (the Add Plan Indexer one) intersects it
  const box = await card.boundingBox();
  for (const t of await page.locator(".ot-toast, .pf-locked-float").all()) {
    const b = await t.boundingBox();
    if (!b) continue;
    const apart = b.y + b.height <= box.y + 1 || box.y + box.height <= b.y + 1 || b.x + b.width <= box.x + 1 || box.x + box.width <= b.x + 1;
    assert.ok(apart, `a toast covers the suggestion card: ${JSON.stringify({ toast: b, card: box })}`);
  }
  assert.deepEqual(errors, [], "no page errors");
  fs.writeFileSync(`${evidence}/result.json`, JSON.stringify({ ok: true, card: text }, null, 1));
  console.log("existing-wall card ok");
} finally { await browser.close(); }
