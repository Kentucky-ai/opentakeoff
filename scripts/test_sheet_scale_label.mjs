// A sheet card shows the scale a person set on the canvas when nothing read one off the sheet (trade check 2026-11-21:
// a free account's cards said "Scale not read" for sheets already scaled at 1/8" = 1'-0" by hand).
import assert from "node:assert/strict";
import { sheetScaleLabel } from "../frontend/src/lib/projectWorkspace.js";
assert.equal(sheetScaleLabel({ named_from_file: true }, { scale_origin: { selected_label: "1/8\" = 1'-0\"" }, units_per_px: 0.0556 }), "1/8\" = 1'-0\" · set by hand");
assert.equal(sheetScaleLabel({ named_from_file: true }, { units_per_px: 0.05 }), "Scale set · set by hand");
assert.equal(sheetScaleLabel({ named_from_file: true }, null), "Scale not read");
assert.equal(sheetScaleLabel({ scale: { label: "1/4\" = 1'-0\"" } }, { scale_origin: { selected_label: "1/8\" = 1'-0\"" } }), "1/4\" = 1'-0\"", "the sheet's own read scale wins");
assert.equal(sheetScaleLabel({}, null), "No scale printed");
console.log("sheet scale label: ok");

// unnumbered sheets of two files list file by file, not interleaved by page number
const { sheetsByDiscipline } = await import("../frontend/src/lib/projectWorkspace.js");
const g = sheetsByDiscipline([{ file: "big.pdf", page: 1 }, { file: "big.pdf", page: 2 }, { file: "a-rotated.pdf", page: 1 }, { file: "big.pdf", page: 3 }]);
assert.deepEqual(g[0].sheets.map((s) => `${s.file}#${s.page}`), ["a-rotated.pdf#1", "big.pdf#1", "big.pdf#2", "big.pdf#3"]);
console.log("unnumbered sheets keep their file together: ok");
