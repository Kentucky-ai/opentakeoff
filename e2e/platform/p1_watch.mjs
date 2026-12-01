import { open, step, api, SHOTS, APP } from "./lib.mjs";
import { readFileSync, writeFileSync } from "node:fs";
const pid = readFileSync(`${process.env.OTP_E2E_STATE || process.cwd()}/pid`, "utf8").trim();
const { ctx, page } = await open();
await page.goto(`${APP}/projects/${pid}`); await page.waitForTimeout(4000);
const t0 = Date.now(); let last = "";
for (let i = 0; i < 400; i++) {
  let st; try { st = (await api("GET", `/api/projects/${pid}/plan-index`)).body; } catch (e) { await page.waitForTimeout(5000); continue; }
  const words = await page.locator("[data-index-progress]").first().innerText().catch(() => "");
  const line = JSON.stringify({ state: st.state, progress: st.progress, pages_read: st.pages_read, ui: words.replace(/\s+/g, " ").slice(0, 160) });
  if (line !== last) { step(`${((Date.now() - t0) / 1000).toFixed(0)}s ${line}`); last = line; }
  if (i % 12 === 2) await page.screenshot({ path: `${SHOTS}/p1-13-progress-${String(i).padStart(3, "0")}.png` });
  if (["ready", "error", "locked", "failed"].includes(st.state)) { writeFileSync(`${SHOTS}/../index_final.json`, JSON.stringify(st, null, 1)); break; }
  await page.waitForTimeout(10000);
}
await page.reload(); await page.waitForTimeout(6000);
await page.screenshot({ path: `${SHOTS}/p1-14-project-indexed.png` });
await ctx.close();
