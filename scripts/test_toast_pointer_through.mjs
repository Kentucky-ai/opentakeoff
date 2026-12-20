// Toasts swallowed drawing clicks (time-to-value round 4, item 2). The bottom toast ("Use this scale on the other 3
// sheets…", "Deleted 1 shape") sat over the plans at about y 746–792 of a 1440×900 window and took every click on its
// box: a room drawn with a corner under it came out a triangle. Only what a toast offers takes the pointer now (its
// buttons and the words of its message); the stack, the toast's box, its padding and icon pass a click through to the
// plans. The Undo toast's own contract (test_toast_action_still.mjs, lib/toast.js placeToast) is unchanged.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const root = new URL("../frontend/src/", import.meta.url).pathname;
const read = (p) => readFileSync(join(root, p), "utf8");
const css = read("styles/feedback.css");
const toaster = read("components/Toaster.jsx");
let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

// the declarations of the rule whose selector list is exactly `selector` (whitespace-insensitive)
const rule = (text, selector) => {
  const want = selector.replace(/\s+/g, " ").trim();
  for (const m of text.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (m[1].replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s+/g, " ").trim() === want) return m[2];
  }
  return null;
};
const pe = (decls) => (String(decls || "").match(/pointer-events:\s*([\w-]+)/) || [])[1] || null;

t("the stack and each toast's box let a click through", () => {
  assert.equal(pe(rule(css, ".ot-toaster")), "none");
  assert.equal(pe(rule(css, ".ot-toast")), "none", "the toast's padding, icon and empty space are not a target");
});

t("only its buttons take the pointer; the message words let a click through", () => {
  assert.equal(pe(rule(css, ".ot-toast-act, .ot-toast-x")), "auto");
  assert.doesNotMatch(css, /\.ot-toast-msg[^{]*\{[^}]*pointer-events:\s*auto/, "the message words pass a click through");
  assert.match(toaster, /<div className="ot-toast-msg"><span>\{t\.message\}<\/span><\/div>/, "the words are an inline box of their own");
  assert.match(toaster, /<button type="button" className="ot-toast-act"/);
  assert.match(toaster, /<button type="button" className="ot-toast-x"/);
});

t("no other stylesheet gives a toast's box back the pointer", () => {
  const files = [];
  const walk = (dir) => { for (const n of readdirSync(dir)) { const p = join(dir, n); if (statSync(p).isDirectory()) walk(p); else if (p.endsWith(".css")) files.push(p); } };
  walk(root);
  for (const f of files) {
    const text = readFileSync(f, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const m of text.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      if (pe(m[2]) !== "auto" || !/\.ot-toast(er)?\b(?![-\w])/.test(m[1])) continue;
      assert.fail(`${f.slice(root.length)}: "${m[1].trim()}" sets pointer-events: auto on a toast's box`);
    }
  }
});

t("the Undo toast still arrives where it stays (its own entrance, its own button)", () => {
  assert.match(css, /\.ot-toast:has\(>\s*\.ot-toast-act\)\s*\{\s*animation-name:\s*ot-toast-fade;\s*\}/);
});

console.log(`\n${pass} passed`);
