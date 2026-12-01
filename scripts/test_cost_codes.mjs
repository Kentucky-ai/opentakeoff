// Cost-code pickers list the company's own trades first (frontend/src/lib/costCodes.js; e2e P1-11: a roofing +
// electrical company saw Flooring, Painting, Carpentry … first and no roofing code at all).
import assert from "node:assert/strict";
import { codeTrade, costCodeGroups, standardCodeRow, TRADE_CODE_SETS, tradeForCode } from "../frontend/src/lib/costCodes.js";

const catalog = [{ id: "flooring", label: "Flooring" }, { id: "paint", label: "Paint", aliases: ["painting"] },
  { id: "carpentry", label: "Rough carpentry" }, { id: "concrete", label: "Concrete" }, { id: "electrical", label: "Electrical" },
  { id: "plumbing", label: "Plumbing" }, { id: "general", label: "General", aliases: ["general conditions"] }, { id: "roofing", label: "Roofing" }];

// division numbers → trade
assert.equal(tradeForCode("26 27 26"), "electrical");
assert.equal(tradeForCode("26"), "electrical");
assert.equal(tradeForCode("07 54 00"), "roofing");
assert.equal(tradeForCode("07-62-00"), "roofing");
assert.equal(tradeForCode("07 21 00"), "waterproofing");
assert.equal(tradeForCode("07"), "");                       // Div 07 holds roofing and waterproofing: not a guess
assert.equal(tradeForCode("09 68 13"), "flooring");
assert.equal(tradeForCode("flooring"), "");
assert.equal(tradeForCode("07 00 00", ["roofing"]), "roofing");

// the library's seeded codes (backend costbook._empty) by their trade names
const seeded = ["Flooring", "Painting", "Carpentry", "Concrete", "Electrical", "Plumbing", "General conditions"]
  .map((t, i) => ({ id: `c${i}`, name: t, code: t.toLowerCase().replace(" ", "-"), parent_id: "", trade: t }));
assert.equal(codeTrade(seeded[1], catalog), "paint");
assert.equal(codeTrade(seeded[6], catalog), "general");

const g = costCodeGroups(seeded, ["roofing", "electrical"], catalog);
assert.deepEqual(g.mine.map((c) => c.name), ["Electrical"]);                       // the company's trade first …
assert.ok(g.offered.length >= TRADE_CODE_SETS.roofing.length + TRADE_CODE_SETS.electrical.length - 1);
assert.equal(g.offered[0].trade, "roofing");                                         // … in the company's trade order
assert.ok(g.offered.some((c) => c.code === "07 54 00") && g.offered.some((c) => c.code === "26 27 26"));
assert.ok(!g.offered.some((c) => c.trade === "flooring"), "nothing offered from a trade the company did not pick");
assert.equal(g.other[0].name !== "Flooring" || g.mine.length > 0, true);
assert.ok(g.other.some((c) => c.name === "Flooring") && !g.mine.some((c) => c.name === "Flooring"), "Flooring sits behind Other divisions");
// a standard code already in the library is not offered twice
const withRoof = [...seeded, { id: "r", name: "Thermoplastic membrane roofing", code: "07 54 00", trade: "Roofing" }];
const g2 = costCodeGroups(withRoof, ["roofing", "electrical"], catalog);
assert.ok(g2.mine.some((c) => c.code === "07 54 00") && !g2.offered.some((c) => c.code === "07 54 00"));
assert.equal(g2.mine[0].code, "07 54 00");                                            // roofing (picked first) before electrical
assert.deepEqual(standardCodeRow({ code: "26 27 26", name: "Wiring devices", trade: "electrical" }, catalog),
  { name: "Wiring devices", code: "26 27 26", parent_id: "", trade: "Electrical" });
console.log("cost codes ok");
