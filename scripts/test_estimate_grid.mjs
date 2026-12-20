import assert from "node:assert/strict";
import { takeoffQtyInUnit, unitsFor, costColumn, costTiles, filterLines, groupLines, lineStatus, markupStack, nextCell, pageGroups, placeholderSummary,
  rateKind, sellFactors, sellUnitPrice, libraryItems, libraryMatches, libraryFields, itemPrice, sectionOf, rateCellText, shownLine, pricedShare, lineNeedsPrice, parsePastedPrices, rememberBody, rememberSkip, bookItemFor, priceSourceWords, qtyFromWord, conditionMeasured, measuredWords } from "../frontend/src/lib/estimateGrid.js";

// The County priced estimate's totals (stack engine), as the audit saw them.
const totals = { cost: 2213.2, labor_cost: 458.73, hard_material_cost: 1754.47, material_cost: 1720.07, bid_total: 3338.54,
  by_category: { labor: 458.73, material: 1720.07, equipment: 0, subcontract: 0, other: 0, travel: 0 },
  markup_steps: [
    { id: "freight", kind: "cost", name: "Materials handling", categories: ["material"], rate_pct: 2, base: 1720.07, amount: 34.4, total: 2213.2 },
    { id: "labor_margin", kind: "margin", name: "Labor margin", categories: ["labor"], rate_pct: 25, base: 458.73, amount: 152.91, total: 2366.11 },
    { id: "material_margin", kind: "margin", name: "Material margin", categories: ["material"], rate_pct: 20, base: 1754.47, amount: 438.62, total: 2804.73 },
    { id: "tax", kind: "tax", name: "Sales tax", categories: ["material"], rate_pct: 7, base: 2193.09, amount: 153.52, total: 2958.24 },
    { id: "overhead", kind: "sell", name: "Overhead", categories: ["labor", "material"], rate_pct: 10, base: 2213.2, amount: 221.32, total: 3179.56 },
    { id: "profit", kind: "sell", name: "Profit", categories: ["labor", "material", "travel"], rate_pct: 5, base: 3179.56, amount: 158.98, total: 3338.54 },
    { id: "round", kind: "round", name: "Round up", round_to: 0, amount: 0, total: 3338.54 }] };

const stack = markupStack(totals, {});
assert.equal(stack.rows.map((r) => r.id).join(), "freight,labor_margin,material_margin,tax,overhead,profit,round", "engine order, never re-sorted");
assert.equal(Math.round(stack.direct * 100) / 100, 2178.8, "line costs exclude the handling step the engine adds to cost");
assert.equal(stack.rows.at(-1).running, 3338.54);
assert.equal(stack.rows.find((r) => r.id === "profit").field, "profit_pct");
assert.equal(stack.rows.find((r) => r.id === "tax").field, "tax_rate_pct");
assert.ok(!stack.rows.some((r) => /blended|labor \+ material/i.test(r.name)), "no unexplained blended margin row");

// Legacy totals (no steps) read the same way and still reconcile.
const legacy = markupStack({ cost: 110, labor_cost: 60, material_cost: 50, hard_material_cost: 50, labor_bid: 75, hard_material_bid: 60,
  tax: 3, overhead: 0, bid_total: 138, tax_rate_pct: 5, labor_margin_pct: 20, material_margin_pct: 16.67 }, { profit_pct: 0 });
assert.equal(legacy.rows.find((r) => r.id === "labor_margin").amount, 15);
assert.equal(legacy.rows.find((r) => r.id === "profit").rate, 0, "profit is always on the stack, even at 0");

// The tiles are the lines as printed (fix round F1, 2026-10-31: Material used to carry the handling step, $1,754.47
// here, while the lines summed to $1,720.07): Material and Labor = Σ their lines, handling sits in Markups, and the four
// tiles add up to the bid total. scripts/test_estimate_reconcile.mjs pins the arithmetic on the reviewer's bid.
const tiles = costTiles({ totals, lines: [{ role: "labor", cost_category: "labor", qty: 10, unit_price: 45.873, extended: 458.73, hours: null },
  { role: "finish", cost_category: "material", qty: 100, unit_price: 17.2007, extended: 1720.07 }] });
assert.deepEqual([tiles.material, tiles.labor, tiles.other, tiles.markups, tiles.total], [1720.07, 458.73, 0, 1159.74, 3338.54]);
assert.equal(tiles.hours, null, "no production rate on any labor line: hours are not set, never 0");
assert.equal(tiles.hoursMissing, 1);

