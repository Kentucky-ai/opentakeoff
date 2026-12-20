// Foreman's "Use the practice set" did nothing in a brand-new account (P1, first run): a new account lands on
// /projects/start, and Foreman's button there only navigated to /projects/start (the same page) without loading the set.
// The blank canvas's own "Try the practice set" button worked. Foreman's button now asks the blank canvas to load the set
// (lib/practiceSet.js, via the router's location state), so both do the same thing.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PRACTICE_STATE, goPractice, practiceAsked, practiceTarget } from "../frontend/src/lib/practiceSet.js";

// where it goes
assert.equal(practiceTarget({ pathname: "/" }), "/projects/start", "from home: the new-project canvas");
assert.equal(practiceTarget({ pathname: "/settings" }), "/projects/start");
assert.equal(practiceTarget({ pathname: "/projects/start" }), "/projects/start", "on /projects/start: stays there");
assert.equal(practiceTarget({ pathname: "/projects/p1/canvas", search: "?sheet=x", onBlankCanvas: true }), "/projects/p1/canvas?sheet=x",
  "a project's own blank canvas takes it");
assert.equal(practiceTarget({ pathname: "/projects/p1/canvas" }), "/projects/start", "a project with plans: a new blank canvas");

// it carries the request, a fresh one each time (a second press on the same page is a new request)
const calls = [];
goPractice((to, opts) => calls.push([to, opts]), { pathname: "/projects/start" });
assert.equal(calls.length, 1);
assert.equal(calls[0][0], "/projects/start");
assert.ok(practiceAsked(calls[0][1].state), "the state asks for the practice set");
assert.equal(practiceAsked(null), "");
assert.equal(practiceAsked({}), "");
assert.equal(practiceAsked({ [PRACTICE_STATE]: 5 }), "5");

// the wiring: Foreman's buttons use it, and the blank canvas acts on it with the same loader its own button uses
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const guide = src("guide/GuideHost.jsx");
assert.match(guide, /import \{ goPractice \} from "\.\.\/lib\/practiceSet\.js";/);
const sample = /const sample = \(\) => \{[\s\S]*?\n {2}\};/.exec(guide)?.[0] || "";
assert.ok(sample, "Foreman's sample() is there");
assert.match(sample, /goPractice\(nav, \{ pathname: loc\.pathname, search: loc\.search, onBlankCanvas: flags\.onBlankCanvas \}\)/);
assert.doesNotMatch(sample, /nav\("\/projects\/start"\)/, "never just the page without the set");
assert.match(guide, /label: tx\("Use the practice set"\), onClick: \(\) => \{ save\(\(s\) => \(\{ run: \{ \.\.\.s\.run, practice: true \} \}\)\); goPractice\(nav, \{ pathname: canvas, onBlankCanvas: true \}\); \}/,
  "the empty job's practice button loads it on that job's canvas");
const blank = src("components/CanvasState.jsx");
assert.match(blank, /const asked = practiceAsked\(loc\.state\);/);
assert.match(blank, /if \(!asked \|\| tookAsk\.current === asked\) return;/, "acted on once");
assert.match(blank, /tookAsk\.current = asked;\s*nav\(`\$\{loc\.pathname\}\$\{loc\.search\}\$\{loc\.hash\}`, \{ replace: true, state: null \}\);\s*if \(!busy\) practice\(\);/,
  "the request is cleared (a reload does not load it again) and the canvas's own loader runs");
assert.match(blank, /data-testid="canvas-practice" onClick=\{practice\}/, "the canvas's own button is unchanged");
console.log("practice set button: ok");
