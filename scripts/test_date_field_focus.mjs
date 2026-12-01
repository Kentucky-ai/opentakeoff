// A date field's calendar button is its own Tab stop; the field shows the focus ring while it has focus
// (frontend/src/styles/ui.css; keyboard check 2026-11-21: the new-project form's Bid due showed no focus there).
import assert from "node:assert/strict";
import fs from "node:fs";
const css = fs.readFileSync(new URL("../frontend/src/styles/ui.css", import.meta.url), "utf8");
assert.match(css, /\.ot-input:focus-within\s*\{[^}]*box-shadow:\s*var\(--ring\)/);
assert.match(css, /\.ot-input::-webkit-calendar-picker-indicator:focus-visible\s*\{[^}]*outline:\s*2px solid/);
console.log("date field focus ok");
