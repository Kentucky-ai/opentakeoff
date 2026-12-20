// Retest G14: the 0 (Fit sheet) shortcut did nothing on a fresh canvas and after every sheet change, while the Fit button
// worked. The tool-shortcut keydown handler closed over a fitView from a render where stage.w was 0 (or the last sheet's
// size): it is re-bound on its own deps, never on the stage size. It now calls the newest fit through fitViewRef. Checked in
// the app with Playwright: zoom in three steps, press 0; before, the transform stayed zoomed; after, it is the fit again.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(src, /if \(e\.key === "0"\) \{ e\.preventDefault\(\); fitViewRef\.current\?\.\(\); return; \}/);
assert.doesNotMatch(src, /if \(e\.key === "0"\) \{ e\.preventDefault\(\); fitView\(\); return; \}/);
assert.match(src, /const fitView = \(\) => \{ if \(stage\.w\) fitToView\(stage\.w, stage\.h\); \};\s*fitViewRef\.current = fitView;/, "the ref is the newest fit, every render");
console.log("fit key on a fresh canvas: ok");
