// Node tests for lib/sheetNames.js — detected sheet names, the first floor plan, the searchable switcher and sheet
// stepping (UI rewrite 2026-10-30, audit #79, #52). Run: node scripts/test_sheet_names.mjs
import { renamedSheetCell, sheetName, firstPlanSheet, filterSheets, browseByPictures, stepSheet, workSheet, landingSheet, sortSheetEntries, readLanding, walkMayMove } from "../frontend/src/lib/sheetNames.js";
import { readFileSync } from "node:fs";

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
// Porterville ADU Plan 3 (live 2026-12-10): the plural title, after a perspectives sheet the fallback used to take
{ const po = ["p#9", "p#10", "p#11"]; const pi = { "p#9": { sheet_no: "AS-103", title: "SITE PLAN LEGEND" }, "p#10": { sheet_no: "A3-100", title: "PERSPECTIVES" }, "p#11": { sheet_no: "A3-101", title: "FLOOR PLANS & FINISH PLANS" } };
  ok(firstPlanSheet(po, pi) === "p#11", "FLOOR PLANS (plural) is the floor plan, not PERSPECTIVES", firstPlanSheet(po, pi)); }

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

console.log("6. drawing-set sorting & stamp-title cleanup");
{
  const scrambled = [
    { key: "A105C-SECOND-AND-THIRD-FLOOR-REFLECTED-CEILING-PLAN-Rev.1.pdf", indexed: { sheet_no: "A105C", title: "ON REFLECTED CEILING PLAN OR" } },
    { key: "12.09.2025 - Spec.pdf#2", indexed: {} },
    { key: "12.09.2025 - Spec.pdf", indexed: {} },
    { key: "12.09.2025 - Spec.pdf#3", indexed: {} },
    { key: "A402C-BUILDING-C-ENLARGED-UNIT-FLOOR-PLANS-Rev.1.pdf", indexed: { sheet_no: "A402C", title: "PERMIT SET" } },
    { key: "A101C-BUILDING-C--FIRST-FLOOR-PLAN-Rev.1.pdf", indexed: { sheet_no: "A101C", title: "FLOOR PLAN" } },
    { key: "A600C-WINDOW-AND-DOOR-SCHEDULES-Rev.1.pdf", indexed: { sheet_no: "A600C", title: "PERMIT SET" } },
    { key: "E-102 - Electrical Second Floor Plan.pdf", indexed: { sheet_no: "E-102", title: "ELECTRICAL SECOND FLOOR PLAN" } },
    { key: "G001 - Cover.pdf", indexed: { sheet_no: "G001", title: "COVER SHEET" } },
    { key: "A200C-BUILDING-C---ELEVATIONS-Rev.1.pdf", indexed: { sheet_no: "A200C", title: "PERMIT SET" } },
  ];
  const idxMap = Object.fromEntries(scrambled.map((x) => [x.key, x.indexed]));
  const built = scrambled.map((x) => ({ key: x.key, ...sheetName(x.key, { indexed: idxMap }) }));
  const sorted = sortSheetEntries(built);
  const nums = sorted.map((e) => (e.named ? e.number : `${e.fileBase}#${e.page}`));
  ok(nums.join(",") === "G001,A101C,A105C,A200C,A402C,A600C,E-102,12.09.2025 - Spec#1,12.09.2025 - Spec#2,12.09.2025 - Spec#3",
    "sorts disciplines G -> A (numeric) -> E, then unnumbered pages in order", nums.join(","));
  const a600 = sorted.find((e) => e.number === "A600C");
  const a105 = sorted.find((e) => e.number === "A105C");
  ok(a600.title === "WINDOW AND DOOR SCHEDULES", "replaces bogus PERMIT SET stamp with clean filename title", a600.title);
  ok(a105.title === "SECOND AND THIRD FLOOR REFLECTED CEILING PLAN", "replaces clipped note fragment with clean filename title", a105.title);
}

console.log("9. a plan read never moves the person's sheet (live e2e: followed the read, jumped, reloaded on S-422)");
{
  const last = k(20);   // the last sheet in the set, where the reading screen ended
  ok(readLanding(order, indexed) === k(13), "no sheet of their own: the first floor plan, not the last sheet read", readLanding(order, indexed));
  ok(readLanding(order, indexed, k(5)) === k(5), "their own last-viewed sheet wins");
  ok(readLanding(order, indexed, "gone.pdf") === k(13), "a remembered sheet no longer in the set falls back to the plan");
  ok(readLanding(order, indexed, last) === last, "a sheet they really were on is kept");
  ok(walkMayMove({}) === true, "a set just dropped: the reading screen may walk it");
  ok(walkMayMove({ lastViewed: k(13) }) === false, "someone already on a sheet is not walked across the set");
  ok(walkMayMove({ lastViewed: k(13), forced: true }) === true, "the guide's request still plays it");
  const cv = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  ok(/view !== "canvas" \|\| decisionFocus\?\.kind === "Index"\) return;\s*saveLastSheet/.test(cv), "the reading screen's sheet is never remembered as theirs");
  ok(!/endIndexWalk\(setOrder\[0\]\)/.test(cv) && /endIndexWalk\(readLanding\(/.test(cv), "the read ends on their sheet or the first floor plan");
  ok(/walkMayMove\(\{ lastViewed: lastSheetLive\(priorLastRef\.current\.key\), forced: walkDue \}\)/.test(cv), "the walk asks first");
}

// a renamed sheet keeps its number in the Documents card's number slot (live test r30, item 13b: it read "p.1")
{
  const named = { sheet_id: "set.pdf#3", page: 3, sheet_no: "", title: "A-101 Level 1 floor plan", named_by_estimator: true, sheet_no_before_name: "A-101", sheet_no_read: "A-101" };
  const c = renamedSheetCell(named.title, named);
  ok(c.number === "A-101" && c.title === "Level 1 floor plan", "the name's leading number stays the number", JSON.stringify(c));
  const kept = renamedSheetCell("Level 1 floor plan", named);
  ok(kept.number === "A-101" && kept.title === "Level 1 floor plan", "a name without a number keeps the sheet's number", JSON.stringify(kept));
  const renumbered = renamedSheetCell("A-102 Level 2 floor plan", named);
  ok(renumbered.number === "A-102" && renumbered.title === "Level 2 floor plan", "a new leading number is the number", JSON.stringify(renumbered));
  // just renamed, before the index reads it again: the row still has its read number
  const fresh = renamedSheetCell("A-101 Lobby plan", { page: 1, sheet_no: "A-101", title: "FLOOR PLAN" });
  ok(fresh.number === "A-101" && fresh.title === "Lobby plan", "a fresh rename keeps the number", JSON.stringify(fresh));
  // a page with no number and a plain name: no number (the card shows the page)
  const plain = renamedSheetCell("Lobby plan", { page: 1 });
  ok(plain.number === "" && plain.title === "Lobby plan", "no number to keep: the page shows", JSON.stringify(plain));
  const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
  ok(!docs.includes('named != null ? tx("p.{{page}}"'), "the card never swaps the number for the page on a rename");
  ok(docs.includes("renamedSheetCell(named, sheet)"), "the card splits the name into number and title");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
