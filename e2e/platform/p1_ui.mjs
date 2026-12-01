// the paid reads in the app UI: the canvas on ME-4 (scanned schedules) with the Schedules panel, the A-8 schedules, Documents
import { open, step, SHOTS, APP } from "./lib.mjs";
import { readFileSync } from "node:fs";
const pid = readFileSync(new URL("./pid", import.meta.url), "utf8").trim();
const tag = process.env.TAG || "p1";
const { ctx, page } = await open();
for (const [n, sheet] of [["me4", "X2534-01-plans.pdf#30"], ["a8", "X2534-01-plans.pdf#22"]]) {
  await page.goto(`${APP}/projects/${pid}/canvas?sheet=${encodeURIComponent(sheet)}`);
  await page.waitForTimeout(9000);
  const dock = page.locator(".cv-dock");
  step(`${n}: dock = ${JSON.stringify(await dock.locator("button").allInnerTexts().catch(() => []))}`);
  const sched = dock.getByRole("button", { name: /Schedules/ });
  if (await sched.count()) {
    await sched.first().click(); await page.waitForTimeout(4000);
    const panel = await page.locator("body").innerText();
    const m = panel.match(/(FAN SCHEDULE|ROOM SCHEDULE|DOOR SCHEDULE|LOUVER SCHEDULE|UNIT HEATER)[\s\S]{0,300}/);
    step(`${n}: schedules panel open; excerpt: ${(m ? m[0] : panel.slice(0, 300)).replace(/\s+/g, " ").slice(0, 300)}`);
  } else step(`${n}: no Schedules button in the dock`);
  await page.screenshot({ path: `${SHOTS}/${tag}-canvas-${n}.png` });
}
// sheet list with titles
const titles = await page.locator("body").innerText();
step("canvas text mentions sheet titles: " + ["ME-4", "A-8 ", "SCHEDULES & DETAILS", "CABIN FLOOR PLAN"].map((t) => `${t}:${titles.includes(t)}`).join(" "));
await page.goto(`${APP}/projects/${pid}#documents`); await page.waitForTimeout(5000);
await page.getByRole("tab", { name: "Documents" }).or(page.getByText("Documents", { exact: true })).first().click().catch(() => {});
await page.waitForTimeout(4000);
await page.screenshot({ path: `${SHOTS}/${tag}-documents.png`, fullPage: true });
const doc = (await page.locator("main").innerText().catch(() => "")).replace(/\s+/g, " ");
step("documents tab: " + doc.slice(0, 700));
await ctx.close();
