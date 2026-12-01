// Replay captured app state, then measure with the real manual Rectangle tool.
// Reference corners are independently picked from the original PDF, never the agent polygon.
import { readFile, writeFile } from "node:fs/promises";
const { chromium } = await import(process.env.AGENT_EVAL_PLAYWRIGHT_MODULE || "playwright");
const cfg = JSON.parse(await readFile(process.argv[2], "utf8"));
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
try {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  await context.addCookies([{ name: "spline_session", value: cfg.cookie, url: cfg.base }]);
  await context.addInitScript(({ user }) => localStorage.setItem(`otp.assistant.v1:${user}`, JSON.stringify({ open: true, width: 560, details: true })), { user: cfg.user });
  const page = await context.newPage();
  const waitForPlan = () => page.waitForFunction(() => {
    if (document.body.innerText.includes("Rendering sheet")) return false;
    return [...document.querySelectorAll("canvas")].some(canvas => {
      if (parseFloat(canvas.style.width) <= 1000 || canvas.style.display === "none" || !canvas.getClientRects().length || !canvas.width || !canvas.height) return false;
      const context = canvas.getContext("2d");
      if (!context) return false;
      for (const fraction of [.2, .4, .6, .8]) {
        const pixels = context.getImageData(0, Math.floor((canvas.height - 1) * fraction), canvas.width, 1).data;
        let ink = 0;
        for (let i = 0; i < pixels.length; i += 4) {
          if (pixels[i + 3] && pixels[i] + pixels[i + 1] + pixels[i + 2] < 600 && ++ink > 10) return true;
        }
      }
      return false;
    });
  });
  await page.route("**/*", route => new URL(route.request().url()).origin === cfg.base ? route.continue() : route.abort());
  await page.goto(`${cfg.base}/projects/${cfg.project}/canvas?sheet=${encodeURIComponent(cfg.sheet)}`, { waitUntil: "domcontentloaded" });
  await page.getByText("Hand check", { exact: true }).waitFor();
  await page.waitForFunction(() => [...document.querySelectorAll("canvas")].some(c =>
    parseFloat(c.style.width) > 1000 && c.style.display !== "none" && c.getClientRects().length));
  await waitForPlan();
  const sourceBox = () => page.evaluate(() => {
    const canvas = [...document.querySelectorAll("canvas")].find(c => parseFloat(c.style.width) > 1000 && c.style.display !== "none");
    if (!canvas) throw new Error("source plan canvas is not rendered");
    const r = canvas.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height };
  });
  const center = cfg.reference.reduce((a, p) => [a[0] + p[0] / cfg.reference.length, a[1] + p[1] / cfg.reference.length], [0, 0]);
  let box = await sourceBox();
  await page.mouse.move(box.x + box.width * center[0], box.y + box.height * center[1]);
  await page.keyboard.down("Control"); await page.mouse.wheel(0, -120); await page.keyboard.up("Control");
  await page.waitForTimeout(800); // wait for the existing tiled canvas zoom to settle
  await waitForPlan();
  await page.screenshot({ path: `${cfg.output}/agent-before-hand-check.png`, fullPage: true });
  // Hide the proposal while hand-measuring; do not use its outline as a reference.
  await page.getByTitle(/Hide FLOOR-AREA's takeoffs/).click();
  const snap = page.getByTitle("Snap to plan lines/corners (beta)");
  if (await snap.isVisible() && (await snap.innerText()).includes("✓")) await snap.click();
  await page.getByText("Hand check", { exact: true }).click();
  await page.getByRole("button", { name: "Rectangle", exact: true }).click();
  box = await sourceBox();
  for (const p of [cfg.reference[0], cfg.reference[2]]) {
    const x = box.x + box.width * p[0], y = box.y + box.height * p[1];
    await page.mouse.move(x, y); await page.mouse.click(x, y);
  }
  await page.waitForFunction(() => document.querySelector(".cv-cond-row[data-active]")?.innerText.includes("SF"));
  await page.waitForTimeout(1800); // app's normal debounced annotation save
  await page.getByTitle(/Show FLOOR-AREA's takeoffs/).click();
  await waitForPlan();
  const saved = await page.evaluate(async (project) => (await fetch(`/api/projects/${project}/canvas/annotations`, { credentials: "include" })).json(), cfg.project);
  await page.screenshot({ path: `${cfg.output}/hand-check.png`, fullPage: true });
  await writeFile(`${cfg.output}/manual-state.json`, JSON.stringify(saved, null, 2));
  await context.close();
} finally {
  await browser.close();
}
