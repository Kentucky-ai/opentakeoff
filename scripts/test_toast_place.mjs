// The canvas's toasts sit above what occupies the bottom of the drawing under them (lib/toastPlace.js). Live test r30
// (item 17a): the Symbol count's "13 found" toast covered the new count's name input ("Count as" › New count…, in the
// review panel at the right, which reaches into the toasts' band below about 1400 px).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { TOAST_AVOID, toastBottom } from "../frontend/src/lib/toastPlace.js";

const W = 1280, H = 800;
const box = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });

assert.equal(toastBottom([], W, H), 40, "nothing under it: the toasts' own spot");
// the Symbol count's name row, low in the review panel at the right (right: 92 px, 320 px wide)
const nameRow = box(W - 92 - 320 + 12, 560, 296, 56);
const bottom = toastBottom([nameRow], W, H);
assert.ok(H - bottom <= nameRow.top, `the toast's bottom (${H - bottom}px from the top) is above the name row (${nameRow.top})`);
// out of the band (a wide window) or high up the window: left alone
assert.equal(toastBottom([box(1700, 560, 296, 56)], 2200, H), 40);
assert.equal(toastBottom([box(W - 400, 100, 296, 56)], W, H), 40);
assert.ok(TOAST_AVOID.split(",").map((s) => s.trim()).includes("[data-sweep-target]"), "the name row is avoided");
assert.ok(TOAST_AVOID.includes("[data-bottom-bar]") && TOAST_AVOID.includes(".rv-card"), "what was avoided before still is");

const panel = readFileSync(new URL("../frontend/src/components/SweepReviewPanel.jsx", import.meta.url), "utf8");
assert.match(panel, /<div data-sweep-target /, "the name row carries the attribute");
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.match(canvas, /document\.querySelectorAll\(TOAST_AVOID\)/);
assert.match(canvas, /toastBottom\(rects, window\.innerWidth, window\.innerHeight\)/);
console.log("toast place: ok");

// Retest I2: the "Pasted" toast covered the double-count card's "Keep both" / "Trim mine" (CanvasQualityLayer's
// [data-qq-warn], docked in the float zone at the bottom right: right 16 px, 372 px wide, bottom 76 px).
assert.ok(TOAST_AVOID.split(",").map((s) => s.trim()).includes("[data-qq-warn]"), "the overlap card is avoided");
const qq = readFileSync(new URL("../frontend/src/components/CanvasQualityLayer.jsx", import.meta.url), "utf8");
assert.match(qq, /className=\{`qq-card[^`]*`\} data-qq-warn=""/, "the overlap card carries the attribute");
const warnCard = box(W - 16 - 372, H - 76 - 150, 372, 150);
const over = toastBottom([warnCard], W, H);
assert.ok(H - over <= warnCard.top, `the toast's bottom (${H - over}px from the top) is above the overlap card (${warnCard.top})`);
// the Cut toolbar: each key stays with its word ("stop" wrapped alone)
assert.match(canvas, /<span className="cv-cut-key"><kbd className="cv-kbd">\{tx\("Esc"\)\}<\/kbd><span className="cv-draw-mut">\{tx\("stop"\)\}<\/span><\/span>/);
const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
assert.match(css, /\.cv-cut-key \{[^}]*white-space: nowrap;/);
console.log("toast place: the overlap card, and the Cut toolbar's keys: ok");
