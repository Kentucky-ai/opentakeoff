// lib/singleKeys.js: which key presses the "single-key shortcuts" switch turns off (WCAG 2.1.4).
import assert from "node:assert/strict";
import { blocksKey } from "../frontend/src/lib/singleKeys.js";

const k = (key, extra = {}, tag = "DIV") => ({ key, ctrlKey: false, metaKey: false, altKey: false, target: { tagName: tag, isContentEditable: false, getAttribute: () => null }, ...extra });
assert.equal(blocksKey(k("a"), true), false);                // on: nothing is blocked
for (const key of ["a", "L", "1", "+", "0", "q"]) assert.equal(blocksKey(k(key), false), true, key);
assert.equal(blocksKey(k("?"), false), false, "? still opens the shortcuts list, where the switch is (retest G15)");   // off: bare character keys are
for (const key of ["Enter", "Escape", "Tab", "Backspace", "Delete", "PageDown", "ArrowLeft", " "]) assert.equal(blocksKey(k(key), false), false, key);
assert.equal(blocksKey(k("z", { ctrlKey: true }), false), false);   // Ctrl/⌘ combinations are not character-key shortcuts
assert.equal(blocksKey(k("c", { metaKey: true }), false), false);
assert.equal(blocksKey(k("a", {}, "INPUT"), false), false);         // typing in a field is never blocked
assert.equal(blocksKey(k("a", {}, "TEXTAREA"), false), false);
assert.equal(blocksKey(k("a", { target: { tagName: "DIV", isContentEditable: true, getAttribute: () => null } }), false), false);
assert.equal(blocksKey(k("a", { target: { tagName: "DIV", isContentEditable: false, getAttribute: () => "combobox" } }), false), false);
console.log("single keys ok");
