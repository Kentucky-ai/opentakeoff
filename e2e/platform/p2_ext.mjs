// Cloud Backup and job-mail ingestion (the bid inbox): added on the platform (its own API from the signed-in portal session:
// platform main has no button for them), seen in the app, its MCP tools and the account; then removed
import { open, step, pane, portalApi, ext, stack, kaToolNames, kaTool, api, until, SHOTS, APP } from "./lib.mjs";
const which = process.env.WHICH || "cloud-backup";
const action = process.env.ACTION || "add";
const tool = { "cloud-backup": "cloud_backup_list", "mail-ingestion": "mail_ingestion_record_message" }[which];
const { ctx, page } = await open();
const snap = async () => ({ app_ext: (await ext()).extensions, app_stack: (await stack()).extensions.filter((e) => e.on).map((e) => e.id), mcp: (await kaToolNames()).filter((n) => n === tool) });
step(`${which} before ${action}: ` + JSON.stringify(await snap()));
await pane(page, "/ka/");
await page.screenshot({ path: `${SHOTS}/p2-${which}-${action}-0.png` });
const r = await portalApi(page, action === "add" ? "POST" : "DELETE", `/api/ka/extensions/${which}/`);
step(`platform ${action}: ${r.status} ${r.body.slice(0, 250)}`);
await api("POST", "/api/kentucky/refresh");
const want = action === "add";
const t = await until(async () => (await ext()).extensions.includes(which) === want, 30000, 500);
const t2 = await until(async () => (await kaToolNames()).includes(tool) === want, 60000, 1000);
step(`${which} after ${action}: app extensions in ${t.s}s, MCP tool in ${t2.s}s: ` + JSON.stringify(await snap()));
await page.goto(APP + "/marketplace"); await page.waitForTimeout(3500);
await page.screenshot({ path: `${SHOTS}/p2-${which}-${action}-1-mystack.png`, fullPage: true });
const mk = (await stack()).extensions.find((e) => e.id === which);
step("app Marketplace row: " + JSON.stringify(mk || null));
await ctx.close();
