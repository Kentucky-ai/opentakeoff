// A toast with an action (the canvas's "Deleted X. Undo") must not move after it appears (final walk 2026-12-15: the
// Undo did not respond within 1.5 s after a delete). The slide-in moved the button for the whole animation, so a click
// aimed at it right after the delete missed or waited; the action toast only fades in, and keeps the same box.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../frontend/src/styles/feedback.css", import.meta.url), "utf8");
const toaster = readFileSync(new URL("../frontend/src/components/Toaster.jsx", import.meta.url), "utf8");
const frames = (name) => (css.match(new RegExp(`@keyframes ${name}\\s*\\{([^@]*?)\\}\\s*\\}`)) || [])[1] || "";

assert.match(toaster, /className="ot-toast-act"/, "the action is a direct child button of the toast");
const rule = css.match(/\.ot-toast:has\(>\s*\.ot-toast-act\)\s*\{([^}]*)\}/);
assert.ok(rule, "a toast with an action has its own entrance");
const name = (rule[1].match(/animation(?:-name)?:\s*([\w-]+)/) || [])[1];
assert.ok(name, "it names its animation");
const body = frames(name);
assert.ok(body, `@keyframes ${name} exists`);
assert.ok(!/transform|translate|scale|top|bottom|margin/.test(body), `the action toast's entrance moves nothing: ${body}`);
assert.match(body, /opacity/, "it still fades in");
// the plain toast keeps its slide (design unchanged for toasts without an action)
assert.match(frames("ot-toast-in"), /translateY/);
// the click handler runs the action at once: no await, no timer before it
const click = toaster.match(/onClick=\{\(\) => \{([^}]*)\}\}>\s*\{t\.action\.label\}/);
assert.ok(click && /t\.action\.onClick\?\.\(\)/.test(click[1]) && !/await|setTimeout|then\(/.test(click[1]), "the action runs synchronously in the click");
console.log("toast action still: ok");
