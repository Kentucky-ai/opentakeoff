// The review page an outside AI agent's approval link opens (/approvals/:project/:approval), in a real browser against
// a disposable local app (mcp/test/harness.mjs) with the MCP server driving it over stdio. Checks, by hand-computed
// arithmetic, the quantity shown (a 974 x 574 px rectangle at 1/4" = 1'-0" on a 1224 x 792 pt sheet: 2 px per point,
// 1 px = 0.027778 ft, so 27.056 ft x 15.944 ft = 431.39 SF), that Decline changes nothing, that Approve
// saves, and that the heading says what is true after each decision (it used to say "Nothing has changed yet" after
// the change was saved). Run: OTP_PYTHON=<python with backend deps> node e2e/mcp-approval-page.mjs
import assert from "node:assert/strict";
import { join } from "node:path";
import { createRequire } from "node:module";
import { ROOT, startLocalApp, mcpClient } from "../mcp/test/harness.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const PLAN = join(ROOT, "evals/mcp-workflow-bench/plan-set/control/sample-plan.pdf");
const SHEET = "sample-plan.pdf#1";
const app = await startLocalApp();
let browser, m;
try {
  await app.person("POST", "/api/mcp/connect");
  m = await mcpClient({ home: app.home, staged: false });
  const pid = (await m.call("create_project", { name: "Approval page check" })).data.project.id;
  await m.call("upload_documents", { project_id: pid, paths: [PLAN] });
  await m.call("open_sheet", { project_id: pid, sheet_id: SHEET });
  await app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: SHEET, label: "1/4\" = 1'-0\"" });
  const cid = (await m.call("add_condition", { project_id: pid, trade: "flooring", measure_kind: "area", tag: "LVT-1" })).data.condition_id;
  const ring = [[243, 1361], [1217, 1361], [1217, 787], [243, 787]].map(([x, y]) => [x / 2448, y / 1584]);
  const ids = (await m.call("propose_takeoff", { project_id: pid, shapes: [{ sheet_id: SHEET, condition_id: cid, measure_role: "floor_area", label: "OFFICE 101", verts_norm: ring }] })).data.shape_ids;
  const reviewed = async () => (await app.person("GET", `/api/projects/${pid}/canvas/annotations`)).shapes.find((s) => s.id === ids[0]).origin.reviewed;
  const ask = (reason) => m.call("propose_shape_review", { project_id: pid, op: "keep", shape_ids: ids, reason });
  const local = (r) => r.data.review_url.replace(/^https?:\/\/[^/]+/, app.url);

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 390, height: 800 } });
  const lede = () => page.getByTestId("agent-approval-lede").innerText();
  const open = async (r) => {
    await page.goto(local(r));
    await page.getByRole("button", { name: "Continue without an account" }).click({ timeout: 4000 }).catch(() => {});   // first-run welcome
    await page.getByTestId("agent-approval").waitFor();
  };

  const first = await ask("declined one");
  await open(first);
  await page.getByText("431.39 SF").first().waitFor();
  assert.match(await lede(), /Nothing has changed yet/);
  await page.getByRole("button", { name: /Decline/ }).click();
  await page.getByText("Declined. Nothing changed.").waitFor();
  assert.match(await lede(), /declined .*Nothing was changed/);
  assert.equal(await reviewed(), false);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "no sideways scroll at phone width");

  const second = await ask("approved one");
  assert.equal(second.data.state, "awaiting_approval");
  await open(second);
  await page.getByText("431.39 SF").first().waitFor();
  await page.getByRole("button", { name: /Approve and save/ }).click();
  await page.getByText("Done: the change is saved.").waitFor();
  assert.match(await lede(), /approved this change and it is saved/);
  assert.doesNotMatch(await lede(), /Nothing has changed yet/);
  assert.equal(await reviewed(), true);
  await open(second);                                              // the same link again, later
  await page.getByText("Done: the change is saved.").waitFor();
  assert.match(await lede(), /it is saved/);
  console.log("mcp-approval-page: ok");
} finally {
  await browser?.close(); await m?.close(); await app.stop();
}
