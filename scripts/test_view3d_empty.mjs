// The 3D view with nothing measured on the sheet showed a blank dark viewport (live test r30, item 17b). It now says
// what to do there, with the canvas's own empty-state look (styles/canvas.css .cv-state), and never takes the pointer.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const view = readFileSync(new URL("../frontend/src/components/View3D.jsx", import.meta.url), "utf8");
const at = view.indexOf("data-view3d-empty");
assert.ok(at > 0, "the viewport has an empty state");
const block = view.slice(view.lastIndexOf("{scene && !built.error", at), view.indexOf("</div>\n        )}", at));
const attrs = view.slice(at, view.indexOf(">", at));
assert.match(block, /\{scene && !built\.error && !legend\.length && !trimLegend\.length && \(/, "only when nothing is built");
assert.match(block, /className="cv-state"/, "the existing empty-state style");
assert.match(block, /pointerEvents: "none"/, "orbiting still works through it");
assert.match(block, /tx\("Nothing to build in 3D yet"\)/);
assert.match(block, /tx\("Measure floors, walls or ceilings on this sheet, and they are built here\."\)/);
assert.ok(view.indexOf("data-view3d-empty") < view.indexOf("data-pick-chip"), "inside the drawing area, before the pick chip");
const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
assert.match(css, /\.cv-state \{ position: absolute; inset: 0; display: flex;/);
// Retest I3: white text on the near-white viewport (setClearColor 0xf4f5f7) was unreadable. The words sit on a card in
// the theme's paper and ink tokens, so they read in either theme; no hard-coded white is left.
assert.match(view, /renderer\.setClearColor\(0xf4f5f7, 1\)/, "the viewport's real background is near-white");
assert.doesNotMatch(block, /#fff|rgba\(255, ?255, ?255/, "no white text");
assert.doesNotMatch(attrs, /color:/, "the overlay itself keeps .cv-state's token colours");
assert.match(block, /background: "var\(--paper-bright\)", color: "var\(--ink-muted\)"/, "a token card behind the words");
assert.match(block, /<b style=\{\{ color: "var\(--ink\)" \}\}>/, "the heading in ink");
console.log("3D empty state: ok");
