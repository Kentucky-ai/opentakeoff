// node scripts/test_library_drop_review_kept.mjs — a half-done price-list review survives a reload and comes back where it
// was (TTV walk 2026-12-15: the review was lost on a reload and the list was dropped again).
//
// Why it was still lost after "an open review comes back" (366a8cbb1): the drop and every choice made in it were on the
// server, but on load the flow could not tell the review this tab was in from any other open drop, and since a stranded
// drop once hid the items list (11c350853) every open drop found on load waited behind a "waiting for your review" notice
// over the drop box. After a reload the person saw the empty drop box again, read it as lost, and dropped the file again.
// This tab now keeps which drop it is reviewing, the group shown and whether it was finishing the held rows
// (lib/libraryDrop.js reviewKept, sessionStorage): a reload restores that review in place; a drop open elsewhere still
// waits as the notice. In the app: e2e/price-drop-while-reading.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { restoreAs, reviewGroup, reviewKept } from "../frontend/src/lib/libraryDrop.js";

let n = 0;
// a tab's sessionStorage: what the page wrote before the reload is what it reads after it
const tab = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
const look = [{ why: "no_price" }];
const ready = { id: "d1", status: "ready", files: [{ name: "northwind_doors_prices.csv" }], rows: [{ key: "a", look }, { key: "b" }] };

// 1. an unfinished review persists: kept while it is open, read back after a reload
const s = tab();
assert.equal(reviewKept.get(s), null, "nothing kept yet"); n++;
reviewKept.set(s, { id: "d1", group: "t:doors", finishing: false });
assert.deepEqual(reviewKept.get(s), { id: "d1", group: "t:doors", finishing: false }, "the reload reads what was kept"); n++;
reviewKept.set(s, { id: "d1", group: "need", finishing: true });
assert.deepEqual(reviewKept.get(s), { id: "d1", group: "need", finishing: true }); n++;
// …and it restores where it was: this tab's own drop opens its review (or its reading), not the notice
assert.equal(restoreAs(ready, reviewKept.get(s)), "review"); n++;
assert.equal(restoreAs({ ...ready, status: "reading" }, { id: "d1" }), "reading", "still being read: the reading screen"); n++;
assert.equal(restoreAs({ ...ready, status: "accepted" }, { id: "d1", finishing: true }), "finishing", "the held rows reopened after Accept"); n++;
assert.equal(restoreAs({ ...ready, status: "accepted" }, { id: "d1", finishing: false }), "held", "the done banner with the rows waiting"); n++;
// on the group it showed, while the review still has that group
assert.equal(reviewGroup("t:doors", ["need", "files", "t:doors", "t:drywall"], "need"), "t:doors"); n++;
assert.equal(reviewGroup("t:roofing", ["need", "files", "t:doors"], "need"), "need", "a group that is gone: the review's first"); n++;
assert.equal(reviewGroup("", ["need"], "need"), "need"); n++;

// 2. a drop this tab was not reviewing (another tab, another browser, an old one) still waits as the notice, never taking
//    the Library over; a drop that stopped, was cancelled or undone does not come back at all
assert.equal(restoreAs(ready, null), "pending"); n++;
assert.equal(restoreAs(ready, { id: "other" }), "pending"); n++;
assert.equal(restoreAs({ ...ready, status: "reading" }, null), "pending"); n++;
assert.equal(restoreAs({ ...ready, status: "accepted" }, null), "held"); n++;
for (const status of ["failed", "cancelled", "undone"]) assert.equal(restoreAs({ ...ready, status }, { id: "d1" }), "", status), n++;
assert.equal(restoreAs({ ...ready, status: "accepted", rows: [{ key: "a", look, looked: true }] }, { id: "d1" }), "", "nothing left to look at"); n++;
assert.equal(restoreAs(null, { id: "d1" }), ""); n++;

// 3. cleared when the review ends; storage that refuses or holds junk reads as nothing kept
reviewKept.set(s, null);
assert.equal(reviewKept.get(s), null); n++;
s.setItem("ot.library.review", "{not json"); assert.equal(reviewKept.get(s), null); n++;
s.setItem("ot.library.review", JSON.stringify({ id: 7 })); assert.equal(reviewKept.get(s), null); n++;
const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => { throw new Error("blocked"); } };
reviewKept.set(blocked, { id: "d1" }); assert.equal(reviewKept.get(blocked), null); n++;

// 4. the drop flow keeps it and restores from it (components/library/LibraryDrop.jsx useDropFlow)
const src = readFileSync(new URL("../frontend/src/components/library/LibraryDrop.jsx", import.meta.url), "utf8");
const hook = src.slice(src.indexOf("export function useDropFlow"), src.indexOf("const ACTIVE = "));
// read once at mount, before any effect can change it, from this tab's sessionStorage
assert.match(hook, /if \(keptAtLoad\.current === undefined\) keptAtLoad\.current = reviewKept\.get\(tabStore\(\)\);/); n++;
assert.match(src, /const tabStore = \(\) => \{ try \{ return globalThis\.sessionStorage \|\| null; \} catch \{ return null; \} \};/); n++;
// kept while a drop is open in this tab, with its group and finishing
assert.match(hook, /if \(drop\?\.id && KEEP_PHASES\.includes\(phase\)\) reviewKept\.set\(tabStore\(\), \{ id: drop\.id, group, finishing \}\);/); n++;
assert.match(src, /const KEEP_PHASES = \["reading", "ready", "accepting"\];/); n++;
// on load: this tab's drop first; restoreAs decides; "pending" is the notice; the others open where they were
const load = hook.slice(hook.indexOf("const resume = (d) => {"), hook.indexOf("const fromServer"));
assert.match(load, /const how = restoreAs\(d, kept\);/); n++;
assert.match(load, /if \(how === "pending"\) \{ setPending\(d\); return true; \}/); n++;
assert.match(load, /if \(how === "reading" \|\| how === "review"\) \{ setPhase\(how === "reading" \? "reading" : "ready"\); return true; \}/); n++;
assert.match(load, /if \(how === "finishing"\) \{ setFinishing\(true\); setPhase\("ready"\); \} else setPhase\("done"\);/); n++;
assert.match(hook, /const id = kept\?\.id \|\| lastDrop\.get\(\);/); n++;
// cleared by Cancel (reset), Accept, Back, a failed read and a new drop
for (const re of [/const reset = \(\) => \{ forget\(\);/, /lastDrop\.set\(Number\(r\.held\) > 0 \? drop\.id : ""\); forget\(\);/, /const back = \(\) => \{ forget\(\);/,
  /if \(next\.status === "failed"\) \{ forget\(\);/, /setGroup\(""\); forget\(\); setPhase\("uploading"\);/]) { assert.match(hook, re); n++; }
const cancel = hook.slice(hook.indexOf("const cancel = () => {"), hook.indexOf("const held = "));
assert.match(cancel, /reset\(\);/); n++;
// the review opens on the kept group and keeps the one the person picks
const review = src.slice(src.indexOf("function Review("), src.indexOf("function DoneBanner"));
assert.match(review, /useState\(\(\) => reviewGroup\(flow\.group, ids, first\)\)/); n++;
assert.match(review, /const setCurrent = \(id\) => \{ setShown\(id\); flow\.setGroup\?\.\(id\); \};/); n++;

console.log(`library drop review kept: ${n} checks passed`);
