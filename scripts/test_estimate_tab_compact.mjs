// The canvas top bar's Estimate tab at 1024 x 768: "Not priced · $X" was cut to "Not priced · …" and the amount was lost
// (live test 2026-12-15; the earlier fix covered 1440 and 1280, see test_priced_feed.mjs). Where the bar is that narrow
// (the cvbar container query at 1040 px, the one that already narrows the tabs) the tab shows the money alone, in the
// warning colour; the words stay for screen readers and the whole of it stays in the title.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const tab = readFileSync(new URL("../frontend/src/components/CanvasEstimateLink.jsx", import.meta.url), "utf8");
const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");

// both forms are in the tab: the words (the accessible name) and the bare amount (hidden from screen readers)
assert.match(tab, /shows\.kind === "draft" \? <><span className="cv-est-long"><Tx k=\{"Not priced<0> · <1\/><\/0>"\} c=\{\[<small className="cv-est-draft" \/>, amount\]\} \/><\/span><span className="cv-est-short" aria-hidden="true">\{amount\}<\/span><\/>/);
assert.match(tab, /warn \? tx\("Not priced · draft \{\{amount\}\}", \{ amount \}\)/, "the whole of it in the title");
assert.match(tab, /data-warn=\{warn \? "" : undefined\}/, "the warning colour marks it not priced");
assert.match(css, /\.cv-tab-est\[data-warn\] \.cv-est-amt \{ color: var\(--c-warning\); \}/);

// wide bars: the words, not the bare amount
assert.match(css, /\.cv-root \[data-topbar\] \.cv-tab-est \.cv-est-short \{ display: none; \}/);
// narrow bars: the bare amount; the words visually hidden (not display: none, so the button keeps its name)
const blocks = [...css.matchAll(/@container cvbar \(max-width: (\d+)px\) \{([\s\S]*?)\} \}/g)];
const narrow = blocks.find(([, w, body]) => w === "1040" && body.includes(".cv-est-short"));
assert.ok(narrow, "the compact form rides the 1040 px bar query");
assert.match(narrow[2], /\.cv-tab-est \.cv-est-long \{ position: absolute; width: 1px; height: 1px;[^}]*clip: rect\(0 0 0 0\)/);
assert.match(narrow[2], /\.cv-tab-est \.cv-est-short \{ display: inline; $/);
assert.doesNotMatch(narrow[2], /\.cv-est-long \{[^}]*display: none/);
// the 1024 px viewport's bar (1024 less the 64 px rail) is inside that query; 1280's (1216) is not
assert.ok(1024 - 64 <= 1040 && 1280 - 64 > 1040);
// below 900 px the amount column goes altogether (unchanged)
assert.match(css, /@container cvbar \(max-width: 900px\)[^\n]*\n[^\n]*\.cv-tab-est \.cv-est-amt \{ display: none; \}/);
console.log("estimate tab: at 1024 px it keeps the money");
