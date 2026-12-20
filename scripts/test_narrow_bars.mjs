// Retest G6: at 800 px the canvas's top bar was 106 px wider than its room (measured in the app: 842 px of content in
// 736 px), so the language and notification buttons were off screen, and below 900 px of bar the Estimate tab dropped its
// total; the Projects list at 760 px and under hid each row's Archive / Restore and broke Canvas / Estimate one letter per
// line in a 112 px column. Measured again with the rules below (Playwright, 800 x 700, a $123,456 total in the tab):
// 736 px of content in 736 px, the bell's right edge at 792 px; the list keeps both buttons on one line and the archive
// button.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const canvas = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const narrow = /@container cvbar \(max-width: 900px\) \{\n  \.cv-root \[data-topbar\] \.cv-bar-rule, \.cv-root \[data-topbar\] \.cv-back-ic \{ display: none; \}([^]*?)\n\}/.exec(canvas);
assert.ok(narrow, "the narrow-bar block");
const rules = narrow[0];
assert.match(rules, /\.ot-lang-code \{ display: none; \}/, "the globe alone");
assert.match(rules, /\[data-bar-end\] \.cv-menu-face > :not\(:first-child\) \{ display: none !important; \}/, "⋯ without its chevron");
assert.match(rules, /\.cv-tab-est:is\(\[data-state="total"\], \[data-state="draft"\]\) \.cv-est-amt \{ display: flex;/, "the total stays");
assert.match(rules, /\.cv-tab-est:is\(\[data-state="total"\], \[data-state="draft"\]\) \.cv-est-short \{ display: inline; \}/, "as the amount alone");
assert.match(canvas, /@media \(max-width: 960px\) \{ \.cv-root \[data-topbar\]\.cv-topbar \{ column-gap: 8px; padding: 0 8px !important; \} \}/);
// it comes after the 900 px block that hid the amount, so it wins
assert.ok(canvas.indexOf(rules) > canvas.indexOf(".cv-root [data-topbar] .cv-tab-est .cv-est-amt { display: none; }"));

const platform = readFileSync(new URL("../frontend/src/styles/platform.css", import.meta.url), "utf8");
assert.doesNotMatch(platform, /\.pf-next-group \.pf-row-act \{ display: none; \}/, "Archive / Restore stays on a narrow list");
assert.match(platform, /@media \(max-width: 760px\) \{\n  \.pf-projects\.pf-sheet \.set-table col:last-child \{ width: 204px !important; \}\n  \.pf-projects \.pf-next-label \{ overflow-wrap: normal; word-break: normal; hyphens: manual; \}/);
assert.match(platform, /@media \(max-width: 480px\) \{\n  \.pf-projects\.pf-sheet \.set-table col:last-child \{ width: 132px !important; \}\n  \.pf-projects \.pf-next-group \.pf-next:not\(\.ot-btn-primary\) \{ display: none; \}/);
console.log("narrow bars: ok");
