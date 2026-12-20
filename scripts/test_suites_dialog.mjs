// "Manage trades & suites" (the canvas status bar's Trade picker, last entry) opened an unstyled wide panel at the
// bottom-left (live test 2026-12-15). It opens as the app's dialog: the scrim and card of styles/feedback.css (.ot-dialog,
// as lib/dialogs.js's DialogHost and Purchase setup use), a title, aria-modal, focus moved in and kept there, Escape or a
// click outside closes it, and the form inside it unchanged.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const sw = read("components/WorkPackageSwitcher.jsx");
const css = read("styles/feedback.css");
const host = read("components/DialogHost.jsx");

// the app's dialog, as DialogHost renders it
assert.match(host, /<div className="ot-dialog-scrim" onMouseDown=/);
assert.match(host, /className="ot-dialog" role="dialog" aria-modal="true"/);
assert.match(css, /\.ot-dialog-scrim \{\n\s+position: fixed; inset: 0; z-index: 1300; background: var\(--scrim\);\n\s+display: flex; align-items: center; justify-content: center;/,
  "the scrim centres its card");

const portal = sw.slice(sw.indexOf("compact ? createPortal("), sw.indexOf("document.body)", sw.indexOf("compact ? createPortal(")));
assert.ok(portal.length > 0, "the compact picker's dialog");
assert.match(portal, /<div className="ot-dialog-scrim" data-suites-dialog="" onMouseDown=\{event => \{ if \(event\.target === event\.currentTarget\) setSuiteMenu\(false\); \}\}>/,
  "the scrim, and a click outside closes it");
assert.match(portal, /<div ref=\{box\} className="ot-dialog" role="dialog" aria-modal="true" aria-label=\{tx\("Project suites"\)\} aria-labelledby="wps-suites-title" onKeyDown=\{trapTab\}/);
assert.match(portal, /<h2 id="wps-suites-title" className="ot-dialog-title">\{tx\("Project suites"\)\}<\/h2>/, "a title in the dialog's style");
assert.match(portal, /\{suiteControls\(\)\}/, "the same suites and Add work package form");
assert.match(portal, /<div className="ot-dialog-actions"><button type="button" className="ot-btn" onClick=\{\(\) => setSuiteMenu\(false\)\}>\{tx\("Close suites"\)\}<\/button><\/div>/,
  "Close suites as the dialog's action button");
// the hand-placed panel is gone: no absolute box pinned to the bottom-left
assert.doesNotMatch(sw, /position:'absolute',bottom:36,left:16/);
assert.doesNotMatch(portal, /style=\{\{position:'fixed',inset:0/);
// focus: moved in on open, kept in by Tab, back where it was on close; Escape closes
assert.match(sw, /box\.current\?\.querySelector\('button:not\(:disabled\), input, select'\)\?\.focus\(\);/);
assert.match(sw, /return \(\) => \{ window\.removeEventListener\('keydown', close\); back\.current\?\.focus\?\.\(\); back\.current = null; \};/);
assert.match(sw, /const close = event => \{ if \(event\.key === 'Escape'\) setSuiteMenu\(false\); \};/);
assert.match(sw, /if \(event\.shiftKey && i <= 0\) \{ event\.preventDefault\(\); f\[f\.length - 1\]\.focus\(\); \}/);
// the form's fields read as the dialog's fields; the form itself is as it was
for (const label of ["Package name", "Trade", "Responsibility"]) assert.match(sw, new RegExp(`<label className="ot-dialog-field">\\{tx\\("${label}"\\)\\}`));
assert.match(sw, /<form aria-label=\{tx\("Add work package"\)\} style=\{\{display:'grid',gap:8,marginTop:12,minWidth:260\}\}/);
assert.match(sw, /\{tx\("Manage trades & suites…"\)\}/, "opened from the picker's last entry");
console.log("suites dialog: the app's dialog, centred, modal, focus kept");
