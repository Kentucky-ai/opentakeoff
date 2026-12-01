// The row that carries Reference and Layers must render with ONE sheet open (sweep-04): it used to appear only with a
// second tab, so a schedule could not be kept beside the plan until another sheet was opened first. The tab chips alone
// wait for a second tab.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const src = readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'utf8');
const at = src.indexOf('<div data-sheet-row className="cv-sheet-row"');
assert(at > 0, 'the sheet row is where this test looks');
const gate = src.slice(Math.max(0, at - 160), at);
assert(/\{!focusMode && \(\s*$/.test(gate), 'the sheet row is shown whenever focus mode is off, not only with several tabs');
assert(!/openTabs\.length > 1[^\n]*&& !focusMode && \(\s*$/.test(gate), 'the row is not gated on a second tab');
const after = src.slice(at, at + 900);
assert(/\(openTabs\.length > 1 \|\| sheetGroup\.length > 0 \|\| lastGroup\.length >= 2\) && openTabs\.map/.test(after), 'only the tab chips wait for a second tab');
assert(src.includes('data-split-toggle') && src.includes('data-layers-toggle'), 'Reference and Layers buttons live in that row');
console.log('Canvas sheet row: passed');
