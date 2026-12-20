// Bid settings › Add-ons (tester report W5 on 90d2dcfa9): a quantity of -4 (or letters) was sent as typed, the server's
// own error text came back in a toast and the box kept "-4". The panel now refuses it before anything is sent, with the
// words the grid's add-on cells use, and puts the saved figure back; a credit's price may still be negative.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { addonEntryRefusal } from "../frontend/src/lib/estimateGrid.js";

assert.equal(addonEntryRefusal("qty", ""), null, "blank counts as one");
assert.equal(addonEntryRefusal("qty", "4"), null);
assert.equal(addonEntryRefusal("qty", "0"), null);
assert.equal(addonEntryRefusal("qty", "-4"), "Enter a quantity of 0 or more.");
assert.equal(addonEntryRefusal("qty", "abc"), "Type the quantity with a decimal point (12.5) and commas only for thousands (1,250.5).");
assert.equal(addonEntryRefusal("qty", "1e9"), "Type the quantity with a decimal point (12.5) and commas only for thousands (1,250.5).");
assert.equal(addonEntryRefusal("unit_cost", "12.50"), null);
assert.equal(addonEntryRefusal("unit_cost", "-5"), "Enter a price of 0 or more.");
assert.equal(addonEntryRefusal("unit_cost", "-5", { credit: true }), null, "a credit's price may be negative");
assert.equal(addonEntryRefusal("unit_cost", "abc"), "Type the price with a decimal point (12.50) and commas only for thousands (1,250.50).");

const src = readFileSync(new URL("../frontend/src/pages/project/EstimateTab.jsx", import.meta.url), "utf8");
for (const field of ["qty", "unit_cost"]) {
  const at = src.indexOf(`<DraftInput field="${field}" legacyKey={JSON.stringify(num(a.${field}))}`);
  assert.ok(at > 0, `the panel's ${field} box`);
  const blur = src.slice(at, src.indexOf("style=", at));
  assert.ok(blur.includes(`addonEntryRefusal("${field}"`), `the ${field} box refuses before it saves`);
  assert.ok(blur.indexOf(`addonEntryRefusal("${field}"`) < blur.indexOf("commitAddon("), `the ${field} box checks first`);
  assert.match(blur, /e\.target\.value = /, `the ${field} box puts the saved figure back`);
}
console.log("add-on panel figures: ok");
