// Import from Bluebeam / PlanSwift / OST, end to end in the browser, against a disposable local-mode server (OTP_LOCAL=1).
// Fictional Markups List; no model is called.
//
//   OTP_LOCAL=1 SPLINE_WORKSPACE=$(mktemp -d) SPLINE_SESSION_SECRET=... OTP_SECRET_KEY=... python backend/local_server.py --port 8765 &
//   OTP_E2E_URL=http://127.0.0.1:8765 node e2e/bluebeam-markups-import.mjs
//
// 1. New project -> Takeoff stage: the empty-project hint and the "Import from Bluebeam / PlanSwift / OST…" button.
// 2. A native .bax file gets the "export a CSV or Excel" message inline.
// 3. The Markups List: preview shows each condition's quantity (to 0.01), its per-page split, a name the project already
//    has, and the rows left out with reasons. Import adds the new ones; the existing condition is untouched.
// 4. The toast's Undo removes exactly what was added.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";

const pw = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const chromium = pw.chromium || pw.default.chromium;
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || fs.mkdtempSync(path.join(os.tmpdir(), "bb-shots-"));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "bb-files-"));
const csv = path.join(tmp, "Markups List.csv");
fs.writeFileSync(csv, [
  "Subject,Label,Page Label,Layer,Color,Status,Length,Area,Count,Measurement",
  'LVT,,A101,Flooring,#00FF00,None,,"1,245.50 sf",,"1,245.50 sf"',
  'LVT,,A102,Flooring,#00FF00,None,,"0.10 sf",,',
  `Base,,A101,Walls,#FF0000,None,"125' 6 1/2""",,,`,
  "Door D1,,A101,Doors,#0000FF,None,,,12,12 ea",
  "Door D1,,A102,Doors,#0000FF,None,,,3,",
  'Wall,,A101,Walls,#FF0000,Rejected,"10.00 ft",,,',
  'Odd,,A101,Walls,#FF0000,None,"5 furlongs",,,',
  "Existing,,A101,X,#000000,None,,,4,",
].join("\n"));
const bax = path.join(tmp, "takeoff.bax"); fs.writeFileSync(bax, "binary");

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
const page = await context.newPage(); page.setDefaultTimeout(15000);
const errors = []; page.on("pageerror", (e) => errors.push(e.message));
const api = async (method, url, body) => { const r = await context.request[method](base + url, body ? { data: body } : undefined); assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`); return r.json(); };
const conditions = async (pid) => (await api("get", `/api/projects/${pid}/canvas/annotations`)).conditions;
try {
  const { id: pid } = await api("post", "/api/projects", { name: "Fictional Bluebeam switch" });
  await api("put", `/api/projects/${pid}/canvas/annotations`, { base_rev: 0, sheets: [], shapes: [], conditions: [{ id: "mine", finish_tag: "Existing", trade: "general", measure_kind: "count" }] });
  await page.goto(base + `/projects/${pid}#takeoff`);
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.waitFor({ timeout: 6000 }).then(() => true, () => false)) await skip.click();
  const open = page.getByRole("button", { name: /Import from Bluebeam \/ PlanSwift \/ OST/ });
  await open.click();
  const dialog = page.getByRole("dialog", { name: /Import from Bluebeam/ });
  const file = dialog.locator('input[type=file]');

  await file.setInputFiles(bax);
  assert.match(await dialog.getByTestId("markups-import-error").innerText(), /Export a CSV or Excel file from Bluebeam Revu/);

  await file.setInputFiles(csv);
  const preview = dialog.getByTestId("markups-import-preview"); await preview.waitFor();
  const row = (name) => preview.locator(`tr[data-row="${name}"]`);
  assert.match(await row("LVT").innerText(), /1,245\.60 SF/);
  assert.match(await row("LVT").innerText(), /A101: 1,245\.50 · A102: 0\.10/);
  assert.match(await row("Base").innerText(), /125\.54 LF/);
  assert.match(await row("Door D1").innerText(), /15\.00 EA/);
  assert.match(await row("Door D1").innerText(), /A101: 12\.00 · A102: 3\.00/);
  assert.match(await row("Existing").innerText(), /already exists/);
  const out = await dialog.getByTestId("markups-left-out").innerText();
  assert.match(out, /Rejected/); assert.match(out, /furlongs/);
  await page.screenshot({ path: path.join(evidence, "preview.png") });
  const before = await conditions(pid);
  assert.equal(before.length, 1, "preview wrote nothing");

  await dialog.getByRole("button", { name: /^Import 3 conditions$/ }).click();
  await page.getByText(/Imported 3 conditions/).waitFor();
  const after = await conditions(pid);
  assert.equal(after.length, 4);
  // (the app books a work package onto a condition on any write: that is not the import's doing)
  assert.deepEqual(after.find((c) => c.id === "mine"), { ...before.find((c) => c.id === "mine") }, "existing condition untouched");
  const qty = Object.fromEntries(after.filter((c) => c.source === "bluebeam_markups").map((c) => [c.finish_tag, c.buildup[0].manual_qty]));
  assert.deepEqual(qty, { LVT: 1245.6, Base: 125.54, "Door D1": 15 });
  assert(after.filter((c) => c.source === "bluebeam_markups").every((c) => c.buildup[0].measured_outside && /Measured outside the app/.test(c.notes)));
  await page.screenshot({ path: path.join(evidence, "imported.png") });

  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByText("Import undone").waitFor();
  assert.deepEqual((await conditions(pid)).map((c) => c.id), ["mine"], "undo removed exactly what was added");
  assert.deepEqual(errors, [], errors.join("; "));
  console.log("PASS bluebeam markups import: preview, import, undo");
} finally { await browser.close(); }
