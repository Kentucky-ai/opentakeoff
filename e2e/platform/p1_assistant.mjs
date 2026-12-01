// the Assistant in the app UI: ask about the indexed set, wait for the answer, record its text and citations
import { open, step, SHOTS, APP } from "./lib.mjs";
import { readFileSync, writeFileSync } from "node:fs";
const pid = readFileSync(new URL("./pid", import.meta.url), "utf8").trim();
const tag = process.env.TAG || "p1";
const questions = JSON.parse(process.env.QS || "null") || [
  "What finish does room 104 get? Cite the schedule.",
  "List the fans on the fan schedule on sheet ME-4 with their CFM.",
  "What does the spec say about gypsum board? Cite the section.",
];
const { ctx, page } = await open();
await page.goto(`${APP}/projects/${pid}`); await page.waitForTimeout(4000);
if (!(await page.getByLabel("Message the assistant").count())) await page.getByRole("button", { name: /Assistant/ }).first().click({ timeout: 15000 }).catch(async () => { await page.keyboard.press("Control+j"); });
const box = page.getByLabel("Message the assistant");
await box.waitFor({ timeout: 30000 });
if (process.env.NEW_CHAT) { await page.getByRole("button", { name: "New chat" }).first().click(); await page.waitForTimeout(1500); }
const out = [];
for (const [i, q] of questions.entries()) {
  await box.fill(q);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const t0 = Date.now();
  await page.waitForTimeout(3000);
  // done when no Stop button for 4 s
  let quiet = 0;
  for (let k = 0; k < 150 && quiet < 2; k++) { await page.waitForTimeout(2000); quiet = (await page.locator("button.as-send-stop").count()) ? 0 : quiet + 1; }
  const turns = page.locator(".as-turn, [data-turn], [data-role='assistant']");
  const text = (await page.locator(".as-thread, .as-messages, [role='log']").first().innerText().catch(async () => await page.locator("body").innerText())).slice(-2500);
  const cites = await page.locator("a[href*='sheet'], button[data-cite], [data-citation], .as-cite, a[href*='#page'], a[href*='canvas']").allInnerTexts().catch(() => []);
  step(`Q${i + 1} (${((Date.now() - t0) / 1000).toFixed(0)}s): ${q}\n--- answer tail ---\n${text.slice(-1200)}\n--- citation chips: ${JSON.stringify(cites.slice(-12))}`);
  await page.screenshot({ path: `${SHOTS}/${tag}-assistant-${i + 1}.png` });
  out.push({ q, text, cites });
}
writeFileSync(new URL(`./assistant_${tag}.json`, import.meta.url), JSON.stringify(out, null, 1));
await ctx.close();
