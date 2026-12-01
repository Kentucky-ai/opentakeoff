// The assistant's pending estimate changes (an MCP agent's writes saved as proposals) are kept or dismissed in the
// Keep / Dismiss card on the project Overview, the same card the Assistant shows inline in its reply. The project
// page's own proposal panel was removed at the owner's request (2026-10-31); this script used to wait for it.
import assert from "node:assert/strict";
import fs from "node:fs";
const { chromium } = await import(
  process.env.OTP_PLAYWRIGHT_MODULE || "playwright"
);
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname))
  throw new Error("Use a disposable local tenant.");
const seats = JSON.parse(
  fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"),
);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.OTP_CHROMIUM_PATH
    ? { executablePath: process.env.OTP_CHROMIUM_PATH }
    : {}),
});
const contexts = await Promise.all([
  browser.newContext(),
  browser.newContext(),
]);
let pid;
// the turn's own buttons: "Keep" / "Dismiss" for one change, "Keep all N" / "Dismiss all" for several (a row's own
// buttons are named after the row: "Keep <summary>")
const KEEP_TURN = /^Keep( all \d+)?$/;
const DISMISS_TURN = /^Dismiss( all)?$/;
const errors = [];
const json = async (context, method, path, data) => {
  const response = await context.request[method](
    base + path,
    data ? { data } : {},
  );
  assert.equal(
    response.status(),
    200,
    `${method} ${path}: ${await response.text()}`,
  );
  return response.json();
};
const { execFileSync } = await import("node:child_process");
const nonce = crypto.randomUUID();
const python = process.env.OTP_E2E_PYTHON || process.env.OTP_TEST_PYTHON || "backend/.venv/bin/python";
let agentContext;
const tokenFixture = (...args) =>
  execFileSync(python, ["e2e/agent-token.py", ...args], {
    env: process.env,
    stdio: ["ignore", "pipe", "pipe"],
  });
try {
  for (let i = 0; i < 2; i++)
    await json(contexts[i], "post", "/api/login", {
      name: seats[i].email,
      password: seats[i].password,
      accept_terms: true,
    });
  pid = (
    await json(contexts[0], "post", "/api/projects", { name: "Maple Clinic" })
  ).id;
  const root = `/api/projects/${pid}`;
  const teammate = await json(contexts[1], "get", "/api/me");
  await json(contexts[0], "post", root + "/members", {
    user_id: teammate.user_id,
    role: "estimator",
  });
  execFileSync(python, ["e2e/seed-estimate.py", pid], {
    env: process.env,
    stdio: "pipe",
  });
  const token = tokenFixture("create", nonce, teammate.user_id)
    .toString()
    .trim();
  agentContext = await browser.newContext({
    extraHTTPHeaders: {
      "X-Spline-Agent-Token": token,
      "X-OTP-Agent-Group": crypto.randomUUID(),
    },
  });
  for (const context of contexts)
    await context.addInitScript(() =>
      localStorage.setItem("spline_tour_seen", "1"),
    );
  const pages = await Promise.all(contexts.map((c) => c.newPage()));
  for (const page of pages) {
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(base + root.replace("/api", "") + "#overview");
  }
  async function offer(area) {
    const model = await json(contexts[0], "get", root + "/model");
    const response = await json(agentContext, "post", root + "/scope-measure", {
      scope_item_id: "s1",
      area_sf: area,
      base_rev: model.rev,
    });
    assert.equal(response.proposal_saved, true);
    return response;
  }
  await offer(30);
  for (const page of pages)
    await page
      .getByRole("region", { name: "Suggested estimate changes", exact: true })
      .waitFor();
  // one area write is one change to review: no default-filled settings, its decision-log entry rides with it
  await pages[0].getByText("1 estimate change to review", { exact: true }).waitFor();
  let model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 10);
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    fs.mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await pages[0].screenshot({
      path: process.env.OTP_E2E_EVIDENCE_DIR + "/estimate-pencil.png",
    });
  }
  await pages[0]
    .getByRole("button", { name: KEEP_TURN })
    .click();
  for (const page of pages)
    await page
      .getByRole("region", { name: "Suggested estimate changes", exact: true })
      .waitFor({ state: "hidden" });
  model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 30);
  await offer(50);
  await pages[0]
    .getByRole("button", { name: KEEP_TURN })
    .waitFor();
  model = await json(contexts[0], "get", root + "/model");
  await json(contexts[0], "post", root + "/scope-measure", {
    scope_item_id: "s1",
    area_sf: 55,
    base_rev: model.rev,
  });
  await pages[0]
    .getByRole("button", { name: KEEP_TURN })
    .click();
  await pages[0]
    .getByText(
      "Accepted values changed after the proposal. Ask the agent to update it.",
      { exact: true },
    )
    .first()
    .waitFor();
  await pages[0]
    .getByRole("button", { name: DISMISS_TURN })
    .click();
  await pages[0]
    .getByRole("region", { name: "Suggested estimate changes", exact: true })
    .waitFor({ state: "hidden" });
  model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 55);
  await offer(65);
  await pages[0]
    .getByRole("button", { name: KEEP_TURN })
    .waitFor();
  await pages[0].route(
    "**/estimate-proposals/*/review",
    async (route) => {
      await offer(75);
      await route.continue();
      await pages[0].unroute("**/estimate-proposals/*/review");
    },
    { times: 1 },
  );
  await pages[0]
    .getByRole("button", { name: KEEP_TURN })
    .click();
  await pages[0]
    .getByText(
      "The agent added suggestions after you opened this turn. Review the updated turn.",
      { exact: true },
    )
    .first()
    .waitFor();
  model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 55);
  await json(contexts[0], "post", root + "/members", {
    user_id: teammate.user_id,
    role: "reviewer",
  });
  await pages[1].reload();
  await pages[1]
    .getByText("Someone who can edit the estimate keeps or dismisses these.", { exact: true })
    .waitFor();
  assert.equal(await pages[1].getByRole("button", { name: KEEP_TURN }).count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "Estimate changes card: live visibility, unchanged accepted values, human approval, conflict/reject, unseen-suggestion refusal and reviewer boundary passed.",
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  tokenFixture("remove", nonce);
  await agentContext?.close();
  await Promise.all(contexts.map((c) => c.close()));
  await browser.close();
}
