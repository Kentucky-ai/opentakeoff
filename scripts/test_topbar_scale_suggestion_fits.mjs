// The canvas top bar at 1000 and 1100 px (live check on 7cb01c5b9): on a sheet whose printed scale was read but not set
// (the scale chip offers "Use 1/8" = 1'-0"") and whose title block gave no name ("Name it"), the centre pill held more
// than its fixed width. The sheet switch shrank to nothing but its "Name it" button kept its whole width (flex: none) and
// ran under the scale chip: 64 px of "Name it" covered at 1000 and 1100 px in English, more in German ("Benennen" under
// "Verwenden"). Shrink only, nothing moves: below a 1240 px bar the sheet's ‹ › step out while the chip offers a scale
// (the name's menu, Sheets and Page Up / Down still switch, as below 900 px), and "Name it" gives way before the chip,
// ending in "…" with its title kept. Checked in a browser at 1000, 1100 and 1366 (deviceScaleFactor 1), English, Polish
// and German: no top-bar control overlaps another and the bell stays inside the window.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const block = (head) => {
  const at = css.indexOf(head);
  assert.ok(at >= 0, `missing: ${head}`);
  return css.slice(at, css.indexOf("\n}\n", at));
};
const band = block("@media (min-width: 1000px) and (max-width: 1500px) {");
assert.match(band, /\.cv-center-pill \.cv-sheet-nameit \{ flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;/,
  "Name it gives way inside the pill instead of running under the scale chip");
const q = block("@container cvbar (max-width: 1240px) {\n  /* a scale offered");
assert.match(q, /\.cv-center-pill:has\(\.cv-scale-chip\[data-suggest\]\) \.cv-sheet-switch > \.ot-icon-btn \{ display: none; \}/,
  "the sheet's ‹ › step out while the chip offers a scale");
// the rules come after the pill's own (the later rule wins at the same specificity)
assert.ok(css.indexOf("flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;") > css.indexOf(".cv-center-pill .cv-sheet-nameit { align-self: center;"));
const sw = readFileSync(new URL("../frontend/src/components/SheetSwitcher.jsx", import.meta.url), "utf8");
assert.match(sw, /cv-sheet-nameit" onClick=\{.*?\} title=\{tx\("This page has no title-block name/, "Name it keeps its whole words in its title");
console.log("top bar scale suggestion fits: ok");
