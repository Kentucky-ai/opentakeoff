// The labor-rate offer shows wherever an estimate line has labor hours and no rate (final walk 2026-12-15: on a project
// without imported hours the line said nothing; only a price book's labor twin offered the company rate). It offers the
// rate and never applies it by itself (founder rule 2026-11-30).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { lineSetupOffer, offerWords } from "../frontend/src/lib/laborOffer.js";

const row = { id: "EL-0001", role: "labor", unit: "sf", unit_price: null, item: "Luxury Vinyl Tile Labor" };
const hours = [{ line: "EL-0001", hours_per_unit: 0.04, unit: "sf" }];
const offer = { kind: "use_setup_labor_rate", rate: 58.5, labor_class_id: "blend",
  edits: [{ line: "EL-0001", label: "luxury vinyl tile labor", unit: "sf", rate: 2.34, hours_per_unit: 0.04, finish_tags: ["LVT-1"] }] };

// with a setup rate: the line's own edit, the rate offered
let o = lineSetupOffer(row, { hours, offer });
assert.deepEqual(o, { hours: 0.04, unit: "sf", rate: 58.5, edit: offer.edits[0] });
const w = offerWords(o);
assert.equal(w.what, "Labor 0.04 h/SF");
assert.equal(w.use, "Use the company rate $58.50/h");
// without one: the hours, and where to set a rate; nothing to apply
o = lineSetupOffer(row, { hours, offer: null });
assert.deepEqual(o, { hours: 0.04, unit: "sf", rate: null, edit: null });
assert.equal(offerWords(o).none, "No company labor rate yet");
// a line that is not one of them, or no readiness yet: nothing
assert.equal(lineSetupOffer({ ...row, id: "EL-0002" }, { hours, offer }), null);
assert.equal(lineSetupOffer(row, null), null);
assert.equal(lineSetupOffer(row, { hours: [{ line: "EL-0001", hours_per_unit: 0 }], offer: null }), null, "no hours: no offer");

