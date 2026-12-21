// The canvas top bar from 1000 to 1500 px (W21): the left zone (back, project name, save line, Sheets), the centre and the
// right zone (⋯, language, bell) added up to more than the bar, and its right end ran off the screen (the bell clipped at
// 1366x768 once "Not priced" showed, the language button and the bell gone at 1200 and 1000). The left zone gives way
// first there: name and save line end in "…", never below the back and Sheets buttons. Checked in a browser at 1366, 1200,
// 1000, 900 and 800 (bell and language button inside the window); this keeps the rules in place.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const block = (head) => {
  const at = css.indexOf(head);
  assert.ok(at >= 0, `missing: ${head}`);
  return css.slice(at, css.indexOf("\n}\n", at));
};
const band = block("@media (min-width: 1000px) and (max-width: 1500px) {");
assert.match(band, /\.cv-topbar \{ grid-template-columns: minmax\(150px, max-content\) auto minmax\(max-content, 1fr\); \}/,
  "the left column shrinks to what is left, the right column keeps its own width");
assert.match(band, /\.cv-bar-side\[data-side="left"\] \{ min-width: 0; overflow: hidden; \}/);
const shrink = block("@media (min-width: 481px) and (max-width: 1500px) {");
assert.match(shrink, /\.cv-bar-side\[data-side="left"\] > :not\(\.cv-bar-project\) \{ flex-shrink: 0; \}/, "back and Sheets keep their width");
// the name (plain text since 2026-12-21) ends in "…" in the room left; the canvas tools go to their icons to give it room
assert.match(shrink, /\.cv-bar-project > \.cv-project-name \{ flex: 0 1 auto; min-width: 0; \}/);
assert.match(band, /\.cv-topbar-tools \.cv-tool-word \{ display: none; \}/, "Questions, Scope, Reference and Layers go to icons");
assert.match(shrink, /\.cv-bar-project > \[data-save-status\] \{ min-width: 0; flex: 0 4 auto; \}/, "the save line gives way before the name");
const narrow = block("@media (min-width: 481px) and (max-width: 1250px) {");
assert.match(narrow, /\[data-save-status\]:not\(:has\(button\)\) \{ display: none !important; \}/, "a save line with a button stays");
// the band's rule comes after the base grid rule it overrides
assert.ok(css.indexOf("minmax(150px, max-content)") > css.indexOf("grid-template-columns: minmax(max-content, 1fr) auto minmax(max-content, 1fr)"));
console.log("top bar right end fits: ok");
