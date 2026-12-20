// The sheet picker (components/assistant/SheetPicker.jsx, rows from lib/sheetPickerRows.js) lists every sheet of the
// project (tester 2026-12-15: "only 14 sheets"). A file whose page count the manifest has not stamped yet once listed as
// one row; the count now comes from whatever knows it (manifest, page sizes, the index's file row, the index's sheets).
// Fictional set only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { filePageCount, pagesUnknown, pickerRows } from "../frontend/src/lib/sheetPickerRows.js";

const keyOf = (name, p) => (p === 1 ? name : `${name}#${p}`);

{ // one 45-page set, the manifest's count not stamped yet, the index knows it
  const files = [{ name: "Fictional Clinic Set.pdf" }];
  const index = { files: [{ name: "Fictional Clinic Set.pdf", pages: 45 }], sheets: [] };
  const rows = pickerRows(files, index);
  assert.equal(rows.length, 45, "every page of the set");
  assert.equal(new Set(rows.map((r) => r.sheet_id)).size, 45);
  assert.equal(rows[44].sheet_id, "Fictional Clinic Set.pdf#45");
}
{ // 14 files, no counts anywhere but the index's sheet rows (45 sheets in all), many without a number or title
  const files = Array.from({ length: 14 }, (_, i) => ({ name: `Part ${i + 1}.pdf` }));
  const sheets = [];
  let total = 0;
  files.forEach((f, i) => {
    const n = i < 3 ? 6 : i < 8 ? 3 : 2;   // 3×6 + 5×3 + 6×2 = 45
    for (let p = 1; p <= n; p++, total++) sheets.push({ sheet_id: keyOf(f.name, p), file: f.name, page: p, sheet_no: p % 2 ? `A-${i}${p}` : "", title: "" });
  });
  assert.equal(total, 45);
  const rows = pickerRows(files, { files: [], sheets });
  assert.equal(rows.length, 45, `all 45 sheets, not one per file (${rows.length})`);
  assert.deepEqual(new Set(rows.map((r) => r.sheet_id)), new Set(sheets.map((s) => s.sheet_id)));
}
{ // page sizes count too; a 45-file set of single pages lists 45
  assert.equal(filePageCount({ name: "S.pdf", page_sizes: Array(45).fill([2592, 1728]) }, null), 45);
  const files = Array.from({ length: 45 }, (_, i) => ({ name: `Sheet ${i + 1}.pdf`, pages: 1 }));
  assert.equal(pickerRows(files, null).length, 45);
}
{ // an unknown count is said, so the picker asks again
  assert.equal(pagesUnknown([{ name: "New.pdf" }], { files: [{ name: "New.pdf", pages: 0 }], sheets: [] }), true);
  assert.equal(pagesUnknown([{ name: "New.pdf", pages: 3 }], null), false);
  assert.equal(pagesUnknown([{ name: "Old.pdf", superseded_by: "New.pdf" }], null), false);
}
{ // the picker renders every row it built: no slice or page size on the list
  const page = readFileSync(new URL("../frontend/src/components/assistant/SheetPicker.jsx", import.meta.url), "utf8");
  assert.match(page, /shown\.map\(/);
  assert.ok(!/shown\.slice\(|rows\.slice\(/.test(page), "no cap on the listed sheets");
  assert.match(page, /pagesUnknown\(/, "an unstamped count is asked for again");
}
console.log("sheet picker: every sheet of a 45-sheet set is listed");
