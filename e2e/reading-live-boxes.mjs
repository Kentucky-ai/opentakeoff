// The reading screen boxes each sheet's tables WHILE the Plan Indexer reads the set, and closes the moment the read ends
// (owner 2026-12-16: the step-through after the read added 25-30 s on a 40-sheet set). End to end in the browser, against
// the fake Kentucky AI platform (backend/tests/fake_ka_platform.py), whose scripted indexer job (POST /__test/indexer)
// sends `progress.live` growing poll by poll, then its result. Fictional fixtures only.
//
//   1. Three sheets are read. The job's live field brings A602's tables, then A601 with none: A602's boxes pop on the
//      reading screen and its row turns read, A601's row turns read, A603 stays grey, all while the set is still being read.
//   2. The read ends: the screen closes within a beat of the app learning it (no step-through of A603, no dwell waited
//      on), Foreman's card is no longer held back, and the marks carry the final boxes, not the live ones.
//   3. With the platform's switch off (no live field): the scan and grey rows during the read, closed at its end, no replay.
//
//   python backend/tests/fake_ka_platform.py --port 8786 --user pat &
//   KENTUCKY_AI_URL=http://127.0.0.1:8786 OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 OTP_LOCAL_TOKEN=<token> OTP_INDEX_PREWARM=0 \
//     SPLINE_WORKSPACE=<a folder of your own> SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> \
//     python backend/local_server.py --port 8785 &
//   OTP_LOCAL_TOKEN=<token> NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8785 \
//     OTP_FAKE_KA=http://127.0.0.1:8786 node e2e/reading-live-boxes.mjs
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const here = path.dirname(fileURLToPath(import.meta.url));
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8785";
const fake = process.env.OTP_FAKE_KA || "http://127.0.0.1:8786";
for (const u of [base, fake]) assert(["localhost", "127.0.0.1"].includes(new URL(u).hostname), "Disposable local servers only");
const evidence = process.env.OTP_E2E_EVIDENCE || "";
if (evidence) fs.mkdirSync(evidence, { recursive: true });