// Sell factors reconcile to the bid total.
const f = sellFactors(totals);
const sell = totals.by_category.labor * f.labor + totals.by_category.material * f.material;
assert.ok(Math.abs(sell - totals.bid_total) < 0.02, `sell ${sell} reconciles to ${totals.bid_total}`);
assert.ok(f.labor > 1.3 && f.material > 1.4);
assert.equal(sellUnitPrice({ unit_price: 6.5, cost_category: "labor" }, f).toFixed(2), (6.5 * f.labor).toFixed(2));
assert.equal(sellUnitPrice({ unit_price: 6.5, cost_category: "material", by_owner: true }, f), null);
assert.equal(costColumn({ cost_category: "equipment" }), "other");

// Plain statuses.
assert.equal(lineStatus({ responsibility_pending: true }).label, "Who supplies? — choose");
assert.equal(lineStatus({ qty: null, needs_qty: true }, { pending: { count: 3 } }).label, "Waiting for review");
assert.equal(lineStatus({ qty: 5, unit_price: 2, extended: 10, qty_issue: "You typed 12" }).label, "Check quantity");   // a typed quantity a pack change dropped (sweep 09)
assert.equal(lineStatus({ qty: 4, unit_price: null, extended: null }).label, "Needs price");
// a line whose only rate is a sample one says so (novice pass: "Needs price" read like the sample prices had not loaded)
assert.equal(lineStatus({ qty: 4, unit_price: null, extended: null, matched_by: "sample_unpriced", sample_price: true }).label, "Sample price — type yours");
assert.equal(lineStatus({ qty: 4, unit_price: 5, extended: 20, matched_by: "override" }).label, "Your price");
assert.equal(lineStatus({ qty: 4, unit_price: 1, extended: 4, matched_by: "stub" }).label, "Placeholder $1 — type a price");
assert.equal(lineStatus({ qty: 4, unit_price: null, extended: null, matched_by: "choose_item" }).label, "Choose labor item");
assert.equal(lineStatus({ qty: 4, unit_price: 2, extended: 8, matched_by: "override", match_issue: "x" }).label, "Check labor item");
assert.equal(lineStatus({ qty: 4, unit_price: 2, extended: 8, matched_by: "override" }).label, "Your price");
assert.equal(lineStatus({ qty: 4, unit_price: 2, extended: 8, matched_by: "costbook" }).label, "Priced");
for (const word of ["stub", "override", "scope unresolved", "shared label", "Review responsibility"])
  assert.ok(![lineStatus({ responsibility_pending: true }), lineStatus({ qty: 1, unit_price: 1, extended: 1, matched_by: "stub" })]
    .some((s) => s.label.includes(word)), `no jargon: ${word}`);

// Whole-group subtotals exclude furnished-by-others rows; pages never cut a subtotal.
const rows = [
  { id: "a", finish_tag: "CPT-1", extended: 10, line_key: "k1", review: { current: true } },
  { id: "b", finish_tag: "CPT-1", extended: 5, by_owner: true, line_key: "k2" },
  { id: "c", finish_tag: "CPT-1", extended: null, line_key: "k3" },
  ...Array.from({ length: 150 }, (_, i) => ({ id: `r${i}`, finish_tag: "RB-1", extended: 1 })),
];
const groups = groupLines(rows);
assert.deepEqual(groups.map((g) => [g.key, g.cost, g.unpriced, g.reviewed, g.reviewable]), [["CPT-1", 10, 1, 1, 3], ["RB-1", 150, 0, 0, 0]]);
const pages = pageGroups(groups, 100);
assert.equal(pages.length, 3);
assert.equal(pages[1][0].cost, 150, "a group split across pages still shows the whole group's subtotal");
assert.ok(pages[2][0].continued);

// Placeholder lines include hidden rows with no quantity.
const ph = placeholderSummary({ lines: [{ id: "x", item: "Adhesive", matched_by: "stub", extended: null }, { id: "y", item: "CPT", matched_by: "stub", extended: 9 }] });
assert.deepEqual([ph.count, ph.inTotal], [2, 1]);
assert.deepEqual(placeholderSummary({ placeholder_lines: [{ id: "x", in_total: false }] }).count, 1);

// Filters.
assert.deepEqual(filterLines(rows.slice(0, 3), { show: "unreviewed" }).map((r) => r.id), ["b", "c"]);
assert.deepEqual(filterLines([{ id: "p", matched_by: "stub" }, { id: "q" }], { show: "placeholder" }).map((r) => r.id), ["p"]);
assert.deepEqual(filterLines([{ id: "d", item: "x", description: "Corridor LVT" }], { query: "corridor" }).map((r) => r.id), ["d"]);

