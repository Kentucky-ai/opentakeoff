// The project's page drawer (Proposal, Documents, ... sliding out over the Estimate) is a dialog: focus moves into it when it
// opens, Tab stays inside it, and Esc or Close hands focus back to what opened it, the Proposal button (live test
// 2026-12-15: focus never moved in, Tab walked the Estimate behind it, and after Esc focus sat on a background money button).
// It reuses the app's one modal-focus helper (lib/modalFocus.js), which acts on every visible aria-modal dialog.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { focusLeftWith, nextFocus } from "../frontend/src/lib/modalFocus.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const pd = read("pages/ProjectDetail.jsx");
const mf = read("lib/modalFocus.js");
const insp = read("components/set/Inspector.jsx");

// the drawer is modal while it is out, so lib/modalFocus.js takes it on
const drawer = pd.slice(pd.indexOf('<aside className="pcw-drawer"'), pd.indexOf("<header", pd.indexOf('<aside className="pcw-drawer"')));
assert.match(drawer, /role="dialog" aria-modal=\{sheet && base === "estimate" \? "true" : "false"\}/, "modal while it is out");
assert.doesNotMatch(drawer, /aria-modal="false"/);
assert.match(pd, /<div className="pcw-veil" aria-hidden="true" onClick=\{closeSheet\}/, "the veil behind it still closes it");
// its own Esc still closes it (the drawer being modal must not count as "another dialog is up")
assert.match(pd, /document\.querySelector\("\.set-insp, \[data-tool-menu\], \[aria-modal='true'\]:not\(\.pcw-drawer\), \[role='menu'\]"\)/);
// an inspector inside it still closes on Esc
assert.match(insp, /if \(otherModal && otherModal !== ref\.current && !otherModal\.contains\(ref\.current\)\) return;/);

// the helper: focus in, Tab wraps, focus back on close
assert.match(mf, /mo\.observe\(doc\.body, \{ childList: true, subtree: true, attributes: true, attributeFilter: \["aria-modal", "hidden"\] \}\)/,
  "a drawer that is hidden (not unmounted) is noticed");
assert.match(mf, /if \(!stack\.length && focusLeftWith\(a, doc\.body, gone\.el\) && gone\.opener && gone\.opener\.isConnected\) gone\.opener\.focus/);
assert.equal(nextFocus(["close", "send"], 1, false), "close", "Tab off the last stop wraps inside");
assert.equal(nextFocus(["close", "send"], -1, false), "close", "focus behind it is pulled in");

// focus that was left on a button inside the hidden drawer goes back to the opener; focus someone moved elsewhere stays
const el = (inside = []) => ({ contains: (n) => n === el.self || inside.includes(n) });
const body = { tag: "body" }, sendBtn = { tag: "button" }, money = { tag: "button" };
const gone = el([sendBtn]);
assert.equal(focusLeftWith(body, body, gone), true);
assert.equal(focusLeftWith(null, body, gone), true);
assert.equal(focusLeftWith(sendBtn, body, gone), true, "still on the hidden drawer's button");
assert.equal(focusLeftWith(money, body, gone), false, "something else took focus on purpose");
console.log("proposal drawer: focus in, kept in, back to the Proposal button");
