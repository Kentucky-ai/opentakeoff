// Retest G9: Esc did not close Addenda or the Questions popover on the canvas. Addenda had no Escape at all; Questions'
// listener was keyed on its onClose prop, a new function each canvas render, so a render during the Escape's own dispatch
// removed and re-added it, and a listener added mid-dispatch is not called (checked in the app with Playwright: a real Esc
// left the popover open, a synthetic one closed it). Both now keep one listener per opening and read onClose from a ref.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/components/${p}`, import.meta.url), "utf8");
const qp = read("CanvasQuestionsPanel.jsx");
const anchor = qp.slice(qp.indexOf("export function useDropAnchor("), qp.indexOf("export default function CanvasQuestionsPanel("));
assert.match(anchor, /const closeRef = useRef\(onClose\);\s*closeRef\.current = onClose;/);
assert.match(anchor, /e\.key === "Escape" && !e\.target\.closest\?\.\("input, textarea, select"\)\) closeRef\.current\?\.\(\)/);
assert.match(anchor, /window\.addEventListener\("keydown", key\);[^]*?\}, \[open\]\);/, "registered per opening, not per onClose");
assert.doesNotMatch(anchor, /\[open, onClose\]/);

const ad = read("AddendaPanel.jsx");
assert.match(ad, /const closeRef = useRef\(onClose\);\s*closeRef\.current = onClose;/);
assert.match(ad, /if \(embedded\) return undefined;/, "the Documents page's block has no Close, so no Escape");
assert.match(ad, /if \(e\.key !== "Escape" \|\| e\.defaultPrevented\) return;/);
assert.match(ad, /closest\?\.\("input, textarea, select, \[contenteditable='true'\], \[role=dialog\]"\)\) return;/, "typing, or a dialog of its own, keeps it");
assert.match(ad, /window\.addEventListener\("keydown", key\);\s*return \(\) => window\.removeEventListener\("keydown", key\);\s*\}, \[embedded\]\);/);
console.log("Esc closes Addenda and Questions: ok");
