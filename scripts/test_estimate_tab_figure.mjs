// The Estimate tab's total is never cut (live test r30, item 12c): at 1280 px "$12,345.67" read "$12,34…" because the
// figure shrank into the fixed --bar-ctl-w switch. The figure keeps its own width and the switch grows only when it needs
// to. Static check of canvas.css; with OTP_PLAYWRIGHT_MODULE set it also measures the switch in a browser at the bar
// widths of a 1280 and a 1024 screen.
import assert from "node:assert/strict";
import fs from "node:fs";
const css = fs.readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");

const block = css.match(/@container cvbar \(min-width: 901px\) \{([\s\S]*?\}) \}/);
assert.ok(block, "a figure rule from 901 px (below that the tabs drop the figure)");
assert.match(block[1], /\.cv-tabs:has\(\.cv-tab-est:is\(\[data-state="total"\], \[data-state="draft"\]\)\) \{ width: auto; min-width: var\(--bar-ctl-w\); \}/,
  "the switch keeps its width and grows for a figure");
assert.match(block[1], /\.cv-tab-est:is\(\[data-state="total"\], \[data-state="draft"\]\) \.cv-est-amt \{ flex: 1 0 auto; \}/,
  "the figure never shrinks below its own width");
// words ("no lines yet" in a long language) still end in "…"
assert.match(css, /\.cv-tab-est \.cv-est-amt-text \{ min-width: 0; overflow: hidden; text-overflow: ellipsis;/);

if (process.env.OTP_PLAYWRIGHT_MODULE) {
  const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE);
  const page = (w, amt) => `<style>${css}</style><style>body{margin:0;font-family:sans-serif}</style><div class="cv-root">
    <div data-topbar class="cv-topbar" style="width:${w}px;display:grid"><span></span><span class="cv-bar-center" style="display:flex">
    <span class="cv-tabs"><button class="cv-tab"><span class="cv-tab-label">Canvas</span></button><button class="cv-tab cv-tab-est" data-state="total">
    <span class="cv-tab-label">Estimate</span><span class="cv-est-amt"><span class="cv-est-amt-text">${amt}</span></span></button></span></span><span></span></div></div>`;
  const browser = await chromium.launch();
  try {
    const p = await browser.newPage();
    for (const w of [1216, 1000]) for (const amt of ["$12,345.67", "$123,456.78"]) {
      await p.setContent(page(w, amt));
      const [full, shown] = await p.evaluate(() => { const t = document.querySelector(".cv-est-amt-text"); return [t.scrollWidth, t.clientWidth]; });
      assert.ok(full <= shown, `${amt} fits at a ${w} px bar (${full} > ${shown})`);
    }
  } finally { await browser.close(); }
  console.log("measured in the browser");
}
console.log("the Estimate tab's figure is never cut: ok");
