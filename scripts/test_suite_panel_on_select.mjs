// Selecting a door condition in the Conditions column never opens the "Doors on A3-101 / Finding doors" panel or starts
// its door reads (QA re-check 2026-12-15). The canvas follows the armed condition's trade, so picking a door row picks the
// Doors trade and turns the Doors suite on; the suite used to turn on with its panel open and its reads running. It now
// turns on closed (lib/suitePanel.js) and reads only once its panel was opened on purpose.
// Run: node scripts/test_suite_panel_on_select.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SUITE_CLOSED, suitePanelNext, suiteReadsWanted } from "../frontend/src/lib/suitePanel.js";

// a door row picked: the trade follows, the suite turns on and starts from the closed state
let st = SUITE_CLOSED;
assert.equal(st.panel, false, "the suite turns on with its panel closed");
assert.equal(suiteReadsWanted(true, st), false, "no door read starts because the suite turned on");
// picking another door row, or the same one again, changes nothing (no open event)
assert.equal(suitePanelNext(st, false), st);
// the deliberate open (Run models › Doors, a takeoff's result, Reopen, a find on the plan)
st = suitePanelNext(st, true);
assert.deepEqual(st, { panel: true, opened: true });
assert.equal(suiteReadsWanted(true, st), true, "the reads start once the panel is opened");
assert.equal(suitePanelNext(st, true), st, "opening an open panel is no change");
// closed again: what was read stays, nothing is read again by closing
st = suitePanelNext(st, false);
assert.deepEqual(st, { panel: false, opened: true });
assert.equal(suiteReadsWanted(true, st), true);
// the suite off (another trade): nothing reads
assert.equal(suiteReadsWanted(false, st), false);
assert.equal(suiteReadsWanted(true, null), false);

// the hook is wired to it
const src = readFileSync(new URL("../frontend/src/components/CvSuite.jsx", import.meta.url), "utf8");
const hook = src.slice(src.indexOf("export function useCvSuite"), src.indexOf("// ── on the plan"));
assert.ok(hook.length > 100, "useCvSuite found");
assert.doesNotMatch(hook, /useState\(true\)/, "no suite state starts open");
assert.match(hook, /const \[panelState, setPanelState\] = useState\(SUITE_CLOSED\);/);
assert.match(hook, /const reading = suiteReadsWanted\(on, panelState\);/);
// turning on (project, kind or trade changed) resets to closed, never to open
const reset = hook.match(/useEffect\(\(\) => \{ setSel\(null\);[^\n]*\}, \[projectId, kind, on\]\);/);
assert.ok(reset, "the reset effect on turning on");
assert.match(reset[0], /setPanelState\(SUITE_CLOSED\)/);
assert.doesNotMatch(reset[0], /setPanel\(true\)/);
// both door reads (the set-wide one and each sheet's) wait for `reading`, not for the suite merely being on
const docsRead = hook.match(/useEffect\(\(\) => \{\s*setDocs\(null\);[\s\S]*?\}, \[projectId, kind, reading\]\);/);
assert.ok(docsRead && /if \(!reading \|\| kind !== "doors"\) return undefined;/.test(docsRead[0]) && /api\.doorSuiteDocs/.test(docsRead[0]),
  "the door schedule read waits for an opened panel");
const sheetRead = hook.match(/useEffect\(\(\) => \{\s*const key = bare\(sheet\);[\s\S]*?\}, \[projectId, kind, reading, sheet, !!docs\]\);/);
assert.ok(sheetRead && /if \(!reading \|\| kind !== "doors"/.test(sheetRead[0]) && /api\.doorSuiteSheet/.test(sheetRead[0]),
  "each sheet's door read waits for an opened panel");
// the deliberate paths still open it
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /if \(!cvSuite\.panel\) cvSuite\.setPanel\(true\);/, "a takeoff's result / Run models opens the suite's panel");
assert.match(canvas, /if \(suiteRan\) \{ cvSuite\.setPanel\(true\); return; \}/);
console.log("suite panel on select: ok");
