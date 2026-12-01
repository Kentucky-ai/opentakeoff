// add the Plan Indexer again, upload R2509 to a new project in the UI, and record the progress the app shows while the hosted
// Plan Indexer reads it (the fix: its own steps, not "0 of N pages read")
import { open, step, pane, paneClick, ext, api, until, SHOTS, APP } from "./lib.mjs";
const { ctx, page } = await open();
let fr = await pane(page, "/ka/extensions/plan-indexer/");
await paneClick(page, fr, "Add Plan Indexer to My models");
step("Plan Indexer added again: " + JSON.stringify(await until(async () => (await ext()).plan_indexer, 30000, 500)));
await page.goto(APP + "/projects/new"); await page.waitForTimeout(3000);
await page.getByLabel(/Project name/i).first().fill("R2509 progress check");
await page.locator('.np-drop[data-kind="plan"] input[type="file"]').first().setInputFiles("/home/user/bench/sets/R2509-01-plans.pdf");
await page.waitForTimeout(1000);
await page.locator('button[type="submit"]').first().click();
for (let i = 0; i < 60; i++) { await page.waitForTimeout(2000); if (/\/projects\/[^/]+/.test(page.url()) && !page.url().includes("/new")) break; }
const pid = page.url().match(/\/projects\/([^/?#]+)/)[1];
step("project " + pid);
let last = "", n = 0;
for (let i = 0; i < 240; i++) {
  const st = (await api("GET", `/api/projects/${pid}/plan-index`)).body;
  const words = (await page.locator("[data-index-progress]").first().innerText().catch(() => "")).replace(/\s+/g, " ").slice(0, 200);
  const line = JSON.stringify({ state: st.state, progress: st.progress, ui: words });
  if (line !== last) { step(line); last = line; if (/step \d+ of \d+/.test(words) && n < 3) await page.screenshot({ path: `${SHOTS}/p1-30-progress-${n++}.png` }); }
  if (["ready", "error"].includes(st.state)) break;
  await page.waitForTimeout(3000);
}
await page.screenshot({ path: `${SHOTS}/p1-31-progress-done.png` });
await ctx.close();
