// A sheet whose title was not read (the Plan Indexer's title "" + title_note: a repeated title-block string or a generic
// label): Documents names it by its number with "Add a title" (frontend/src/lib/sheetNames.js sheetTitleCell,
// components/SheetTitle.jsx, pages/project/DocsTab.jsx). Never "undefined", the dropped text, or a blank cell.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { sheetName, sheetTitleCell } from "../frontend/src/lib/sheetNames.js";

let failed = 0;
function test(name, fn) {
  try { fn(); console.log("ok", name); } catch (e) { failed++; console.log("FAIL", name, "\n ", e?.stack || e); }
}

const note = "title not read (the title block repeats FICTIONAL COUNTY FACILITIES on every sheet)";
const untitled = { sheet_id: "set.pdf#1", page: 1, sheet_no: "A-101", title: "", title_note: note, title_read: "FICTIONAL COUNTY FACILITIES" };

test("an untitled sheet offers Add a title beside its number, never the dropped text", () => {
  const c = sheetTitleCell(untitled);
  assert.deepEqual(c, { number: "A-101", title: "", added: false, addTitle: true, note });
  assert.doesNotMatch(JSON.stringify(c), /undefined|FACILITIES"/);
});

test("a title missing from the row (undefined, null) is not 'undefined'", () => {
  for (const title of [undefined, null, "  "]) {
    const c = sheetTitleCell({ sheet_no: "G-001", title });
    assert.equal(c.title, ""); assert.equal(c.addTitle, true);
  }
  assert.equal(sheetTitleCell(null).addTitle, false);
  assert.equal(sheetTitleCell({ title: "" }).addTitle, false);       // no number either: "Untitled", as before
});

test("a title just added shows at once, beside the number, and stays editable", () => {
  const c = sheetTitleCell(untitled, "Lobby floor plan");
  assert.equal(c.title, "Lobby floor plan"); assert.equal(c.added, true); assert.equal(c.addTitle, false); assert.equal(c.number, "A-101");
  const back = sheetTitleCell({ ...untitled, title: "Lobby floor plan", title_added: true });
  assert.equal(back.added, true);
  assert.equal(sheetTitleCell(untitled, "").addTitle, true);            // cleared: offered again
});

test("a read title is shown as read", () => {
  const c = sheetTitleCell({ sheet_no: "A-102", title: "LEVEL 2 - FLOOR PLAN" });
  assert.equal(c.title, "LEVEL 2 - FLOOR PLAN"); assert.equal(c.added, false); assert.equal(c.addTitle, false);
});

test("the sheet list and the sheet cards use it, saved through the project's sheet names", () => {
  const comp = readFileSync(new URL("../frontend/src/components/SheetTitle.jsx", import.meta.url), "utf8");
  assert.match(comp, /api\.renameSheet\(projectId, sheet\.sheet_id, next\)/);
  assert.match(comp, />\{tx\("Add a title"\)\}</);
  assert.match(comp, /Title not read/);
  const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
  assert.match(docs, /<SheetTitle projectId=\{projectId\} sheet=\{s\} canEdit=\{canEdit\}/);
  assert.match(docs, /sheetTitleCell\(sheet, override\)/);
  assert.match(docs, /"Add a title"/);
  assert.doesNotMatch(docs, /\{s\.title \|\| "Untitled"\}/);            // the list's old cell (blank title -> Untitled) is gone
});

test("the canvas names a sheet by the plan index's resolved title, not an addendum page's raw snapshot", () => {
  // a set whose title blocks print "Administration" on every sheet: the addendum lineage kept the reader's title
  const revisions = { "set.pdf#2": { sheet_no: "A-101", title: "Administration" }, "set.pdf#3": { sheet_no: "A-501", title: "Administration" } };
  const indexed = { "set.pdf#2": { sheet_no: "A-101", title: "LEVEL 1 - FLOOR PLAN" },
                    "set.pdf#3": { sheet_no: "A-501", title: "", title_note: note } };
  assert.equal(sheetName("set.pdf#2", { indexed, revisions }).full, "A-101 LEVEL 1 - FLOOR PLAN");
  const untitledName = sheetName("set.pdf#3", { indexed, revisions });
  assert.equal(untitledName.full, "A-501"); assert.equal(untitledName.title, "");
  // the index has no word on a page: the lineage title still names it
  assert.equal(sheetName("set.pdf#4", { revisions: { "set.pdf#4": { sheet_no: "A-601", title: "DOOR SCHEDULE" } } }).full, "A-601 DOOR SCHEDULE");
});

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("sheet title: all passed");
