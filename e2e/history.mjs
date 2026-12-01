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
  const { execFileSync } = await import("node:child_process");
  execFileSync(
    process.env.OTP_E2E_PYTHON || process.env.OTP_TEST_PYTHON || "backend/.venv/bin/python",
    ["e2e/seed-estimate.py", pid],
    { env: process.env, stdio: "pipe" },
  );
  for (const context of contexts)
    await context.addInitScript(() =>
      localStorage.setItem("spline_tour_seen", "1"),
    );
  const pages = await Promise.all(contexts.map((c) => c.newPage()));
  for (const page of pages) {
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(base + root.replace("/api", "") + "#activity");
    // The Overview's Activity feed starts folded to one line ("N changes · Show"); opening it is remembered per
    // browser, so later visits in this context land open.
    await page.locator("[data-activity-feed] > button.pw-activity-head[aria-expanded=false]").click();
  }
  const change = await json(contexts[0], "post", root + "/scope-measure", {
    scope_item_id: "s1",
    area_sf: 30,
    base_rev: 1,
  });
  const recent=(await json(contexts[0],"get",root+"/activity")).entries.find(e=>e.changes.some(c=>c.kind==="scope_item" && c.id==="s1" && c.summary.includes("30 sq ft")));
  assert.ok(recent,"New scope activity exists");
  const entry = pages[0].locator("[data-activity-feed] ol > li").filter({hasText:recent.summary}).first();
  await entry
    .getByRole("button", { name: "Revert change", exact: true })
    .click();
  await pages[0]
    .getByRole("button", { name: "Confirm revert", exact: true })
    .click();
  await pages[1]
    .getByText(/30 sq ft.*10 sq ft/)
    .first()
    .waitFor();
  // The row text "30 sq ft ... 10 sq ft" also matches the ORIGINAL change (from 10 to 30), so it does not prove the
  // revert finished; wait on the stored condition instead (a slow revert otherwise races this read and the cleanup).
  let model;
  for (let attempt = 0; attempt < 60; attempt++) {
    model = await json(contexts[0], "get", root + "/model");
    if (model.scope_items[0].measure.area_sf === 10) break;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  assert.equal(model.scope_items[0].measure.area_sf, 10);
  assert.equal(model.rev, 3);
  const original = (
    await json(contexts[0], "get", root + "/activity")
  ).entries.find((e) =>
    e.changes.some(
      (c) =>
        c.kind === "scope_item" &&
        c.summary.includes("created") &&
        c.summary.includes("LVT-1"),
    ),
  );
  assert.ok(original, "Initial scope activity exists");
  const old = pages[0]
    .locator("[data-activity-feed] ol > li")
    .filter({ hasText: original.summary })
    .first();
  await old.getByRole("button", { name: "View version", exact: true }).click();
  await pages[0]
    .getByRole("region", { name: `Version ${original.seq_to}`, exact: true })
    .waitFor();
  await pages[0]
    .getByRole("button", { name: "Restore this version", exact: true })
    .waitFor();
  await json(contexts[0], "post", root + "/scope-measure", {
    scope_item_id: "s1",
    area_sf: 40,
    base_rev: 3,
  });
  await pages[0]
    .getByRole("button", { name: "Restore this version", exact: true })
    .click();
  await pages[0]
    .getByRole("button", { name: "Confirm restore", exact: true })
    .click();
  await pages[0]
    .getByText("The project changed after your preview. Preview it again.", {
      exact: true,
    }).first()
    .waitFor();
  model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 40);
  await pages[0]
    .getByRole("button", { name: "Close version", exact: true })
    .click();
  await old.getByRole("button", { name: "View version", exact: true }).click();
  await pages[0]
    .getByRole("button", { name: "Restore this version", exact: true })
    .click();
  await pages[0]
    .getByRole("button", { name: "Confirm restore", exact: true })
    .click();
  await pages[0]
    .getByRole("button", { name: "Close version", exact: true })
    .waitFor({ state: "hidden" });
  model = await json(contexts[0], "get", root + "/model");
  assert.equal(model.scope_items[0].measure.area_sf, 10);
  assert.equal(model.rev, 5);
  await pages[1].reload();
  await pages[1]
    .locator("[data-activity-feed] ol > li")
    .filter({ hasText: original.summary })
    .first()
    .getByRole("button", { name: "View version", exact: true })
    .click();
  await pages[1]
    .getByRole("region", { name: `Version ${original.seq_to}`, exact: true })
    .waitFor();
  assert.equal(
    await pages[1]
      .getByRole("button", { name: "Restore this version", exact: true })
      .count(),
    0,
  );
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    fs.mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await pages[1].getByRole("region",{name:`Version ${original.seq_to}`,exact:true}).scrollIntoViewIfNeeded();
    await pages[1].screenshot({
      path: process.env.OTP_E2E_EVIDENCE_DIR + "/history-preview.png",
    });
  }
  // A submitted bid is locked: history needs the same confirmation as any estimate edit, and declining changes nothing.
  await json(contexts[0], "post", root + "/status", { status: "submitted" });
  model = await json(contexts[0], "get", root + "/model");
  await json(contexts[0], "post", root + "/scope-measure", {
    scope_item_id: "s1", area_sf: 50, base_rev: model.rev, locked_ok: true,
  });
  const locked = (await json(contexts[0], "get", root + "/activity")).entries.find((e) =>
    e.changes.some((c) => c.kind === "scope_item" && c.id === "s1" && c.summary.includes("50 sq ft")));
  assert.ok(locked, "Locked-bid scope activity exists");
  await pages[0].goto(base + "/");   // a same-URL hash navigation would keep the stale page
  await pages[0].goto(base + root.replace("/api", "") + "#activity");
  const lockedRow = pages[0].locator("[data-activity-feed] ol > li").filter({ hasText: locked.summary }).first();
  const prompts = [];
  pages[0].on("dialog", (dialog) => { prompts.push(dialog.message()); void (prompts.length === 1 ? dialog.dismiss() : dialog.accept()); });
  await lockedRow.getByRole("button", { name: "Revert change", exact: true }).click();
  await pages[0].getByRole("button", { name: "Confirm revert", exact: true }).click();
  await pages[0].getByText("Estimate change cancelled.", { exact: true }).first().waitFor();
  assert.equal((await json(contexts[0], "get", root + "/model")).scope_items[0].measure.area_sf, 50, "declined: nothing moved");
  await lockedRow.getByRole("button", { name: "Revert change", exact: true }).click();
  await pages[0].getByRole("button", { name: "Confirm revert", exact: true }).click();
  for (let attempt = 0; attempt < 60; attempt++) {
    model = await json(contexts[0], "get", root + "/model");
    if (model.scope_items[0].measure.area_sf === 10) break;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  assert.equal(model.scope_items[0].measure.area_sf, 10, "confirmed revert on a locked bid applied");
  assert.ok(prompts.length >= 2, "declined once, then confirmed");   // a queued history command may re-ask once on a slow runner
  assert.match(prompts[0], /frozen/);
  assert.deepEqual(errors, []);
  console.log(
    "History: live attributed revert, point-in-time preview, stale restore refusal, fresh restore and role boundary passed.",
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  await Promise.all(contexts.map((c) => c.close()));
  await browser.close();
}
