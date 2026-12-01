// remove everything paid from My models in the Marketplace pane, then add the Plan Indexer
import { open, step, pane, paneClick, ext, stack, kaToolNames, until, SHOTS } from "./lib.mjs";
const { ctx, page } = await open();
let fr = await pane(page, "/ka/extensions/plan-indexer/");
if (await paneClick(page, fr, "Remove Plan Indexer from My models", "Remove")) {
  const r = await until(async () => !(await ext()).plan_indexer, 30000, 500);
  step(`Plan Indexer removed in the pane; app plan_indexer=false after ${r.s}s`);
}
for (const [slug, name] of [["opentakeoff-door-detector", "Remove from My models"], ["claude-sonnet-5-5", "Remove Claude Sonnet 5.5 from My models"]]) {
  fr = await pane(page, `/ka/models/hosted/${slug}/`);
  await page.screenshot({ path: `${SHOTS}/p1-00-${slug}.png` });
  const ok = await paneClick(page, fr, name, "Remove");
  step(`remove ${slug}: ${ok}`);
}
await page.waitForTimeout(3000);
step("stack after reset: " + JSON.stringify({ ext: (await ext()).extensions, models: (await stack()).models.map((m) => m.id), mcp: await kaToolNames() }));
fr = await pane(page, "/ka/extensions/plan-indexer/");
await page.screenshot({ path: `${SHOTS}/p1-01-pane-plan-indexer-off.png` });
const t0 = Date.now();
await paneClick(page, fr, "Add Plan Indexer to My models");
const r = await until(async () => (await ext()).plan_indexer, 60000, 500);
step(`Plan Indexer added in the pane; app plan_indexer=true after ${r.s}s (no restart)`);
const r2 = await until(async () => (await kaToolNames()).includes("plan_indexer_submit"), 60000, 1000);
step(`MCP KA tools after add (${r2.s}s): ` + JSON.stringify(await kaToolNames()));
await page.screenshot({ path: `${SHOTS}/p1-02-pane-plan-indexer-added.png` });
await page.goto((process.env.APP || "http://127.0.0.1:8766") + "/marketplace"); await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p1-03-my-stack.png`, fullPage: true });
await ctx.close();
