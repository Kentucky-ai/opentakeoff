// node scripts/test_library_bulk_scope.mjs — Library › Items › "Change price…": a scope that matches none of the selection
// changes nothing (QA 2026-11-30: idsFor() gave [] and the server read an empty list as "every row"). The server half is
// backend/tests/test_estimate_workbench_b.py::test_bulk_price_change_with_an_empty_scope_changes_nothing.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../frontend/src/components/library/ItemsSection.jsx", import.meta.url), "utf8");
const sheet = src.slice(src.indexOf("function BulkSheet"), src.indexOf("async function applyTag"));
let n = 0;
const preview = sheet.slice(sheet.indexOf("async function previewPrice"), sheet.indexOf("async function applyPrice"));
const apply = sheet.slice(sheet.indexOf("async function applyPrice"));
// the preview never sends an empty list
assert.match(preview, /const ids = idsFor\(scope\);\s*\n[^\n]*\n\s*if \(!ids\.length\) \{[^}]*setPreview\(\{[^}]*rows: \[\][^}]*\}\); return; \}/); n++;
assert.ok(preview.indexOf("if (!ids.length)") < preview.indexOf("api.costbookBulkAdjust"), "the empty check comes before the call"); n++;
// applying never sends an empty list either
assert.match(apply, /if \(!ids\.length\) return;/); n++;
assert.ok(apply.indexOf("if (!ids.length) return;") < apply.indexOf("api.costbookBulkAdjust"), "the empty check comes before the call"); n++;
assert.doesNotMatch(sheet, /all: true/, "the selection sheet never asks for the whole library"); n++;
// a percent with a decimal comma reads
assert.match(preview, /parseDecimalInput\(value, \{ grouping: false, allowNegative: true \}\)/); n++;
console.log(`test_library_bulk_scope: ${n} assertions passed`);
