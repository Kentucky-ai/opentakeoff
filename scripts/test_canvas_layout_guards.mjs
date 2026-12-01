// Two canvas layout guards (browser-checked in the sweep: fit at 1440x900 left the sheet's right edge under the dock; the
// locked "From schedule" tile's "Needs Plan Indexer" line ran into the tray edge). Source checks, since both live in a
// component and a stylesheet. Run: node scripts/test_canvas_layout_guards.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "latin1");
const canvas = read("pages/TakeoffCanvas.jsx");
const fit = canvas.slice(canvas.indexOf("function fitToView"), canvas.indexOf("const lastFitRef"));
assert(fit.length > 100, "found fitToView");
assert(/\.cv-dock/.test(fit), "fit reads the dock's position");
assert(/availW/.test(fit) && !/\(r\.width - 40\) \/ w/.test(fit), "fit's width leaves the dock's room");
const css = read("styles/canvas.css");
assert(/\.cv-pal-items:has\(\[data-locked\]\)\s*\{[^}]*minmax\(48px, auto\)/.test(css), "a tray row holding a locked tile grows to fit its note");
assert(/\[data-locked\]\s*\.cv-pal-lock\s*\{[^}]*white-space:\s*normal/.test(css), "the locked note wraps inside its tile");
console.log("canvas layout guards: ok");
