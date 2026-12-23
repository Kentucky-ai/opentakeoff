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
// Scope (live 2026-12-14): an empty band opened mid-panel (the grid's stretching row fell on "Other trades in the set"),
// the trade tabs ran past the column's edge, and with the Assistant docked the drawing was left ~580 px wide
const panels = read("styles/canvasPanels.css");
assert(/\.qp\.sp\s*\{[^}]*flex-direction:\s*column/.test(panels) && /\.qp\.sp > \.qp-body\s*\{[^}]*flex:\s*1 1 auto[^}]*min-height:\s*0/.test(panels),
  "only Scope's list stretches");
assert(/\.qp\.sp \.sp-trades\s*\{[^}]*flex-wrap:\s*wrap/.test(panels), "every trade tab stays in view");
assert(/SCOPE_COL_W = "clamp\(236px, calc\(100vw - var\(--assistant-w, 0px\)/.test(canvas) && /width: scopeSide \? SCOPE_COL_W : condW/.test(canvas),
  "the Scope column narrows while the Assistant is docked");
const placed = read("lib/canvasPanels.js");
assert(/panelBarLeft\(a\)/.test(placed.slice(placed.indexOf("export function assistantRect"))), "the floating Assistant opens left of the panel bar");
console.log("canvas layout guards: ok");