assert.equal(rateKind({ role: "labor" }, "separate"), "labor");
assert.equal(rateKind({ role: "finish" }, "installed"), "installed");
assert.equal(rateKind({ role: "finish", responsibility_pending: true }, "separate"), null);

// Arrow keys skip non-editable cells.
const grid = [[1, null, 1], [null, null, 1], [1, 1, 1]];
assert.deepEqual(nextCell(grid, 0, 0, "ArrowDown"), [2, 0]);
assert.deepEqual(nextCell(grid, 0, 0, "ArrowRight"), [0, 2]);
assert.equal(nextCell(grid, 2, 2, "ArrowDown"), null);
assert.deepEqual(nextCell(grid, 2, 2, "ArrowUp"), [1, 2]);
// ── e2e round 2, P1-4: one library item is one pick, and adding it brings its code, waste and labor ──────────────
const book = [
  { id: "m1", code: "R-110", name: "Fictional drip edge", category: "material", unit: "lf", unit_cost: 1.2, suggested_waste: 5 },
  { id: "l1", code: "R-110", name: "Fictional drip edge", category: "labor", unit: "lf", unit_cost: 0.85, hours_per_unit: 0.02 },
  { id: "m2", code: "R-130", name: "Fictional roof drain", category: "material", unit: "ea", unit_cost: 140 },
  { id: "l2", code: "R-130", name: "Fictional roof drain", category: "labor", unit: "ea", unit_cost: null, hours_per_unit: 1.5 },
  { id: "e1", code: "", name: "Fictional crane", category: "equipment", unit: "day", unit_cost: 1850 },
];
const items = libraryItems(book);
assert.equal(items.length, 3, "material and labor of one item are one pick");
const drip = items.find((g) => g.code === "R-110");
assert.equal(itemPrice(drip), "$1.20 material + $0.85 labor / lf");
assert.equal(itemPrice(items.find((g) => g.code === "R-130")), "$140.00 material + labor: no price yet / ea");
assert.deepEqual(libraryMatches(items, "r-110").map((g) => g.code), ["R-110"], "the code finds it");
assert.deepEqual(libraryMatches(items, "drip").map((g) => g.name), ["Fictional drip edge"]);
assert.deepEqual(libraryFields(drip), { name: "Fictional drip edge", unit: "lf", code: "R-110", unit_cost: 1.2, section: "material", cost_item_ref: "m1",
  waste_pct: 0.05, with_labor: true, labor_unit_cost: 0.85, labor_cost_item_ref: "l1", labor_hours_per_unit: 0.02 });
assert.deepEqual(libraryFields(drip, "material"), { name: "Fictional drip edge", unit: "lf", code: "R-110", unit_cost: 1.2, section: "material", cost_item_ref: "m1", waste_pct: 0.05 });
assert.deepEqual(libraryFields(drip, "labor"), { name: "Fictional drip edge", unit: "lf", code: "R-110", unit_cost: 0.85, section: "labor", cost_item_ref: "l1", hours_per_unit: 0.02 },
  "labor alone is never bought with waste");
const drain = libraryFields(items.find((g) => g.code === "R-130"));
assert.equal(drain.with_labor, true);
assert.equal(drain.labor_unit_cost, null, "an unpriced labor part comes along and asks for its price");
assert.equal(drain.labor_hours_per_unit, 1.5, "with the library's 1.5 h/ea");
assert.equal(libraryFields(items.find((g) => g.name === "Fictional crane")).section, "equipment");
assert.equal(sectionOf({ category: "Widgets" }), "material");
// a unit cost in a cell is grouped like every other figure (it read "1850.00")
assert.equal(rateCellText(1850), "1,850.00");
assert.equal(rateCellText(0.125), "0.125");
assert.equal(rateCellText(null), "");

// exact to the cent (sweep 09): the amount is the printed quantity x the unit cost at full precision, rounded once; the
// rate the grid prints (4 places) is display only. A crew line: 1,250 SF x ($80.92 / 55) = $1,839.09, not 1,250 x 1.4713.
assert.equal(shownLine({ qty: 1250, unit_price: 80.92 / 55, extended: 1839.09 }).amount, 1839.09);
assert.equal(shownLine({ qty: 10000, unit_price: 2.1 / 9, extended: 2333.33 }).amount, 2333.33);   // $2.10/SY over 10,000 SF
assert.equal(shownLine({ qty: 50000, unit_price: 66.67 / 800, extended: 4166.88 }).amount, 4166.88);
assert.equal(shownLine({ qty: 701.34, unit_price: 1.25, extended: 876.68 }).amount, 876.68);       // a half cent rounds up
assert.equal(shownLine({ qty: 1250, unit_price: 80.92 / 55, extended: 1839.09 }).rate, 1.4713);    // printed for display
console.log("estimate grid: ok");

