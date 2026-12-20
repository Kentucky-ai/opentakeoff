// Retest G4: the free-pages chip said 457 after a second read until a reload, then 417. A read that started and ended
// between two polls of the settled back-off never showed "indexing", and the poll forgot what it had seen each time an
// upload restarted it, so the allowance was not asked again. lib/planIndexPoll.js readEnded also counts a settled set
// with more pages read than before; hooks/usePlanIndex.js keeps the last answer per project across restarts and asks the
// allowance again at once and once more a little later.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readEnded } from "../frontend/src/lib/planIndexPoll.js";

assert.equal(readEnded(null, { state: "ready", pages_indexed: 40 }), false, "the first answer is not an end");
assert.equal(readEnded({ state: "indexing", pages_indexed: 10 }, { state: "ready", pages_indexed: 40 }), true);
assert.equal(readEnded({ state: "stale", pages_indexed: 40 }, { state: "ready", pages_indexed: 40 }), true);
assert.equal(readEnded({ state: "indexing" }, { state: "indexing" }), false, "still reading");
assert.equal(readEnded({ state: "ready", pages_indexed: 43 }, { state: "ready", pages_indexed: 83 }), true, "a second read that was never seen running");
assert.equal(readEnded({ state: "ready", pages_indexed: 43 }, { state: "ready", pages_indexed: 43 }), false);
assert.equal(readEnded({ state: "ready", pages_indexed: 43 }, { state: "indexing", pages_indexed: 60 }), false, "not over yet");

const hook = readFileSync(new URL("../frontend/src/hooks/usePlanIndex.js", import.meta.url), "utf8");
assert.match(hook, /^const lastRead = new Map\(\);/m, "kept across the poll's restarts");
assert.match(hook, /const prev = lastRead\.get\(String\(projectId\)\) \|\| null;/);
assert.match(hook, /if \(readEnded\(prev, out\.index\)\) recountFree\(\);/);
assert.match(hook, /refreshBilling\(true\)[^\n]*\n\s*clearTimeout\(recount\);\s*recount = setTimeout\([^\n]*refreshBilling\(true\)/, "asked now and once more later");
assert.match(hook, /clearTimeout\(timer\); clearTimeout\(recount\);/);
console.log("free pages recount: ok");
