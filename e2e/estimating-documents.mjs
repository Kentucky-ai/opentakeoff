// Real local API, saved estimate, browser and exported documents; no provider calls.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";

const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8005";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local tenant only");
assert(process.env.SPLINE_WORKSPACE && process.env.OTP_E2E_SEATS_FILE);
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE))[0];
const python = process.env.OTP_E2E_PYTHON || "python3";
const evidence = process.env.OTP_E2E_EVIDENCE;
const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium",
  headless: true, args: ["--no-sandbox"] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1080 } });
const page = await context.newPage(), errors = [];
page.on("pageerror", error => errors.push(error.message));
let root;
try {
  const login = await context.request.post(base + "/api/login", {
    data: { name: seat.email, password: seat.password, accept_terms: true },
  });
  assert(login.ok(), await login.text());
  const created = await context.request.post(base + "/api/projects", { data: { name: "Fictional estimating check" } });
  assert(created.ok(), await created.text());
  const { id } = await created.json();
  root = `/api/projects/${id}`;
  execFileSync(python, ["e2e/seed-estimating-documents.py", id], { env: process.env, stdio: "pipe" });
  const get = async url => {
    const response = await context.request.get(base + root + url);
    assert(response.ok(), await response.text());
    return response;
  };
  const response = await context.request.post(base + root + "/priced-estimate");
  assert(response.ok(), await response.text());
  const priced = await response.json();
  assert.equal(priced.totals.bid_total, 300);
  assert.equal(priced.alternates[0].unpriced, 1);
  assert(priced.alternates[0].lines[0].needs_qty);
  assert.equal(priced.alternates[0].lines[0].alt_qty, null);
  const takeoff = await (await get("/exports/takeoff.json?prices=bid")).json();
  assert.deepEqual(Object.fromEntries(takeoff.lines.map(line => [line.item, line.extended])), {
    "Fictional material": 100, "Fictional equipment": 200,
  });
  const budgetCsv = await (await get("/exports/accounting?format=csv")).text();
  const budget = JSON.parse(execFileSync(python, ["-c",
    "import csv,json,sys; print(json.dumps({row['Cost Code']: row['Base Bid'] for row in csv.DictReader(sys.stdin)}))"],
    { input: budgetCsv, encoding: "utf8" }));
  assert.deepEqual(budget, { M: "100.00", E: "200.00" });
  // bid_gate decides the document: the base bid here is fully priced (the unpriced line is an alternate), so the
  // default is the client document, which never prints a draft banner (audit #6); draft=1 asks for the Internal draft.
  const client = await get("/proposal?format=html"), html = await client.text();
  assert.equal(client.headers()["x-otp-document"], "client");
  assert(html.includes("Equipment") && html.includes("$200.00") && !html.includes("INTERNAL DRAFT"));
  const internal = await get("/proposal?format=html&draft=1"), draftHtml = await internal.text();
  assert.equal(internal.headers()["x-otp-document"], "internal-draft");
  assert(draftHtml.includes("INTERNAL DRAFT") && draftHtml.includes("$200.00"));
  assert(!html.includes("ALT-1"), "Alternate-only condition must not enter the base scope/inclusions");
  assert(!html.includes("Materials bid</td><td class=\"num\">$300.00"));
  await page.addInitScript(() => localStorage.setItem("spline_tour_seen", "1"));
  await page.goto(base + `/projects/${id}#estimate`);
  // the Estimate tab prices itself on entry; a manual refresh button is optional
  const price = page.getByRole("button", { name: /^(Price it|Refresh pricing)$/ }); if (await price.count()) await price.first().click();
  // alternates now live in the Bid settings drawer (More project actions → Bid settings)
  await page.locator(".es").getByRole("button", { name: "More project actions" }).click(); // the estimate workbench menu, not the project header menu
  await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
  await page.getByText("complete quantities to price it", { exact: true }).waitFor();
  await page.getByText(/1 line · labor/).click();
  await page.getByText("Fictional alternate labor — needs quantity", { exact: true }).waitFor();
  if (evidence) {
    fs.mkdirSync(evidence, { recursive: true });
    await page.getByText("complete quantities to price it", { exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(evidence, "alternate-missing-quantity.png"), animations: "disabled" });
    // the proposal HTML is served as a download (Content-Disposition); render the bytes we fetched above
    await page.setContent(html, { waitUntil: "load" });
    await page.screenshot({ path: path.join(evidence, "category-proposal.png"), fullPage: true, animations: "disabled" });
  }
  assert.deepEqual(errors, []);
  console.log("PASS: category prices agree across live API/proposal/takeoff/accounting; missing alternate quantity stays explicit in browser.");
} finally {
  if (root) await context.request.delete(base + root);
  await browser.close();
}
