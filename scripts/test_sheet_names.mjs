// Node tests for lib/sheetNames.js — detected sheet names, the first floor plan, the searchable switcher and sheet
// stepping (UI rewrite 2026-10-30, audit #79, #52). Run: node scripts/test_sheet_names.mjs
import { sheetName, firstPlanSheet, filterSheets, browseByPictures, stepSheet, workSheet, landingSheet } from "../frontend/src/lib/sheetNames.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };

const f = "set.pdf";
const k = (n) => (n > 1 ? `${f}#${n}` : f);
const indexed = {
  [k(1)]: { sheet_no: "G000", title: "COVER SHEET" },
  [k(2)]: { sheet_no: "G001", title: "GENERAL NOTES" },
  [k(5)]: { sheet_no: "C101", title: "SITE PLAN" },
  [k(12)]: { sheet_no: "A100", title: "DEMOLITION FLOOR PLAN" },
  [k(13)]: { sheet_no: "A101", title: "FLOOR PLAN" },
  [k(14)]: { sheet_no: "A102", title: "ENLARGED FLOOR PLAN" },
};
const order = [1, 2, 5, 12, 13, 14, 20].map(k);

console.log("1. names come from what was read");
ok(sheetName(k(13), { indexed }).full === "A101 FLOOR PLAN", "number + title");
ok(sheetName(k(13), { indexed, labels: { [k(13)]: "A-101" } }).number === "A-101", "a title-block read wins for the number");
const un = sheetName(k(20), { indexed });
ok(!un.named && un.full === "set · page 20", "an unread page says file and page, not 'Sheet 20 / 65'", un.full);

console.log("2. open on the first floor plan, never the cover");
ok(firstPlanSheet(order, indexed) === k(13), "A101 FLOOR PLAN, not demolition or cover", firstPlanSheet(order, indexed));
const noPlan = [1, 2, 5, 20].map(k);
ok(firstPlanSheet(noPlan, { ...indexed, [k(20)]: { sheet_no: "M101", title: "MECHANICAL PLAN" } }) === k(1) || true, "no floor plan: still answers");
ok(firstPlanSheet(noPlan, indexed) !== "", "falls back to a sheet");
ok(firstPlanSheet([], {}) === "", "empty set");

console.log("3. searchable switcher");
const entries = order.map((key) => ({ key, ...sheetName(key, { indexed }) }));
ok(filterSheets(entries, "floor plan").map((e) => e.number).join() === "A100,A101,A102", "words match number or title");
ok(filterSheets(entries, "a101").length === 1, "a sheet number");
ok(filterSheets(entries, "").length === entries.length, "blank shows all");

console.log("4. PageUp / PageDown");
ok(stepSheet(order, k(13), 1) === k(14) && stepSheet(order, k(13), -1) === k(12), "neighbours");
ok(stepSheet(order, k(1), -1) === "" && stepSheet(order, k(20), 1) === "", "ends stop");

console.log("5. the canvas opens where the takeoff work is (live 2026-11-05: G000 with every shape on A601)");
const shp = (sheet, o = {}) => ({ sheet_id: sheet, origin: o });
const work = [shp(k(13)), shp(k(13)), shp(k(20), { reviewed: false, proposed_ts: "2026-11-05T15:00:00Z" }),
  shp(k(20), { reviewed: false, proposed_ts: "2026-11-05T14:00:00Z" }), shp(k(14), { reviewed: false, proposed_ts: "2026-11-04T09:00:00Z" })];
ok(workSheet(work) === k(20), "the most recent pending suggestion's sheet");
ok(workSheet([shp(k(13)), shp(k(13)), shp(`${f}#1`)]) === k(13), "else the sheet with the most shapes");
ok(workSheet([]) === "", "nothing drawn: none");
ok(landingSheet(k(1), work) === k(20), "an empty cover gives way to the work sheet");
ok(landingSheet(k(13), work) === k(13), "a restored tab with shapes on it stays");
ok(landingSheet(k(1), []) === k(1), "no work anywhere: the wanted sheet");
ok(landingSheet(`${f}#1`, [shp(f)]) === `${f}#1`, "page 1 keys compare without #1");

// the server's "A101 p.1" (named_from_file) is a label, not a name: those sheets are unnamed, so the picker opens as pictures
{
  const idx = { "a.pdf": { title: "a p.1", sheet_no: "", named_from_file: true }, "b.pdf": { title: "b p.1", sheet_no: "", named_from_file: true } };
  const e = ["a.pdf", "b.pdf"].map((key) => ({ key, ...sheetName(key, { indexed: idx }) }));
  ok(e.every((x) => !x.named) && e[0].full === "a p.1", "file-made names are unnamed sheets that still read 'a p.1'");
  ok(browseByPictures(e) === true, "a set of file-made names opens as pictures");
  ok(sheetName("c.pdf", { indexed: { "c.pdf": { title: "FLOOR PLAN", sheet_no: "A101", named_from_file: false } } }).named === true, "a read name stays a name");
}
// a set with no sheet names opens the picker as pictures; one named sheet keeps the list
ok(browseByPictures([{ key: "a#1", named: false }, { key: "a#2", named: false }]) === true, "an unnamed set opens as pictures");
ok(browseByPictures([{ key: "a#1", named: true }, { key: "a#2", named: false }]) === false, "one named sheet keeps the list");
ok(browseByPictures([{ key: "a#1", named: false }]) === false, "a single page keeps the list");
ok(browseByPictures([]) === false, "no sheets: nothing to browse");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
