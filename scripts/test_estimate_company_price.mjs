// "Use a company price" on an estimate line (tester 2026-12-15, fictional): HVAC items came first for a door line (the
// list was the Library's order), and a door priced from it read "this bid only" with no labor offer (the pick was stored
// as a bare price for the bid). The list is ranked by what the line is (lib/libraryCodePrice.js rankForLine), and the pick
// binds the line to the Library item (backend line_override cost_item: backend/tests/test_line_company_price.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { rankForLine } from "../frontend/src/lib/libraryCodePrice.js";

const item = (id, name, extra = {}) => ({ id, name, unit: "ea", unit_cost: 100, category: "material", ...extra });
const items = [
  item("rtu", "Fictional rooftop unit 5 ton", { trade: "mechanical" }),
  item("diff", "Fictional 24x24 supply diffuser", { trade: "mechanical" }),
  item("hm", "Fictional hollow metal door 3068", { trade: "doors" }),
  item("wd7", "Fictional wood door 3070", { trade: "doors" }),
  item("wd", "Fictional wood door 3068 solid core", { trade: "doors" }),
  item("fr", "Fictional hollow metal frame 3068 KD", { trade: "doors" }),
  item("lock", "Fictional lever lockset", { trade: "doors" }),
];
const ids = (row) => rankForLine(row, items).map((x) => x.id);

// a wood 3068 door: the wood 3068 first, the other doors after, the frame and hardware later, HVAC last
let got = ids({ item: "Door type D-2", schedule_text: "Wood door 3-0x6-8, solid core", finish_tag: "D-2", trade: "doors" });
assert.equal(got[0], "wd", got.join(" "));
assert.ok(got.indexOf("hm") < got.indexOf("rtu") && got.indexOf("wd7") < got.indexOf("diff"), got.join(" "));
assert.deepEqual(got.slice(-2).sort(), ["diff", "rtu"], "the HVAC items come last for a door line");
// a code the line goes by comes first
got = rankForLine({ item: "DR-HM-3068", finish_tag: "DR-HM-3068" }, [...items, item("code", "Fictional premium door", { code: "DR-HM-3068" })]).map((x) => x.id);
assert.equal(got[0], "code");
// an HVAC line the other way round
got = ids({ item: "Supply diffuser 24x24", trade: "mechanical" });
assert.equal(got[0], "diff");
assert.ok(got.indexOf("rtu") < got.indexOf("wd"), "its own trade before another's");
// a line that says nothing it can be ranked by keeps the Library's order
assert.deepEqual(rankForLine({ item: "Mobilization" }, items.map((x) => ({ ...x, trade: "" }))).map((x) => x.id), items.map((x) => x.id));

// the estimate: the picker ranks, and a pick on a takeoff material line binds the line to the item
const src = readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
const picker = src.slice(src.indexOf("function PriceItemPicker("), src.indexOf("function PriceItemPicker(") + 1500);
assert.match(picker, /: rankForLine\(row, \(book\?\.items \|\| \[\]\)\.filter\(/);
assert.match(src, /selected\.line_key && \(selKind \|\| "material"\) === "material" \? priceFromCompanyItem\(selected, o\)/);
const fn = src.slice(src.indexOf("async function priceFromCompanyItem("), src.indexOf("async function priceFromCompanyItem(") + 400);
assert.match(fn, /await onEdit\("line_override", \{ cost_item: item\.id \}, row\.line_key\);/);
assert.match(fn, /if \(row\.matched_by === "override"\) await onRate\("material", row\.item, 0,/, "a price typed before gives way to the item");

// "Close in your Library" (one click under a line that needs a price) binds the same way, for an item in the line's unit
assert.match(src, /else if \(kind === "material" && row\.line_key && item\?\.id && item\.category !== "labor" && item\.converted_cost == null\) attempt\(`\$\{row\.id\}:rate`, \(\) => priceFromCompanyItem\(row, item\)\);/);

console.log("estimate company price: ok");
