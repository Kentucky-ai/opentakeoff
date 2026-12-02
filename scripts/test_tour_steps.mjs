// The guided tour (frontend/src/components/Shell.jsx TOUR_STEPS) points only at tabs and views that exist
// (2026-10-31: its last steps still opened #scope and #audit, and a Takeoff tab the project head no longer shows).
// Every #hash is a stage the project head shows; every data-tour target is rendered somewhere in the app.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { STAGES, UTILITIES } from "../frontend/src/lib/projectNav.js";

const SRC = new URL("../frontend/src/", import.meta.url).pathname;
const shell = readFileSync(join(SRC, "components/Shell.jsx"), "utf8");
const at = shell.indexOf("export const TOUR_STEPS = [");
const block = shell.slice(at, shell.indexOf("];", at));
const steps = [...block.matchAll(/\{ path: ([^,]+), target: (.+?), title: tx\("([^"\)]+)"/g)].map((m) => ({ path: m[1], target: m[2], title: m[3] }));
assert.ok(steps.length >= 12, `the tour has its steps (${steps.length})`);

// the tabs the project head shows (ProjectDetail filters Takeoff out: "Open the canvas" is its way in)
const shown = new Set([...STAGES, ...UTILITIES].map((s) => s.id).filter((id) => id !== "takeoff"));
const files = [];
const walk = (dir) => {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p);
    else if (/\.(jsx|js)$/.test(f)) files.push(p);
  }
};
walk(SRC);
const rendered = new Set();
for (const f of files) for (const m of readFileSync(f, "latin1").matchAll(/data-tour="([^"]+)"/g)) rendered.add(m[1]);

for (const s of steps) {
  const hash = /#([a-z-]+)/.exec(s.path)?.[1];
  if (hash) assert.ok(shown.has(hash), `"${s.title}" opens #${hash}, a tab the project head shows`);
  assert.ok(!/#(scope|audit|takeoff|bid|decisions|exports)\b/.test(s.path), `"${s.title}" uses no old tab hash`);
  if (s.path.includes("/canvas")) continue;   // the canvas's own controls live in TakeoffCanvas
  for (const t of s.target.matchAll(/data-tour="([^"]+)"/g)) {
    assert.ok(rendered.has(t[1]), `"${s.title}" spotlights [data-tour="${t[1]}"], which the app renders`);
  }
}
// the project part runs in the head's tab order, ending on the proposal
const order = steps.map((s) => /#([a-z-]+)/.exec(s.path)?.[1]).filter(Boolean);
assert.deepEqual([...new Set(order)], ["overview", "documents", "estimate", "questions", "proposal"]);
console.log(`tour: ${steps.length} steps, every tab and spotlight current`);
// The tour teaches what makes an automated takeoff good (2026-12-02): the Marketplace where the AI is turned on, the Plan
// Indexer that reads every sheet first, an AI takeoff run, labels (keep / fix / dismiss what it suggests) and the Assistant.
// The first two sit on the dashboard, so the tour without a sample project still teaches them.
const titled = (re) => steps.find((s) => re.test(s.title));
for (const [re, what] of [[/Marketplace/, "the Marketplace"], [/Plan Indexer/, "the Plan Indexer"], [/AI takeoff/, "an AI takeoff run"], [/^Labels/, "labels"], [/Assistant/, "the Assistant"], [/automated takeoff/, "why the AI pieces matter"]]) {
  assert.ok(titled(re), `the tour has a step on ${what}`);
}
assert.equal(titled(/Marketplace/).path, '"/"', "the Marketplace step is on the dashboard (it survives the tour without a sample)");
assert.equal(titled(/automated takeoff/).path, '"/"', "the why-step is on the dashboard");
console.log("tour: teaches the Marketplace, Plan Indexer, AI takeoff, labels and the Assistant");
