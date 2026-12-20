// Layout checks for three tester reports (P3 polish, 2026-12-16), at deviceScaleFactor 1 on fictional data this script
// writes through the API:
//   1. Library › Items: Unit stays in the grid at 1024 px (it hid there), and Supplier shows on a 1280 / 1440 laptop (it
//      hid below ~1700 px); Price source and Used in give way first, the inspector shows them.
//   2. Library › Labor: a 200-character labor class name ends in an ellipsis with the whole name in its title, and the
//      table stays inside its pane (it ran 1,758 px wide and pushed the rates out of view).
//   3. Estimate: a huge bid total ($987,653,332,345.68) stays inside the Bid total card.
//
//   python backend/tests/fake_ka_platform.py --port 8766 --user pat --scripted-tools &
//   KENTUCKY_AI_URL=http://127.0.0.1:8766 OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 OTP_LOCAL_TOKEN=<token> SPLINE_WORKSPACE=$(mktemp -d) \
//     SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> python backend/local_server.py --port 8765 &
//   OTP_LOCAL_TOKEN=<token> NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 \
//     node e2e/library-and-total-fit.mjs
import assert from "node:assert/strict";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["127.0.0.1", "localhost"].includes(new URL(base).hostname), "a disposable local server only");

async function call(method, path, body) {
  const res = await fetch(base + path, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const text = await res.text();
  assert.ok(res.ok, `${method} ${path}: ${res.status} ${text}`);
  return JSON.parse(text);
}

for (const i of [1, 2, 3]) {
  await call("PUT", `/api/library/costbook/items/fitcheck${i}`, { name: `Fictional fit tile ${i}`, code: `FF-${i}`, category: "material", unit: "sf", unit_cost: 3.5, vendor: "Fictional supply" });
}
const longName = "Fictional journeyman finisher ".repeat(7).slice(0, 200);
await call("PUT", "/api/library/costbook/labor_classes/fitchecklong", { name: longName, base_wage: 42, burden_pct: 30 });
const project = await call("POST", "/api/projects", { name: "Fictional huge total" });
await call("POST", `/api/projects/${project.id}/edit`, { target: "addon_add", id: "fitbig", fields: { name: "Fictional mega line", unit: "ls", qty: 999999, unit_cost: 987654.32, section: "other" } });

const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
const open = async (width, url) => {
  const context = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 1 });
  const page = await context.newPage();
  await page.goto(base + url, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Continue without an account" }).click({ timeout: 4000 }).catch(() => {});
  return { context, page };
};
const shown = (page, text) => page.$$eval("table.lib-grid thead th", (ths, t) => ths.some((th) => th.textContent.trim() === t && getComputedStyle(th).display !== "none" && th.getBoundingClientRect().width > 0), text);

// 1. the items grid's columns
for (const [width, want] of [[1024, ["Unit"]], [1280, ["Unit", "Supplier"]], [1440, ["Unit", "Supplier"]], [1600, ["Unit", "Supplier", "Price source", "Used in"]]]) {
  const { context, page } = await open(width, "/library?tab=cost_items");
  await page.waitForSelector("table.lib-grid thead th");
  for (const col of want) assert.ok(await shown(page, col), `${col} is in the items grid at ${width} px`);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `no page scroll at ${width} px`);
  await context.close();
}
console.log("ok  items grid: Unit at 1024, Supplier from 1280");

// 2. the labor classes table
for (const width of [1024, 1440]) {
  const { context, page } = await open(width, "/library?tab=cost_items");
  await page.locator(".lib-index").getByText("Labor", { exact: true }).first().click();
  const cell = page.locator("table.lib-rate-table .lib-rate-name-in", { hasText: "Fictional journeyman" }).first();
  await cell.waitFor();
  const got = await cell.evaluate((el) => {
    const table = el.closest("table");
    return { title: el.title, cut: el.scrollWidth > el.clientWidth, ellipsis: getComputedStyle(el).textOverflow,
      table: table.getBoundingClientRect().width, pane: table.parentElement.clientWidth };
  });
  assert.equal(got.title, longName, "the whole name is in the title");
  assert.ok(got.cut && got.ellipsis === "ellipsis", `the name ends in an ellipsis at ${width} px`);
  assert.ok(got.table <= got.pane + 1, `the labor classes table fits its pane at ${width} px (${got.table} > ${got.pane})`);
  await context.close();
}
console.log("ok  labor classes: a long name ends in an ellipsis, the table fits");

// 3. the Bid total card
for (const width of [1280, 1440, 1920]) {
  const { context, page } = await open(width, `/projects/${project.id}#estimate`);
  const total = page.locator(".es2-side .es2-total-v");
  await page.waitForFunction(() => /987,653,332,345/.test(document.querySelector(".es2-side .es2-total-v")?.textContent || ""), null, { timeout: 30000 });
  const box = await total.evaluate((el) => { const c = el.closest(".es2-side").getBoundingClientRect(); const b = el.getBoundingClientRect(); return { l: b.left, r: b.right, cl: c.left, cr: c.right, size: parseFloat(getComputedStyle(el).fontSize) }; });
  assert.ok(box.l >= box.cl && box.r <= box.cr, `the bid total stays in its card at ${width} px (${JSON.stringify(box)})`);
  assert.ok(box.size >= 20, "and stays large");
  await context.close();
}
console.log("ok  bid total: a twelve-digit total stays in the card");
await browser.close();
