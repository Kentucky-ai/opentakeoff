// Library's Accept: the button goes disabled while the rows save and the review then gives way to the done banner, so
// focus fell to <body> (live test 2026-12-15). The banner takes the lost focus (its status, tabindex -1: announced, and
// the next Tab reaches Undo); focus someone moved elsewhere meanwhile stays where it is.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { takeLostFocus } from "../frontend/src/lib/focusRescue.js";

const focusable = (name, log) => ({ name, isConnected: true, focus: (o) => log.push([name, o]) });
const log = [];
const body = { name: "body" }, html = { name: "html" };
const banner = focusable("banner", log);
const doc = (active) => ({ activeElement: active, body, documentElement: html });

assert.equal(takeLostFocus(banner, doc(body)), true, "focus on the body: the banner takes it");
assert.deepEqual(log.pop(), ["banner", { preventScroll: true }], "without scrolling (the banner scrolls itself into view)");
assert.equal(takeLostFocus(banner, doc(null)), true, "no active element");
log.pop();
assert.equal(takeLostFocus(banner, doc({ name: "gone", isConnected: false })), true, "focus on a removed button");
log.pop();
assert.equal(takeLostFocus(banner, doc(focusable("search", []))), false, "focus someone put elsewhere stays");
assert.equal(log.length, 0);
assert.equal(takeLostFocus(null, doc(body)), false, "nothing to focus");

const src = readFileSync(new URL("../frontend/src/components/library/LibraryDrop.jsx", import.meta.url), "utf8");
assert.match(src, /import \{ takeLostFocus \} from "\.\.\/\.\.\/lib\/focusRescue\.js";/);
// the Library page's done banner (FlowView) and the compact one (CompactView, the dialogs) both take it
assert.match(src, /useEffect\(\(\) => \{ ref\.current\?\.scrollIntoView\?\.\(\{ block: "start", behavior: "smooth" \}\); takeLostFocus\(said\.current\); \}, \[\]\);/);
assert.match(src, /<div ref=\{said\} className="lm-done" role="status" tabIndex=\{-1\}>/);
assert.match(src, /if \(phase === "done"\) \{ doneRef\.current\?\.scrollIntoView\?\.\(\{ block: "start", behavior: "smooth" \}\); takeLostFocus\(doneRef\.current\); \}/);
assert.match(src, /<div ref=\{doneRef\} className="ldrop-bar ldrop-done" role="status" tabIndex=\{-1\}>/);
// Undo is the next stop after the status in both
const done = src.slice(src.indexOf('<div ref={said} className="lm-done"'));
assert.ok(done.indexOf("onClick={flow.undo}") < done.indexOf("onClick={flow.reset}"));
console.log("library accept: focus goes to the done banner, then Undo");
