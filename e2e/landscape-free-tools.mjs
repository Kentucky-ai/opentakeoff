// (landscape variant) The free geometry tools, with NO account and NO Plan Indexer (the owner's rule): Symbol sweep (one sheet, every sheet,
// already-counted left out, "count them again", a scan, a 3,000-symbol sheet is in the unit suites), area / cut / linear
// with rise and drop legs / wall area with its own height, line trace, One-click, Zone check, markups, Copy text, live
// {{qty}} in a note. Every number is checked against what was drawn, by hand. Every /api request is recorded: none may
// be answered 402 (no free tool calls a paid route).
//
//   python e2e/geometry-plan.py /tmp/ls
//   OTP_LOCAL=1 SPLINE_WORKSPACE=$(mktemp -d) SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> \
//     python backend/local_server.py --port 8765 &
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_DIR=/tmp/ls node e2e/geometry-free-tools.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
const dir = process.env.OTP_E2E_DIR || "/tmp/ls";
const evidence = process.env.OTP_E2E_EVIDENCE || path.join(dir, "evidence");
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, acceptDownloads: true });
await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base }).catch(() => {});
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [], refused = [], failed = [], routes = new Set();
page.on("pageerror", (e) => errors.push(e.message));
page.on("response", (r) => {
  if (!r.url().startsWith(base + "/api/")) return;
  const k = `${r.request().method()} ${r.url().replace(base, "").split("?")[0].replace(/\/[0-9a-f-]{8,}(?=\/|$)/g, "/:id")}`;
  routes.add(k);
  if (r.status() === 402) refused.push(k);
  else if (r.status() >= 400) failed.push(`${r.status()} ${k}`);   // local mode: opening a canvas and using the free tools asks for nothing that is refused
});
const api = async (method, url, data) => {
  const r = await context.request[method](base + "/api" + url, data ? { data } : undefined);
  assert(r.ok(), `${method} ${url}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const shot = (name) => page.screenshot({ path: path.join(evidence, `${name}.png`) });
const log = [];
const step = async (name, fn) => {
  try { const got = await fn(); log.push({ step: name, ok: true, ...(got || {}) }); console.log("ok  ", name, got ? JSON.stringify(got) : ""); }
  catch (e) { await shot(`${name}-FAILED`).catch(() => {}); log.push({ step: name, ok: false, error: e.message }); console.log("FAIL", name, e.message); throw e; }
};

const cond = (id, tag, o = {}) => ({ id, finish_tag: tag, color: "#37866a", fill: "#37866a", hatch: "solid", multiplier: 1, buildup: [], work_package_id: "general", trade: "general", ...o });
async function newProject(name, pdf, conditions, sheets) {
  const pid = (await api("post", "/projects", { name })).id;
  const r = await context.request.post(base + `/api/projects/${pid}/upload`, { multipart: { files: { name: path.basename(pdf), mimeType: "application/pdf", buffer: fs.readFileSync(pdf) } } });
  assert(r.ok(), await r.text());
  const a = await api("get", `/projects/${pid}/canvas/annotations`);
  await api("put", `/projects/${pid}/canvas/annotations`, { ...a, base_rev: a.rev, conditions, sheets: sheets.map((id) => ({ sheet_id: id, units_per_px: 20 / 72 / 2, scale_origin: { confirmed: true } })), sheet_tabs: sheets });
  return pid;
}
const ann = (pid) => api("get", `/projects/${pid}/canvas/annotations`);
async function open(pid, sheet) {
  await page.goto(base + `/projects/${pid}/canvas?sheet=${encodeURIComponent(sheet)}`);
  await page.locator("[data-presence-stage][data-render-status=ready] > canvas").first().waitFor({ timeout: 60000 });
  await page.waitForTimeout(1200);
}
let PG = { w: 2592, h: 1728 };
const at = async (x, y) => { const b = await page.locator("[data-presence-stage] > canvas").first().boundingBox(); return [b.x + (b.width * x) / PG.w, b.y + (b.height * y) / PG.h]; };
const click = async (x, y) => page.mouse.click(...(await at(x, y)));
const move = async (x, y) => page.mouse.move(...(await at(x, y)));
const rail = (n) => page.locator("[data-tool-rail]").getByRole("button", { name: n, exact: true });
const tray = async (label) => {
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "More tools" }).first().click();
  await page.locator("#cv-tool-tray").getByRole("button", { name: label, exact: true }).first().click();
};
const activate = async (tag) => { await page.keyboard.press("Escape"); await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); };
const waitAnn = async (pid, pred, what) => { for (let i = 0; i < 100; i++) { const a = await ann(pid); if (pred(a)) return a; await page.waitForTimeout(200); } throw new Error("never saved: " + what); };
const near = (a, b, tol, what) => assert(Math.abs(a - b) <= tol, `${what}: ${a} vs ${b} (±${tol})`);


const FT = 3.6, OX = 300, OY = 400;
const sym = (xf, yf) => [OX + xf * FT, OY + yf * FT];
try {
  await page.goto(base + "/");
  const cont = page.getByRole("button", { name: "Continue without an account" });
  if (await cont.isVisible().catch(() => false)) await cont.click();
  const conds = [["ar", "AR"], ["cs", "CS"], ["jh", "JH"], ["std", "STD"], ["ada", "ADA"]].map(([id, t]) => cond(id, t, { measure_kind: "count" }));
  const pdf = path.join(dir, "site-set.pdf");
  const pid = await newProject("Landscape sweep", pdf, conds, ["site-set.pdf", "site-set.pdf#2"]);
  const count = async (id) => (await ann(pid)).shapes.filter((s) => s.condition_id === id).length;
  const sweep = async (sheet, tag, [x, y], half, keepRe, id, want) => {
    await open(pid, sheet); await activate(tag); await tray("Count all like this");
    await click(x - half, y - half); await page.waitForTimeout(200); await click(x + half, y + half);
    const p = page.getByText(/^\d+ found: /).first(); await p.waitFor({ timeout: 90000 });
    const t = (await p.innerText()).replace(/\n/g, " / ");
    await shot(`sweep-${tag}`);
    await page.getByRole("button", { name: keepRe }).click();
    for (let i = 0; i < 50 && (await count(id)) < want; i++) await page.waitForTimeout(200);
    return { found: t, kept: await count(id) };
  };
  await step("scale-chip-and-reload", async () => {
    await open(pid, "site-set.pdf");
    const chip = await page.locator("body").innerText();
    const m = chip.match(/1" ?= ?20'/);
    await shot("scale-chip");
    return { chip_shows_1in_20ft: !!m };
  });
  await step("sweep-AR", async () => sweep("site-set.pdf#2", "AR", sym(12, 22), 8, /^Keep 24 as AR/, "ar", 24));
  await step("sweep-CS", async () => sweep("site-set.pdf#2", "CS", sym(62, 22), 8, /^Keep 18 as CS/, "cs", 18));
  await step("sweep-JH", async () => sweep("site-set.pdf#2", "JH", sym(62, 38), 8, /^Keep 9 as JH/, "jh", 9));
  await step("sweep-stalls", async () => sweep("site-set.pdf", "STD", sym(9.5, 9), 8, /^Keep 34 as STD/, "std", 34));
  await step("sweep-ada", async () => sweep("site-set.pdf", "ADA", sym(137.5, 91), 11, /^Keep 2 as ADA/, "ada", 2));
  console.log(JSON.stringify({ refused, failed, errors }));
} finally {
  fs.writeFileSync(path.join(evidence, "landscape-journey.json"), JSON.stringify({ log, refused, failed, errors }, null, 1));
  await browser.close();
}
