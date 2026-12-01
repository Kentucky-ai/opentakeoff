// The scale cards' "this sheet prints N scales" hint (Pass 2 siding): shown when the Plan Indexer's scale read finds
// several distinct scales on one sheet, in the Set-the-scale card and the Viewport-scale card; absent for one or none.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const cache = path.join(root, "frontend/node_modules/.cache");   // inside frontend/ so react and react-dom resolve
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "scale-cards-"));
const entry = path.join(dir, "entry.jsx");
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { PrintedScalesHint, ScaleSetCard, ViewportCard } from ${JSON.stringify(path.join(root, "frontend/src/components/ScaleCards.jsx"))};
export const hint = (scales) => renderToStaticMarkup(createElement(PrintedScalesHint, { scales }));
export const setCard = (props) => renderToStaticMarkup(createElement(ScaleSetCard, { sheetName: "A-202", standard: [], onClose() {}, ...props }));
export const vpCard = (props) => renderToStaticMarkup(createElement(ViewportCard, { stage: "box", units: "imperial", standard: [], onName() {}, onCancel() {}, ...props }));
`);
execFileSync(path.join(root, "frontend/node_modules/.bin/rolldown"), [entry, "-f", "esm", "-o", path.join(dir, "out.mjs")], { cwd: path.join(root, "frontend"), stdio: "pipe" });
const { hint, setCard, vpCard } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
const three = ['1/8" = 1\'-0"', '3/16" = 1\'-0"', '1/4" = 1\'-0"'];
assert.match(hint(three), /data-printed-scales="3"/);
assert.match(hint(three), /prints 3 scales: 1\/8&quot; = 1&#x27;-0&quot;, 3\/16/);
assert.match(hint(three), /Viewport scale/);
for (const none of [undefined, [], ['1/8" = 1\'-0"']]) assert.equal(hint(none), "");
assert.match(setCard({ printedScales: three }), /data-printed-scales="3"/);
assert.doesNotMatch(setCard({}), /data-printed-scales/);
assert.match(vpCard({ printedScales: three }), /data-printed-scales="3"/);
assert.doesNotMatch(vpCard({}), /data-printed-scales/);
fs.rmSync(dir, { recursive: true, force: true });
console.log("scale cards: the printed-scales hint shows for 2+ scales in both cards, never for 0 or 1");
process.exit(0);   // react-dom/server leaves a handle open
