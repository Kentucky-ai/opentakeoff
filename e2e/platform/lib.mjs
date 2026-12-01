// shared driver for the platform e2e: a persistent Chromium profile, the app on :8766 with its local token
import { readFileSync, mkdirSync } from "node:fs";
export const S = process.env.OTP_E2E_STATE || process.cwd();
export const APP = process.env.APP || "http://127.0.0.1:8766";
export const KA = process.env.KA || "http://127.0.0.1:8080";
export const TOKEN = readFileSync(`${S}/local_token`, "utf8").trim();
export const AGENT = readFileSync(`${S}/agent_token`, "utf8").trim();
export const SHOTS = process.env.SHOTS || `${S}/shots`;
mkdirSync(SHOTS, { recursive: true });
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "/opt/node-tools/node_modules/playwright/index.mjs");
export const step = (s) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${s}`);
export async function open(profile = "profile") {
  const ctx = await chromium.launchPersistentContext(`${S}/${profile}`, { viewport: { width: 1440, height: 900 },
    extraHTTPHeaders: { "X-OTP-Local-Token": TOKEN } });
  const page = ctx.pages()[0] || await ctx.newPage();
  await page.goto(`${APP}/api/local/session?token=${TOKEN}`);
  return { ctx, page };
}
const H = { "X-OTP-Local-Token": TOKEN };
const MH = { ...H, "X-Spline-Agent-Token": AGENT, "X-OTP-Connector": "opentakeoff-mcp/1.0.0", "Content-Type": "application/json" };
export async function api(method, path, body) {
  const r = await fetch(APP + path, { method, headers: { ...H, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text(); let j; try { j = JSON.parse(t); } catch { j = t; } return { status: r.status, body: j };
}
export async function mcp(method, path, body) {
  const r = await fetch(APP + path, { method, headers: MH, body: body ? JSON.stringify(body) : undefined });
  const t = await r.text(); let j; try { j = JSON.parse(t); } catch { j = t; } return { status: r.status, body: j };
}
export const tool = (name, project_id, args = {}) => mcp("POST", `/api/mcp/tools/${name}`, { project_id, arguments: args });
export const kaTool = (name, args = {}) => mcp("POST", `/api/mcp/ka/call`, { name, arguments: args });
export const kaToolNames = async () => ((await mcp("GET", "/api/mcp/ka/tools")).body?.tools || []).map((t) => t.name);
export const short = (x, n = 400) => { const s = typeof x === "string" ? x : JSON.stringify(x); return s.length > n ? s.slice(0, n) + "…" : s; };
// the app's Marketplace pane at a platform page; returns the frame locator
export async function pane(page, path) {
  await page.goto(APP + "/marketplace?next=" + encodeURIComponent(path));
  await page.getByTestId("mk-frame").waitFor({ timeout: 30000 });
  await page.waitForTimeout(4000);
  const fr = page.frameLocator('[data-testid="mk-frame"]');
  const cont = fr.getByRole("button", { name: /^Continue as/i });
  if (await cont.count()) { await cont.first().click(); await page.waitForTimeout(5000); }   // the portal's one-time SSO confirm
  return fr;
}
// click a button in the pane, confirming the portal's dialog when it asks
export async function paneClick(page, fr, name, confirm) {
  const b = fr.getByRole("button", { name }).first();
  if (!(await b.count())) return false;
  await b.click();
  if (confirm) { const c = fr.getByRole("button", { name: confirm, exact: true }).last(); if (await c.waitFor({ timeout: 4000 }).then(() => true, () => false)) await c.click(); }
  await page.waitForTimeout(1500);
  return true;
}
export const ext = async () => (await api("GET", "/api/kentucky/extensions")).body;
export const stack = async () => (await api("GET", "/api/marketplace")).body;
export async function until(fn, ms = 60000, every = 1000) { const t0 = Date.now(); let v; while (Date.now() - t0 < ms) { v = await fn(); if (v) return { v, s: (Date.now() - t0) / 1000 }; await new Promise((r) => setTimeout(r, every)); } return { v, s: null }; }
// a call to the platform's own API from the pane's signed-in portal session (what the portal's buttons do)
export async function portalApi(page, method, path) {
  const f = page.frames().find((x) => x.url().includes("/ka/") || x.url().startsWith(KA));
  return f.evaluate(async ([m, p]) => {
    const tok = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || "";
    const r = await fetch(p, { method: m, credentials: "same-origin", headers: { "X-CSRFToken": tok, "Content-Type": "application/json" } });
    return { status: r.status, body: (await r.text()).slice(0, 600) };
  }, [method, path]);
}
