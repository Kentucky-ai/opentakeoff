// New project in the app UI: X2534 plans + spec book, then watch the Plan Indexer progress
import { open, step, api, SHOTS, APP, S } from "./lib.mjs";
import { writeFileSync } from "node:fs";
const { ctx, page } = await open();
await page.goto(APP + "/projects/new"); await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p1-10-new-project.png` });
const inputs = page.locator('input[type="file"]');
step("file inputs: " + await inputs.count());
const name = page.getByLabel(/Project name/i).first();
await name.fill("X2534 platform e2e");
// the plan drop and the spec drop each own a hidden input
const drops = page.locator(".np-drop");
step("drops: " + JSON.stringify(await drops.evaluateAll((ds) => ds.map((d) => d.getAttribute("data-kind")))));
await page.locator('.np-drop[data-kind="plan"] input[type="file"], .np-drop[data-kind="plans"] input[type="file"]').first().setInputFiles("/home/user/bench/sets/X2534-01-plans.pdf").catch(async (e) => { step("plan input via drop failed: " + e.message.slice(0, 100)); await inputs.nth(0).setInputFiles("/home/user/bench/sets/X2534-01-plans.pdf"); });
await page.locator('.np-drop[data-kind="spec"] input[type="file"]').first().setInputFiles("/home/user/bench/sets/X2534-01-specs.pdf").catch(async (e) => { step("spec input via drop failed: " + e.message.slice(0, 100)); await inputs.nth(1).setInputFiles("/home/user/bench/sets/X2534-01-specs.pdf"); });
await page.waitForTimeout(1500);
await page.screenshot({ path: `${SHOTS}/p1-11-files-added.png` });
await page.locator('button[type="submit"]').first().click();
const t0 = Date.now();
for (let i = 0; i < 120; i++) { await page.waitForTimeout(2000); if (/\/projects\/[^/]+(\/|$)/.test(page.url()) && !page.url().endsWith("/new")) break; }
step("after create: " + page.url());
const pid = page.url().match(/\/projects\/([^/?#]+)/)?.[1];
writeFileSync(`${S}/pid`, pid || "");
await page.screenshot({ path: `${SHOTS}/p1-12-project-opened.png` });
let last = "";
for (let i = 0; i < 360; i++) {
  const st = (await api("GET", `/api/projects/${pid}/plan-index`)).body;
  const line = JSON.stringify({ state: st.state, stage: st.stage, done: st.done, total: st.total, progress: st.progress, job: st.job?.state || st.remote?.state }).slice(0, 300);
  if (line !== last) { step(`index ${((Date.now() - t0) / 1000).toFixed(0)}s ${line}`); last = line; }
  if (i % 30 === 5) await page.screenshot({ path: `${SHOTS}/p1-13-progress-${String(i).padStart(3, "0")}.png` });
  if (["ready", "error", "locked", "failed"].includes(st.state)) { writeFileSync(`${S}/index_final.json`, JSON.stringify(st, null, 1)); break; }
  await page.waitForTimeout(10000);
}
await page.reload(); await page.waitForTimeout(5000);
await page.screenshot({ path: `${SHOTS}/p1-14-project-indexed.png` });
await ctx.close();
