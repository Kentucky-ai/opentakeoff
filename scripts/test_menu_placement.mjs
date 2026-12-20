// The Estimate's Export menu and line-selection bar stay on screen at 1440 x 900 (live test 2026-12-14 #33): the menu
// opens upward / lines up left when it would be cut (lib/menuPlacement.js); the bar floats inside the lines card and
// carries Delete on the inspector's own delete path.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { menuPlacement, visibleBounds } from "../frontend/src/lib/menuPlacement.js";

const rect = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
// as measured at 1440 x 900: Export at y 745 in the Bid total card (x 1037–1415), the 278 px menu drawn below it
const card = { top: 114, left: 1037, right: 1415, bottom: 900 };
const button = rect(1057, 745, 164, 36), menu = rect(989, 787, 232, 278);
const p = menuPlacement({ button, menu, bounds: card });
assert.equal(p.up, true, "no room below the Export button: the menu opens upward");
assert.equal(p.alignLeft, true, "the card would cut its left edge: left edges line up");
assert.equal(p.maxHeight, null, "it fits above, no inner scroll");
// a menu with room below opens down as before
assert.deepEqual(menuPlacement({ button: rect(900, 120, 40, 36), menu: rect(708, 162, 232, 300), bounds: { top: 0, left: 0, right: 1440, bottom: 900 } }),
  { up: false, alignLeft: false, maxHeight: null });
// no room either way: the bigger side, scrolling inside itself
const tight = menuPlacement({ button: rect(100, 200, 80, 36), menu: rect(0, 242, 232, 600), bounds: { top: 0, left: 0, right: 1440, bottom: 500 } });
assert.equal(tight.up, false); assert.equal(tight.alignLeft, false, "lining up left would not fit either (bounds start at 0)"); assert.ok(tight.maxHeight > 0 && tight.maxHeight < 600);
// visibleBounds narrows the viewport by clipping ancestors
const fakeWin = { innerWidth: 1440, innerHeight: 900, getComputedStyle: (n) => n.style };
const outer = { style: { overflowX: "visible", overflowY: "auto" }, getBoundingClientRect: () => rect(64, 52, 1376, 848), parentElement: null };
const cardEl = { style: { overflowX: "hidden", overflowY: "hidden" }, getBoundingClientRect: () => rect(1037, 114, 378, 900), parentElement: outer };
const plain = { style: { overflowX: "visible", overflowY: "visible" }, getBoundingClientRect: () => rect(0, 0, 1, 1), parentElement: cardEl };
assert.deepEqual(visibleBounds({ parentElement: plain }, fakeWin), { top: 114, left: 1037, right: 1415, bottom: 900 });

// wiring
const ws = readFileSync(new URL("../frontend/src/pages/project/Workspace.jsx", import.meta.url), "utf8");
assert.match(ws, /menuPlacement\(\{ button: b\.getBoundingClientRect\(\), menu: m\.getBoundingClientRect\(\), bounds: visibleBounds\(ref\.current\) \}\)/);
assert.match(ws, /data-up=\{place\?\.up \? "" : undefined\}/);
const css = readFileSync(new URL("../frontend/src/styles/project.css", import.meta.url), "utf8");
assert.match(css, /\.ot-more-menu\[data-up\] \{ top: auto; bottom: calc\(100% \+ 6px\); \}/);
assert.match(css, /\.ot-more-menu\[data-align="left"\] \{ right: auto; left: 0; \}/);
const wcss = readFileSync(new URL("../frontend/src/pages/project/workspace.css", import.meta.url), "utf8");
assert.match(wcss, /\.es2-main \{ position: relative; \}/, "the bar is placed against the lines card");
assert.match(wcss, /\.es2-main > \.eg-bulk\.set-glass \{ position: absolute;/, "and beats the glass's sticky placement");
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /data-testid="bulk-delete"/, "the selection bar has Delete");
const del = wb.slice(wb.indexOf("async function deleteChecked"), wb.indexOf("let gridRow"));
assert.match(del, /confirmDialog\(/, "one confirm for the batch");
assert.match(del, /await deleteAddon\(aid\)/, "the inspector's own delete path");
assert.match(del, /commitAddon\(aid, \{ with_labor: false \}\)/, "a selected labor part alone removes only the labor, as the inspector does");
console.log("menu placement + selection bar: ok");
