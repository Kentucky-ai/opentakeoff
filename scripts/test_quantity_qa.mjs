// Node tests for lib/quantityQa.js — the double-count warning's words, the review walk, the QA queue's order,
// due times and the bounded lists. Run: node scripts/test_quantity_qa.mjs — exits non-zero on any failure.
import {
  qtyText, whose, overlapSentence, overlapReason, overlapRow, overlapSummary, warningFor, checkShape, toScreen, focusFor,
  qaSort, qaStatus, dueText, defaultDue, localInput, bounded, qaPins, warnCardPlacement,
} from "../frontend/src/lib/quantityQa.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (v) => JSON.stringify(v);

const dana = { shape_id: "d1", author_id: "dana@x", author_name: "Dana Estimator", tag: "CPT-1", sheet_label: "A-201" };
const mine = { shape_id: "m1", author_id: "me@x", author_name: "Sam Estimator", tag: "CPT-1", sheet_label: "A-201" };
const pair = { key: "ovl-1", kind: "area", unit: "SF", quantity: 312.4, reason: "same_condition", where: "same_sheet", older: dana, newer: mine,
  status: "open", region: { sheet_id: "plan.pdf#3", box: [0.1, 0.2, 0.3, 0.4] } };

console.log("words");
ok(qtyText(312.44, "SF") === "312 SF" && qtyText(14.46, "LF") === "14.5 LF" && qtyText(1250, "SF") === "1,250 SF", "quantities read like the takeoff");
ok(whose(dana, "me@x") === "Dana's" && whose(mine, "me@x") === "your" && whose({ author_name: "Chris Jones" }) === "Chris'", "whose: first name, you, an s");
ok(whose({ author_id: "agent", author_name: "AI draft" }) === "the AI draft's" && whose({}) === "an earlier", "whose: AI and unknown");
ok(overlapSentence(pair, "me@x") === "Overlaps 312 SF of Dana's CPT-1 on A-201", "the warning names the quantity, the person, the condition, the sheet", overlapSentence(pair, "me@x"));
ok(overlapSentence({ ...pair, kind: "linear", unit: "LF", quantity: 18 }, "me@x") === "Runs along 18 LF of Dana's CPT-1 on A-201", "runs");
ok(overlapSentence({ ...pair, kind: "count", unit: "EA", quantity: 1 }, "me@x") === "Sits on Dana's CPT-1 on A-201", "one count");
ok(overlapSentence({ ...pair, where: "superseded_revision" }, "me@x").endsWith("(an earlier revision of the sheet)"), "a revision says so");
ok(overlapReason(pair) === "CPT-1 measured twice over the same area", "same condition, area", overlapReason(pair));
const dev = { ...pair, kind: "count", unit: "EA", newer: { ...mine, tag: "E-100", trade: "Electrical" }, older: { ...dana, tag: "E-100", trade: "Electrical" } };
ok(overlapReason(dev) === "Two counts of E-100 at the same spot", "a device count reads as a count", overlapReason(dev));
ok(overlapReason({ ...dev, kind: "linear", unit: "LF", newer: { ...dev.newer, tag: '3/4" EMT' } }) === 'Two runs of 3/4" EMT coincide', "a conduit run");
const roof = { ...pair, reason: "same_trade", newer: { ...mine, tag: "TPO", trade: "Roofing" }, older: { ...dana, tag: "Roof membrane", trade: "Roofing" } };
ok(overlapReason(roof) === "Two roofing area takeoffs overlap" && overlapReason({ ...roof, kind: "linear" }) === "Two roofing runs of the same kind coincide", "trade-neutral same-trade words", overlapReason(roof));
ok(overlapReason({ ...pair, reason: "same_item", newer: { ...mine, tag: "Duplex" }, older: { ...dana, tag: "E-100" } }) === "One item under two conditions (E-100 and Duplex)", "one item, two conditions");
ok(!/floor/i.test([pair, dev, roof].map(overlapReason).join(" ").replace("CPT-1", "")), "no flooring words outside a flooring pair");
const row = overlapRow(pair, "me@x");
ok(row.title === "CPT-1" && row.qty === "312 SF" && row.sheet === "A-201" && row.people === "You and Dana Estimator", "a list row", J(row));
ok(overlapRow({ ...pair, newer: { ...mine, tag: "CPT-2", sheet_label: "A-201r1" } }, "x").title === "CPT-2 over CPT-1", "two conditions read as one over the other");
ok(overlapSummary({ open: 3, by_unit: { SF: 412, LF: 18.2 }, usd_at_risk: 1830 }) === "3 possible double counts · 18.2 LF, 412 SF · about $1,830 at cost",
  "the summary", overlapSummary({ open: 3, by_unit: { SF: 412, LF: 18.2 }, usd_at_risk: 1830 }));
ok(overlapSummary({ open: 0 }) === "" && overlapSummary({ open: 1, by_unit: { SF: 10 } }) === "1 possible double count · 10 SF", "empty and unpriced");

console.log("the moment of drawing");
const small = { ...pair, key: "ovl-2", quantity: 20 };
const done = { ...pair, key: "ovl-3", quantity: 900, status: "intentional" };
ok(warningFor([small, pair, done], ["m1"])?.key === "ovl-1", "warns about the biggest open pair of the shape just drawn");
ok(warningFor([pair], ["other"]) === null, "nothing for a shape that overlaps nothing");
const shape = { id: "s", sheet_id: "a", condition_id: "c", measure_role: "linear", verts_norm: [[0, 0], [1, 1]], computed: { perimeter_lf: 3 },
  vector_segs_norm: [1, 2, 3], text_spans: ["x"] };