// a takeoff quantity follows a unit change of the same kind; another kind is not a conversion (2026-11-21)
assert.equal(takeoffQtyInUnit(3541.93, "sf", "sq"), 35.42);
assert.equal(takeoffQtyInUnit(900, "SF", "sy"), 100);
assert.equal(takeoffQtyInUnit(2.5, "cy", "cf"), 67.5);
assert.equal(takeoffQtyInUnit(240, "lf", "sq"), null);
assert.equal(takeoffQtyInUnit(240, "lf", "s"), null);
assert.equal(takeoffQtyInUnit(240, "lf", "ft"), 240);
assert.equal(unitsFor("sf"), "sf, sq or sy");
assert.equal(unitsFor("lf"), "lf or ft");
console.log("takeoff unit change ok");

// % priced: lines that need a price, owner/others-furnished and zero-quantity lines left out; a line whose supplier is
// not set is out of the bid and counted as not priced (trades tester 2026-12-16)
{
  const lines = [
    { id: 1, unit_price: 2, qty: 10, matched_by: "library" },
    { id: 2, unit_price: 3, qty: 5, matched_by: "override" },
    { id: 3, unit_price: 1, qty: 5, matched_by: "stub" },
    { id: 4, unit_price: null, qty: 5, matched_by: "sample_unpriced" },
    { id: 5, unit_price: null, qty: 5, by_others: true },
    { id: 6, unit_price: null, qty: 5, by_owner: true },
    { id: 7, unit_price: null, qty: 0 },
    { id: 8, unit_price: null, qty: 4 },
    { id: 9, unit_price: null, qty: 4, responsibility_pending: true },
  ];
  assert.deepEqual(pricedShare(lines), { priced: 2, total: 6, pct: 33, unresolved: 1 });
  assert.deepEqual(pricedShare([]), { priced: 0, total: 0, pct: 0, unresolved: 0 });
  assert.equal(pricedShare([{ unit_price: 2, qty: 1 }, { unit_price: 1, qty: 1 }, { unit_price: 3, qty: 1 }]).pct, 100);
  // 99.6% never rounds up to a finished 100
  assert.equal(pricedShare([...Array(499).fill({ unit_price: 2, qty: 1 }), { unit_price: null, qty: 1 }]).pct, 99);
  assert.equal(pricedShare([{ unit_price: 2, qty: 1 }, { unit_price: 2, qty: 1 }, { unit_price: 2, qty: 1 }, { unit_price: null, qty: 1 }, { unit_price: null, qty: 1 }, { unit_price: null, qty: 1 }]).pct, 50);
  assert.equal(lineNeedsPrice(lines[2]), true);
  assert.equal(lineNeedsPrice(lines[0]), false);
  assert.equal(lineNeedsPrice(lines[4]), false);
}
// paste a column
assert.deepEqual(parsePastedPrices("1.5\r\n$2,000.25\r\n\r\nabc\r\n3\t9\r\n"), [1.5, 2000.25, null, null, 3]);
assert.deepEqual(parsePastedPrices("4.2"), [4.2]);
assert.deepEqual(parsePastedPrices("0\n-1"), [null, null]);
// what is remembered after a typed price
assert.deepEqual(rememberBody({ item: "Drywall 5/8", unit: "sf", cost_item_ref: "abc123" }, "material", 0.45, "p1"),
  { name: "Drywall 5/8", unit: "sf", unit_cost: 0.45, category: "material", project_id: "p1", item_id: "abc123" });
