// The canvas's Review suggestions panel (.rv-mode, right: 12px, z-index 10) sat under the upright panel bar (.cv-dock, 10px off
// the right edge, 64px buttons + 10px padding, z-index 45), hiding its quantity column (doors trade check 2026-11-21).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const canvas = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const dock = /\.cv-root \.cv-dock \{[^}]*right: calc\((\d+)px \+ var\(--cv-ref-right, 0px\)\)[^}]*\}/.exec(canvas);
assert.ok(dock, "the upright dock's right offset");
const btn = /\.cv-root \.cv-dock \.cv-dock-btn \{[^}]*width: (\d+)px/.exec(canvas);
const pad = /\.cv-root \.cv-dock \{[^}]*padding: (\d+)px/.exec(canvas);
const dockLeftEdge = Number(dock[1]) + Number(btn[1]) + 2 * Number(pad[1]);   // distance from the canvas's right edge
const rule = /\.cv-root:has\(\.cv-dock\) \.rv-mode \{\s*right: calc\((\d+)px \+ var\(--cv-ref-right, 0px\)\);\s*\}/.exec(canvas);
assert.ok(rule, "with a dock on the canvas, the review panel is placed by its own right offset");
assert.ok(Number(rule[1]) >= dockLeftEdge, `review panel right ${rule[1]}px clears the dock's left edge at ${dockLeftEdge}px`);
console.log(`review panel beside dock: ok (${rule[1]}px >= ${dockLeftEdge}px)`);