const lean = checkShape(shape);
ok(lean && !("vector_segs_norm" in lean) && !("text_spans" in lean) && lean.computed.perimeter_lf === 3, "the check sends geometry and quantity only");
ok(checkShape({ id: "x" }) === null, "an incomplete shape is not sent");
const [sx, sy] = toScreen([0.5, 0.25], { xOffset: 100, img: { w: 1000, h: 800 } }, { x: 10, y: 20, scale: 0.5 });
ok(sx === 10 + (100 + 500) * 0.5 && sy === 20 + 200 * 0.5, "page fractions land on screen under the canvas transform");
const walk = focusFor([pair, { ...pair, key: "k2", region: null }]);
ok(walk.n === 1 && walk.spots[0].sheet_id === "plan.pdf#3" && walk.spots[0].box[0] === 0.1 && walk.kind === "Review", "the review walk", J(walk));
ok(focusFor([]) === null, "no walk without a located pair");

console.log("the QA queue");
const now = new Date("2026-11-02T12:00:00");
const items = [
  { id: "a", status: "approved", severity: "high", created_at: "1" },
  { id: "b", status: "open", severity: "low", assignee: "other", due_at: "2026-11-05T10:00:00Z" },
  { id: "c", status: "open", severity: "medium", assignee: "me", due_at: "2026-11-04T10:00:00Z" },
  { id: "d", status: "open", severity: "high", assignee: "other", overdue: true },
  { id: "e", status: "resolved", severity: "low", can: { approve: true } },
];
ok(J(qaSort(items, "me").map((i) => i.id)) === J(["c", "e", "d", "b", "a"]), "my move first, then overdue, severity, due; closed last", J(qaSort(items, "me").map((i) => i.id)));
ok(qaStatus({ status: "resolved", needs_independent: true }) === "Needs an independent approval" && qaStatus({ status: "open", overdue: true }) === "Overdue", "status words");
ok(dueText("2026-11-02T17:00:00", now) === "Due today 5:00 PM", "due today", dueText("2026-11-02T17:00:00", now));
ok(dueText("2026-11-03T09:30:00", now) === "Due tomorrow 9:30 AM", "due tomorrow");
ok(dueText("2026-11-02T09:00:00", now) === "Overdue by 3 h" && dueText(null) === "No due time" && dueText("x") === "No due time", "overdue and none");
ok(/^Due (Wed|Thu) /.test(dueText("2026-11-05T09:00:00", now)), "a weekday this week", dueText("2026-11-05T09:00:00", now));
const fri = defaultDue(new Date("2026-11-06T15:00:00"));   // a Friday
ok(fri.getDay() === 1 && fri.getHours() === 17, "a flag raised on Friday is due Monday 5 PM", String(fri));
ok(localInput(new Date(2026, 10, 2, 17, 0)) === "2026-11-02T17:00", "datetime-local value");
const b = bounded([1, 2, 3, 4, 5, 6, 7], 5);
ok(b.shown.length === 5 && b.more === 2 && bounded([], 5).more === 0, "lists are bounded with a count of the rest");
const pins = qaPins([{ status: "open", target: { kind: "shape", sheet_id: "s1", at: [0.1, 0.2] } },
  { status: "approved", target: { kind: "shape", sheet_id: "s1", at: [0.1, 0.2] } },
  { status: "open", target: { kind: "shape", sheet_id: "s2", at: [0.1, 0.2] } },
  { status: "resolved", target: { kind: "shape", sheet_id: "s1", gone: true, at: [0.1, 0.2] } },
  { status: "open", target: { kind: "estimate_line" } }], [{ key: "s1" }]);
ok(pins.length === 1, "pins: open or waiting flags on the sheets on screen, never a closed or removed one");

{
  // the double-count card docks with the scale cards, never over the sheet beside the overlap (drywall trade test)
  const docked = warnCardPlacement(true), loose = warnCardPlacement(false);
  ok(docked.dock === true && docked.style === null, "the card goes in the canvas's float zone");
  ok(loose.style && loose.style.right === 16 && loose.style.bottom === 76 && !("left" in loose.style) && !("top" in loose.style),
    "without the dock, the same bottom-right corner, never placed by the overlap");
}

// a possible double count (two marks of one condition a tag's width apart, or at one schedule tag) reads as a question
{
  const near = { ...dev, possible: "tag_radius", newer: { ...dev.newer, tag: "HM-1" }, older: { ...dev.older, tag: "HM-1" } };
  ok(overlapReason(near) === "Possible double count: two HM-1 counts a tag's width apart (or a pair's two leaves?)", "possible, tag radius", overlapReason(near));
  const tag = { ...near, possible: "same_tag", tag: "102" };
  ok(overlapReason(tag) === "Possible double count: two HM-1 counts at tag 102", "possible, same tag", overlapReason(tag));
}

{
  const { readFileSync } = await import("node:fs");
  const qq = readFileSync(new URL("../frontend/src/components/QualityQueue.jsx", import.meta.url), "utf8");
  ok(/summary\.sure === 0 \? " " \+ tx\("· a warning: check each is not one opening counted twice"\) : " " \+ tx\("· a warning: trim one of each pair, or mark it intentional"\)/.test(qq),
    "the queue says a possible-only list is a check, a sure one a warning (double counts never hold the bid: owner decision)");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
