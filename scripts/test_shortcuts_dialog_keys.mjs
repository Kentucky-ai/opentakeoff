// Retest G15: + / - zoomed the canvas behind the open Keyboard shortcuts dialog, toasts sat over that modal, and with the
// single-key shortcuts switched off "?" was off too, though the shortcuts list is where they are switched back on.
// Checked in the app with Playwright: with the list open, + and = leave the view as it was; the toaster sits under its
// scrim; with single keys off, ? still opens the list.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { blocksKey } from "../frontend/src/lib/singleKeys.js";

const key = (k, extra = {}) => ({ key: k, target: { tagName: "DIV", getAttribute: () => "" }, ...extra });
assert.equal(blocksKey(key("?"), false), false, "? opens the list even with single keys off");
assert.equal(blocksKey(key("a"), false), true, "other bare keys stay off");
assert.equal(blocksKey(key("+"), false), true);
assert.equal(blocksKey(key("a"), true), false);

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /const inModal = \(e\) => !!e\?\.target\?\.closest\?\.\('\[role="dialog"\]\[aria-modal="true"\]'\);/);
const tools = canvas.slice(canvas.indexOf("// Single-letter tool shortcuts"), canvas.indexOf('if (e.key === "0")'));
assert.match(tools, /if \(pageCovers\(\) \|\| inModal\(e\)\) return;/, "the zoom and tool keys leave a modal alone");
assert.match(canvas, /if \(pageCovers\(\) \|\| inModal\(e\)\) return;\s*if \(e\.target\.tagName === "INPUT"[^\n]*\n\s*const n = parseInt\(e\.key, 10\);/, "1-9 too");
const overlay = readFileSync(new URL("../frontend/src/components/ShortcutsOverlay.jsx", import.meta.url), "utf8");
assert.match(overlay, /role="dialog" aria-modal="true"/, "the list is a modal dialog, so inModal sees it");
const css = readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
assert.match(css, /body:has\(\.cv-keys-overlay\) \.ot-toaster \{ z-index: 999; \}/, "under the overlay's scrim (1000)");
console.log("shortcuts dialog keys: ok");
