// Reading never blocks working (time-to-value 2026-12-15): while a new set is still being read, each sheet's scale chip
// comes up as soon as that sheet is read, the Scale menu and the measuring tools work (the reading view keeps the tool bar),
// and a scale the person sets by hand stays theirs when the read lands later (it can only offer). Nothing the canvas asks
// for waits on the whole set's read.
//
// Signed in to the fake Kentucky AI platform (backend/tests/fake_ka_platform.py --user pat --scripted-tools), on a set
// heavy enough that its read takes minutes (OTP_E2E_SET_PDF from `python e2e/reading-set-pdf.py /tmp/set40.pdf`: fictional
// plan sheets; sheet n prints PRINTED[(n - 1) % 3]).
//   OTP_E2E_MODE=indexer  (default) a new account on its free pages: the Plan Indexer job is sent and, with no stand-in,
//                         stays queued (a read that has not landed); the free open-source readers answer meanwhile
//   OTP_E2E_MODE=free     the company has no Plan Indexer: the free readers read the set
//
//   NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_LOCAL_TOKEN=<token> OTP_E2E_URL=http://127.0.0.1:8911 \
//   OTP_E2E_KA=http://127.0.0.1:8913 OTP_E2E_SET_PDF=/tmp/set40.pdf [OTP_E2E_MODE=free] [OTP_E2E_EVIDENCE=/tmp/ttv] \
//   node e2e/scale-while-reading.mjs
// Prints the timings (seconds from the upload) as one JSON line, then PASS.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL, KA = process.env.OTP_E2E_KA, MODE = process.env.OTP_E2E_MODE || "indexer";
assert(base && ["127.0.0.1", "localhost"].includes(new URL(base).hostname), "Use a disposable local server");
assert(KA, "OTP_E2E_KA: the fake platform");
const evidence = process.env.OTP_E2E_EVIDENCE || "";
if (evidence) fs.mkdirSync(evidence, { recursive: true });
const OPEN = "set.pdf#5";                 // a sheet in the middle of the set, printing 1/4" = 1'-0"
const PRINTED = ["1/8\" = 1'-0\"", "1/4\" = 1'-0\"", "3/16\" = 1'-0\""];   // sheet n prints PRINTED[(n - 1) % 3]
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH, args: ["--no-sandbox"] });
const errors = [], times = {};
const condition = [{ id: "line", finish_tag: "LINE-1", trade: "general", measure_kind: "linear", thickness_in: 6, multiplier: 1,
  color: "#8855bb", fill: "#558866", hatch: "solid", buildup: [] }];
