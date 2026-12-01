// node scripts/test_labor_readiness_ui.mjs — labor with no cost reaches the estimate with the setup rate offered in one
// click, never applied by itself (QA 2026-11-30: "Labor $0 on every line"; founder: don't auto-apply). The server half
// is backend/tests/test_labor_readiness.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { checkAction, readinessChecks } from "../frontend/src/lib/projectWorkspace.js";

let n = 0;
const offer = { kind: "use_setup_labor_rate", rate: 58.5, label: "Use your setup labor rate ($58.50/hr)",
  edits: [{ label: "install labor", finish_tags: ["LVT-1"], unit: "sf", rate: 2.34, hours_per_unit: 0.04, line: "EL-1" }] };
const gate = { blockers: [], warnings: [{ key: "labor_unpriced", severity: "warn", label: "Labor priced", count: 3,
  detail: "Labor not priced on 3 lines.", fix: { tab: "estimate" }, action: offer }] };
const checks = readinessChecks({ project: {}, model: { scope_items: [] }, pricing: { lines: [], totals: {} }, gate });
const labor = checks.find((c) => c.id === "gate:labor_unpriced");
assert.ok(labor && !labor.done && !labor.blocking, "a warning, never a blocker"); n++;
assert.deepEqual(labor.quick, offer, "the server's one-click offer rides on the check"); n++;
assert.equal(labor.count, 3); n++;
assert.equal(checkAction(labor), "Price the labor"); n++;
// a gate item with no offer carries none
const plain = readinessChecks({ project: {}, model: { scope_items: [] }, pricing: { lines: [], totals: {} },
  gate: { blockers: [], warnings: [{ ...gate.warnings[0], action: undefined }] } }).find((c) => c.id === "gate:labor_unpriced");
assert.equal(plain.quick, undefined); n++;

const panel = readFileSync(new URL("../frontend/src/components/ReadinessPanel.jsx", import.meta.url), "utf8");
const button = panel.slice(panel.indexOf("export function SetupLaborRateButton"), panel.indexOf("function FixLink"));
assert.match(button, /api\.edit\(projectId, "labor_override"/, "applied through the ordinary labor-rate edit"); n++;
assert.match(button, /onClick=\{apply\}/, "only on a click"); n++;
assert.match(button, /action: \{ label: tx\("Undo"\), onClick: undo \}/, "with Undo"); n++;
assert.doesNotMatch(panel.slice(0, panel.indexOf("export function SetupLaborRateButton")), /useEffect\([^)]*labor_override/, "never applied on load"); n++;
const workbench = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(workbench, /data-testid="labor-unpriced"/, "said in the estimate"); n++;
assert.match(workbench, /<SetupLaborRateButton projectId=\{id\} offer=\{readiness\.labor\.offer\} \/>/); n++;
console.log(`test_labor_readiness_ui: ${n} assertions passed`);
