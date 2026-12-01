// "Merge into…" through the real canvas: three base-cabinet conditions (the same cabinet drawn as BC, BC-1 and BC-2),
// merged into one from the condition panel; every takeoff lands on the survivor, the sources go, one Undo brings all back.
// Synthetic plan only (e2e/integration-plan.py). Run against a local-mode server:
//   python e2e/integration-plan.py /tmp/A101.pdf
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf node e2e/condition-merge.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
const pw = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const chromium = pw.chromium || pw.default.chromium;
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const pdf = process.env.OTP_E2E_PDF;
assert(pdf && fs.existsSync(pdf), "Set OTP_E2E_PDF to the plan from e2e/integration-plan.py");
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const api = async (method, url, data) => {
  const r = await context.request[method](base + "/api" + url, data ? { data } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const proj = await api("post", "/projects", { name: "Casework merge (fictional)" });
const pid = proj.id || proj.project_id;
const up = await context.request.post(`${base}/api/projects/${pid}/upload`, { multipart: { files: { name: "A101.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(pdf) } } });
assert(up.ok(), `upload ${up.status()}`);
const cond = (id, tag, extra = {}) => ({ id, finish_tag: tag, flooring_type: "rubber base", measure_kind: "linear", color: "#2a6", fill: "#2a6", hatch: "grid", multiplier: 1, buildup: [], ...extra });
const lin = (id, cid, x0, x1, y, lf) => ({ id, sheet_id: "A101.pdf#1", condition_id: cid, measure_role: "linear", verts_norm: [[x0, y], [x1, y]], computed: { perimeter_lf: lf }, origin: { reviewed: true } });
const doc0 = await api("get", `/projects/${pid}/canvas/annotations`);
const seed = {
  ...doc0, base_rev: doc0.rev,
  conditions: [
    cond("c-a", "BC-1", { buildup: [{ key: "r1", role: "material", item: "Base cabinet", basis: "perimeter_lf", unit: "LF" }] }),
    cond("c-b", "BC", { buildup: [{ key: "x1", role: "material", item: "base cabinet", basis: "perimeter_lf", unit: "LF" }, { key: "x2", role: "hardware", item: "Pulls", basis: "perimeter_lf", unit: "LF" }] }),
    cond("c-c", "BC-2"),
  ],
  shapes: [lin("s1", "c-a", 0.1, 0.2, 0.2, 10), lin("s2", "c-b", 0.1, 0.2, 0.3, 7.5), lin("s3", "c-b", 0.3, 0.4, 0.3, 2.25), lin("s4", "c-c", 0.1, 0.2, 0.4, 4)],
};
await api("put", `/projects/${pid}/canvas/annotations`, seed);
const lfByCond = (a) => Object.fromEntries(a.conditions.map((c) => [c.finish_tag, a.shapes.filter((s) => s.condition_id === c.id).map((s) => s.id).sort().join("+")]));
const waitAnn = async (pred, what) => { for (const end = Date.now() + 25000; Date.now() < end;) { const a = await api("get", `/projects/${pid}/canvas/annotations`); if (pred(a)) return a; await page.waitForTimeout(250); } throw new Error(`never saved: ${what}`); };
try {
  await page.goto(`${base}/projects/${encodeURIComponent(pid)}/canvas`, { waitUntil: "networkidle" });
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
  // open BC's panel (double-click its chip), then Merge into… BC-1
  await page.locator("[data-tool-rail]").first().waitFor();
  await page.getByText("BC", { exact: true }).first().click();
  await page.getByRole("button", { name: "Merge into…" }).scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Merge into…" }).click();
  const dlg = page.getByRole("dialog", { name: "Merge this condition into another" });
  await dlg.waitFor();
  await dlg.getByLabel("Condition to merge into").selectOption({ label: "BC-1" });
  const said = await dlg.getByTestId("merge-preview").innerText();
  assert.match(said, /2 takeoffs move to BC-1; 1 build-up row it did not have comes along and prices all of its takeoffs; 1 row it already has is kept once\. BC is removed\./);
  await dlg.getByRole("button", { name: "Merge", exact: true }).click();
  const merged = await waitAnn((a) => a.conditions.length === 2 && a.shapes.every((s) => s.condition_id !== "c-b"), "merge");
  assert.deepEqual(lfByCond(merged), { "BC-1": "s1+s2+s3", "BC-2": "s4" }, "the takeoffs of BC moved to BC-1, none counted twice");
  assert.deepEqual(merged.conditions.find((c) => c.id === "c-a").buildup.map((r) => r.item), ["Base cabinet", "Pulls"], "the row BC-1 lacked came along once");
  assert.equal(merged.shapes.length, 4, "no takeoff was copied or lost");
  // one Undo: BC and its takeoffs are back, BC-1 gives back the carried row
  await page.keyboard.press("Escape");
  await page.locator("body").click({ position: { x: 5, y: 5 } });
  await page.keyboard.press("Control+z");
  const undone = await waitAnn((a) => a.conditions.length === 3, "undo");
  assert.deepEqual(lfByCond(undone), { "BC-1": "s1", "BC": "s2+s3", "BC-2": "s4" });
  assert.deepEqual(undone.conditions.find((c) => c.id === "c-a").buildup.map((r) => r.item), ["Base cabinet"]);
  // and redo merges again, once
  await page.keyboard.press("Control+Shift+z");
  const redone = await waitAnn((a) => a.conditions.length === 2, "redo");
  assert.deepEqual(lfByCond(redone), { "BC-1": "s1+s2+s3", "BC-2": "s4" });
  assert.deepEqual(errors, [], "no page errors");
  console.log("condition merge e2e: ok");
} finally { await browser.close(); }
