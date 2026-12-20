// Owner 2026-12-02: there is no Models tab. A model takeoff's results open under Schedules, and only for the model that
// ran: an HVAC estimator on a mechanical plan was shown the free door finder's "3 doors ready to price" they never asked for.
import fs from "node:fs";
import assert from "node:assert/strict";
const read = (p) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
const dock = read("../frontend/src/components/CanvasDock.jsx");
const canvas = read("../frontend/src/pages/TakeoffCanvas.jsx");
const sched = read("../frontend/src/components/PlanSchedules.jsx");
const shell = read("../frontend/src/components/Shell.jsx");

assert(!/Models|dock-models|onModels/.test(dock), "the dock has no Models button");
assert(!/toggleModels|Find with models/.test(canvas), "the canvas has no Models launcher");
assert(!/dock-models/.test(shell), "the tour does not point at a Models button");
// a forced suite is the one model that ran, nothing alongside it
assert(/const suiteKinds = \[\.\.\.new Set\(\[\.\.\.suitesFor\(suitePackage\), \.\.\.\(suiteForced \? \[suiteForced\] : \[\]\)\]\)\]\.filter\(\(k\) => addedModels\[k\]\);/.test(canvas),
  "a run's results show that model only (no free door finder added)");
// the Schedules button carries the run's results
const use = canvas.match(/<CanvasDock[\s\S]*?\/>/);
assert(use && /schedules=\{schedulesOn \|\| suiteRan\} schedulesOpen=\{schedulesOpen \|\| cvPanelOn\} onSchedules=\{toggleSchedules\}/.test(use[0]),
  "Schedules shows when a model ran, and is pressed while its results are open");
const toggle = canvas.match(/const toggleSchedules = \(\) => \{([\s\S]*?)\n  \};/);
assert(toggle && /if \(cvPanelOn\) \{ cvSuite\.setPanel\(false\); return; \}/.test(toggle[1]) && /if \(suiteRan\) \{ cvSuite\.setPanel\(true\); return; \}/.test(toggle[1]),
  "Schedules opens and closes the results");
assert(/onClick=\{toggleSchedules\}/.test(canvas), "the right-edge Schedules launcher uses the same toggle");
assert(/setSuiteForced\(d\.kind\); setSuiteChoice\(d\.kind\); setView\("canvas"\); setSchedulesOpen\(false\);/.test(canvas),
  "a run's result opens its results in the Schedules slot");
// between the results and the schedule tables, both ways
assert(/data-testid="suite-to-schedules"/.test(canvas) && /modelResults=\{suiteRan \?/.test(canvas), "the results link to the schedule tables");
assert(/modelResults = null(, [^)]*)? \}\) \{/.test(sched) && /data-testid="schedules-model-results"/.test(sched), "the schedule tables link back to the results");
console.log("schedules holds model results: ok");
