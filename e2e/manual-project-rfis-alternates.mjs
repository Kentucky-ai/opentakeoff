// RFIs and alternates on a manual project (no parsed documents): through the app UI in a real browser and through the
// MCP server, against a disposable local app. They used to answer 404 "no model - run parse first" and the RFIs tab said
// "RFIs open once the project has a scope". Run: OTP_PYTHON=<python with backend deps> node e2e/manual-project-rfis-alternates.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { startLocalApp, mcpClient } from "../mcp/test/harness.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const app = await startLocalApp();
let browser, m;
try {
  const pid = (await app.person("POST", "/api/projects", { name: "Manual bid, no plans" })).id;
  await app.person("POST", "/api/mcp/connect");
  m = await mcpClient({ home: app.home, staged: false });
  // the agent's reads work on the empty project
  assert.deepEqual((await m.call("list_rfis", { project_id: pid })).data.rfis, []);
  assert.deepEqual((await m.call("list_alternates", { project_id: pid })).data.alternates, []);

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1300, height: 950 } });
  await page.goto(`${app.url}/projects/${pid}`);
  await page.getByRole("button", { name: "Continue without an account" }).click({ timeout: 5000 }).catch(() => {});
  await page.getByRole("tablist", { name: "Project stages" }).getByRole("tab", { name: "Questions" }).click();
  await page.getByRole("tab", { name: /^RFIs/ }).click();
  await page.getByRole("button", { name: "New RFI" }).click();
  await page.locator("#rfi-new-title").fill("Is the corridor LVT-1 or LVT-2?");
  await page.locator("#rfi-new-why").fill("Schedule and plan disagree");
  await page.getByRole("button", { name: "Add RFI" }).click();
  await page.getByText("Is the corridor LVT-1 or LVT-2?").waitFor();
  // it is the same RFI the agent sees, and it survives a reload
  const seen = (await m.call("list_rfis", { project_id: pid })).data.rfis;
  assert.equal(seen.length, 1);
  assert.equal(seen[0].title, "Is the corridor LVT-1 or LVT-2?");
  await page.reload();
  await page.getByRole("tablist", { name: "Project stages" }).getByRole("tab", { name: "Questions" }).click();
  await page.getByRole("tab", { name: /^RFIs/ }).click();
  await page.getByText("Is the corridor LVT-1 or LVT-2?").waitFor();
  // the agent raises one and resolves the first; the page shows both after a reload
  await m.call("create_rfi", { project_id: pid, title: "Who supplies the adhesive?", rationale: "Not in Division 09", priority: "high" });
  const first = (await m.call("resolve_rfi", { project_id: pid, rfi_id: seen[0].id, status: "resolved", resolution_note: "LVT-1" })).data.rfis;
  assert.equal(first.find((r) => r.id === seen[0].id).status, "resolved");
  await page.reload();
  await page.getByRole("tablist", { name: "Project stages" }).getByRole("tab", { name: "Questions" }).click();
  await page.getByRole("tab", { name: /^RFIs/ }).click();
  await page.getByText("Who supplies the adhesive?").waitFor();

  // an alternate on the same project, by the agent, and the unpriced base
  const alt = await m.call("set_alternate", { project_id: pid, label: "ALT 1", description: "Upgrade corridor to LVT-2", kind: "add" });
  assert.equal(alt.isError, undefined, alt.text);
  const alts = (await m.call("list_alternates", { project_id: pid })).data;
  assert.equal(alts.alternates.length, 1);
  assert.equal(alts.alternates[0].label, "ALT 1");
  assert.equal(alts.base_bid_total, 0);
  // and in the app, on a second manual project: the first estimate line, then Bid settings holds the alternates card
  const pid2 = (await app.person("POST", "/api/projects", { name: "Manual bid two" })).id;
  await page.goto(`${app.url}/projects/${pid2}`);
  await page.getByRole("tablist", { name: "Project stages" }).getByRole("tab", { name: "Estimate" }).click();
  await page.getByRole("button", { name: "Add a line" }).click();
  await page.locator("#eg-add-name").fill("Corridor LVT install");
  const fields = page.locator("input:visible");
  await fields.nth(1).fill("100"); await fields.nth(2).fill("SF"); await fields.nth(3).fill("4.25");
  await page.getByRole("button", { name: "Add line" }).click();
  await page.getByText("$425.00").first().waitFor();                   // 100 SF x $4.25, before markups
  await page.goto(`${app.url}/projects/${pid2}#estimate/alternates`);
  await page.reload();
  await page.getByRole("button", { name: /Add alternate/ }).first().click();
  await page.locator("[data-alternates-card]").getByText("Price it to see").waitFor();
  const second = (await m.call("list_alternates", { project_id: pid2 })).data;
  assert.equal(second.alternates.length, 1);
  assert.equal(second.base_bid_total, 656.45);   // 100 SF x $4.25 = $425.00 material; the company's markups, tax and freight make it $656.45
  // a project that does not exist is still a 404, not an empty list
  assert.equal((await m.call("list_rfis", { project_id: "no-such-project" })).isError, true);
  console.log("manual-project-rfis-alternates: ok");
} finally {
  await browser?.close(); await m?.close(); await app.stop();
}