try {
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  // the first-run guide's own missions are done: this run is about the canvas while the set is read (its panel would
  // cover the conditions rail mid-run)
  await context.addInitScript((now) => {
    try {
      if (!localStorage.getItem("otp:guide:v1")) localStorage.setItem("otp:guide:v1", JSON.stringify({ m: { company_basics: { done: now }, first_plans: { done: now }, first_win: { done: now } }, savedAt: now }));
    } catch { /* blocked */ }
  }, Date.now());
  const page = await context.newPage();
  let t0 = Date.now();
  const at = () => Math.round((Date.now() - t0) / 100) / 10;
  page.on("pageerror", (e) => errors.push(e.message));
  // nothing the canvas asks for may wait on the whole set's read (each such request held a server thread that long): a
  // page read on its own takes seconds, the set's read minutes. Requests over 8 s are listed; none may take a minute.
  const slow = [], scaleAsks = [];
  page.on("response", async (r) => {
    if (!r.url().includes("/canvas/plan-scale")) return;
    const body = await r.json().catch(() => ({}));
    scaleAsks.push({ sheet: new URL(r.url()).searchParams.get("sheet_id"), at: at(), label: body.suggestion?.label || null, indexed: body.indexed });
  });
  page.on("requestfinished", (r) => {
    const t = r.timing();
    const ms = t.responseEnd > 0 ? t.responseEnd - t.requestStart : 0;
    if (r.url().includes("/api/") && ms > 8000) slow.push({ path: new URL(r.url()).pathname.replace(/^\/api\/projects\/[^/]+/, ""), s: Math.round(ms / 100) / 10 });
  });
  const req = async (method, route, options) => {
    const r = await context.request[method](base + route, options);
    assert(r.ok(), `${route}: ${r.status()} ${await r.text()}`);
    return r.json();
  };
  const shot = async (name) => { if (evidence) await page.screenshot({ path: path.join(evidence, `${name}.png`) }); };
  // sign in as Pat; free: the company has no Plan Indexer
  if (MODE === "free") await fetch(`${KA}/__test/stacks?reset=1`);
  const { authorize_url } = await req("post", "/api/account/start", { data: { intent: "signin" } });
  const tab = await context.newPage();
  await tab.goto(authorize_url); await tab.locator("#continue").click(); await tab.waitForURL(/\/auth\/callback/); await tab.close();
  const id = (await req("post", "/api/projects", { data: { name: "Reading never blocks" } })).id;
  t0 = Date.now();
  await req("post", `/api/projects/${id}/upload`, { multipart: { files: { name: "set.pdf", mimeType: "application/pdf", buffer: fs.readFileSync(process.env.OTP_E2E_SET_PDF) } } });
  times.uploaded = at();
  // the read's own progress, polled beside the browser: when the open sheet's row has its scale, when the whole set is read
  let done = false;
  const readDone = (ix) => (ix.sheets || []).length > 0 && ix.sheets.every((s) => s.read_by || s.reading);
  const watch = (async () => {
    while (!done) {
      const ix = await req("get", `/api/projects/${id}/plan-index`).catch(() => null);
      if (ix) {
        const rows = ix.sheets || [];
        if (times.first_row_scale == null && rows.some((s) => s.scale)) times.first_row_scale = at();
        if (times.open_row_scale == null && rows.find((s) => s.sheet_id === OPEN)?.scale) times.open_row_scale = at();
        if (times.read_done == null && readDone(ix)) { times.read_done = at(); times.rows_with_scale = rows.filter((s) => s.scale).length; }
      }
      await new Promise((r) => setTimeout(r, 500));
    }
  })();
  const v = await req("get", `/api/projects/${id}/canvas/annotations`);
  await req("put", `/api/projects/${id}/canvas/annotations`, { data: { ...v, base_rev: v.rev, conditions: condition, shapes: [], markups: [], sheets: [], sheet_tabs: [OPEN], sheet_group: [OPEN] } });
  await page.goto(`${base}/projects/${id}/canvas`);
  await page.locator("[data-tool-rail]").waitFor({ timeout: 60000 });
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 90000 });
  times.sheet_on_screen = at();
  // the scale chip: "Use <the printed scale>" in the scale slot, read off this sheet
  const use = page.locator('[data-tour="canvas-scale"] .cv-scale-use');
  await use.waitFor({ timeout: 240000 });
  times.scale_chip = at();
  const offered = (await use.innerText()).replace(/\s+/g, " ").trim();
  // the sheet in focus: the one opened, or the one the reading screen sits on ("The plan notes … on set p.N")
  const title = (await use.getAttribute("title")) || "";
  const n = Number(title.match(/ p\.(\d+)/)?.[1] || title.match(/A-1(\d\d)/)?.[1] || title.match(/Sheet (\d+)/)?.[1] || NaN);
  assert(n > 0, `the chip names its sheet: "${title}"`);
  const focus = n === 1 ? "set.pdf" : `set.pdf#${n}`;
  times.sheet = focus;
  assert(offered.includes(PRINTED[(n - 1) % 3]), `${focus}: the chip offers the sheet's own printed scale, not "${offered}"`);
  const HAND = PRINTED.find((x) => x !== PRINTED[(n - 1) % 3]);
  await shot("1-chip-while-reading");
  console.log(JSON.stringify({ chip: offered, ...times, scale_asks: scaleAsks }));
  // (c) the Scale menu works while reading: the person picks another scale from the list by hand
  await page.keyboard.press("Escape");
  await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
  const pick = page.locator('[data-guide="scale-standard"]');
  await pick.waitFor({ timeout: 10000 });
  await pick.selectOption({ label: HAND });
  times.hand_scale_picked = at();
  let saved;
  for (let i = 0; i < 80 && !(saved?.units_per_px > 0); i++) {
    await page.waitForTimeout(250);
    saved = (await req("get", `/api/projects/${id}/canvas/annotations`)).sheets.find((x) => x.sheet_id === focus);
  }
  assert(saved?.units_per_px > 0, "the hand-set scale was saved");
  times.hand_scale_saved = at();
  assert.equal(saved.scale_origin?.selected_label, HAND);
  // and a measurement on it, still while reading: the tools are on screen (the reading view never hides them); arming
  // one closes the reading view, where the walk stood
  await page.keyboard.press("Escape");
  times.tools_on_screen_while_reading = await page.locator("[data-tool-rail]").getByRole("button", { name: "Linear", exact: true }).isVisible();
  assert(times.tools_on_screen_while_reading, "the measuring tools are on screen while the set is read");
  await page.locator("[data-tool-rail]").getByRole("button", { name: "Linear", exact: true }).click();
  await page.locator('[title^="LINE-1 — press"], [title^="LINE-1 · click activates"]').first().click();
  await page.locator("[data-tool-rail]").getByRole("button", { name: "Linear", exact: true }).click();
  await page.waitForTimeout(1500);   // the sheet fits the canvas again once the conditions rail is back
  const box = await page.locator("[data-presence-stage] > canvas").first().boundingBox();
  await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.85);
  await page.mouse.dblclick(box.x + box.width * 0.6, box.y + box.height * 0.85);
  let shapes = [];
  for (let i = 0; i < 80 && !shapes.length; i++) {
    await page.waitForTimeout(250);
    shapes = (await req("get", `/api/projects/${id}/canvas/annotations`)).shapes || [];
  }
  if (shapes.length !== 1) await shot("2-measure-failed");
  assert.equal(shapes.length, 1, "a measurement was drawn and saved while the set was read");
  times.measured = at();
  times.read_done_at_measure = times.read_done ?? null;
  await shot("2-hand-scale-and-measure");
  // (d) the read lands later: the person's scale stays, the chip offers nothing over it
  for (let i = 0; i < 600 && times.read_done == null; i++) await page.waitForTimeout(500);
  if (MODE === "free") assert(times.read_done != null, "the free read finished");
  await page.waitForTimeout(6000);   // a poll or two after the read
  const after = (await req("get", `/api/projects/${id}/canvas/annotations`)).sheets.find((x) => x.sheet_id === focus);
  assert.equal(after?.units_per_px, saved.units_per_px, "the read result left the person's scale alone");
  assert.equal(after?.scale_origin?.selected_label, HAND);
  assert.equal(await use.count(), 0, "no Use offer over a scale the person set");
  const chipText = (await page.locator('[data-tour="canvas-scale"]').innerText()).replace(/\s+/g, " ");
  assert(chipText.includes(HAND.split(" ")[0]), `the chip still shows the person's scale ${HAND}: "${chipText}"`);
  await shot("3-after-read");
  done = true; await watch;
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ mode: MODE, ...times, slow_requests: slow, scale_asks: scaleAsks.length }));
  assert.deepEqual(slow.filter((x) => x.s >= 60), [], "no request waited on the whole set's read");
  assert(times.read_done == null || times.scale_chip < times.read_done, `the first scale chip (${times.scale_chip} s) came before the read finished (${times.read_done} s)`);
  console.log(`PASS (${MODE}) the scale chip came up at ${times.scale_chip} s, before the read finished (${times.read_done ?? "still reading"} s); a hand-set scale and a measurement worked while reading and the person's scale stayed`);
} finally { await browser.close(); }
