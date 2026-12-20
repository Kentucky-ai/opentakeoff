// The integrated app end to end, in a real browser, as a new user with no account (phase 6 integration, 2026-11-20).
// Against a disposable local-mode server (OTP_LOCAL=1, a fresh SPLINE_WORKSPACE). Fictional data only: the cost
// fixtures in backend/tests/fixtures/cost_imports and the synthetic plan from e2e/integration-plan.py. No model is
// ever called.
//
//   Part A (no account): company setup → cost library import → conditions → a project with its plan → scale →
//   manual takeoff with every tool, snapping and Symbol Sweep → estimate → proposal → exports.
//   Part B (OTP_E2E_SIGNED_IN=1): the same app signed in to Kentucky AI with the Plan Indexer stubbed on (the account
//   routes answered in the browser, the index answered by the recorded stand-in on the server): index, schedules,
//   Assistant answers.
//
//   python e2e/integration-plan.py /tmp/A101.pdf
//   (start the server and run this script as e2e/README.md "The local token" describes: OTP_LOCAL_TOKEN on the server, NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" on the script)
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf OTP_E2E_EVIDENCE=/tmp/journey node e2e/integration-journey.mjs
//
// Every step saves a screenshot to OTP_E2E_EVIDENCE and a line to its journey.json. Exits non-zero on the first failure.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const here = path.dirname(fileURLToPath(import.meta.url));
const FIX = path.join(here, "../backend/tests/fixtures/cost_imports");
const expected = JSON.parse(fs.readFileSync(path.join(FIX, "expected.json"), "utf8"));
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const pdf = process.env.OTP_E2E_PDF;
assert(pdf && fs.existsSync(pdf), "Set OTP_E2E_PDF to the plan from e2e/integration-plan.py");
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(here, "evidence", "integration-journey");
fs.mkdirSync(evidence, { recursive: true });
const only = (process.env.OTP_E2E_ONLY || "").split(",").filter(Boolean);
const signedIn = process.env.OTP_E2E_SIGNED_IN === "1";   // part B: KENTUCKY_AI_URL points the app at the fake platform

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [], failures = [], journal = [], locked402 = [], routes = new Set();
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  // a 4xx the app expects in local mode without an account is not a failure; a 5xx always is
  if (r.status() >= 500) failures.push(`${r.status()} ${r.request().method()} ${r.url().replace(base, "")}`);
  // every /api route the free tools reach (ids folded), and any paid-feature refusal (402): part A has no account, so the
  // manual tools must never be refused (the owner's rule: they work with no account and no Plan Indexer)
  if (r.url().startsWith(base + "/api/")) {
    routes.add(`${r.request().method()} ${r.url().replace(base, "").split("?")[0].replace(/\/[0-9a-f-]{8,}(?=\/|$)/g, "/:id")}`);
    if (r.status() === 402) locked402.push(`${r.request().method()} ${r.url().replace(base, "")}`);
  }
});
let shot = 0;
const snap = async (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });
const api = async (method, url, body) => {
  const r = await context.request[method](base + "/api" + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const money = (v) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const cents = (text) => Math.round(Number(String(text).replace(/[^0-9.-]/g, "")) * 100);
const near = (a, b, tol, what) => assert(Math.abs(a - b) <= tol, `${what}: ${a} vs ${b} (±${tol})`);
const state = { pid: process.env.OTP_E2E_PID || "" };   // OTP_E2E_PID + OTP_E2E_ONLY: re-run later steps on a made project

async function step(name, fn) {
  if (only.length && !only.some((o) => name.startsWith(o))) return;
  const t = Date.now();
  try {
    const got = await fn();
    await snap(name);
    journal.push({ step: name, ok: true, ms: Date.now() - t, ...(got && typeof got === "object" ? got : {}) });
    console.log("ok  ", name, got ? JSON.stringify(got) : "");
  } catch (e) {
    await snap(`${name}-FAILED`).catch(() => {});
    journal.push({ step: name, ok: false, ms: Date.now() - t, error: e.message });
    console.log("FAIL", name, e.message);
    throw e;
  } finally {
    fs.writeFileSync(path.join(evidence, "journey.json"), JSON.stringify({ base, journal, errors, failures, locked402, routes: [...routes].sort() }, null, 2));
  }
}

const welcome = async () => {
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
  // signed in, Foreman's first run opens over the page; this journey checks the app's own screens, so it declines him like a person can
  // only Foreman's own "Skip for now": every setup sheet has one too, and clicking that skips the sheet
  const skip = page.locator(".fm-bubble").getByRole("button", { name: "Skip for now", exact: true });
  if (signedIn) await skip.waitFor({ timeout: 4000 }).catch(() => {});
  if (await skip.isVisible().catch(() => false)) { await skip.click(); await skip.waitFor({ state: "hidden" }).catch(() => {}); }
  // then his next mission's bubble: hidden for this journey, or it sits over the sheet's own controls (Subcontractor on Trades)
  const hide = page.locator(".fm-bubble .fm-x:not(.fm-fold)").first();
  if (signedIn) await hide.waitFor({ timeout: 2500 }).catch(() => {});
  if (await hide.isVisible().catch(() => false)) await hide.click().catch(() => {});
};
const go = async (route) => { await page.goto(base + route, { waitUntil: "networkidle" }); await welcome(); };
const wizardIdle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 120000 });
};

// ── the plan: 1224 x 792 pt, 1/8" = 1'-0" (9 pt per foot), the building's corner at (162, 144) pt ─────────────────────
const PAGE = { w: 1224, h: 792 }, FT = 9, X0 = 162, Y0 = 144;
const stage = () => page.locator("[data-presence-stage] > canvas").first();
async function at(xFt, yFt) {
  const b = await stage().boundingBox();
  assert(b, "the sheet is on screen");
  return [b.x + b.width * (X0 + xFt * FT) / PAGE.w, b.y + b.height * (Y0 + yFt * FT) / PAGE.h];
}
const clickFt = async (x, y, opts) => { const [px, py] = await at(x, y); await page.mouse.click(px, py, opts); };
const moveFt = async (x, y) => { const [px, py] = await at(x, y); await page.mouse.move(px, py); };
const ann = () => api("get", `/projects/${state.pid}/canvas/annotations`);
async function waitAnn(predicate, what) {
  for (const end = Date.now() + 25000; Date.now() < end;) {
    const a = await ann();
    if (predicate(a)) return a;
    await page.waitForTimeout(200);
  }
  throw new Error(`saved takeoff never showed: ${what}`);
}
// the tray's tiles show short names ("Rect"); the full name starts the tile's tooltip ("Rectangle (R)")
const rail = (label) => page.locator("[data-tool-rail]").locator(`button[title^="${label}"]`)
  .or(page.locator("[data-tool-rail]").getByRole("button", { name: label, exact: true })).first();

