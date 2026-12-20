// Opening /setup directly goes to a real setup sheet at once (live test 2026-12-14 #78: an untitled shell — the progress
// line and a skeleton — while it waited for the server's setup view), then on to the sheet to resume.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { setupRedirect, SHEETS } from "../frontend/src/lib/setupModel.js";

const first = SHEETS[0].id;
assert.equal(setupRedirect({ sheet: undefined, view: null }), `/setup/${first}`, "no view yet: the first sheet now, not a wait");
assert.equal(setupRedirect({ sheet: undefined, view: { resume: "labor" } }), "/setup/labor", "the view in: the sheet to resume");
assert.equal(setupRedirect({ sheet: "nonsense", view: null }), `/setup/${first}`, "an unknown sheet is not a page");
assert.equal(setupRedirect({ sheet: undefined, view: { resume: "bogus" } }), `/setup/${first}`);
assert.equal(setupRedirect({ sheet: first, view: null, resumeAsked: true }), null, "on the first sheet while the view loads");
assert.equal(setupRedirect({ sheet: first, view: { resume: "labor" }, resumeAsked: true }), "/setup/labor", "then on to the resume, once");
assert.equal(setupRedirect({ sheet: first, view: { resume: "labor" } }), null, "a sheet opened on purpose stays");
assert.equal(setupRedirect({ sheet: "labor", view: { resume: "labor" }, resumeAsked: true }), null);

const flow = readFileSync(new URL("../frontend/src/pages/Setup/SetupFlow.jsx", import.meta.url), "utf8");
assert.match(flow, /setupRedirect\(\{ sheet, view, resumeAsked: !!loc\.state\?\.setupResume && !resumed\.current \}\)/);
assert.match(flow, /state=\{!view && !current \? \{ setupResume: true \} : undefined\}/);
assert.ok(!/if \(!current && view\) return <Navigate/.test(flow), "no longer waits for the view on a bare /setup");
assert.match(flow, /<div className="setup-loading"><h1 className="set-sheet-title">\{tx\("Company setup"\)\}<\/h1>/, "a loading sheet says what page it is");
// hooks before any early return
assert.ok(flow.indexOf("const resumed = useRef(false)") < flow.indexOf("if (!isManager) return"), "the ref is a hook: declared before the early returns");
console.log("setup bare route: ok");
