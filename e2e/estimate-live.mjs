const { chromium } = await import(
  process.env.OTP_PLAYWRIGHT_MODULE || "playwright"
);
import fs from "node:fs";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
(async () => {
  const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
  if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname))
    throw new Error("Run against a disposable local tenant.");
  const seats = JSON.parse(
    fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"),
  );
  const database = new URL(process.env.DATABASE_URL);
  if (!["127.0.0.1", "localhost"].includes(database.hostname))
    throw new Error("Use a disposable local test database.");
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.OTP_CHROMIUM_PATH
      ? { executablePath: process.env.OTP_CHROMIUM_PATH }
      : {}),
  });
  const contexts = await Promise.all([
    browser.newContext({ viewport: { width: 1440, height: 1100 } }),
    browser.newContext({ viewport: { width: 1440, height: 1100 } }),
  ]);
  let pid;
  const errors = [],
    writes = [];
  const json = async (context, method, path, data) => {
    const res = await context.request[method](
      base + path,
      data ? { data } : {},
    );
    assert.equal(res.status(), 200, `${method} ${path}: ${await res.text()}`);
    return res.json();
  };
  try {
    for (let i = 0; i < 2; i++)
      await json(contexts[i], "post", "/api/login", {
        name: seats[i].email,
        password: seats[i].password,
        accept_terms: true,
      });
    pid = (
      await json(contexts[0], "post", "/api/projects", {
        name: "Maple Clinic",
        // a flooring job: the Scope list offers a floor-finish type only on a project with a Flooring work package
        work_packages: [{ id: "floors", label: "Flooring", trade: "flooring", suite_id: "flooring" }],
        active_work_package_id: "floors",
      })
    ).id;
    const root = `/api/projects/${pid}`;
    const user = await json(contexts[1], "get", "/api/me");
    await json(contexts[0], "post", root + "/members", {
      user_id: user.user_id,
      role: "estimator",
    });
    const seeded = spawnSync(
      process.env.OTP_E2E_PYTHON ||
        fileURLToPath(new URL("../backend/.venv/bin/python", import.meta.url)),
      [fileURLToPath(new URL("seed-estimate.py", import.meta.url)), pid],
      { encoding: "utf8", env: process.env },
    );
    assert.equal(seeded.status, 0, seeded.stderr);
    const pages = await Promise.all(contexts.map((c) => c.newPage()));
    for (const page of pages) {
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (request) => {
        if (
          request.method() === "POST" &&
          request.url().endsWith("/scope-measure")
        )
          writes.push({
            body: request.postDataJSON(),
            id: request.headers()["x-otp-client-op-id"],
          });
      });
    }
    await Promise.all(
      pages.map((page) => page.goto(`${base}/projects/${pid}#estimate`)),
    );
    for (const page of pages) await openTypedQuantities(page);
    await Promise.all(
      pages.map((page) =>
        page.getByLabel("Area for LVT-1", { exact: true }).waitFor(),
      ),
    );
    const qty = pages[0].getByLabel("Area for LVT-1", { exact: true });
    await qty.fill("25");
    const revision = (await json(contexts[1], "get", root + "/model/rev")).rev;
    await json(contexts[1], "post", root + "/scope-measure", {
      scope_item_id: "s1",
      area_sf: 30,
      base_rev: revision,
    });
    await pages[0]
      .getByText("Robin changed this to 30.", { exact: true })
      .waitFor();
    assert.equal(await qty.inputValue(), "25");
    const secondRev = (await json(contexts[1], "get", root + "/model/rev")).rev;
    await json(contexts[1], "post", root + "/scope-measure", {
      scope_item_id: "s2",
      area_sf: 40,
      base_rev: secondRev,
    });
    await pages[0].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-2"]')?.value === "40",
    );
    assert.equal(await qty.inputValue(), "25");
    if (process.env.OTP_E2E_SCREENSHOTS)
      await pages[0].screenshot({
        path: process.env.OTP_E2E_SCREENSHOTS + "/focused-draft.png",
      });
    await pages[0].getByLabel("Perimeter for LVT-1", { exact: true }).click();
    // A save over a teammate's newer value is kept and flagged (Edit conflicts to review): the flag names both values
    // and puts Robin's back on request.
    const flag = pages[0].locator("[data-edit-flags] .cx-flag").filter({ hasText: "Robin changed area on LVT-1" });
    await flag.waitFor();
    await flag.getByRole("button", { name: "Put back Robin's 30", exact: true }).click();
    await pages[0].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "30",
    );
    await qty.fill("35");
    await pages[0].getByLabel("Perimeter for LVT-1", { exact: true }).click();
    await pages[1].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "35",
    );
    // A late receipt for one field must preserve a newer draft in another field.
    let releaseAck, committed;
    const ackGate = new Promise((resolve) => {
        releaseAck = resolve;
      }),
      saved = new Promise((resolve) => {
        committed = resolve;
      });
    await pages[0].route("**/scope-measure", async (route) => {
      const reply = await route.fetch();
      assert.equal(reply.status(), 200);
      committed();
      await ackGate;
      await route.fulfill({ response: reply });
    });
    await qty.fill("36");
    await pages[0].getByLabel("Area for LVT-2", { exact: true }).click();
    await saved;
    const second = pages[0].getByLabel("Area for LVT-2", { exact: true });
    await second.fill("77");
    await json(contexts[1], "post", root + "/scope-measure", {
      scope_item_id: "s1",
      area_sf: 38,
      base_rev: (await json(contexts[1], "get", root + "/model/rev")).rev,
    });
    await pages[1].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "38",
    );
    releaseAck();
    await pages[0].waitForTimeout(1200);
    assert.equal(await second.inputValue(), "77");
    await pages[0].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "38",
    );
    await pages[0].unroute("**/scope-measure");
    await qty.click();
    await pages[1].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-2"]')?.value === "77",
    );
    let unlock, dropped, original;
    const gate = new Promise((resolve) => {
        unlock = resolve;
      }),
      lost = new Promise((resolve) => {
        dropped = resolve;
      });
    let first = true;
    await pages[0].route("**/scope-measure", async (route) => {
      if (first) {
        first = false;
        original = {
          body: route.request().postDataJSON(),
          id: route.request().headers()["x-otp-client-op-id"],
        };
        const reply = await route.fetch();
        assert.equal(reply.status(), 200);
        await route.abort("failed");
        dropped();
      } else {
        await gate;
        await route.continue();
      }
    });
    pages[0].on("dialog", (dialog) => dialog.accept());
    await qty.fill("46");
    await pages[0].getByLabel("Perimeter for LVT-1", { exact: true }).click();
    await lost;
    const later = (await json(contexts[1], "get", root + "/model/rev")).rev;
    await json(contexts[1], "post", root + "/scope-measure", {
      scope_item_id: "s1",
      area_sf: 50,
      base_rev: later,
    });
    await pages[0].reload();
    await openTypedQuantities(pages[0]);
    await pages[0].getByLabel("Area for LVT-1", { exact: true }).waitFor();
    unlock();
    await pages[0].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "50",
    );
    await pages[1].waitForFunction(
      () =>
        document.querySelector('[aria-label="Area for LVT-1"]')?.value === "50",
    );
    assert.equal(
      (await json(contexts[0], "get", root + "/model")).scope_items[0].measure
        .area_sf,
      50,
    );
    await pages[0].unroute("**/scope-measure");
    const replay = writes.filter((write) => write.id === original.id);
    assert.ok(replay.length >= 2);
    assert.deepEqual(
      replay[0],
      replay.at(-1),
      "retry preserves UUID and original request revision",
    );
    await pages[0].goto(`${base}/projects/${pid}#scope`);
    // The Scope list is open by default; an untyped item first asks "Not typed · set floor type".
    await pages[0].getByRole("button", { name: "Set a floor finish type for LVT-1", exact: true }).click();
    const picker = pages[0].getByLabel("Floor finish type for LVT-1", { exact: true });
    await picker.focus();
    const changed = pages[0].waitForResponse(
      (response) =>
        response.request().method() === "POST" &&
        response.url().endsWith("/edit") &&
        response.status() === 200,
    );
    await picker.selectOption("lvt|");
    await changed;
    await json(contexts[1], "post", root + "/edit", {
      target: "scope_item",
      id: "s1",
      fields: { flooring_type: "carpet_tile" },
      base_rev: (await json(contexts[1], "get", root + "/model/rev")).rev,
    });
    await pages[0].getByText(/changed this to carpet_tile/).waitFor();
    assert.equal(await picker.inputValue(), "lvt|");
    await picker.evaluate((element) => element.blur());
    await pages[0].waitForFunction(
      () =>
        document.querySelector('select[aria-label="Floor finish type for LVT-1"]')?.value === "carpet_tile|",
    );
    assert.deepEqual(errors, []);
    console.log(
      "Two estimate browsers: push updates, focused draft+attributed hint, other row updates while focused, original revision 409, stored choice, accepted convergence and lost-response/reload replay preserving a later edit passed",
    );
  } finally {
    if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});

// Hand-typed scope quantities sit in the Estimate tab's Bid settings drawer (the toolbar's "More project actions" →
// Bid settings), in its collapsed "Typed quantities" section (the canvas measures them; typing is for jobs without a
// drawing): open both before using the Area / Perimeter fields.
async function openTypedQuantities(page) {
  const stage = page.locator('[data-tour="estimate-price"]');
  await stage.getByRole("button", { name: "More project actions", exact: true }).click();
  await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
  const summary = page.locator("summary").filter({ hasText: /^Typed quantities/ }).first();
  await summary.waitFor();
  if (!(await summary.evaluate((el) => el.parentElement.open))) await summary.click();
}
