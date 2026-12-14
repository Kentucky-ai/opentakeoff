// The trade on a person's canvas is THEIR view (three-user run 2026-11-01): Sam opening M1.01 set the project's
// active package to HVAC for everyone, tester on A121 saw "Conditions · A121 / HVAC", and the canvases raced on the
// package version with six silent 409s. Opening a sheet must never write the project's work packages.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { conditionDefaults, projectActivePackageId, sheetTradePackage, viewCapabilities, viewTradeKey } from "../frontend/src/lib/projectPackages.js";

const packages = [
  { id: "roofing", label: "Roofing", trade: "roofing", suite_id: null },
  { id: "electrical", label: "Electrical", trade: "electrical", suite_id: null },
  { id: "hvac", label: "HVAC", trade: "mechanical", suite_id: null },
  { id: "plumbing", label: "Plumbing", trade: "plumbing", suite_id: null },
  { id: "general", label: "General", trade: "general", suite_id: null },
];
const caps = { version: 7, active_work_package_id: "roofing", work_packages: packages, suites: [], core: { can_edit: true } };

// no pick, or the project's own: the project's capabilities, untouched
assert.equal(viewCapabilities(caps, ""), caps);
assert.equal(viewCapabilities(caps, "roofing"), caps);
assert.equal(viewCapabilities(null, "hvac"), null);
// a package the project does not have is ignored (a stale remembered pick)
assert.equal(viewCapabilities(caps, "flooring"), caps);
// a pick: this canvas's defaults follow it; the project's own active package is kept beside it
const sam = viewCapabilities(caps, "hvac");
assert.equal(sam.active_work_package_id, "hvac");
assert.equal(conditionDefaults(sam).work_package_id, "hvac");
assert.equal(projectActivePackageId(sam), "roofing");
assert.equal(projectActivePackageId(caps), "roofing");
assert.equal(caps.active_work_package_id, "roofing", "the project's capabilities are not mutated");
assert.equal(sam.version, 7);

// the sheet's discipline names the trade; general never wins by name; nothing for an unknown discipline
assert.equal(sheetTradePackage(packages, "mechanical")?.id, "hvac");
assert.equal(sheetTradePackage(packages, "electrical")?.id, "electrical");
assert.equal(sheetTradePackage(packages, "plumbing")?.id, "plumbing");
assert.equal(sheetTradePackage(packages, "general"), null);
assert.equal(sheetTradePackage(packages, ""), null);
assert.equal(sheetTradePackage(packages, "fireprotection"), null);

// remembered per project AND per person
assert.notEqual(viewTradeKey("p1", "terry"), viewTradeKey("p1", "sam"));
assert.notEqual(viewTradeKey("p1", "terry"), viewTradeKey("p2", "terry"));

// the canvas: following the sheet sets the view, never PUTs /work-packages; the status bar's picker is the view too
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const follow = canvas.slice(canvas.indexOf("const tradeFollowRef"), canvas.indexOf("const scopeConds = useMemo"));
assert.ok(follow.length > 200, "the trade-follow block is where the test expects it");
assert.ok(!/setWorkPackages/.test(follow), "opening a sheet never writes the project's work packages");
assert.match(follow, /viewTrade\.setPick\(pkg\.id\)/);
assert.match(canvas, /useViewTrade\(id, projectCapabilities\)/);
assert.match(canvas, /<WorkPackageSwitcher compact [^>]*onPick=\{pickViewTrade\}/);
// the one remaining canvas write (adding General for a stray trade) keeps the PROJECT's active package
assert.match(canvas, /active_work_package_id: projectActivePackageId\(capabilities\)/);
assert.ok(!/active_work_package_id: capabilities\.active_work_package_id/.test(canvas));
// no silent failure: that write reports its error
assert.match(canvas, /toast\.error\(tx\("\{\{trade\}\} has no work package in this project yet/);

const switcher = readFileSync(new URL("../frontend/src/components/WorkPackageSwitcher.jsx", import.meta.url), "utf8");
// owner 2026-12-04 (1.0.23): an explicit pick on the canvas picker changes the view AND the project's active package
// (the Assistant read Flooring while the canvas showed Electrical); opening a sheet still never writes (above)
const pick = switcher.slice(switcher.indexOf("if (onPick) {"), switcher.indexOf("setBusy(true); setError('');"));
assert.match(pick, /onPick\(id\);/, "the canvas picker changes the view first");
assert.match(pick, /api\.setWorkPackages\(projectId, \{ work_packages: capabilities\.work_packages,\s+active_work_package_id: id/, "and moves the project's active package");
assert.match(pick, /can_edit && id !== projectActivePackageId\(capabilities\)/, "only for an editor, only when it changes");

console.log("view trade: per-person canvas trade, no project write on open; an explicit pick sets the active package");
