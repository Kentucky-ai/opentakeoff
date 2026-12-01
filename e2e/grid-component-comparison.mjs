// Isolated component spike, NOT a production grid or an estimator usability study.
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { chromium } from "playwright";
const base = process.env.OTP_GRID_SPIKE_URL || "http://127.0.0.1:5010";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Local spike server required");
const destination = process.env.OTP_GRID_SPIKE_OUTPUT || "/tmp/stage6-comparison";
const dist = process.env.OTP_GRID_SPIKE_DIST || "/tmp/premium-stage6-spike/dist";
fs.mkdirSync(destination, { recursive: true });
const results = [];
const quantile = (values, q) => [...values].sort((a, b) => a - b)[Math.ceil(values.length * q) - 1];
for (const rows of [200, 2000, 10000]) for (const kind of ["native", "rdg", "tanstack", "ag"]) {
  const browser = await chromium.launch({ executablePath: process.env.OTP_CHROMIUM_PATH || "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  try {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Performance.enable");
    await page.goto(`${base}/?kind=${kind}&rows=${rows}`, { timeout: 45000 });
    await page.waitForFunction(() => window.gridReady > 0, null, { timeout: 45000 });
    if (errors.length) throw Error(errors.join("; "));
    const firstPaintMs = await page.evaluate(() => window.gridReady);
    const edits = [];
    for (let i = 0; i < 20; i++) edits.push(await page.evaluate(i => new Promise(resolve => {
      const start = performance.now();
      window.editCell(0, "c1", `changed-${i}`);
      requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - start)));
    }), i));
    if (await page.evaluate(() => window.valueAt(0, "c1")) !== "changed-19") throw Error("State edit lost");
    if (!await page.getByText("changed-19", { exact: true }).count()) throw Error("Edited value did not render");
    const scrolls = [];
    for (let i = 0; i < 20; i++) scrolls.push(await page.evaluate(i => new Promise(resolve => {
      const node = document.querySelector(".ag-grid-viewport") || document.querySelector("[data-scroll]") || document.querySelector(".rdg");
      if (!node) throw Error("No scroll container");
      const start = performance.now();
      node.scrollTop = i % 2 ? 0 : Math.floor(node.scrollHeight * .5);
      requestAnimationFrame(() => requestAnimationFrame(() => resolve(performance.now() - start)));
    }), i));
    const metrics = await cdp.send("Performance.getMetrics");
    const dom = await cdp.send("Memory.getDOMCounters");
    const scripts = await page.evaluate(() => [...new Set(performance.getEntriesByType("resource").map(r => new URL(r.name).pathname).filter(p => p.endsWith(".js")))]);
    const gzipBytes = scripts.reduce((sum, name) => sum + zlib.gzipSync(fs.readFileSync(path.join(dist, name))).length, 0);
    const result = { kind, rows, columns: 20, firstPaintMs, editP50: quantile(edits, .5), editP95: quantile(edits, .95), scrollP95: quantile(scrolls, .95), edits, scrolls,
      heapBytes: metrics.metrics.find(m => m.name === "JSHeapUsedSize").value, domNodes: dom.nodes, loadedJsGzipBytes: gzipBytes, scripts, status: "passed" };
    if (rows === 2000) await page.screenshot({ path: path.join(destination, `${kind}-2000.png`), fullPage: false });
    results.push(result);
    console.log(kind, rows, "passed", firstPaintMs.toFixed(1), "ms initial", result.editP95.toFixed(1), "ms edit P95", gzipBytes, "gzip JS bytes");
  } catch (error) {
    results.push({ kind, rows, columns: 20, status: "failed", error: error.message });
    console.log(kind, rows, "FAILED", error.message);
  } finally { await browser.close(); }
  fs.writeFileSync(path.join(destination, "results.json"), JSON.stringify({ synthetic: true, samplesPerInteraction: 20, method: "Fresh Chromium per case; common React state update, double-animation-frame completion; component prototypes, not equal feature-complete editors or human timings", results }, null, 2) + "\n");
}
