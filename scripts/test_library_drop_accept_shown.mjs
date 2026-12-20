// node scripts/test_library_drop_accept_shown.mjs — the review and its Accept open right after a drop (live test
// 2026-12-15, item 31: on the Library and in the canvas's "Your price list" dialog the review had no Accept, even after
// 15 s; it showed only after leaving and choosing Library > "Resume it").
//
// The full-width flow holds the sorted trades on screen for a beat after the read (FlowView `holding`), then opens the
// review. The hold's timer was armed inside the phase effect and returned as that effect's cleanup, so any phase change
// during the hold (the load-time restore answering late while the server was busy reading the plans and putting its own
// phase back, a second read) cleared the timer and armed none: the hold stayed on, the sorting screen stayed up, and the
// review with its Accept never opened in that flow. A fresh flow (Resume) has no hold, so Accept showed there.
// Now the hold's timer is keyed on the hold alone, and the load-time restore never touches a drop started since.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sortHolding } from "../frontend/src/lib/libraryDrop.js";

let n = 0;
// 1. the hold: starts when a read finishes, keeps while ready, ends on any other phase
assert.equal(sortHolding("reading", "ready", false), true); n++;
assert.equal(sortHolding("ready", "ready", true), true); n++;
assert.equal(sortHolding("ready", "reading", true), false, "a phase change during the hold ends it"); n++;
assert.equal(sortHolding("idle", "ready", false), false, "a review opened straight (Resume) is never held"); n++;
assert.equal(sortHolding("ready", "accepting", true), false); n++;

// 2. a timeline with React's effect semantics: the phase effect, and the timer effect keyed on `holding`
function run(phases, { holdMs = 1400 } = {}) {
  let holding = false, was = phases[0][1], timer = null, now = 0;
  const timerEffect = () => { if (timer) timer = null; if (holding) timer = now + holdMs; };
  for (const [at, phase] of phases) {
    now = at;
    if (timer != null && timer <= now) { timer = null; holding = false; timerEffect(); }
    const before = was; was = phase;
    const next = sortHolding(before, phase, holding);
    if (next !== holding) { holding = next; timerEffect(); }
  }
  now += 60_000;
  if (timer != null && timer <= now) { holding = false; timer = null; }
  return holding;
}
assert.equal(run([[0, "reading"], [5000, "ready"]]), false, "the review opens after the hold"); n++;
assert.equal(run([[0, "reading"], [5000, "ready"], [5200, "reading"], [5600, "ready"]]), false,
  "a phase flicker during the hold (a late restore putting \"reading\" back) still ends on the review"); n++;
assert.equal(run([[0, "reading"], [5000, "ready"], [5100, "ready"]]), false); n++;

// 3. the component: the timer belongs to the hold; the phase effect arms none
const src = readFileSync(new URL("../frontend/src/components/library/LibraryDrop.jsx", import.meta.url), "utf8");
const flowView = src.slice(src.indexOf("function FlowView("), src.indexOf("function FlowIdle("));
const phaseEffect = flowView.slice(flowView.indexOf("useEffect(() => { const before"), flowView.indexOf("}, [phase]);"));
assert.ok(phaseEffect.length > 0, "the phase effect"); n++;
assert.doesNotMatch(phaseEffect, /setTimeout/, "the phase effect arms no timer"); n++;
assert.match(flowView, /useEffect\(\(\) => \{\s*if \(!holding\) return undefined;\s*const t = setTimeout\(\(\) => setHolding\(false\), SORT_HOLD_MS\);\s*return \(\) => clearTimeout\(t\);\s*\}, \[holding\]\);/); n++;
assert.match(flowView, /\{!holding && \(phase === "ready" \|\| phase === "accepting"\) && drop && <Review/, "the review, with Accept, once the hold ends"); n++;
// 4. the load-time restore leaves a drop the person started alone (it answered late and put its own phase over it)
const hook = src.slice(src.indexOf("export function useDropFlow"), src.indexOf("const ACTIVE = "));
assert.match(hook, /if \(!alive\.current \|\| started\.current\) return false;/); n++;
assert.match(hook, /if \(!ok && !started\.current\) \{ lastDrop\.set\(""\); return fromServer\(\); \}/, "nor clears the new drop's id on this browser"); n++;
const start = hook.slice(hook.indexOf("async function start("), hook.indexOf("// poll the record"));
assert.match(start, /started\.current = true;/); n++;
// the review's bar always carries Accept (CompactView and the full-width Review)
assert.equal((src.match(/<AcceptButtons flow=\{flow\} \/>/g) || []).length, 2); n++;

console.log(`library drop accept shown: ${n} checks passed`);