// wired: the readiness gate's hours reach the estimate, and the line renders the offer through the readiness's own edit
const ws = readFileSync(new URL("../frontend/src/lib/projectWorkspace.js", import.meta.url), "utf8");
assert.match(ws, /hours: g\.hours/, "the gate item's hours are kept on the check");
const tab = readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
assert.match(tab, /hours: labor\.hours \|\| \[\]/, "the estimate gets them");
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const at = wb.indexOf("lineSetupOffer(row, readiness?.labor)");
assert.ok(at > 0, "every estimate line asks for its offer");
const block = wb.slice(at, at + 900);
assert.match(block, /<SetupLaborRateButton projectId=\{id\} offer=\{readiness\.labor\.offer\} only=\{row\.id\} label=\{w\.use\} \/>/, "one click, this line only");
assert.doesNotMatch(block, /useEffect|apply\(|api\./, "nothing is applied by itself");
// a labor line typed on the estimate (an add-on) gets the rate on its own line: a project rate by label never priced it
const panel = readFileSync(new URL("../frontend/src/components/ReadinessPanel.jsx", import.meta.url), "utf8");
const button = panel.slice(panel.indexOf("export function SetupLaborRateButton"), panel.indexOf("function FixLink"));
assert.match(button, /e\.addon_id\) await api\.edit\(projectId, "addon_update", \{ id: e\.addon_id/, "an add-on's own rate");
assert.match(button, /e\.addon_part === "labor" \? "labor_unit_cost" : "unit_cost"/, "its labor part's rate when the offer is for that part");
console.log("labor offer on any line: ok");

// worker rates and no blended rate (QA 2026-12-15: "No company labor rate yet · Set your labor rate" beside $29-$66/hr
// worker rates): the line offers their average (how it is figured is said) or one worker's rate, never applied by itself
{
  const { chosenOffer, rateOffer } = await import("../frontend/src/lib/laborOffer.js");
  const choose = { blended: { rate: 47.33, n: 3, low: 29, high: 66 },
    workers: [{ id: "app", name: "Apprentice", rate: 29 }, { id: "jm", name: "Journeyman", rate: 47 }, { id: "fm", name: "Foreman", rate: 66 }],
    edits: [{ line: "EL-0001", label: "luxury vinyl tile labor", unit: "sf", hours_per_unit: 0.04, finish_tags: ["LVT-1"] },
      { line: "EL-0002", label: "carpet labor", unit: "sy", hours_per_unit: 0.2, finish_tags: ["CPT-1"] }] };
  const own = lineSetupOffer(row, { hours, offer: null, choose });
  assert.equal(own.rate, null);
  assert.deepEqual(own.choose.edits.map((e) => e.line), ["EL-0001"], "this line's edit only");
  const words = offerWords(own);
  assert.equal(words.none, null, "never 'No company labor rate yet' beside worker rates");
  assert.equal(words.average, "Worker average $47.33/h");
  assert.equal(words.how, "The plain average of your 3 worker rates ($29.00 to $66.00/h). Offered, never applied by itself.");
  assert.equal(words.worker(choose.workers[2]), "Foreman $66.00/h");
  const avg = chosenOffer(own.choose, "blended");
  assert.equal(avg.labor_class_id, "", "an average is no labor class: this project's labor rate");
  assert.deepEqual(avg.edits.map((e) => e.rate), [1.8932]);
  const fm = chosenOffer(choose, "fm");
  assert.equal(fm.labor_class_id, "fm"); assert.deepEqual(fm.edits.map((e) => e.rate), [2.64, 13.2]);
  assert.equal(chosenOffer(choose, "nobody"), null);
  // a setup rate still wins: no choice
  assert.equal(lineSetupOffer(row, { hours, offer, choose }).choose, undefined);
  // a Library labor twin with no setup rate: a worker's rate to pick (its labor class)
  const twin = { id: "lab1", category: "labor", unit: "ea", hours_per_unit: 1.5 };
  const t = rateOffer(twin, null, choose);
  assert.deepEqual(t.workers.map((w) => w.id), ["app", "jm", "fm"]);
  assert.equal(offerWords(t).none, null); assert.equal(offerWords(t).pick, "Use a worker's rate…");
  assert.equal(rateOffer(twin, null, null).workers, undefined);
  // wired: the gate's choice reaches the estimate line and the chip; the choice applies only on a click
  assert.match(ws, /choose: g\.choose/);
  assert.match(tab, /choose: labor\.choose \|\| null/);
  assert.match(wb, /o\.choose \? <WorkerLaborRateChoice projectId=\{id\} choose=\{o\.choose\} only=\{row\.id\}/);
  const choice = panel.slice(panel.indexOf("export function WorkerLaborRateChoice"), panel.indexOf("async function applyLaborOffer"));
  assert.match(choice, /onClick=\{\(\) => take\("blended"\)\}/);
  assert.doesNotMatch(choice, /useEffect/, "nothing is applied by itself");
  console.log("labor offer: worker rates to choose from: ok");
}

// a price book's labor twin on the estimate line: its own offer with a setup rate; with worker rates only, the line's choice
{
  const { lineTwinOffer } = await import("../frontend/src/lib/laborOffer.js");
  const book = { items: [{ id: "lab1", category: "labor", unit: "sf", hours_per_unit: 0.04 }], setup_labor_rate: null };
  const twinRow = { ...row, cost_item_ref: "lab1" };
  const choose = { blended: { rate: 47.33, n: 3, low: 29, high: 66 }, workers: [], edits: [{ line: "EL-0001", hours_per_unit: 0.04, unit: "sf" }] };
  assert.equal(lineTwinOffer(twinRow, book, { hours, offer: null, choose }), null, "the average and the worker rates are offered instead");
  assert.equal(lineTwinOffer(twinRow, book, { hours, offer: null }).rate, null, "nothing to choose from: the twin's own words");
  assert.equal(lineTwinOffer(twinRow, { ...book, setup_labor_rate: { id: "b", name: "Blended labor rate", rate: 60 } }, { hours, offer: null, choose }).rate, 60);
  console.log("labor offer: a twin's line takes the worker-rate choice: ok");
}
