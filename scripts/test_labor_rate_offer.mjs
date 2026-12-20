// node scripts/test_labor_rate_offer.mjs — a price book's labor twin carries hours and waits for a rate (founder rule
// 2026-11-30: the company's setup rate is offered in one click, never applied by itself). Tester 2026-12-15: the estimate
// line still said "Add labor" at $0.00. The line and the Library inspector now say "Labor 1.5 h/EA — use the company
// rate $60.00/h", which gives the twin the setup labor class; with no setup rate they say so and link to where it is set.
// The server half: backend/tests/test_library_drop_columns.py (pricing.twin_labor_rows, readiness.labor_offer).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SETUP_LABOR_HREF, lineRateOffer, offerWords, rateOffer, waitsForRate, withLaborClass } from "../frontend/src/lib/laborOffer.js";

let n = 0;
const setup = { id: "blendedrate1", name: "Blended labor rate", rate: 60 };
const twin = { id: "lab1", name: "Fictional door 3070", code: "DR-1", category: "labor", unit: "ea", unit_cost: null, hours_per_unit: 1.5,
  trade_label: "Doors" };
const book = { setup_labor_rate: setup, items: [{ id: "mat1", name: "Fictional door 3070", code: "DR-1", category: "material", unit: "ea", unit_cost: 412 }, twin] };

// 1. what waits for a rate: a labor item with hours and no price, class or crew
assert.ok(waitsForRate(twin)); n++;
for (const other of [{ ...twin, unit_cost: 96 }, { ...twin, labor_class_id: "blendedrate1" }, { ...twin, crew_id: "c1" }, { ...twin, hours_per_unit: null },
  { ...twin, hours_per_unit: 0 }, { ...twin, category: "material" }, null])
  assert.equal(waitsForRate(other), false, JSON.stringify(other)), n++;

// 2. the offer and its words, with and without the company's setup rate
const offer = rateOffer(twin, setup);
assert.deepEqual(offer, { itemId: "lab1", hours: 1.5, unit: "ea", rate: 60, classId: "blendedrate1", className: "Blended labor rate", perUnit: 90 }); n++;
const words = offerWords(offer);
assert.equal(words.what, "Labor 1.5 h/EA"); n++;
assert.equal(words.use, "Use the company rate $60.00/h"); n++;
assert.equal(words.none, null); n++;
const none = rateOffer(twin, null);
assert.equal(none.rate, null); n++;
assert.equal(none.classId, ""); n++;
assert.equal(offerWords(none).use, null, "never a rate that is not there"); n++;
assert.equal(offerWords(none).none, "No company labor rate yet"); n++;
assert.equal(SETUP_LABOR_HREF, "/setup/labor"); n++;
assert.equal(rateOffer({ ...twin, unit_cost: 96 }, setup), null, "a priced twin offers nothing"); n++;

// 3. the estimate line: an unpriced labor line priced from the twin (the backend's twin_labor_rows line, or a build-up row)
const line = { id: "EL-0001-TWN", role: "labor", cost_category: "labor", cost_item_ref: "lab1", unit_price: null, hours_per_unit: 1.5, labor_twin_of: "d1::fictional door 3070::finish" };
assert.equal(lineRateOffer(line, book).rate, 60); n++;
assert.equal(lineRateOffer({ ...line, unit_price: 90 }, book), null, "a priced line offers nothing"); n++;
assert.equal(lineRateOffer({ ...line, cost_item_ref: "mat1", role: "finish", cost_category: "material" }, book), null); n++;
assert.equal(lineRateOffer({ ...line, addon: true }, book), null); n++;
assert.equal(lineRateOffer(line, { ...book, setup_labor_rate: null }).rate, null, "no setup rate: said, not guessed"); n++;

// 4. taking it gives the twin the labor class (the summary's derived fields are not stored); Undo clears it
assert.deepEqual(withLaborClass({ ...twin, hour_rate: 90, rate_from_hours: true }, "blendedrate1"),
  { id: "lab1", name: "Fictional door 3070", code: "DR-1", category: "labor", unit: "ea", unit_cost: null, hours_per_unit: 1.5, labor_class_id: "blendedrate1" }); n++;
assert.equal(withLaborClass(twin, "").labor_class_id, ""); n++;

// 5. where it is shown: the estimate line, the Library inspector, and the readiness chip's button sets the twin's class
const panel = readFileSync(new URL("../frontend/src/components/ReadinessPanel.jsx", import.meta.url), "utf8");
const offerSrc = readFileSync(new URL("../frontend/src/components/LaborRateOffer.jsx", import.meta.url), "utf8");
assert.doesNotMatch(offerSrc, /\.css"/, "no page styles: the Library inspector imports it"); n++;
assert.match(offerSrc, /onClick=\{apply\}/, "only on a click"); n++;
assert.match(offerSrc, /api\.costbookPut\("items", item\.id, withLaborClass\(item, classId\)\)/, "the twin's labor class"); n++;
assert.match(offerSrc, /<Link className="ot-link" to=\{SETUP_LABOR_HREF\}>/, "no setup rate: links to where it is set"); n++;
assert.match(offerSrc, /label: tx\("Undo"\)/, "with Undo"); n++;
const button = panel.slice(panel.indexOf("export function SetupLaborRateButton"), panel.indexOf("function FixLink"));
assert.match(button, /e\.item_id && offer\.labor_class_id/, "the readiness offer gives a twin its class, not a project rate"); n++;
const wb = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
assert.match(wb, /lineTwinOffer\(row, book, readiness\?\.labor\) \? <div className="es2-meta" data-labor-offer="">/, "a price book's labor twin: its own offer"); n++;
assert.match(wb, /<LaborRateOffer item=\{\(book\?\.items \|\| \[\]\)\.find\(\(i\) => i\.id === row\.cost_item_ref\)\} setup=\{book\?\.setup_labor_rate\}/); n++;
const insp = readFileSync(new URL("../frontend/src/components/library/ItemInspector.jsx", import.meta.url), "utf8");
assert.match(insp, /<LaborRateOffer item=\{laborItem\} setup=\{book\?\.setup_labor_rate\}/); n++;
assert.match(insp, /row\.labor \|\| \(row\.primary\?\.category === "labor" \? row\.primary : null\)/, "the twin, or the labor item itself"); n++;
const routes = readFileSync(new URL("../frontend/src/main.jsx", import.meta.url), "utf8");
const sheets = readFileSync(new URL("../frontend/src/pages/Setup/sheets.js", import.meta.url), "utf8");
assert.match(routes, /path="\/setup\/:sheet\?"/, "the link's route exists"); n++;
assert.match(sheets, /labor: LaborSheet/); n++;
// the estimate re-reads the Library after the offer is taken
const tab = readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
assert.match(tab, /api\.costbook\(\)\.then\(\(b\) => \{ if \(live\) setBook\(b\); \}\)[^\n]*\[api, id, keptTick\]\);/); n++;

console.log(`labor rate offer: ${n} checks passed`);