try {
  // ═════════ Part B starts signed in: the welcome dialog's Sign in, the platform's authorize page, back to the app ═════════
  if (signedIn) await step("B00-sign-in-with-kentucky-ai", async () => {
    await page.goto(base + "/", { waitUntil: "networkidle" });
    // sign-in opens the platform's page top-level, a new tab in a browser (lib/account.js startSignIn: an embedded pane got a CSRF 403
    // at launch); the tab comes back to the app's /auth/callback and the app moves on by itself
    const tab = context.waitForEvent("page");
    await page.getByRole("dialog").getByRole("button", { name: "Sign in", exact: true }).click();
    const platform = await tab;
    await platform.waitForLoadState("domcontentloaded");
    await platform.locator("#continue").click();
    for (const end = Date.now() + 30000; !(await api("get", "/ka/account")).signed_in;) {
      assert(Date.now() < end, "signed in from the platform's tab"); await page.waitForTimeout(300);
    }
    await platform.close().catch(() => {});
    await welcome();   // Foreman's first run opens over the app once signed in
    const acct = await api("get", "/ka/account");
    assert.equal(acct.signed_in, true);
    assert.equal(acct.features.plan_indexer, true, "the company has the Plan Indexer");
    assert.equal(acct.features.hosted_models, true, "and Kentucky AI models for the Assistant");
    await page.getByTestId("account-chip").filter({ hasText: acct.account.company }).first().waitFor({ timeout: 3000 }).catch(() => {});
    return { company: acct.account.company, features: acct.features };
  });

  // ═════════ Part A: a new company with no account (part B: the same, signed in) ═════════
  await step("A01-company", async () => {
    await go("/");
    if (!/\/setup\/company/.test(page.url())) {
      // canvas first: a new workspace opens on a blank project canvas (Foreman's first run); company setup is a sheet away
      await go("/setup/company");
    }
    assert.match(page.url(), /\/setup\/company/, "company setup opens from the canvas");
    await page.getByLabel("Company name").fill("Fictional Floors & Finishes");
    await page.getByRole("radiogroup").getByText("United States", { exact: true }).click();   // not the live preview's copy
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL(/\/setup\/trades/);
    await welcome();   // Foreman's next bubble can sit over the trade choices
    for (const t of ["Flooring", "Paint"]) await page.getByText(t, { exact: true }).first().click();
    await page.getByText("Subcontractor", { exact: true }).click();
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL(/\/setup\/cost_data/);
    return { company: "Fictional Floors & Finishes", trades: ["flooring", "paint"] };
  });

  await step("A02-cost-library-import", async () => {
    await page.getByRole("radio", { name: /Drop in the files you have/ }).or(page.getByRole("button", { name: /Drop in the files you have/ })).first().click();
    await page.getByRole("button", { name: /Continue to your files/ }).click();
    await page.waitForURL(/\/setup\/import/);
    await page.getByRole("button", { name: "Map columns yourself" }).click();     // the one-spreadsheet column wizard
    await page.locator('input[aria-label="Price list file"]').setInputFiles(path.join(FIX, "supplier_pricelist_messy.csv"));
    await wizardIdle();
    await page.getByRole("button", { name: "Check the rows" }).click(); await wizardIdle();
    await page.getByRole("button", { name: "See the dry run" }).click(); await wizardIdle();
    await page.getByRole("button", { name: "Commit import" }).click(); await wizardIdle();
    await page.getByText(/new items — now in your library/).waitFor();
    const items = (await api("get", "/library/costbook")).items;
    const flooring = expected.materials.filter((m) => m.code.startsWith("NG-"));
    for (const m of flooring) {
      const item = items.find((i) => i.code === m.code);
      assert(item, `${m.code} imported`);
      assert.deepEqual([item.name, item.unit, item.unit_cost], [m.name, m.unit, m.unit_cost], `${m.code} to the cent`);
    }
    assert.equal(items.length, flooring.length, "no subtotal, total or note row became an item");
    return { items: items.length };
  });

  await step("A03-conditions-labor-markups", async () => {
    // the flow moves past sheets that are already complete (import can make the conditions; labor and markups have defaults), so
    // each sheet is opened by its address and checked rather than reached through a fixed run of Next buttons
    await page.getByRole("button", { name: /Next: (conditions|labor rates)/ }).click();
    await page.waitForURL(/\/setup\/(conditions|labor|markups|proposal|team|first_bid)/);
    await go("/setup/conditions");
    const make = page.getByRole("button", { name: /^Make \d+ conditions?/ });
    await make.waitFor({ timeout: 15000 }).catch(() => {});
    if (await make.isVisible().catch(() => false)) { await make.click(); await page.getByText(/conditions? made/).first().waitFor(); }
    const onSheet = new URL(page.url()).pathname;
    const lib = (await api("get", "/library/conditions")).conditions;
    assert.equal(lib.find((c) => c.tag === "NG-RB-4")?.measure_kind, "linear", `rubber base is measured in LF (${lib.length} conditions; sheet ${onSheet})`);
    await go("/setup/labor");
    await page.getByText("One blended rate", { exact: true }).click();
    await page.getByLabel(/Blended hourly rate/).fill("58.50");
    await page.getByRole("button", { name: /Save and continue/ }).click();
    await page.waitForURL((u) => !/\/setup\/labor/.test(u.pathname));
    await go("/setup/first_bid");
    return { conditions: lib.map((c) => `${c.tag}:${c.measure_kind}`) };
  });

  await step("A04-project-and-plan-upload", async () => {
    await page.getByRole("button", { name: /^Upload plans$/ }).last().click();
    await page.waitForURL(/\/projects\/new/);
    await page.getByLabel("Project name").fill("Fictional Tenant Fit-Out");
    await page.getByLabel(/General contractor/).fill("Sample Builders (fictional)");
    await page.locator("input[type=file]").first().setInputFiles(pdf);
    await page.getByText("A101.pdf").first().waitFor();
    const trades = page.locator("main").getByText("Flooring", { exact: true });
    await trades.first().waitFor();
    const sent = page.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/projects");
    await page.getByRole("button", { name: /^Create project/ }).click();
    const body = JSON.parse((await sent).postData() || "{}");
    await page.waitForURL((u) => /^\/projects\/[^/]+/.test(u.pathname) && !/^\/projects\/(new|start)/.test(u.pathname));   // a project is its canvas
    state.pid = decodeURIComponent(new URL(page.url()).pathname.split("/")[2]);
    const rec = await api("get", `/projects/${state.pid}`);
    assert.equal((rec.source_files || []).length, 1, "the plan is on the project");
    assert.deepEqual((body.work_packages || []).map((w) => w.trade), ["general", "flooring", "paint"], "the form sends the company's trades");
    assert.deepEqual((rec.work_packages || []).map((w) => w.trade), ["general", "flooring", "paint"], "the project has the company's trades");
    return { project: state.pid, packages: rec.work_packages.map((w) => w.id), active: rec.active_work_package_id };
  });

  // ── the canvas ──
  const openCanvas = async () => {
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}/canvas`, { waitUntil: "networkidle" });
    await welcome();
    await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
    await page.waitForTimeout(500);
  };
  const closeLockedCard = async () => {
    const card = page.locator(".pf-locked-float");
    if (await card.isVisible().catch(() => false)) await card.getByRole("button").filter({ hasText: /^×$|^$/ }).first().click().catch(() => {});
  };

  // ═════════ Part B only: the Plan Indexer reads the set; schedules; the Assistant answers from them ═════════
  if (signedIn) {
    await step("B05-index", async () => {
      // the upload queued the read: the project shows it reading, then ready, with the sheet's title and scale
      let idx;
      for (const end = Date.now() + 180000; ; await page.waitForTimeout(1000)) {
        idx = await api("get", `/projects/${state.pid}/plan-index`);
        if (idx.state === "ready") break;
        assert(Date.now() < end, `the plan index finished (${idx.state})`);
        assert.notEqual(idx.state, "locked", "the signed-in account has the Plan Indexer");
      }
      assert.equal(idx.pages_indexed, 1);
      const [sheet] = idx.sheets;
      assert.equal(sheet.title, "A101 FLOOR PLAN", "the title block read");
      assert.equal(sheet.scale.label, '1/8" = 1\'-0"', "the printed scale read");
      await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#documents`, { waitUntil: "networkidle" });
      await page.getByText("A101 FLOOR PLAN").first().waitFor();
      return { state: idx.state, title: sheet.title, scale: sheet.scale.label };
    });

    await step("B06-schedules", async () => {
      await openCanvas();
      await page.getByRole("button", { name: /^Schedules/ }).first().click();
      const panel = page.getByRole("complementary", { name: "Schedules", exact: true });
      await panel.getByText(/1 schedule/).first().waitFor({ timeout: 30000 });
      for (const cell of ["OFFICE", "NG-CT-2424", "CONFERENCE", "NG-LVT-0748"]) await panel.getByText(cell, { exact: true }).first().waitFor();
      const tables = (await api("get", `/projects/${state.pid}/sheet-graph?part=tables`)).items;
      const finish = tables.find((t) => t.kind === "room-finish");
      assert(finish, "a room finish schedule");
      const rows = Object.fromEntries(finish.rows.map((r) => [r.key, r.cells.FLOOR?.text]));
      assert.deepEqual(rows, { 101: "NG-CT-2424", 102: "NG-CT-1836", 103: "NG-VCT-12", 104: "NG-LVT-0748" });
      await snap("B06-schedules-panel");
      await page.keyboard.press("Escape");
      return { schedule: finish.title.text, floors: rows };
    });

    await step("B07-assistant-answers", async () => {
      await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#overview`, { waitUntil: "networkidle" });
      await page.keyboard.press("Control+j");
      const composer = page.getByLabel("Message the assistant");
      await composer.waitFor();
      assert(await composer.isEnabled(), "the Assistant takes questions once signed in");
      const ask = async (question, expect) => {
        await composer.fill(question);
        await composer.press("Enter");
        const reply = page.locator(".as-panel").getByText(expect).last();
        await reply.waitFor({ timeout: 60000 });
        return (await reply.innerText()).slice(0, 300);
      };
      // the scripted model (fake platform) calls the app tool the question names and answers with what it returned
      const schedule = await ask("What does the room finish schedule on A101.pdf say for each room?", /From read_room_finish_schedule: .*NG-CT-2424/s);
      await snap("B07-assistant-panel");
      // close the docked panel again (Ctrl+J toggles it): the canvas steps measure on the full-width sheet
      await page.keyboard.press("Control+j");
      await page.locator(".as-panel").waitFor({ state: "hidden", timeout: 10000 }).catch(async () => {
        await page.getByRole("button", { name: /^(Close|Hide) (the )?assistant/i }).first().click().catch(() => {});
      });
      return { schedule: schedule.slice(0, 200) };
    });
  }

  await step("A05-scale-and-calibrate", async () => {
    await openCanvas();
    // no Plan Indexer: plan reading is free (the open-source readers), so no locked card stands in the way; the
    // drawing tools work as they are
    await closeLockedCard();
    await page.keyboard.press("Escape");
    await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
    await page.getByLabel("Standard scale").selectOption({ label: '1/8" = 1\'-0"' });
    await page.keyboard.press("Escape");
    let sheet = (await waitAnn((a) => (a.sheets || []).some((x) => x.units_per_px), "the picked scale")).sheets[0];
    near(sheet.units_per_px, 1 / 18, 1e-6, "1/8\" = 1'-0\" is 1/18 ft per canvas px (2 px per point)");
    // calibrate from the plan's own 40'-0" dimension string
    await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
    await page.getByRole("menuitem", { name: /^Calibrate from a known length/ }).first().click();
    await clickFt(0, 52); await page.waitForTimeout(200); await clickFt(40, 52);
    await page.getByLabel(/^Known length in feet/).first().fill("40");
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    sheet = (await waitAnn((a) => a.sheets?.[0]?.scale_origin?.via === "calibrate", "the calibration")).sheets[0];
    near(sheet.units_per_px, 40 / 720, 1e-4, "40 ft over 360 pt calibrates to the same scale");
    return { units_per_px: sheet.units_per_px, via: sheet.scale_origin.via };
  });

  await step("A06-conditions-on-the-job", async () => {
    await page.getByText("Add condition", { exact: true }).first().click();
    let dialog = page.getByRole("dialog").first();
    await dialog.getByRole("button", { name: /^Add all 7/ }).click();
    await dialog.waitFor({ state: "detached" }).catch(() => {});
    // a count condition for the fixtures (General): a flooring finish is never counted
    await page.getByText("Add condition", { exact: true }).first().click();
    dialog = page.getByRole("dialog").first();
    await dialog.locator("select").first().selectOption({ label: "Another trade…" });
    const tradeName = dialog.getByLabel(/Trade name/i).or(dialog.locator("input").nth(0));
    await tradeName.first().fill("general");
    await dialog.getByText("COUNT", { exact: false }).first().click();
    await dialog.locator("#add-cond-tag").fill("FX-1");
    await dialog.getByRole("button", { name: "Create", exact: true }).click();
    const a = await waitAnn((x) => x.conditions.length === 8, "8 conditions on the job");
    const byTag = Object.fromEntries(a.conditions.map((c) => [c.finish_tag, c]));
    assert.equal(byTag["FX-1"].measure_kind, "count");
    assert.equal(byTag["NG-CT-2424"].work_package_id, "flooring", "flooring conditions land in the Flooring package");
    const lib = (await api("get", "/library/conditions")).conditions;
    assert.equal(lib.find((c) => c.tag === "NG-RB-4").measure_kind, "linear", "using the rubber base on a job leaves the library entry linear");
    state.cond = Object.fromEntries(a.conditions.map((c) => [c.finish_tag, c.id]));
    return { conditions: a.conditions.map((c) => c.finish_tag) };
  });

  const condId = async (tag) => (await ann()).conditions.find((c) => c.finish_tag === tag).id;
  const activate = async (tag) => {
    await page.keyboard.press("Escape");
    await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click();
  };
  const tray = async (label) => {
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "More tools" }).first().click();
    const t = page.locator("#cv-tool-tray");   // a tile's name, or the full name its tooltip starts with
    await t.locator(`button[title^="${label}"]`).or(t.getByRole("button", { name: label, exact: true })).first().click();
  };
  const shapesOf = async (tag) => { const id = await condId(tag); return (await ann()).shapes.filter((x) => x.condition_id === id); };
  // the next shape saved after this point: the canvas autosaves each finished takeoff
  const nextShape = async (what, role) => {
    const before = new Set((await ann()).shapes.map((x) => x.id));
    return async () => {
      const a = await waitAnn((x) => x.shapes.some((y) => !before.has(y.id) && (!role || y.measure_role === role)), what);
      return a.shapes.filter((y) => !before.has(y.id));
    };
  };
  const takeoff = {};

  await step("A07-area-rectangle-linear-count-cut", async () => {
    if (!page.url().includes("/canvas")) await openCanvas();
    // Area (polygon): Office, inside the walls, 23.5' x 27.5'
    await activate("NG-CT-2424");
    await rail("Area").click();
    let wait = await nextShape("the Office area");
    for (const [x, y] of [[0.5, 0.5], [24, 0.5], [24, 28], [0.5, 28]]) { await clickFt(x, y); await page.waitForTimeout(120); }
    await page.keyboard.press("Enter");
    const [officeShape] = await wait();
    near(officeShape.computed.area_sf, 646.25, 0.05, "Office area SF");
    takeoff.office = officeShape.id;
    // Rectangle: Conference, 31.5' x 27.5'
    await activate("NG-CT-1836");
    await rail("Rectangle").click();
    wait = await nextShape("the Conference rectangle");
    await clickFt(24.5, 0.5); await page.waitForTimeout(120); await clickFt(56, 28);
    const [conference] = await wait();
    near(conference.computed.area_sf, 866.25, 0.05, "Conference rectangle SF");
    // Linear: rubber base along the Office's corridor wall, 23.5'
    await activate("NG-RB-4");
    await rail("Linear").click();
    wait = await nextShape("the base run");
    await clickFt(0.5, 28); await page.waitForTimeout(120); await clickFt(24, 28);
    await page.keyboard.press("Enter");
    const [run] = await wait();
    assert.equal(run.measure_role, "linear");
    const lf = run.computed.length_lf ?? run.computed.perimeter_lf ?? run.computed.lf;
    near(lf, 23.5, 0.05, "base LF");
    // Count: three fixtures
    await activate("FX-1");
    await rail("Count").click();
    const countsBefore = (await shapesOf("FX-1")).length;
    for (const [x, y] of [[5, 5], [31, 5], [61, 5]]) { await clickFt(x, y); await page.waitForTimeout(150); }
    await page.keyboard.press("Escape");
    for (const end = Date.now() + 20000; (await shapesOf("FX-1")).length < countsBefore + 3;) {
      assert(Date.now() < end, "three counts saved"); await page.waitForTimeout(200);
    }
    // Cut (rectangle cutout): a 2' x 2' column box out of the Office
    await activate("NG-CT-2424");
    await rail("Cut").click();
    await page.getByRole("radio", { name: /^Rectangle cutout/ }).click();
    const holesBefore = (officeShape.verts_norm_holes || []).length;
    const idsBefore = new Set((await ann()).shapes.map((x) => x.id));
    await clickFt(10, 10); await page.waitForTimeout(120); await clickFt(12, 12);
    // a cutout lands as a hole in the room it falls in, or as its own deduct shape
    const got = await waitAnn((a) => a.shapes.some((x) => !idsBefore.has(x.id) && x.measure_role === "deduct")
      || (a.shapes.find((x) => x.id === takeoff.office)?.verts_norm_holes || []).length > holesBefore, "the cutout");
    const office = got.shapes.find((x) => x.id === takeoff.office);
    const deduct = got.shapes.find((x) => !idsBefore.has(x.id) && x.measure_role === "deduct");
    const net = deduct ? office.computed.area_sf - deduct.computed.area_sf : office.computed.area_sf;
    near(net, 642.25, 0.05, "Office net of the 4 SF cutout");
    return { office_sf: officeShape.computed.area_sf, conference_sf: conference.computed.area_sf, base_lf: lf, counts: 3, office_net_sf: net,
             cut_as: deduct ? "deduct shape" : "hole" };
  });

  await step("A08-storage-and-symbol-sweep", async () => {
    if (!page.url().includes("/canvas")) await openCanvas();
    // Storage (NG-VCT-12): One-Click Area was retired from the canvas (b052d6a68, on main too), so the room is drawn with the
    // Rectangle tool inside its walls, 23.5' x 27.5' = 646.25 SF; the estimate in A10 prices the same area
    await activate("NG-VCT-12");
    await rail("Rectangle").click();
    const wait = await nextShape("the Storage rectangle");
    await clickFt(56.5, 0.5); await page.waitForTimeout(120); await clickFt(80, 28);
    const [storage] = await wait();
    near(storage.computed.area_sf, 646.25, 0.05, "Storage rectangle SF");
    // Symbol Sweep: box one fixture, every match on the sheet is proposed for review, kept as FX-1 counts
    await activate("FX-1");
    await tray("Count all like this");
    const before = (await shapesOf("FX-1")).length;
    await clickFt(39.6, 33.6); await page.waitForTimeout(200); await clickFt(42.4, 37.3);
    const panel = page.getByText(/^\d+ found: /).first();
    await panel.waitFor({ timeout: 60000 });
    const found = await panel.innerText();
    // three of the six already carry the hand counts from A07: Keep leaves them out (no double count for the bid gate)
    assert.match(found, /^6 found: 3 sure, 0 to check, 3 already counted/, "all six fixtures, three already counted");
    await page.locator("[data-sweep-recount]").waitFor({ timeout: 5000 });
    assert.equal((await shapesOf("FX-1")).length, before, "a sweep is a proposal until kept");
    const countAs = page.locator("select").filter({ has: page.locator("option", { hasText: "FX-1" }) }).first();
    if (await countAs.count()) {
      const value = await countAs.locator("option").filter({ hasText: /^FX-1\b/ }).first().getAttribute("value");
      await countAs.selectOption(value);
    }
    await page.getByRole("button", { name: /^Keep 3 as FX-1/ }).click();
    for (const end = Date.now() + 20000; (await shapesOf("FX-1")).length < before + 3;) {
      assert(Date.now() < end, "the swept fixtures saved as FX-1"); await page.waitForTimeout(200);
    }
    await page.waitForTimeout(1500);
    const after = (await shapesOf("FX-1")).length;
    assert.equal(after, before + 3, "only the three not yet counted are added");
    return { storage_sf: storage.computed.area_sf, sweep: found, fx1_counts: after, added: after - before };
  });

  await step("A09-snapping-wall-area-checks-markups", async () => {
    if (!page.url().includes("/canvas")) await openCanvas();
    // Snap (More tools › Aids): off by default; on, a click 0.3' off a wall corner lands on it
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "More tools" }).first().click();
    const snapButton = page.locator("#cv-tool-tray").getByRole("button", { name: "Snap to lines", exact: true }).first();
    if ((await snapButton.getAttribute("aria-pressed")) !== "true") await snapButton.click();
    await page.keyboard.press("Escape");
    await activate("NG-RB-4");
    await rail("Linear").click();
    let wait = await nextShape("the snapped base run");
    await clickFt(56.8, 27.75); await page.waitForTimeout(150); await clickFt(79.8, 27.7);
    await page.keyboard.press("Enter");
    const [snapped] = await wait();
    const toFt = ([x, y]) => [Math.round((x * PAGE.w - X0) / FT * 1000) / 1000, Math.round((y * PAGE.h - Y0) / FT * 1000) / 1000];
    assert.deepEqual(snapped.verts_norm.map(toFt), [[56.5, 28], [80, 28]], "both ends snapped onto the wall corners");
    near(snapped.computed.perimeter_lf, 23.5, 0.01, "snapped run LF");
    // snap off again: the next traces click exact interior corners, which a snap would move to the nearest line end
    await page.getByRole("button", { name: "More tools" }).first().click();
    if ((await snapButton.getAttribute("aria-pressed")) === "true") await snapButton.click();
    await page.keyboard.press("Escape");
    // Wall area: a height on the condition, then the traced LF x height
    await activate("NG-SHT-6");
    if (!(await page.locator('input[aria-label="Condition wall height in feet"]').count())) await page.locator('[title^="NG-SHT-6"]').first().click();
    const height = page.locator('input[aria-label="Condition wall height in feet"]').first();
    await height.fill("4"); await height.press("Tab"); await page.waitForTimeout(600);
    await tray("Wall area");
    wait = await nextShape("the wall area", "surface_area");
    await clickFt(0.5, 0.5); await page.waitForTimeout(150); await clickFt(24, 0.5);
    await page.keyboard.press("Enter");
    const [wall] = await wait();
    near(wall.computed.area_sf, 94, 0.05, "23.5 LF of wall x 4 ft");
    // Check a dimension: the printed 40'-0" measures 40' at this scale; nothing is saved
    const count = (await ann()).shapes.length;
    await tray("Check a dimension");
    await clickFt(0, 52); await page.waitForTimeout(150); await clickFt(40, 52);
    const reading = page.getByText(/^40′ 0″/).first();
    await reading.waitFor({ timeout: 10000 });
    const check = await reading.innerText();
    assert.match(check, /^40′ 0″/, "the check reads 40' 0\"");
    // Zone check: trace around the Office, every condition inside listed; nothing saved
    await tray("Totals in an area");
    for (const [x, y] of [[-1, -1], [25, -1], [25, 29], [-1, 29]]) { await clickFt(x, y); await page.waitForTimeout(120); }
    await page.keyboard.press("Enter");
    const zone = page.getByText(/NG-CT-2424/).last();
    await zone.waitFor({ timeout: 10000 });
    await snap("A09-zone-check");
    await page.keyboard.press("Escape"); await page.keyboard.press("Escape");
    assert.equal((await ann()).shapes.length, count, "checks save no takeoff");
    // Markups: an arrow, a revision cloud, a text note and a dimension line
    const marks = async () => ((await ann()).markups || []).length;
    const m0 = await marks();
    for (const [tool, pts] of [["Arrow", [[60, 40], [66, 36]]], ["Dimension", [[0, 50], [24, 50]]], ["Cloud", [[30, 38], [50, 46]]]]) {
      await tray(tool);
      for (const p of pts) { await clickFt(...p); await page.waitForTimeout(150); }
      // a cloud or callout asks for its note in the canvas's own dialog
      await page.waitForTimeout(300);
      const ask = page.locator("[role=dialog],[role=alertdialog]").filter({ has: page.getByRole("button", { name: /^Place (note|cloud|callout)$/ }) });
      if (await ask.count()) { await ask.getByRole("textbox").fill(`${tool}: fictional review note`); await ask.getByRole("button", { name: /^Place / }).click(); }
      const field = page.getByLabel("Annotation note", { exact: true });
      if (await field.count()) { await field.fill(`${tool}: fictional review note`); await page.getByRole("button", { name: "Apply note", exact: true }).click(); }
      await page.waitForTimeout(400);
    }
    // applying the cloud's note opens the sheet's Markups list on the left, and the floating zoom stack moves beside it,
    // over the sheet: its 3D button sits where the text goes. Close the list first, as a person would.
    const list = page.locator(".cv-markup-panel");
    if (await list.isVisible().catch(() => false)) {
      await list.getByRole("button", { name: "Close markups list", exact: true }).first().click();
      await list.waitFor({ state: "hidden" });
    }
    await tray("Text");
    await clickFt(30, 47);
    // the text goes in the canvas's "Text note" dialog, as the cloud's note does: wait for it rather than type blind
    // (typing before it opened sent the letters to the canvas's shortcuts: one opened 3D)
    const note = page.getByRole("dialog").filter({ has: page.getByRole("button", { name: "Place note", exact: true }) });
    await note.waitFor({ timeout: 10000 });
    await note.getByRole("textbox").fill("VERIFY BASE AT CORRIDOR");
    await note.getByRole("button", { name: "Place note", exact: true }).click();
    const m1 = await (async () => { for (const end = Date.now() + 15000; Date.now() < end; await page.waitForTimeout(250)) { const n = await marks(); if (n >= m0 + 4) return n; } return marks(); })();
    assert(m1 >= m0 + 4, `arrow, dimension, cloud and text saved (${m1 - m0})`);
    // the room binder needs the Plan Indexer: shown, locked, never run (Import from schedule is free: the open-source reader)
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "More tools" }).first().click();
    const locked = await page.locator("#cv-tool-tray").getByRole("button", { name: /Needs Plan Indexer/ }).allInnerTexts();
    await page.keyboard.press("Escape");
    if (signedIn) assert.equal(locked.length, 0, "with the Plan Indexer nothing in the tray is locked");
    else assert(locked.length >= 1 && !locked.some((t) => /From schedule/.test(t)), "Rooms shows the locked state; From schedule never does");
    return { snapped: snapped.verts_norm.map(toFt), wall_sf: wall.computed.area_sf, check: check.split("\n")[0].slice(0, 80), markups_added: m1 - m0,
             locked: locked.map((t) => t.split("\n")[0]) };
  });

  // ── estimate, proposal, exports ──
  const priced = () => api("get", `/projects/${state.pid}/priced-estimate?live=1`);
  const r2 = (v) => Math.round(v * 100) / 100;

  await step("A10-estimate-to-the-cent", async () => {
    // the canvas sends its takeoff to the estimate once it settles
    if (!page.url().includes("/canvas")) await openCanvas();
    for (const end = Date.now() + 90000; ; await page.waitForTimeout(500)) {
      // 404 "no model" until the canvas's first send
      const r = await context.request.get(`${base}/api/projects/${state.pid}/priced-estimate?live=1`);
      const lines = r.ok() ? (await r.json()).lines || [] : [];
      if (lines.some((l) => /FX-1/.test(l.finish_tag || l.name || l.item || ""))) break;
      assert(Date.now() < end, "the canvas sent its takeoff to the estimate");
    }
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#estimate`, { waitUntil: "networkidle" });
    // FX-1 needs a price: type it in the grid
    const price = page.getByLabel("Material price for FX-1 per ea", { exact: true });
    await price.fill("45"); await price.press("Enter");
    const book = Object.fromEntries((await api("get", "/library/costbook")).items.map((i) => [i.code, i.unit_cost]));
    const fxN = (await shapesOf("FX-1")).length;          // six fixtures, each counted once (A07 by hand, A08 swept)
    assert.equal(fxN, 6, "six FX-1 counts");
    let est;
    for (const end = Date.now() + 20000; ; await page.waitForTimeout(400)) {
      est = await priced();
      if (est.totals.by_finish?.["FX-1"] === 45 * fxN) break;
      assert(Date.now() < end, `FX-1 priced at ${fxN} x $45.00`);
    }
    // independently: each line's quantity to 0.01 in its priced unit, times the imported price, to the cent
    const a = await ann();
    const sum = (tag, f) => a.shapes.filter((x) => x.condition_id === a.conditions.find((c) => c.finish_tag === tag).id).reduce((n, x) => n + f(x), 0);
    const net = (x) => x.computed.area_sf || 0;
    const want = {
      "NG-CT-2424": r2(r2(sum("NG-CT-2424", net) / 9) * book["NG-CT-2424"]),
      "NG-CT-1836": r2(r2(sum("NG-CT-1836", net) / 9) * book["NG-CT-1836"]),
      "NG-RB-4": r2(r2(sum("NG-RB-4", (x) => x.computed.perimeter_lf)) * book["NG-RB-4"]),
      "NG-VCT-12": r2(r2(sum("NG-VCT-12", net)) * book["NG-VCT-12"]),
      "NG-SHT-6": r2(r2(sum("NG-SHT-6", net) / 9) * book["NG-SHT-6"]),
      "FX-1": 45 * fxN,
    };
    for (const [tag, amount] of Object.entries(want)) assert.equal(est.totals.by_finish[tag], amount, `${tag} ${money(amount)}`);
    const material = r2(Object.values(want).reduce((n, v) => n + v, 0));
    assert.equal(est.totals.material_cost, material, `material ${money(material)}`);
    // rounding "each line to the cent" (company setup): every line sells at its cost plus freight at the margin, rounded;
    // the bid is the sum of the lines
    const f = (est.totals.freight_rate_pct || 0) / 100, m = est.totals.material_margin_pct / 100;
    const sells = Object.fromEntries(Object.entries(want).map(([tag, v]) => [tag, r2(v * (1 + f) / (1 - m))]));
    for (const line of est.lines) if (sells[line.finish_tag] !== undefined) assert.equal(line.sell, sells[line.finish_tag], `${line.finish_tag} sells at ${money(sells[line.finish_tag])}`);
    const freight = r2(material * f);
    const bid = r2(Object.values(sells).reduce((n, v) => n + v, 0));
    assert.equal(est.totals.bid_total, bid, `bid ${money(bid)}: the lines' cost + ${f * 100}% freight at ${m * 100}% margin, line by line`);
    // the page shows the same numbers
    const tile = async (label) => (await page.locator(".es2-side .es2-rows dt", { hasText: new RegExp(`^${label}`, "i") }).locator("xpath=following-sibling::dd").first().innerText()).split("\n")[0];
    for (let i = 0; i < 40 && cents(await tile("Material")) !== Math.round(material * 100); i++) await page.waitForTimeout(250);
    assert.equal(cents(await tile("Material")), Math.round(material * 100), "the Bid total card's Material row");
    await page.getByText(money(bid)).first().waitFor();
    // review every line, one group at a time
    for (let i = 0; i < 20 && await page.getByRole("button", { name: "Mark all reviewed" }).count(); i++) {
      await page.getByRole("button", { name: "Mark all reviewed" }).first().click();
      await page.waitForTimeout(400);
    }
    assert.equal(await page.getByRole("button", { name: "Mark all reviewed" }).count(), 0, "every group's lines are reviewed");
    state.bid = bid;
    return { lines: want, material: money(material), freight: money(freight), bid_total: money(bid) };
  });

  await step("A11-proposal", async () => {
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#proposal`, { waitUntil: "networkidle" });
    for (const [label, value] of [[/^Attention/, "Pat Example"], [/^GC email/, "estimating@builders.example"], [/^Jobsite address/, "100 Fictional Way, Springfield"]]) {
      const field = page.getByLabel(label).first();
      if (await field.count()) await field.fill(value);
    }
    await page.keyboard.press("Tab"); await page.waitForTimeout(800);
    await page.getByRole("button", { name: "Continue to Send" }).click();
    // nothing blocks (Symbol Sweep left the counted fixtures out); every open warning is acknowledged on its own
    await page.getByText(/Fix before a client copy|Check, then acknowledge/).first().waitFor({ timeout: 30000 }).catch(() => {});
    assert.equal(await page.getByText("Fix before a client copy").count(), 0, "no blocking item");
    const acks = page.locator("label.rc-ack input[type=checkbox]");
    const nAck = await acks.count();
    for (let i = 0; i < nAck; i++) if (!(await acks.nth(i).isChecked())) { await acks.nth(i).check(); await page.waitForTimeout(150); }
    const files = { acknowledged: nAck };
    for (const which of ["Internal draft", "Client copy"]) {
      const button = page.getByRole("button", { name: which, exact: true });
      for (const end = Date.now() + 15000; await button.isDisabled();) {
        assert(Date.now() < end, `${which} is offered: ${await button.getAttribute("title")}`); await page.waitForTimeout(250);
      }
      const [download] = await Promise.all([page.waitForEvent("download", { timeout: 60000 }), page.getByRole("button", { name: which, exact: true }).click()]);
      const file = path.join(evidence, `proposal-${which.replace(/\W+/g, "-").toLowerCase()}${path.extname(download.suggestedFilename()) || ".pdf"}`);
      await download.saveAs(file);
      const head = fs.readFileSync(file).subarray(0, 5).toString();
      assert.equal(head, "%PDF-", `${which} is a PDF`);
      files[which] = `${path.basename(file)} (${fs.statSync(file).size} bytes)`;
    }
    return files;
  });

  await step("A12-exports", async () => {
    await openCanvas();
    await closeLockedCard();
    const got = {};
    for (const [item, suffix] of [["Export marked set (PDF)", ".pdf"], ["Export Excel (.xlsx)", ".xlsx"], ["Export CSV", ".csv"], ["Export report (JSON)", ".json"], ["Export DXF (CAD)", ".dxf"]]) {
      await page.keyboard.press("Escape");
      await page.locator('button[title^="More — setup"]').first().click();
      const escaped = item.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const [download] = await Promise.all([page.waitForEvent("download", { timeout: 90000 }),
        page.locator("[data-tool-menu]").getByRole("menuitem", { name: new RegExp(`^${escaped}`) }).first().click()]);
      const file = path.join(evidence, `export${suffix}`);
      await download.saveAs(file);
      assert(fs.statSync(file).size > 50, `${item} has content`);
      got[item] = fs.statSync(file).size;
    }
    const csv = fs.readFileSync(path.join(evidence, "export.csv"), "utf8");
    for (const tag of ["NG-CT-2424", "NG-RB-4", "FX-1"]) assert(csv.includes(tag), `the CSV lists ${tag}`);
    // the whole workspace as one zip (Settings › AI & data › Download everything). Chromium would ask where to save it
    // (showSaveFilePicker, which a test cannot answer); without it the browser downloads, as in Firefox and Safari.
    await context.addInitScript(() => { delete window.showSaveFilePicker; delete Window.prototype.showSaveFilePicker; });
    await page.goto(base + "/settings#ai", { waitUntil: "networkidle" });
    const all = page.locator("#set-export-body").getByRole("button", { name: /^Download everything/ });
    await all.waitFor();
    const [zip] = await Promise.all([page.waitForEvent("download", { timeout: 120000 }), all.click()]);
    const zfile = path.join(evidence, "workspace-export.zip");
    await zip.saveAs(zfile);
    assert.equal(fs.readFileSync(zfile).subarray(0, 2).toString(), "PK", "the workspace export is a zip");
    got["workspace export"] = fs.statSync(zfile).size;
    return got;
  });

  const gateNow = () => page.evaluate(async (pid) => (await fetch(`/api/projects/${encodeURIComponent(pid)}/client-readiness`)).json(), state.pid);
  const waitGate = async (want, what) => {
    let gate;
    for (const end = Date.now() + 30000; ; await page.waitForTimeout(500)) {
      gate = await gateNow();
      // a double count is a warning, never a bid blocker (owner decision 2026-11-21): it is listed until undone
      assert(!(gate.blockers || []).some((b) => b.key === "double_counts"), `a double count never blocks: ${JSON.stringify(gate.blockers)}`);
      const dc = (gate.warnings || []).find((b) => b.key === "double_counts");
      if (!!dc === want) return { gate, dc };
      assert(Date.now() < end, `${what}: ${JSON.stringify(gate).slice(0, 300)}`);
    }
  };

  await step("A13-a-deliberate-double-count-is-a-warning", async () => {
    // a fixture counted again by hand (the Count tool does not second-guess a person): the bid gate lists it as a
    // warning and the client copy can still go out; undoing the extra count clears it
    await openCanvas();
    await closeLockedCard();
    await waitGate(false, "no double count before");
    await activate("FX-1");
    await rail("Count").click();
    const before = (await shapesOf("FX-1")).length;
    // 0.85' from the A07 marker at (5, 5): the same fixture (marks within a foot are one device) but off the marker
    // itself, which a click would select instead
    await clickFt(5.6, 5.64); await page.waitForTimeout(200);
    await page.keyboard.press("Escape");
    for (const end = Date.now() + 20000; (await shapesOf("FX-1")).length < before + 1;) {
      assert(Date.now() < end, "the second count saved"); await page.waitForTimeout(200);
    }
    const { gate, dc } = await waitGate(true, "the double count is listed");
    assert.equal(gate.client_ready, true, "a warning does not hold the client copy");
    await snap("A13-warned");
    await page.keyboard.press("Control+z");
    for (const end = Date.now() + 20000; (await shapesOf("FX-1")).length > before;) {
      assert(Date.now() < end, "undo removes the extra count"); await page.waitForTimeout(200);
    }
    await waitGate(false, "the warning clears once the double count is gone");
    return { warned: dc.label, detail: dc.detail.slice(0, 160), level: gate.level, after_undo: "cleared" };
  });

  await step("A14-send", async () => {
    // Send: no mail account here, so the proposal goes out from the estimator's own mail and is recorded as sent
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#proposal`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Continue to Send" }).click();
    const acks = page.locator("label.rc-ack input[type=checkbox]");
    await page.waitForTimeout(800);
    for (let i = 0; i < await acks.count(); i++) if (!(await acks.nth(i).isChecked())) { await acks.nth(i).check(); await page.waitForTimeout(150); }
    await page.getByRole("button", { name: /^Record the bid as sent/ }).click();
    // every warning is ticked but still open: the page asks, never records silently and never blocks (novice decision 3)
    const dialog = page.getByRole("dialog");
    await dialog.getByText(/items? still (has|have) (a )?problems?\. Send anyway\?/).waitFor();
    await dialog.getByRole("button", { name: "Send anyway", exact: true }).click();
    await page.getByText(/Recorded as sent/).first().waitFor({ timeout: 30000 });
    const proj = await page.evaluate(async (pid) => (await fetch(`/api/projects/${encodeURIComponent(pid)}`)).json(), state.pid);
    const status = String(proj.status || proj.project?.status || "");
    assert.match(status, /submitted|sent/i, "the bid is recorded as sent");
    return { status };
  });

  if (signedIn) await step("B13-assistant-answers-from-the-estimate", async () => {
    await page.goto(`${base}/projects/${encodeURIComponent(state.pid)}#estimate`, { waitUntil: "networkidle" });
    await page.keyboard.press("Control+j");
    const composer = page.getByLabel("Message the assistant");
    await composer.waitFor();
    await composer.fill("What is the estimate total so far?");
    await composer.press("Enter");
    const total = String(state.bid ?? "");
    const reply = page.locator(".as-panel").getByText(/From estimate_summary: /).last();
    await reply.waitFor({ timeout: 60000 });
    const text = await reply.innerText();
    assert(!/"status": "error"/.test(text), `estimate_summary answered: ${text.slice(0, 200)}`);
    if (total) assert(text.includes(total), `the Assistant's estimate answer carries the bid total ${total}`);
    await snap("B13-assistant-estimate");
    return { answer: text.slice(0, 220) };
  });
} finally {
  fs.writeFileSync(path.join(evidence, "journey.json"), JSON.stringify({ base, journal, errors, failures, locked402, routes: [...routes].sort() }, null, 2));
  await browser.close();
}
// no account (part A): no free tool was refused as a paid feature
if (!signedIn && !only.length) assert.deepEqual(locked402, [], "no free tool was answered 402 paid_feature_locked");
assert.deepEqual(errors, [], "no page errors");
assert.deepEqual(failures, [], "no server errors");
console.log(JSON.stringify({ ok: true, evidence, steps: journal.length }));
