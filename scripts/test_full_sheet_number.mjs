// A project code read as a sheet number ("ABC01" on ABC01-E-R-104-0) gives way to the full number in the file name.
import assert from "node:assert";
import { fullSheetNumber, sheetName } from "../frontend/src/lib/sheetNames.js";

const file = "ABC01-E-R-104-0 Electrical Containment Plan.pdf";
assert.equal(fullSheetNumber("ABC01", file), "ABC01-E-R-104-0");
assert.equal(fullSheetNumber("ABC01", "Abc01-e-r-109-a.pdf"), "ABC01-E-R-109-A");
assert.equal(sheetName(`${file}#1`, { indexed: { [`${file}#1`]: { sheet_no: "ABC01" } } }).number, "ABC01-E-R-104-0");
// a real sheet number stays as read
assert.equal(fullSheetNumber("A-101", "A-101 First Floor.pdf"), "A-101");
assert.equal(fullSheetNumber("A101", "A101-FLOOR-PLAN.pdf"), "A101");
assert.equal(fullSheetNumber("A101", "A101 - 2024-05.pdf"), "A101");
assert.equal(fullSheetNumber("M101", "M101-REV-2.pdf"), "M101");
assert.equal(fullSheetNumber("A101", "A101-REV-12.pdf"), "A101");
assert.equal(fullSheetNumber("E1", "set.pdf"), "E1");
console.log("full sheet number: ok");