assert.equal(rememberBody({ item: "Hang board", description: "Board labor", unit: "sf" }, "labor", 1.7).category, "labor");
assert.equal(rememberBody({ item: "Hang board", description: "Board labor", unit: "sf" }, "labor", 1.7).name, "Hang board");
assert.equal(rememberBody({ item: "x", unit: "sf" }, "labor", 0), null);
// retest 14: a price typed on a line with a blank unit read "$4.00 / ls" on the line, went to the Library as EA, and the
// Library's per-SF item refused it in a red "not saved (per SF; a price per EA does not convert)"
assert.equal(rememberBody({ item: "Fictional base", unit: "" }, "material", 4).unit, "ls", "the unit the line shows, never a silent EA");
{
  const book = { items: [{ id: "i1", name: "Fictional base", unit: "sf", category: "material", unit_cost: 0.9 }, { id: "i2", name: "Fictional base", unit: "ea", category: "labor" }] };
  assert.deepEqual(rememberSkip({ item: "Fictional base", unit: "" }, "material", book), { reason: "no_unit", unit: "sf" });
  assert.deepEqual(rememberSkip({ item: "Fictional base", unit: " " }, "labor", book), { reason: "no_unit", unit: "ea" });
  assert.equal(rememberSkip({ item: "Fictional base", unit: "sf" }, "material", book), null, "a line with a unit is saved as before");
  assert.equal(rememberSkip({ item: "Fictional new thing", unit: "" }, "material", book), null, "nothing in the Library: saved per LS");
  assert.equal(rememberSkip({ item: "Other", unit: "", cost_item_ref: "i1" }, "material", book).unit, "sf", "by its item ref");
  const wb = (await import("node:fs")).readFileSync(new URL("../frontend/src/components/EstimateWorkbench.jsx", import.meta.url), "utf8");
  assert.match(wb, /const skip = rememberSkip\(row, kind, book\);\n\s*if \(skip\) \{\n\s*toast\.info\(/, "said as information, not a red error");
}
console.log("priced share, paste and remember ok");
{
  const book = { items: [{ id: "a1", code: "GB-58", name: "Drywall 5/8", unit: "SF", category: "material" }, { id: "a2", name: "Drywall 5/8", unit: "SF", category: "labor" }] };
  assert.equal(bookItemFor({ item: "x", cost_item_ref: "GB-58" }, book).id, "a1");
  assert.equal(bookItemFor({ item: "Drywall 5/8", unit: "sf" }, book).id, "a1");
  assert.equal(bookItemFor({ item: "drywall  5/8", unit: "sf", role: "labor" }, book).id, "a2");
  assert.equal(bookItemFor({ item: "Paint", unit: "sf" }, book), null);
  assert.equal(bookItemFor({ item: "Paint" }, null), null);
}
console.log("book item for a line ok");
assert.equal(priceSourceWords({ matched_by: "addon_unpriced" }), "Added to this estimate, no price yet");
assert.equal(priceSourceWords({ matched_by: "addon", library_source: "addon" }), "Typed or picked on this estimate");
assert.equal(priceSourceWords({ matched_by: "costbook", library_source: "Company cost item “Stud”, matched by name" }), "Company cost item “Stud”, matched by name");
assert.equal(priceSourceWords({ matched_by: "product:abc" }), "Price list row for the specified product");
assert.equal(priceSourceWords({ matched_by: "some_new_internal_key" }), "");
assert.equal(priceSourceWords({}), "");
console.log("price source words ok");

// a schedule condition priced at its schedule's count until it is counted on the plans says so (QA 2026-12-15)
assert.equal(qtyFromWord({ qty: 3, qty_from: "schedule" }), "Count from the schedule");
assert.equal(qtyFromWord({ qty: 6, qty_from: "plans" }), "Count from the tags on the plans");
assert.equal(qtyFromWord({ qty: 3, qty_from: "schedule", qty_override: true }), "", "a typed quantity is the estimator's own");
assert.equal(qtyFromWord({ qty: 2 }), "", "a takeoff count says nothing more");
assert.equal(qtyFromWord({ qty: null, qty_from: "schedule" }), "");
// the condition group's header never calls a schedule count "measured"
const fromSchedule = { measure: { count: 3, quantity_metadata: { count: { method: { id: "schedule.count" } } } } };
assert.deepEqual(conditionMeasured(fromSchedule, "count"), { qty: 3, unit: "EA", field: "count", from: "schedule" });
assert.equal(measuredWords(conditionMeasured(fromSchedule, "count"), "A-601"), "3 EA from the schedule");
assert.equal(measuredWords(conditionMeasured({ measure: { count: 6, quantity_metadata: { count: { method: { id: "schedule.plan_tags" } } } } })), "6 EA from the tags on the plans");
assert.equal(measuredWords(conditionMeasured({ measure: { count: 2 } }, "count"), "A-101"), "2 EA measured on A-101");
assert.equal(measuredWords(conditionMeasured({ measure: { count: 2 } }, "count")), "2 EA measured");
assert.equal(measuredWords(null), "");
console.log("quantity source words ok");