const plan = fs.readFileSync(path.join(here, "../scripts/fixtures/room-finish-schedule.pdf"));
const sheet = (n) => Buffer.concat([plan, Buffer.from(`\n% fictional sheet A60${n}\n`)]);
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 950 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const snap = async (name) => { if (evidence) await page.screenshot({ path: path.join(evidence, `${name}.png`) }); };
const api = async (method, url, body) => {
  const r = await context.request[method](base + "/api" + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const script = async (body) => {
  const r = await fetch(fake + "/__test/indexer", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  assert(r.ok, `fake indexer script: ${r.status}`);
  return r.json();
};
const welcome = async () => {
  const skip = page.locator(".fm-bubble").getByRole("button", { name: "Skip for now", exact: true });
  await skip.waitFor({ timeout: 4000 }).catch(() => {});
  for (let i = 0; i < 4 && await skip.isVisible().catch(() => false); i++) {
    await skip.click({ timeout: 3000 }).catch(() => {});
    await page.waitForTimeout(500);
  }
};
// when the browser learned the read is over: the first plan-index answer that is no longer "indexing"
let readyAt = 0;
page.on("response", async (r) => {
  if (readyAt || !/\/api\/projects\/[^/]+\/plan-index(\?|$)/.test(r.url())) return;
  try { if ((await r.json())?.state === "ready") readyAt = Date.now(); } catch { /* not JSON */ }
});

// the indexer's final answer for the three sheets: A602 has a door schedule
function result(files) {
  // the legends read at the app's legend version (backend/legend_index.py LEGEND_VERSION), so the set is not stale after
  const LEGENDS = "2026-10-27-1";
  const pages = {}, sheetIndex = {}, legends = {};
  for (const f of files) {
    legends[f.sha] = { version: LEGENDS, name: f.name, legends: [], entries: [], failures: [] };
    pages[f.sha] = { name: f.name, sha256: f.sha, pages: [{ page: 1, w: 1224, h: 792, has_text: true, sheet_no: f.no, scale: null,
      shx_labels: 0, items: [], lines: [] }] };
    sheetIndex[f.sha] = [{ page: 1, sheet_no: f.no, title: f.no === "A602" ? "DOOR SCHEDULE" : "FLOOR PLAN" }];
  }
  return { schema: "kentucky.indexer.result.v1", schema_version: "1.1",
    drawings: { pages, sheet_index: sheetIndex, legends: { version: LEGENDS, files: legends },
      graph: { version: 7, graph: { tables: [{ kind: "door", sheet: "A602.pdf", region: [0.5, 0.1, 0.95, 0.5], title: { text: "DOOR SCHEDULE" } }] } } },
    record: { schema: "opentakeoff.project_record.v1", state: "ready", entities: {}, links: {} } };
}

async function newSet(name) {
  const files = [1, 2, 3].map((n) => ({ name: `A60${n}.pdf`, no: `A60${n}`, bytes: sheet(n) }));
  for (const f of files) f.sha = sha(f.bytes);
  const pid = (await api("post", "/projects", { name })).id;
  for (const f of files) {
    const up = await context.request.post(`${base}/api/projects/${pid}/upload`, { multipart: { files: { name: f.name, mimeType: "application/pdf", buffer: f.bytes } } });
    assert(up.ok(), `upload: ${up.status()}`);
  }
  for (const end = Date.now() + 30000; (await api("get", `/projects/${pid}/plan-index`)).state !== "indexing";) {
    assert(Date.now() < end, "the set is being read"); await page.waitForTimeout(500);
  }
  return { pid, files };
}

async function openReadingScreen(pid) {
  // the reading screen plays once per browser (TakeoffCanvas INDEX_WALK_SEEN): this run plays it twice
  await page.evaluate(() => { try { localStorage.removeItem("otp.index-walk.seen"); } catch { /* blocked */ } }).catch(() => {});
  readyAt = 0;
  await page.goto(`${base}/projects/${pid}/canvas`, { waitUntil: "load" });
  await welcome();
  await page.locator("[data-indexing-list]").waitFor({ timeout: 30000 });
}
const rows = () => page.locator("[data-indexing-list] .ix-list-rows button");
const rowState = (k) => rows().nth(k).getAttribute("data-state");
const indexing = async (pid) => (await api("get", `/projects/${pid}/plan-index`)).state === "indexing";

async function closesAtReadEnd(pid, files, label) {
  await script({ done: true });
  await page.locator("[data-indexing-list]").waitFor({ state: "detached", timeout: 60000 });
  const closedAt = Date.now();
  assert(readyAt, `${label}: the browser saw the read end`);
  const lag = closedAt - readyAt;
  console.log(`${label}: closed ${lag} ms after the app learned the read ended`);
  assert(lag < 1500, `${label}: closes within a beat of the read's end (took ${lag} ms)`);
  assert.equal(await page.locator("[data-guide-yield]").count(), 0, `${label}: Foreman is no longer held back`);
  await snap(`${label}-closed`);
}

try {
  await page.goto(base + "/", { waitUntil: "load" });
  if (!(await api("get", "/ka/account")).signed_in) {
    const tab = context.waitForEvent("page");
    await page.getByRole("dialog").getByRole("button", { name: "Sign in", exact: true }).click();
    const platform = await tab;
    await platform.waitForLoadState("domcontentloaded");
    await platform.locator("#continue").click();
    for (const end = Date.now() + 30000; !(await api("get", "/ka/account")).signed_in;) {
      assert(Date.now() < end, "signed in from the platform's tab"); await page.waitForTimeout(300);
    }
    await platform.close().catch(() => {});
  }

  // 1. live boxes mid-read
  const shas = [1, 2, 3].map((n) => sha(sheet(n)));
  const res = result([1, 2, 3].map((n) => ({ name: `A60${n}.pdf`, no: `A60${n}`, sha: shas[n - 1] })));
  await script({ script: { live: [{}], result: res } });              // the switch on, nothing back yet
  const one = await newSet("Fictional Clinic Remodel");
  await openReadingScreen(one.pid);
  assert.equal(await page.locator('[data-index-walk="read"] rect[data-kind="schedule"]').count(), 0, "nothing boxed before it comes back");
  await snap("1-reading");
  await script({ script: { live: [{ [shas[1]]: { 1: [[0.55, 0.1, 0.95, 0.45]] } }], result: res } });
  await page.locator('[data-index-walk="read"] rect[data-kind="schedule"]').first().waitFor({ state: "attached", timeout: 20000 });
  assert(await indexing(one.pid), "A602's boxes are up while the set is still being read");
  await snap("1-boxes-mid-read");
  await script({ script: { live: [{ [shas[1]]: { 1: [[0.55, 0.1, 0.95, 0.45]] }, [shas[0]]: { 1: [] } }], result: res } });
  // the sheet the walk stands on reads "now"; the header counts the rows read
  const head = page.locator("[data-indexing-list] .ix-list-head b");
  await head.getByText("2 of 3 sheets read", { exact: true }).waitFor({ timeout: 20000 });
  assert.notEqual(await rowState(0), "todo", "A601 (no tables) turned read");
  assert(await indexing(one.pid), "rows turn read while the set is still being read");
  assert.notEqual(await rowState(2), "read", "A603 has not come back: its row stays grey");
  const marks = await api("get", `/projects/${one.pid}/plan-index/marks`);
  assert.deepEqual(marks.live_order, ["A602.pdf", "A601.pdf"], "the marks list the live boxes by sheet, in arrival order");
  await snap("1-rows-read");

  // 2. the read ends: closed at once
  await closesAtReadEnd(one.pid, one.files, "live");
  const after = await api("get", `/projects/${one.pid}/plan-index/marks`);
  assert.deepEqual(after.live, {}, "the final result's boxes replace the live ones");
  assert.ok((after.sheets["A602.pdf"] || []).some((m) => m.kind === "schedule"), "A602's final boxes are in");

  // 3. the switch off: no live field at all
  await script({ script: { live: [null], result: res } });
  const two = await newSet("Fictional Library Addition");
  await openReadingScreen(two.pid);
  await page.waitForTimeout(6000);                                      // a few of the job's polls
  assert(await indexing(two.pid));
  assert.equal(await page.locator('[data-index-walk="read"] rect[data-kind="schedule"]').count(), 0, "no boxes without live");
  for (let k = 0; k < 3; k += 1) assert.notEqual(await rowState(k), "read", `row ${k} stays grey`);
  await snap("3-no-live-reading");
  await closesAtReadEnd(two.pid, two.files, "no-live");

  assert.deepEqual(errors, [], "no page errors");
  console.log("reading live boxes: ok");
} finally {
  await script({ script: {} }).catch(() => {});
  await browser.close();
}
