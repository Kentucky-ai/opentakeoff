// The Dimension line reads to the quarter inch (live test r30, item 17c: 13'-9½" read 13'-9" — the live readout used the
// whole-inch ftIn and the label the whole-inch dimLabel). lib/units.js dimReadout; the marked set's PDF prints the same
// (backend canvas_export.dim_readout, backend/tests/test_dimension_quarter_inch.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dimReadout, dimLabel } from "../frontend/src/lib/units.js";

assert.equal(dimReadout(13 + 9.5 / 12), `13'-9½"`);
assert.equal(dimReadout(13.79), `13'-9½"`, "as stored (len_ft to 2 places)");
assert.equal(dimReadout(13.75), `13'-9"`);
assert.equal(dimReadout(2 + 0.25 / 12), `2'-0¼"`);
assert.equal(dimReadout(2 + 0.75 / 12), `2'-0¾"`);
assert.equal(dimReadout(11.999), `12'-0"`, "12 inches roll up to the next foot");
assert.equal(dimReadout(-1.5), `-1'-6"`);
assert.equal(dimReadout(3.81 / 0.3048, "metric"), "3.81 m");
assert.equal(dimReadout(NaN), "");
assert.equal(dimLabel(13.75), `13'-9"`, "other labels unchanged");

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /const span = spanAt\(\[markupDraft, cur\]\);\s*if \(span\.status === "resolved"\) txt = dimReadout\(span\.feet, units\);/, "the live readout");
assert.match(canvas, /const dimText = \[Number\(m\.len_ft\) > 0 \? dimReadout\(m\.len_ft, units\)/, "the label on the sheet");
assert.match(canvas, /m\.type === "dimension" && Number\(m\.len_ft\) > 0 \? dimReadout\(m\.len_ft, units\)/, "the markup list");
const pdf = readFileSync(new URL("../backend/canvas_export.py", import.meta.url), "utf8");
assert.match(pdf, /lbl = dim_readout\(len_ft\)/, "the marked set");
console.log("dimension readout: ok");

// Check a dimension reads the same quarter inch (retest: it read 39′ 11″ through the whole-inch fmtCheckLen while the
// Dimension line read 39'-10¾"): the live chip, the label on the sheet and the card.
assert.match(canvas, /const span = spanAt\(\[check\[0\], cur\]\);\s*if \(span\.status === "resolved"\) txt = dimReadout\(span\.feet, units\)/, "check: the live readout");
assert.match(canvas, /paintOrder="stroke">\{dimReadout\(checkFeet, units\)\}<\/text>/, "check: the label on the sheet");
assert.match(canvas, /<b style=\{\{ fontFamily: "var\(--f-mono\)" \}\}>\{dimReadout\(checkFeet, units\)\}<\/b>/, "check: the card");
assert.doesNotMatch(canvas, /fmtCheckLen\(checkFeet/, "no whole-inch check readout left");
console.log("check a dimension readout: ok");
