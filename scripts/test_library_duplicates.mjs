// A code or name typed in the Library that another item already has is asked about before it saves (W9): a duplicate
// typed by hand saved with no word, and the next import or picker could not tell the two apart.
import assert from "node:assert/strict";
import { duplicatesOf, productRows } from "../frontend/src/lib/libraryItems.js";

const rows = productRows([
  { id: "m1", name: "Fictional tile", code: "TL-1", unit: "sf", unit_cost: 4, category: "material" },
  { id: "l1", name: "Fictional tile", code: "TL-1", unit: "sf", unit_cost: 2, category: "labor" },   // its labor twin
  { id: "m2", name: "Fictional base", code: "WB-1", unit: "lf", unit_cost: 2, category: "material" },
]);
const tile = rows.find((r) => r.key === "m1");

assert.deepEqual(duplicatesOf({ name: "Fictional grout", code: "GR-1" }, rows), [], "a new name and code");
let d = duplicatesOf({ name: "fictional TILE ", code: "" }, rows);
assert.deepEqual(d.map((x) => [x.field, x.row.key]), [["name", "m1"]], "the same name, whatever its case and spaces");
d = duplicatesOf({ name: "Fictional grout", code: "wb-1" }, rows);
assert.deepEqual(d.map((x) => [x.field, x.row.key]), [["code", "m2"]], "the same code");
// the item being edited is not its own duplicate, nor is its labor twin
assert.deepEqual(duplicatesOf({ name: "Fictional tile", code: "TL-1" }, rows, tile), []);
// renaming the base to the tile's name and code is both
d = duplicatesOf({ name: "Fictional tile", code: "TL-1" }, rows, rows.find((r) => r.key === "m2"));
assert.deepEqual(d.map((x) => x.field).sort(), ["code", "name"]);
// a labor item typed with its material's name and code is that material's twin, not a duplicate
const solo = productRows([{ id: "l9", name: "Fictional sealer", code: "SL-1", unit: "sf", unit_cost: 1, category: "labor" }]);
assert.deepEqual(duplicatesOf({ name: "Fictional sealer", code: "SL-1", category: "material" }, solo), []);
assert.equal(duplicatesOf({ name: "Fictional sealer", category: "labor" }, solo).length, 1);
console.log("library: a duplicate code or name is named before it saves");
