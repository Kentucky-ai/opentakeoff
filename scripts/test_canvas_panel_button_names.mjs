// The canvas's Markups list and Zone check panels: every icon-only button (its text a single glyph such as ×, ✎ or 🗑)
// has an aria-label, so a screen reader names it ("Close markups list", not "×"). Integration 2026-11-20: the Markups
// list's close button was a bare "×", which also made it hard to target in the e2e journey.
import assert from "node:assert/strict";
import fs from "node:fs";

const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const block = (start, length) => { const i = src.indexOf(start); assert.ok(i >= 0, `found ${start}`); return src.slice(i, i + length); };
const panels = { "Markups list": block('className="cv-markup-panel"', 14000), "Zone check": block("{/* zone check results", 3000) };
let checked = 0;
for (const [name, text] of Object.entries(panels)) {
  for (const m of text.matchAll(/>\s*([^<>{}\p{L}\p{N}\s]{1,3})\s*<\/button>/gu)) {
    const open = text.lastIndexOf("<button", m.index);
    assert.ok(open >= 0, `${name}: a button opens before "${m[1]}"`);
    checked++;
    assert.match(text.slice(open, m.index), /aria-label=\{tx\("[^"\)\}]+"/, `${name}: the "${m[1]}" button has no aria-label`);
  }
}
assert.ok(checked >= 4, `found the panels' icon buttons (${checked})`);
console.log(`canvas panel buttons: ${checked} icon-only buttons, each with an aria-label`);
