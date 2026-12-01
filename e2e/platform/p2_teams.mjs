// Teams: buy seats in the Marketplace pane (local test company: test card, nothing charged), share a project from the app
// through the Teams relay, see it in the app and the account; then turn Teams off
import { open, step, pane, ext, stack, api, until, SHOTS, APP } from "./lib.mjs";
import { readFileSync } from "node:fs";
const pid = readFileSync(new URL("./pid", import.meta.url), "utf8").trim();
const seats = Number(process.env.SEATS ?? 2);
const { ctx, page } = await open();
step("before: " + JSON.stringify({ ext: (await ext()).extensions, teams: (await api("GET", "/api/teams")).body }));
let fr = await pane(page, "/ka/extensions/teams/#seats");
await page.waitForTimeout(1500);
await fr.getByLabel("Number of seats").fill(String(seats));
await page.waitForTimeout(800);
await page.screenshot({ path: `${SHOTS}/p2-teams-${seats}-0-picker.png` });
const go = fr.locator("button.tm-go");
step("pane button: " + (await go.innerText()));
await go.click();
await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p2-teams-${seats}-1-after.png` });
await api("POST", "/api/kentucky/refresh");
const r = await until(async () => (await ext()).extensions.includes("teams") === (seats > 0), 30000, 500);
step(`app sees Teams ${seats > 0 ? "on" : "off"} after ${r.s}s: ` + JSON.stringify((await ext()).teams) + " | marketplace row " +
     JSON.stringify((await stack()).extensions.find((e) => e.id === "teams")));
const t = await api("GET", "/api/teams");
step("/api/teams: " + JSON.stringify(t.body).slice(0, 300));
if (seats > 0) {
  const sh = await api("POST", `/api/projects/${pid}/team/share`, {});
  step("share: " + sh.status + " " + JSON.stringify(sh.body).slice(0, 300));
  const t2 = await until(async () => ((await api("GET", "/api/teams")).body.shared || []).length > 0, 60000, 2000);
  step(`shared after ${t2.s}s: ` + JSON.stringify((await api("GET", "/api/teams")).body).slice(0, 400));
  const tm = await api("GET", `/api/projects/${pid}/team`);
  step("project team: " + JSON.stringify(tm.body).slice(0, 300));
}
await page.goto(APP + "/settings#team"); await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p2-teams-${seats}-2-app.png`, fullPage: true });
await page.goto(APP + "/marketplace"); await page.waitForTimeout(3000);
await page.screenshot({ path: `${SHOTS}/p2-teams-${seats}-3-mystack.png`, fullPage: true });
await ctx.close();
