// "Drop your price list while I read", end to end in the browser (lib/priceDropOffer.js, components/PriceDropDialog.jsx).
// Fictional fixtures only, written by this script. The app is signed in to the fake Kentucky AI platform
// (backend/tests/fake_ka_platform.py), whose Plan Indexer keeps a job queued: the set stays "being read" for the run.
//
//   1. A plan set is read on the canvas: the reading card (and the reading bar, and Foreman when he is up) offer the drop.
//   2. One click opens the Library's own drop over the canvas; a price list and a labor-rates file go in.
//   3. Half way through the review (one of two rows fixed, the Doors group open) the page is reloaded: the dialog and the
//      review come back where they were, the fixed row still fixed.
//   4. The review is finished and accepted: the items are in the Library, the labor rates are labor classes (offered in the
//      review), and nothing was put on the job by itself. The set is still being read.
//
//   python backend/tests/fake_ka_platform.py --port 8766 --user pat &
//   KENTUCKY_AI_URL=http://127.0.0.1:8766 OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 OTP_LOCAL_TOKEN=<token> SPLINE_WORKSPACE=$(mktemp -d) \
//     SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> python backend/local_server.py --port 8765 &
//   OTP_LOCAL_TOKEN=<token> NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 \
//     OTP_E2E_EVIDENCE=/tmp/price-drop-shots node e2e/price-drop-while-reading.mjs
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const here = path.dirname(fileURLToPath(import.meta.url));
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(here, "evidence", "price-drop-while-reading");
fs.mkdirSync(evidence, { recursive: true });

// the fictional files: a door supplier's price list with two rows that have no price, and a labor-rates sheet
const files = fs.mkdtempSync(path.join(os.tmpdir(), "ot-price-drop-"));
const priceList = path.join(files, "northwind_doors_prices.csv");
fs.writeFileSync(priceList, [
  "Northwind Door Supply (fictional) - door and hardware budget prices",
  "Item,Description,Unit,Price,Division",
  'DR-3070-HM,"Hollow metal door 3\'-0"" x 7\'-0"", 18 ga",EA,$385.00,Doors',
  'DR-3070-WD,"Solid core wood door 3\'-0"" x 7\'-0""",EA,$310.00,Doors',
  "FR-HM-16,\"Hollow metal frame 16 ga, knock down\",EA,$215.00,Doors",
  "HW-LEV-1,\"Lever lockset, grade 1\",EA,$145.00,Doors",
  "HW-PAN-R,\"Panic device, rim type\",EA,call,Doors",
  "HW-SIL,\"Door silencer, rubber\",EA,TBD,Doors",
  "MS-358,\"Metal stud 3-5/8\"\" 20 ga\",LF,$1.15,Drywall",
].join("\n") + "\n");
const laborFile = path.join(files, "northwind_labor_rates.csv");
fs.writeFileSync(laborFile, "Labor class,Hourly rate\nDoor installer,$52.00\nCarpenter,$58.00\n");
const planPdf = fs.readFileSync(path.join(here, "../scripts/fixtures/room-finish-schedule.pdf"));

