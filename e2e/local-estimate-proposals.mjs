// The Assistant's / MCP server's estimate writes in the LOCAL (files-mode, no account) app wait for Keep or Dismiss.
// Before: they applied the moment they arrived. Against a disposable local server (OTP_LOCAL=1, a fresh SPLINE_WORKSPACE)
// with the same SPLINE_WORKSPACE exported here; fictional data; no model call.
//
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   SPLINE_WORKSPACE=$W OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PYTHON=python node e2e/local-estimate-proposals.mjs
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
assert(process.env.SPLINE_WORKSPACE, "Export the server's SPLINE_WORKSPACE");
const evidence = process.env.OTP_E2E_EVIDENCE || "";
if (evidence) fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const json = async (ctx, method, url, data, expect = 200) => {
  const r = await ctx.request[method](base + url, data ? { data } : {});
  assert.equal(r.status(), expect, `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const snap = async (name) => { if (evidence) await page.screenshot({ path: path.join(evidence, `${name}.png`) }); };
try {
  const pid = (await json(context, "post", "/api/projects", { name: "Local pencil clinic" })).id;
  const token = execFileSync(process.env.OTP_E2E_PYTHON || "python", ["e2e/local-agent-seed.py", pid, "Local estimator"], { env: { ...process.env, OTP_LOCAL: "1" } }).toString().trim().split("\n").pop();
  const agent = await browser.newContext({ extraHTTPHeaders: { "X-Spline-Agent-Token": token } });
  const root = `/api/projects/${pid}`;
  const area = async () => (await json(context, "get", root + "/model")).scope_items[0].measure.area_sf;
  const addons = async () => (await json(context, "get", root + "/model")).addons.map((a) => a.name);
  assert.equal(await area(), 10);

  // the agent suggests a new measure and a line: held, not applied
  const a1 = await json(agent, "post", root + "/scope-measure", { scope_item_id: "s1", area_sf: 30 });
  assert.equal(a1.proposal_saved, true);
  const a2 = await json(agent, "post", root + "/edit", { target: "addon_add", id: "ag1", fields: { name: "Agent mobilization", qty: 2, unit_cost: 125, section: "labor" } });
  assert.equal(a2.proposal_saved, true);
  assert.equal(await area(), 10, "the measure is unchanged until a person keeps it");
  assert.deepEqual(await addons(), [], "the line is not in the estimate until a person keeps it");

  // the person sees the Keep / Dismiss card on the project's Overview
  await page.goto(`${base}/projects/${pid}#overview`, { waitUntil: "networkidle" });
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
  const card = page.getByRole("region", { name: "Suggested estimate changes", exact: true });
  await card.waitFor({ timeout: 20000 });
  await card.getByText("2 estimate changes to review", { exact: true }).waitFor();
  await card.getByText(/Add line .Agent mobilization.: 2 × \$125\.00/).waitFor();
  await snap("local-card-pre");
  assert.match(await card.locator(".ec-change").first().innerText(), /area: 10 → 30/);
  await snap("local-card");

  // Dismiss all: nothing changes
  await card.getByRole("button", { name: "Dismiss all", exact: true }).click();
  await card.waitFor({ state: "hidden" });
  assert.equal(await area(), 10);
  assert.deepEqual(await addons(), []);

  // the agent suggests again; Keep all: both land, as the person's own edit
  await json(agent, "post", root + "/scope-measure", { scope_item_id: "s1", area_sf: 30 });
  await json(agent, "post", root + "/edit", { target: "addon_add", id: "ag2", fields: { name: "Agent mobilization", qty: 2, unit_cost: 125, section: "labor" } });
  await card.waitFor({ timeout: 20000 });
  await card.getByRole("button", { name: "Keep all 2", exact: true }).click();
  await card.waitFor({ state: "hidden" });
  assert.equal(await area(), 30);
  assert.deepEqual(await addons(), ["Agent mobilization"]);
  const priced = await json(context, "get", root + "/priced-estimate?live=1");
  const line = priced.lines.find((l) => l.addon);
  assert.equal(line.extended, 250, "2 x $125.00 = $250.00 labor");
  await snap("local-kept");

  // a value that moved since the agent looked is refused at Keep, with the reason
  await json(agent, "post", root + "/scope-measure", { scope_item_id: "s1", area_sf: 55 });
  await json(context, "post", root + "/scope-measure", { scope_item_id: "s1", area_sf: 31 });
  await page.reload({ waitUntil: "networkidle" });
  await card.waitFor({ timeout: 20000 });
  await card.getByRole("button", { name: /^Keep$/ }).click();
  await card.getByText("Accepted values changed after the proposal. Ask the agent to update it.").waitFor();
  assert.equal(await area(), 31);
  await snap("local-conflict");
  assert.deepEqual(errors, [], `no page errors: ${errors.join("; ")}`);
  console.log("Local estimate pencil: agent writes held, listed on the card, Dismiss drops them, Keep applies them as the person, a stale keep is refused.");
} finally {
  await browser.close();
}
