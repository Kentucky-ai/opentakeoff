// A hand-added estimate line is filed under the trade of the tab it was added on, or of the condition its quantity is
// taken from — never the trade last used on the canvas (live test 2026-12-14 #34: "Floor install labor" under Windows).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addLineTrade, addLineTradeOptions } from "../frontend/src/lib/estimateGrid.js";
import { estimateView } from "../frontend/src/lib/estimateView.js";

const packages = [{ id: "flooring" }, { id: "windows" }, { id: "paint" }];
assert.equal(addLineTrade({ packages, tabPackageId: "flooring" }), "flooring", "the trade tab on screen");
assert.equal(addLineTrade({ packages, tabPackageId: "" }), "", "the All tab: no trade guessed, the editor asks");
assert.equal(addLineTrade({ packages, tabPackageId: "__unassigned" }), "", "the unassigned tab is not a trade");
assert.equal(addLineTrade({ packages, tabPackageId: "", scopeItem: { id: "SI-1", work_package_id: "flooring" } }), "flooring", "the linked condition's trade");
assert.equal(addLineTrade({ packages, tabPackageId: "windows", scopeItem: { id: "SI-1", work_package_id: "flooring" } }), "flooring", "the condition the quantity follows wins over the tab");
assert.equal(addLineTrade({ packages, tabPackageId: "paint", scopeItem: { id: "SI-1", work_package_id: "general" } }), "paint", "a condition with no project trade leaves the tab's");
assert.equal(addLineTrade({ packages: [{ id: "drywall" }] }), "drywall", "a one-trade project files it under that trade");
assert.equal(addLineTrade(), "");

// R9 (fictional): on the Doors tab — Doors Suite conditions on a project with no Doors work package, so the tab is
// "trade:doors" — Add line with no condition picked filed the line under "Unassigned / project costs", and the Trade list
// offered only the project's trades, so Doors could not be picked.
const projectPackages = [{ id: "wp-floor", trade: "flooring", label: "Flooring" }, { id: "wp-paint", trade: "painting", label: "Painting" }];
const proj = projectPackages.map((p) => ({ id: p.id, label: p.label }));
assert.equal(addLineTrade({ packages: proj, tabPackageId: "trade:doors" }), "trade:doors", "the Doors tab's trade");
assert.equal(addLineTrade({ packages: proj, tabPackageId: "trade:general" }), "", "General is not a trade tab");
const tabs = [{ id: "wp-floor", label: "Flooring" }, { id: "trade:doors", label: "Doors" }, { id: "__unassigned", label: "Unassigned / project costs" }];
const opts = addLineTradeOptions({ packages: proj, projectPackages, tabs, tabPackageId: "trade:doors", companyTrades: ["flooring", "doors", "drywall", "general"] });
assert.deepEqual(opts.map((o) => o.id), ["wp-floor", "wp-paint", "trade:doors", "trade:drywall"], "project trades, the tab's, the company's");
assert.equal(opts.find((o) => o.id === "trade:doors").label, "Doors");
assert.deepEqual(addLineTradeOptions({ packages: proj, projectPackages, tabs, tabPackageId: "wp-floor" }).map((o) => o.id), ["wp-floor", "wp-paint"]);
// the saved line (an add-on filed "trade:doors") is shown on the Doors tab, labelled Doors, never Unassigned
const scope = [{ id: "D1", finish_tag: "D-101", trade: "doors" }];
const v = estimateView({ lines: [{ id: "L1", scope_item_ref: "D1", item: "Door 3070" }, { id: "ADD-a", addon: true, work_package_id: "trade:doors", item: "Door hardware install" }] },
  { scope_items: scope }, { work_packages: projectPackages });
assert.deepEqual(v.rows.map((r) => [r.package_id, r.package_label]), [["trade:doors", "Doors"], ["trade:doors", "Doors"]]);
// once the project has a Doors package, the line joins it
const v2 = estimateView({ lines: [{ id: "ADD-a", addon: true, work_package_id: "trade:doors", item: "Door hardware install" }] },
  { scope_items: [] }, { work_packages: [...projectPackages, { id: "wp-doors", trade: "doors", label: "Doors & hardware" }] });
assert.deepEqual(v2.rows.map((r) => [r.package_id, r.package_label]), [["wp-doors", "Doors & hardware"]]);

// the grid no longer files a line under the project's active (last-used) work package
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const target = wb.slice(wb.indexOf("const addTarget = () =>"), wb.indexOf("openAddRef.current ="));
assert.ok(!/active_work_package_id/.test(target), "addTarget never reads the last-used trade");
assert.match(target, /addLineTrade\(\{ packages, tabPackageId: filters\.packageId \}\)/);
assert.match(wb, /packages=\{tradeChoices\}/, "the Trade list is the project's, the tab's and the company's trades");
assert.match(wb, /packageId=\{a\.group === "__top" \? addTarget\(\)\.pkg : a\.pkg\}/, "an open row follows the tab on screen");
const ed = readFileSync(new URL("../frontend/src/components/EstimateAddLine.jsx", import.meta.url), "utf8");
assert.match(ed, /scopeItem: scopeOf\(q\.key\)/, "picking a condition's quantity takes that condition's trade");
assert.match(ed, /from: "", pkg: addLineTrade\(\{ packages, tabPackageId: packageId \}\)/, "the next line starts from the tab's trade again");
console.log("add line trade: ok");
