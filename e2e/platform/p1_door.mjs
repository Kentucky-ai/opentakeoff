// add the door model (Door detector) in the Marketplace pane: the app's stack, MCP tools and the door review
import { open, step, pane, paneClick, stack, kaToolNames, until, SHOTS, APP } from "./lib.mjs";
const { ctx, page } = await open();
let fr = await pane(page, "/ka/models/hosted/opentakeoff-door-detector/");
await page.screenshot({ path: `${SHOTS}/p1-door-01-pane.png` });
const t0 = Date.now();
const ok = await paneClick(page, fr, "Add to My models");
step("clicked Add to My models on the Door detector page: " + ok);
const r = await until(async () => (await stack()).models.some((m) => /door/.test(m.id)), 60000, 1000);
step(`app stack has the door model after ${r.s}s: ` + JSON.stringify((await stack()).models.filter((m) => /door/.test(m.id))));
const r2 = await until(async () => (await kaToolNames()).some((n) => /door/.test(n)), 60000, 1000);
step(`MCP KA tools after ${r2.s}s: ` + JSON.stringify(await kaToolNames()));
await page.goto(APP + "/marketplace"); await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p1-door-02-my-stack.png`, fullPage: true });
await ctx.close();
