import assert from "node:assert/strict";
import {
  byline, lineDetails, dismissKey, forgetVisit, heartbeat, isDismissed, keyRows, qtyChange, regionCounts, sections, signedMoney, stripText, tintRect, tradeGroups, visitOnce,
} from "../frontend/src/lib/catchup.js";

// money: whole dollars, a real minus sign, an explicit ± for no change, nothing for no number
assert.equal(signedMoney(1240.4), "+$1,240");
assert.equal(signedMoney(-310.6), "−$311");
assert.equal(signedMoney(0.2), "±$0");
assert.equal(signedMoney(null), "");
assert.equal(signedMoney("x"), "");

// quantities in words
assert.equal(qtyChange({ before_qty: 490, after_qty: 620.5, unit: "sf" }), "490 → 620.5 sf");
assert.equal(qtyChange({ before_qty: null, after_qty: 12, unit: "ea", new: true }), "new · 12 ea");
assert.equal(qtyChange({ before_qty: 40, after_qty: 0, unit: "lf", removed: true }), "removed (was 40 lf)");
assert.equal(qtyChange({ before_qty: 1, after_qty: 3 }), "1 → 3");

assert.equal(byline([]), "");
assert.equal(byline(["Pat", "Pat"]), "Pat");
assert.equal(byline(["Pat", "Lee"]), "Pat and Lee");
assert.equal(byline(["Pat", "Lee", "Sam"]), "Pat and 2 others");

const data = {
  seq: 42, empty: false, headline: "Pat Manager: 3 estimate lines changed (+$1,240) and 1 question answered.",
  quantities: { lines_total: 4, currency: "USD", cost_delta: 1240, groups: [
    { trade: "Flooring", cost_delta: 1100, lines: [{ item: "Carpet", cost_delta: 1000 }, { item: "Base", cost_delta: 100 }], total: 2 },
    { trade: "Paint", cost_delta: 140, lines: [{ item: "Wall paint", cost_delta: 140 }, { item: "Primer", cost_delta: null }], total: 2 }] },
  for_you: { total: 1, items: [{ kind: "mention", title: "Lee mentioned you" }] },
  questions: { total: 2, answered: 1, new: 1, items: [{ state: "new", title: "Q new" }, { state: "answered", title: "Q done" }] },
  review: { total: 3, items: [{ kind: "canvas", count: 3, title: "3 AI drafts" }] },
  addenda: { total: 0, items: [] },
  people: { total: 1, items: [{ name: "Pat Manager" }] },
};

// sections: reading order, bounded with the rest counted, empty ones dropped
const s = sections(data, 3);
assert.deepEqual(s.map((x) => x.id), ["quantities", "for_you", "questions", "review", "people"]);
assert.equal(s[0].items.length, 3);
assert.equal(s[0].more, 1);
assert.equal(s[0].items[0].trade, "Flooring");
assert.equal(s[0].note, "Flooring +$1,100 · Paint +$140");
assert.deepEqual(sections({ empty: true }), []);
assert.deepEqual(sections(null), []);

// the closed panel: what is for you first, then the dollars; answered questions beat new ones for the last place
const rows = keyRows(data, 4);
assert.deepEqual(rows.map((r) => r.section), ["for_you", "quantities", "quantities", "questions"]);
assert.equal(rows[3].item.state, "answered");
assert.equal(keyRows(data, 99).length, 1 + 4 + 2 + 1, "every row once when there is room");
const few = keyRows({ ...data, quantities: { lines_total: 1, groups: [{ trade: "F", cost_delta: 1, lines: [{ item: "x" }] }] } }, 4);
assert.deepEqual(few.map((r) => r.section), ["for_you", "quantities", "questions", "review"]);
assert.equal(few[2].item.state, "answered", "a new question does not take the last row from an answered one");

// strip: headline without its full stop, plus what is tinted here
assert.equal(stripText(data, 2), "2 areas changed on this sheet · Pat Manager: 3 estimate lines changed (+$1,240) and 1 question answered");
assert.equal(stripText({ empty: true }, 1), "1 area changed on this sheet");
assert.equal(stripText(null, 0), "");

// dismissal comes back for anything newer than what was dismissed
assert.equal(dismissKey("p1"), "otp-catchup-dismissed:p1");
assert.equal(isDismissed("42", data), true);
assert.equal(isDismissed("41", data), false);
assert.equal(isDismissed(null, data), false);
assert.equal(isDismissed("42", null), false);

// geometry: sheet box → screen rect through the canvas transform, padded; degenerate input draws nothing
const panel = { xOffset: 100, img: { w: 1000, h: 800 } };
assert.deepEqual(tintRect([0.1, 0.25, 0.3, 0.5], panel, { x: 10, y: 20, scale: 0.5 }), { left: 10 + (100 + 100) * 0.5 - 4, top: 20 + 200 * 0.5 - 4, width: 200 * 0.5 + 8, height: 200 * 0.5 + 8 });
assert.equal(tintRect(null, panel, { x: 0, y: 0, scale: 1 }), null);
assert.equal(tintRect([0, 0, 1, 1], { xOffset: 0, img: { w: 0, h: 10 } }, { x: 0, y: 0, scale: 1 }), null);
assert.equal(tintRect([0.5, 0.5, 0.4, 0.4], panel, { x: 0, y: 0, scale: 1 }, 0), null);
assert.deepEqual(regionCounts([{ change: "added" }, { change: "removed" }, { change: "added" }, { change: "odd" }]), { added: 2, changed: 0, removed: 1 });

