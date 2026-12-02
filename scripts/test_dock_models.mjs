// The canvas dock carries Models (doors, windows, walls on this sheet) on any trade (triage 2026-12-02): the dock hides the
// right-edge launchers (canvas.css `body:has(.cv-dock) #otp-right-rail > .ps-launcher { display: none }`), so the old
// "Models" launcher was never visible and the Walls panel was out of reach without a drywall / framing package.
import fs from "node:fs";
import assert from "node:assert/strict";
const read = (p) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
const dock = read("../frontend/src/components/CanvasDock.jsx");
const canvas = read("../frontend/src/pages/TakeoffCanvas.jsx");
const css = read("../frontend/src/styles/canvas.css");

assert(/body:has\(\.cv-dock\) #otp-right-rail > :is\(\.ps-launcher, \.as-launcher\) \{ display: none !important; \}/.test(css),
  "the premise: the dock hides the right-edge launchers (if this changes, revisit where Models lives)");
assert(/models = false, modelsOpen = false, onModels/.test(dock), "the dock takes a Models button");
assert(/\{models && <button type="button" className="cv-dock-btn" data-testid="dock-models" aria-pressed=\{!!modelsOpen\} onClick=\{onModels\}/.test(dock),
  "the dock's Models button toggles the panel and says whether it is open");
assert(/<span>\{tx\("Models"\)\}<\/span>/.test(dock), "its label is translated");
const use = canvas.match(/<CanvasDock[\s\S]*?\/>/);
assert(use && /models=\{openTabs\.length > 0\} modelsOpen=\{cvPanelOn\} onModels=\{toggleModels\}/.test(use[0]),
  "the canvas shows it whenever a sheet is open, whatever the trade");
// one toggle for the dock and the launcher: it forces the suite open on any trade
const toggle = canvas.match(/const toggleModels = \(\) => \{([\s\S]*?)\n  \};/);
assert(toggle && /setSuiteForced\(k\)/.test(toggle[1]) && /setSuiteForced\(null\)/.test(toggle[1]), "the toggle opens and closes the forced suite");
assert(/onClick=\{toggleModels\}><Icon name="sparkle"/.test(canvas), "the right-edge launcher uses the same toggle");
// the forced suite offers every model kind, walls included, whatever the package
assert(/const suiteKinds = \[\.\.\.new Set\(\[\.\.\.suitesFor\(suitePackage\), \.\.\.\(suiteForced \? \[suiteForced, "doors", "windows", "walls"\] : \[\]\)\]\)\];/.test(canvas),
  "a forced suite lists doors, windows and walls");
console.log("dock models: ok");
