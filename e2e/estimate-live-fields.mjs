// Two estimate browsers racing financial fields (margin, add-on cost) while the other seat holds an
// unsaved draft: the draft survives a pushed change, the change is applied to every other field, and
// saving over a newer value of the SAME field opens the conflict dialog. Synthetic project only.
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
import fs from "node:fs";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
(async () => {
  const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
  if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw new Error("Run against a disposable local tenant.");
  const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
  const browser = await chromium.launch({ headless: true,
    ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
  const contexts = await Promise.all([0, 1].map(() => browser.newContext({ viewport: { width: 1440, height: 1500 } })));
  const errors = [];
  let pid;
  const json = async (context, method, path, data) => {
    const res = await context.request[method](base + path, data ? { data } : {});
    assert.equal(res.status(), 200, `${method} ${path}: ${await res.text()}`);
    return res.json();
  };
  const blur = (page) => page.evaluate(() => document.activeElement?.blur());
  const rev = async (context) => (await json(context, "get", `/api/projects/${pid}/model/rev`)).rev;
  const shot = (page, name) => process.env.OTP_E2E_SCREENSHOTS && page.screenshot({ path: `${process.env.OTP_E2E_SCREENSHOTS}/${name}.png` });
  try {
    for (let i = 0; i < 2; i++)
      await json(contexts[i], "post", "/api/login", { name: seats[i].email, password: seats[i].password, accept_terms: true });
    pid = (await json(contexts[0], "post", "/api/projects", { name: "Maple Clinic" })).id;
    const root = `/api/projects/${pid}`;
    const user = await json(contexts[1], "get", "/api/me");
    await json(contexts[0], "post", root + "/members", { user_id: user.user_id, role: "estimator" });
    const seeded = spawnSync(process.env.OTP_E2E_PYTHON || fileURLToPath(new URL("../backend/.venv/bin/python", import.meta.url)),
      [fileURLToPath(new URL("seed-estimate.py", import.meta.url)), pid], { encoding: "utf8", env: process.env });
    assert.equal(seeded.status, 0, seeded.stderr);
    await json(contexts[1], "post", root + "/edit", { target: "addon_add", id: "ad-1",
      fields: { name: "Supervision", qty: 1, unit: "ls", section: "labor", unit_cost: 50 }, base_rev: await rev(contexts[1]) });
    const [a, b] = await Promise.all(contexts.map((c) => c.newPage()));
    for (const page of [a, b]) page.on("pageerror", (e) => errors.push(e.message));
    await Promise.all([a, b].map((page) => page.goto(`${base}/projects/${pid}#estimate`)));
    // Current UI: add-ons are edited in the Estimate's Bid settings drawer (toolbar "More project actions" → Bid
    // settings) and also show as grid lines; markup rates are edited in the Markups drawer (the totals bar's Markups
    // figure). One drawer is open at a time; Esc closes it.
    const cost = (page) => page.locator('[data-activity-kind="addon"][data-activity-id="ad-1"] input[placeholder="$ each"]');
    const gridCost = (page) => page.getByLabel(/^(Unit cost|Labor rate) for Supervision per ls$/);
    const margin = (page) => page.getByLabel("Labor margin rate", { exact: true });
    const overhead = (page) => page.getByLabel("Overhead rate", { exact: true });
    const closeDrawer = async (page) => { await page.keyboard.press("Escape"); await page.locator(".es-drawer").waitFor({ state: "hidden" }); };
    const openSettings = async (page) => {
      await page.locator('[data-tour="estimate-price"]').getByRole("button", { name: "More project actions", exact: true }).click();
      await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
      await cost(page).waitFor();
    };
    const openMarkups = async (page) => { await page.locator(".eg-tot-btn").first().click(); await margin(page).waitFor(); };
    const valueIs = (page, label, want) => page.waitForFunction(([l, w]) => {
      const el = [...document.querySelectorAll("input[aria-label]")].find((x) => new RegExp(l).test(x.getAttribute("aria-label")));
      return el && Number(String(el.value).replace(/[$,%\s]/g, "")) === w;
    }, [label, want]);
    await openMarkups(a);
    await openSettings(b);
    // the live-draft wrapper must not distort a row of fields (flex sizing once made the name box 190px tall)
    const box = await b.locator('[data-activity-id="ad-1"] input[placeholder="what it is"]').boundingBox();
    assert.ok(box.height < 60 && box.width > 100, `add-on name field keeps its row layout (${box.width}x${box.height})`);
    const model = async () => json(contexts[0], "get", root + "/model");
    const flags = (page) => page.locator("[data-edit-flags] .cx-flag");

    // 1. A drafts a margin; B changes the add-on cost. A keeps the margin draft and shows B's cost (its grid line).
    await margin(a).fill("41");
    await cost(b).fill("100");
    await blur(b);                                 // B's blur saves the add-on cost
    await valueIs(a, "^(Unit cost|Labor rate) for Supervision per ls$", 100);
    assert.equal(await margin(a).inputValue(), "41", "A's unsaved margin survives B's pushed add-on change");
    assert.equal((await model()).addons.find((x) => x.id === "ad-1").unit_cost, 100);
    await shot(a, "draft-kept-other-field");
    await blur(a);                                 // A's blur saves the margin
    await closeDrawer(b); await openMarkups(b);
    await valueIs(b, "^Labor margin rate$", 41);
    assert.equal((await model()).labor_margin_pct, 41);
    assert.equal((await model()).addons.find((x) => x.id === "ad-1").unit_cost, 100, "A's margin save did not revert B's cost");

    // 2. SAME field: A drafts a cost, B saves a different cost. A's draft stays with an attributed hint; A's save then
    //    lands over B's value as an edit flag naming both, and putting B's value back converges.
    await closeDrawer(a); await openSettings(a);
    await cost(a).fill("55");
    await json(contexts[1], "post", root + "/edit", { target: "addon_update", id: "ad-1", fields: { unit_cost: 77 }, base_rev: await rev(contexts[1]) });
    await a.getByText(/changed this to 77/).waitFor();
    assert.equal(await cost(a).inputValue(), "55", "A's draft of the same field is not overwritten");
    await shot(a, "same-field-hint");
    await blur(a);                                 // blur -> save over a newer value
    const costFlag = flags(a).filter({ hasText: "Robin" }).filter({ has: a.getByRole("button", { name: "Put back Robin's $77.00", exact: true }) });
    await costFlag.waitFor();
    await shot(a, "conflict-flag");
    // 3. A push arrives while the flag is open: the flag survives it.
    await json(contexts[1], "post", root + "/edit", { target: "markup", fields: { overhead_pct: 4 }, base_rev: await rev(contexts[1]) });
    await a.waitForTimeout(1500);
    assert.ok(await costFlag.isVisible(), "the edit flag stays open across a push");
    await costFlag.getByRole("button", { name: "Put back Robin's $77.00", exact: true }).click();
    await a.waitForFunction(() => document.querySelector('[data-activity-id="ad-1"] input[placeholder="$ each"]')?.value === "77");
    assert.equal((await model()).addons.find((x) => x.id === "ad-1").unit_cost, 77);
    await costFlag.waitFor({ state: "hidden" });
    await closeDrawer(a); await openMarkups(a);
    await valueIs(a, "^Overhead rate$", 4);

    // 4. SAME margin field, keep mine: A's value wins, B converges.
    await margin(a).fill("33");
    await json(contexts[1], "post", root + "/edit", { target: "markup", fields: { labor_margin_pct: 36 }, base_rev: await rev(contexts[1]) });
    await a.getByText(/changed this to 36/).waitFor();
    assert.equal(await margin(a).inputValue(), "33", "A's margin draft is not overwritten");
    await blur(a);
    const marginFlag = flags(a).filter({ hasText: "Robin" }).filter({ has: a.getByRole("button", { name: "Keep 33", exact: true }) });
    await marginFlag.waitFor();
    await marginFlag.getByRole("button", { name: "Keep 33", exact: true }).click();
    await marginFlag.waitFor({ state: "hidden" });
    await valueIs(b, "^Labor margin rate$", 33);
    assert.equal((await model()).labor_margin_pct, 33);
    assert.deepEqual(errors, []);
    console.log("Two estimate browsers: margin/add-on drafts kept across pushes, same-field hint, edit flag (put theirs back / keep mine), flag survives a push passed");
  } finally {
    if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
