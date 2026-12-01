// The Takeoffs panel's waste % boxes have accessible names (concrete trade check 2026-11-21: the primary material's waste
// box sat beside a "waste" span with no label, so a screen reader and a test both read an unnamed number box).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/components/TakeoffsPanel.jsx", import.meta.url), "utf8");
// raw inputs name themselves; plumbing's WasteInput (used for the finish and row boxes since the trade merges) takes a
// label it renders as its input's aria-label
const inputs = [...src.matchAll(/<input\b[^>]*?(waste_pct|bulkWaste|finish-waste-pct)[^>]*>/gs)].map((m) => m[0]);
const boxes = [...src.matchAll(/<WasteInput\b[^>]*>/gs)].map((m) => m[0]);
assert.ok(inputs.length + boxes.length >= 3, `found the waste inputs (${inputs.length} + ${boxes.length})`);
for (const tag of inputs) assert.match(tag, /aria-label=/, `a waste % input has an accessible name: ${tag.slice(0, 80)}`);
for (const tag of boxes) assert.match(tag, /\blabel=\{?(["`]|tx\()/, `a WasteInput has a label: ${tag.slice(0, 80)}`);
assert.match(src, /export function WasteInput\(\{ name, label, saved, onSave, width \}\)[\s\S]{0,1200}aria-label=\{label\}/);
console.log(`waste inputs labelled: ${inputs.length}`);
