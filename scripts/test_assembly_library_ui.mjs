// Library → 04 Assemblies, QA walk 2026-12-15:
//   the trade read "Mechanical / Hvac" (the picked label stored lower-case, then title-cased) and a recipe's "flooring"
//   showed as its id; the index's "04 Assemblies" count stayed at what the page opened with; and the sticky Save bar
//   covered the bottom of the component card ("Waste %", "Priced from") on a saved assembly.
import assert from "node:assert/strict";
import fs from "node:fs";
import { tradeLabelText, tradeOfLabelText } from "../frontend/src/lib/tradeWords.js";

// the field shows the catalogue's label and stores the trade id
assert.equal(tradeLabelText("mechanical"), "Mechanical / HVAC");
assert.equal(tradeLabelText("mechanical / hvac"), "Mechanical / HVAC", "an assembly saved with the label lists as the label");
assert.equal(tradeLabelText("flooring"), "Flooring");
assert.equal(tradeOfLabelText("Mechanical / HVAC"), "mechanical");
assert.equal(tradeOfLabelText("mechanical / hvac"), "mechanical");
assert.equal(tradeOfLabelText("Flooring"), "flooring");
assert.equal(tradeOfLabelText("flooring"), "flooring");
assert.equal(tradeOfLabelText("Drywall & framing"), "drywall");
assert.equal(tradeOfLabelText("Finish carpentry"), "wood base");
assert.equal(tradeOfLabelText("Ductwork insulation"), "ductwork insulation", "a typed trade is kept (lower-case, as the server stores it)");
assert.equal(tradeOfLabelText(""), "");
console.log("assembly trade: the catalogue's label on screen, its id saved");

const panel = fs.readFileSync(new URL("../frontend/src/components/AssemblyLibraryPanel.jsx", import.meta.url), "utf8");
assert.doesNotMatch(panel, /toUpperCase\(\)\);\s*$/m, "no title-casing of a trade id");
assert.match(panel, /const tradeName = \(t\) => tradeLabelText\(t\)/);
assert.match(panel, /\{a\.trade \? tradeName\(a\.trade\) : tx\("Any trade"\)\}/, "the list prints the label");
assert.match(panel, /<TradeField key=\{draft\.id \|\| "draft"\} trade=\{draft\.trade\}/, "the editor's field shows the label");
assert.match(panel, /trade: tradeOfLabelText\(draft\.trade \|\| ""\)/, "a save stores the trade id");
const css = fs.readFileSync(new URL("../frontend/src/pages/Library.css", import.meta.url), "utf8");
assert.doesNotMatch(css, /\.lib-asm-meta \{[^}]*text-transform: capitalize/, "the label is shown as the catalogue writes it");
const picker = fs.readFileSync(new URL("../frontend/src/components/ConditionAssemblyPicker.jsx", import.meta.url), "utf8");
assert.match(picker, /\{row\.name\} · \{tradeLabelText\(row\.trade \|\| \(flooringOn \? "flooring" : ""\)\) \|\| tx\("no trade"\)\}/, "Price with names the trade as the catalogue does");
console.log("assembly trade: list, recipes and editor print the trade catalogue's label");

// the index count follows a save, a delete and an import
assert.equal((panel.match(/changed\(\);/g) || []).length, 3, "save, delete and import each refresh the Library's counts");
const page = fs.readFileSync(new URL("../frontend/src/pages/Library.jsx", import.meta.url), "utf8");
assert.match(page, /<AssemblyLibraryPanel [^>]*onChanged=\{data\.reload\}/, "the page reloads the Library behind the index counts");
console.log("assembly count: the index follows the panel's changes");

// the Save bar sticks only while there is something to save, and above the test table's sticky head
assert.match(panel, /<footer className="lib-asm-foot" data-sticky=\{!ro && dirty \? "" : undefined\}>/);
assert.match(css, /\.lib-asm-foot\[data-sticky\] \{ position: sticky; bottom: -96px; \}/);
assert.match(css, /\.lib-asm-foot \{ position: relative; z-index: 3;/);
assert.doesNotMatch(css, /\.lib-asm-foot \{ position: sticky/, "a saved assembly's bar does not cover the card");
console.log("assembly card: the Save bar no longer covers Waste % and Priced from");

// retest 16: a Labor line linked to a material-only item said "Complete."; "Priced from" listed every item whatever the
// line's cost type; the productivity picker offered only "None"
{
  const { costTypeOf, entryTypeOf, pricedFromChoices, typeMismatches } = await import("../frontend/src/lib/assemblyCalc.js");
  const priceable = [{ id: "m1", name: "Fictional LVT", category: "material", unit: "sf" }, { id: "l1", name: "Fictional LVT", category: "labor", unit: "sf" },
    { id: "e1", name: "Fictional floor scraper", rate: 85, period: "day" }, { id: "s1", name: "Fictional prep sub", category: "subcontract" }];
  assert.equal(costTypeOf({ role: "labor" }), "labor"); assert.equal(costTypeOf({}), "material"); assert.equal(entryTypeOf(priceable[2]), "equipment");
  assert.deepEqual(pricedFromChoices({ cost_category: "labor" }, priceable).map((x) => x.id), ["l1"], "a Labor line lists labor items");
  assert.deepEqual(pricedFromChoices({ cost_category: "material" }, priceable).map((x) => x.id), ["m1"]);
  assert.deepEqual(pricedFromChoices({ cost_category: "equipment" }, priceable).map((x) => x.id), ["e1"]);
  assert.deepEqual(pricedFromChoices({ cost_category: "labor", cost_item_ref: "m1" }, priceable).map((x) => x.id), ["m1", "l1"], "what it links stays listed");
  assert.deepEqual(typeMismatches([{ cost_category: "labor", cost_item_ref: "m1" }, { cost_category: "material", cost_item_ref: "m1" }, { cost_category: "labor", cost_item_ref: "l1" }], priceable),
    [{ i: 0, type: "labor", other: "material" }], "a Labor line priced from a material-only item is not complete");
  const ui = fs.readFileSync(new URL("../frontend/src/components/AssemblyLibraryPanel.jsx", import.meta.url), "utf8");
  assert.match(ui, /: mismatched\.length \? <><StatusMark status="needs" decorative \/> \{tx\("Component \{\{n\}\} is a \{\{type\}\} line priced from a \{\{other\}\} item/, "the footer says it before Complete.");
  assert.match(ui, /pricedFromChoices\(c, priceable\)\.map/, "Priced from is filtered by the line's cost type");
  assert.match(ui, /data-no-productivity=""><span>\{tx\("Or a productivity rate"\)\}<\/span><small>\{tx\("No production rates in the company library yet\."\)\}/, "no lone None");
  console.log("assembly card: cost types match, the productivity picker says when there is none");
}