// one visit per project open; every read waits for the same one; a failed visit can be tried again
let calls = 0;
const a = visitOnce("p1", () => { calls += 1; return Promise.resolve({ baseline_seq: 3 }); });
const b = visitOnce("p1", () => { calls += 1; return Promise.resolve({ baseline_seq: 9 }); });
assert.equal(a, b);
assert.deepEqual(await b, { baseline_seq: 3 });
assert.equal(calls, 1);
forgetVisit("p1");
await visitOnce("p1", () => { calls += 1; return Promise.resolve({}); });
assert.equal(calls, 2);
await assert.rejects(visitOnce("p2", () => Promise.reject(new Error("offline"))));
assert.deepEqual(await visitOnce("p2", () => Promise.resolve("again")), "again");

// heartbeat skips a hidden page and stops cleanly
let ticks = 0, visible = true, fire = null, stopped = false;
const stop = heartbeat(() => { ticks += 1; }, { interval: 5, visible: () => visible, every: (fn) => { fire = fn; return 1; }, stop: () => { stopped = true; } });
fire(); visible = false; fire(); visible = true; fire();
assert.equal(ticks, 2);
stop();
assert.equal(stopped, true);

// trades: any trade name the work packages give, biggest dollar move first, bounded with the rest counted
const five = { groups: [
  { trade: "Flooring", cost_delta: 110, total: 2, lines: [{ item: "CPT-1", unit: "sf" }, { item: "Base", unit: "lf" }] },
  { trade: "Roofing", cost_delta: 4170, total: 3, lines: [{ item: "TPO", unit: "sf" }, { item: "Coping", unit: "lf" }, { item: "Drain", unit: "ea" }] },
  { trade: "Electrical", cost_delta: -96, total: 2, lines: [{ item: "Receptacle", unit: "ea" }, { item: "EMT", unit: "lf" }] },
  { trade: "HVAC", cost_delta: 1600, total: 4, lines: [{ item: "Duct" }, { item: "Diffuser" }, { item: "RTU" }, { item: "Grille" }] },
  { trade: "Plumbing", cost_delta: 2709, total: 2, lines: [{ item: "Lav" }, { item: "Pipe" }] }] };
const tg = tradeGroups(five, 3);
assert.deepEqual(tg.map((g) => g.trade), ["Roofing", "Plumbing", "HVAC", "Flooring", "Electrical"]);
assert.equal(tg.find((g) => g.trade === "HVAC").lines.length, 3);
assert.equal(tg.find((g) => g.trade === "HVAC").more, 1);
assert.equal(tg.find((g) => g.trade === "Electrical").more, 0);
assert.deepEqual(tradeGroups(null), []);
assert.equal(qtyChange({ before_qty: 6, after_qty: 8, unit: "ea" }), "6 → 8 ea");
assert.equal(qtyChange({ before_qty: 380, after_qty: 410, unit: "lf" }), "380 → 410 lf");

// FINAL2: two rows both read "Duplex receptacle 20A" — namesakes say which is which; a unique name gets nothing
{
  const lines = [{ item: "Duplex receptacle 20A", category: "material", cost_code: "26-2726", after_unit_price: 38, unit: "ea" },
    { item: "Duplex receptacle 20A", category: "labor", cost_code: "26-2726", after_unit_price: 14, unit: "ea" },
    { item: "Roof drain with dome", category: "material" }];
  const d = lineDetails(lines);
  assert.ok(d[0].startsWith("Material") && d[1].startsWith("Labor"), d.join(" | "));
  assert.ok(!d[0].includes("26-2726"), "a facet the namesakes share is not repeated");
  assert.ok(d[0].includes("$38") && d[1].includes("$14"));
  assert.equal(d[2], "");
  assert.deepEqual(lineDetails([{ item: "X" }, { item: "X" }]), ["line 1 of 2", "line 2 of 2"]);
  assert.deepEqual(lineDetails([{ item: "X", category: "material", cost_code: "1" }, { item: "X", category: "material", cost_code: "2" }]), ["code 1", "code 2"]);
  const s = sections({ quantities: { lines_total: 2, groups: [{ trade: "Electrical", cost_delta: 104, lines: lines.slice(0, 2) }] } });
  assert.ok(s[0].items[0].detail && s[0].items[1].detail && s[0].items[0].detail !== s[0].items[1].detail, "the panel rows carry it");
  assert.ok(tradeGroups({ groups: [{ trade: "Electrical", cost_delta: 104, lines: lines.slice(0, 2) }] })[0].lines[1].detail.startsWith("Labor"));
}

console.log("catchup ok");
