// A library condition with a long tag must not push its unit and price off the Add-condition dialog row (sweep-03):
// the tag shortens with an ellipsis, the unit and price never shrink.
import fs from "node:fs";
import assert from "node:assert/strict";
const css = fs.readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8");
const rule = (sel) => (css.match(new RegExp(`${sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*\\{([^}]*)\\}`)) || [])[1] || "";
const tag = rule(".cv-lib-row b");
for (const need of ["min-width: 0", "overflow: hidden", "text-overflow: ellipsis", "white-space: nowrap"]) assert(tag.includes(need), `.cv-lib-row b needs ${need}`);
assert(rule(".cv-lib-row .cv-add-unit").includes("flex-shrink: 0"), "the unit never shrinks");
assert(rule(".cv-lib-price").includes("flex-shrink: 0"), "the price never shrinks");
console.log("condition library row css: ok");

// The profile import's confirmation lists each line as its own paragraph (a joined string rendered as one wall of
// text) and names what it skipped.
const panel = fs.readFileSync(new URL("../frontend/src/components/ConditionLibraryPanel.jsx", import.meta.url), "utf8");
assert(!/body:\s*lines\.join/.test(panel), "the import summary is paragraphs, not one joined string");
assert(/lines\.map\(\(l, i\) => <p key=\{i\}/.test(panel), "each summary line is a paragraph");
assert(/plan\.skipped\.map\(/.test(panel), "the summary names each skipped entry");
console.log("profile import summary: ok");

// In a metric job the Add-condition dialog's "your conditions" rows show m / m² / m³ like its Measure buttons, not LF / SF.
const dialog = fs.readFileSync(new URL("../frontend/src/components/AddConditionDialog.jsx", import.meta.url), "utf8");
assert(/measureUnit\(e\.measure_kind, units\)/.test(dialog), "library rows take the job's units");
assert(/<LibrarySection units=\{units\}/.test(dialog), "the dialog hands its units to the library rows");
console.log("library rows follow the job's units: ok");

// A condition's tag is at most 60 characters everywhere a person types one — the company library (condition_library.MAX_TAG)
// truncates there, and two long tags sharing a first 60 characters would overwrite each other's saved entry.
assert(/id="add-cond-tag"[^>]*maxLength=\{60\}/.test(dialog), "the new-tag box stops at 60");
const tagInput = fs.readFileSync(new URL("../frontend/src/components/ConditionTagInput.jsx", import.meta.url), "utf8");
assert(/maxLength=\{60\}/.test(tagInput), "the rename box stops at 60");
console.log("tag length: ok");
