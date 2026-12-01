// UI evidence for the MCP connect + approval flow: a real local app in Chromium (Settings → Connect your own AI agent,
// then an agent-requested approval opened from its review_url). OUT=<dir> OTP_PYTHON=<python> node scripts/ui_evidence.mjs
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");
import { startLocalApp, mcpClient } from "../test/harness.mjs";
const OUT = process.env.OUT;
const app = await startLocalApp();
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 }, deviceScaleFactor: 2 });
  await app.person("POST", "/api/account/skip");
  await page.goto(`${app.url}/settings`);
  const own = page.getByTestId("aa-own-agent");
  await own.waitFor({ timeout: 60000 });
  await own.scrollIntoViewIfNeeded();
  await page.locator("#aa-agent").locator("xpath=ancestor::section").screenshot({ path: `${OUT}/01-settings-connect.png` });
  await page.getByTestId("aa-agent-connect").click();
  await page.getByTestId("aa-agent-claude-code").waitFor();
  await page.locator("#aa-agent").locator("xpath=ancestor::section").screenshot({ path: `${OUT}/02-settings-connected.png` });
  console.log("claude code:", await page.getByTestId("aa-agent-claude-code").innerText());
  const m = await mcpClient({ home: app.home, staged: false });
  const pid = (await m.call("create_project", { name: "UI fictional clinic" })).data.project.id;
  await m.call("upload_documents", { project_id: pid, paths: [`${new URL("../../evals", import.meta.url).pathname}/mcp-workflow-bench/plan-set/control/sample-plan.pdf`] });
  await m.call("open_sheet", { project_id: pid, sheet_id: "sample-plan.pdf#1" });
  await app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: "sample-plan.pdf#1", label: "1/4\" = 1'-0\"" });
  const cid = (await m.call("add_condition", { project_id: pid, trade: "flooring", measure_kind: "area", tag: "LVT-1" })).data.condition_id;
  const ring = [[243, 1361], [1217, 1361], [1217, 787], [243, 787]].map(([x, y]) => [x / 2448, y / 1584]);
  const ids = (await m.call("propose_takeoff", { project_id: pid, shapes: [{ sheet_id: "sample-plan.pdf#1", condition_id: cid, measure_role: "floor_area", label: "OFFICE 101", verts_norm: ring }] })).data.shape_ids;
  const keep = await m.call("propose_shape_review", { project_id: pid, op: "keep", shape_ids: ids, reason: "Agent traced OFFICE 101 on the wall faces" });
  console.log("review_url", keep.data.review_url);
  await page.goto(keep.data.review_url);
  await page.getByTestId("agent-approval").waitFor();
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${OUT}/03-approval-page.png`, fullPage: true });
  const btn = page.getByRole("button", { name: /approve|keep/i }).first();
  console.log("button:", await btn.innerText());
  await btn.click();
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${OUT}/04-approval-decided.png`, fullPage: true });
  const v = await m.call("verify_takeoff", { project_id: pid, shape_ids: ids });
  console.log("pending after approve:", v.data.pending_review);
  await m.close();
} finally { await browser.close(); await app.stop(); }