const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1440, height: 950 } });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
let shot = 0;
const snap = (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });
const api = async (method, url, body) => {
  const r = await context.request[method](base + "/api" + url, body ? { data: body } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
// Foreman's first run opens over the app once signed in: his "Skip for now", as a person can (integration-journey.mjs welcome)
const welcome = async () => {
  const skip = page.locator(".fm-bubble").getByRole("button", { name: "Skip for now", exact: true });
  await skip.waitFor({ timeout: 4000 }).catch(() => {});
  for (let i = 0; i < 4 && await skip.isVisible().catch(() => false); i++) {
    await skip.click({ timeout: 3000 }).catch(() => {});
    await page.waitForTimeout(500);
  }
};
const reload = async () => { await page.reload({ waitUntil: "load" }); await welcome(); };
const items = async () => { const b = await api("get", "/library/costbook"); return Array.isArray(b.items) ? b.items : Object.values(b.items || {}); };

// sign in to the fake platform (the welcome dialog's Sign in opens its authorize page in a tab)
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

// 1. a set being read on the canvas
const pid = (await api("post", "/projects", { name: "Fictional Clinic Remodel" })).id;
const up = await context.request.post(`${base}/api/projects/${pid}/upload`, { multipart: { files: { name: "A101.pdf", mimeType: "application/pdf", buffer: planPdf } } });
assert(up.ok(), `upload: ${up.status()}`);
const reading = async () => (await api("get", `/projects/${pid}/plan-index`)).state === "indexing";
for (const end = Date.now() + 20000; !(await reading());) { assert(Date.now() < end, "the set is being read"); await page.waitForTimeout(500); }
const itemsBefore = (await items()).length;
await page.goto(`${base}/projects/${pid}/canvas`, { waitUntil: "load" });
await welcome();
const offer = page.locator("[data-price-drop-offer]").first();
await offer.waitFor({ timeout: 30000 });
assert.equal(await page.locator(".cv-root[data-price-offer]").count(), 1, "the canvas says the offer stands (Foreman reads it)");
assert.equal(await offer.innerText(), "Drop your price list while I read");
await snap("offer-while-reading");

// 2. one click: the Library's drop over the canvas
const started = Date.now();
await offer.click();
const dialog = page.getByTestId("price-drop-dialog");
await dialog.waitFor({ timeout: 10000 });
assert.equal(new URL(page.url()).pathname, `/projects/${pid}/canvas`, "still on the canvas");
await dialog.locator('[data-testid="lm-drop"] input[type="file"]:not([webkitdirectory])').setInputFiles([priceList, laborFile]);
await dialog.getByTestId("lm-review").waitFor({ timeout: 60000 });
const toReview = (Date.now() - started) / 1000;
const need = () => dialog.getByRole("region", { name: "Need a look" }).or(dialog.locator('section[aria-label="Need a look"]'));
await need().first().waitFor({ timeout: 10000 });
assert.match(await dialog.getByTestId("ldrop-headline").innerText(), /Found \d+ items? across \d+ trades?/);
const accept = dialog.getByTestId("ldrop-accept");
assert.match(await accept.innerText(), /2 to check/, "two rows have no price");
await snap("review-over-the-canvas");

// 3. half way: one row priced, the Doors group open, then a reload
const firstPrice = dialog.getByRole("textbox", { name: "Price for Panic device, rim type" });
await firstPrice.fill("418.00");
await firstPrice.press("Enter");
await page.waitForFunction(() => /1 to check/.test(document.querySelector('[data-testid="ldrop-accept"]')?.textContent || ""), null, { timeout: 10000 });
await dialog.locator("nav.lm-groups").getByRole("button", { name: /^Doors/ }).click();
await page.waitForTimeout(300);
await snap("half-done-doors-open");
await reload();
await dialog.getByTestId("lm-review").waitFor({ timeout: 30000 });
assert.equal(await page.getByTestId("library-drop-pending").count(), 0, "the review itself came back, not a notice");
assert.match(await dialog.locator('nav.lm-groups [aria-current="true"]').innerText(), /^Doors/, "on the group it was on");
assert.match(await accept.innerText(), /1 to check/, "the priced row is still priced");
await snap("after-reload-same-place");

// 4. finish: the other row, the labor rates offered, Accept
await dialog.locator("nav.lm-groups").getByRole("button", { name: /^Labor rates/ }).click();
const labor = await dialog.locator('section[aria-label="Labor rates"]').innerText();
assert.match(labor, /Door installer/); assert.match(labor, /Saved as your labor classes when you accept/);
await dialog.locator("nav.lm-groups").getByRole("button", { name: /^Need a look/ }).click();
const second = dialog.getByRole("textbox", { name: "Price for Door silencer, rubber" });
await second.fill("3.25");
await second.press("Enter");
await page.waitForFunction(() => /^Accept$/.test(document.querySelector('[data-testid="ldrop-accept"]')?.textContent?.trim() || ""), null, { timeout: 10000 });
await accept.click();
await dialog.getByTestId("lm-done").waitFor({ timeout: 30000 });
await snap("accepted");
const after = await items();
for (const name of ["Hollow metal door", "Solid core wood door", "Hollow metal frame", "Lever lockset", "Metal stud"]) {
  assert.ok(after.some((x) => x.name.startsWith(name)), `${name} is in the Library`);
}
assert.equal(after.find((x) => /Panic device/.test(x.name))?.unit_cost, 418, "the price typed before the reload");
assert.equal(after.find((x) => /Door silencer/.test(x.name))?.unit_cost, 3.25, "the price typed after it");
const book = await api("get", "/library/costbook");
assert.ok((book.labor_classes || []).some((c) => /Door installer/.test(c.name)), "the labor rates are labor classes, as the review said");
const conds = await api("get", `/projects/${pid}/canvas/annotations`);
assert.equal((conds.conditions || []).length, 0, "nothing was put on the job by itself");
assert.equal(await reading(), true, "the set was being read the whole time");
// closed, the offer is back while the set reads; a reload no longer opens the dialog
await dialog.getByRole("button", { name: "Close" }).first().click();
await page.getByTestId("price-drop-dialog").waitFor({ state: "detached", timeout: 5000 }).catch(() => {});
await page.locator("[data-price-drop-offer]").first().waitFor({ timeout: 10000 });
await reload();
await page.locator("[data-price-drop-offer]").first().waitFor({ timeout: 30000 });
assert.equal(await page.getByTestId("price-drop-dialog").count(), 0, "a finished drop does not reopen the dialog");
assert.deepEqual(errors, [], "no page errors");

console.log(JSON.stringify({ ok: true, project: pid, seconds_to_review: toReview, items_added: after.length - itemsBefore, evidence }));
await browser.close();
