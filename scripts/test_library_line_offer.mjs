// Library price offers for lines that are no finish code (live test 2026-12-15, fictional): "Round spiral duct 8in", flex
// duct, a 24x24 diffuser and door types whose very item was in the Library all read "needs a price", because the offer
// (lib/libraryCodePrice.js libraryPriceOffer) matched a finish code only and skipped any condition with no finish tag.
// Now a line is matched by its code, else by what it is: kind, size and type words. One clear match is a one-click offer;
// several are a choice; nothing is a short reason. Never a guess, never applied by itself.
import assert from "node:assert/strict";
import { lineKind, libraryKindMatch, libraryLineMatch, libraryOfferWhy, libraryPriceOffer, libraryCodeMatch }
  from "../frontend/src/lib/libraryCodePrice.js";

const item = (id, name, unit, unit_cost, extra = {}) => ({ id, name, unit, unit_cost, category: "material", ...extra });
const DUCT8 = item("d8", "Fictional round spiral duct 8\"", "lf", 6.4);
const DUCT10 = item("d10", "Fictional spiral duct, round, 10 in", "lf", 7.9);
const FLEX6 = item("f6", "Fictional flexible duct 6in insulated", "lf", 3.2);
const DIFF = item("df", "Fictional 24 x 24 ceiling diffuser", "ea", 58);
const GRILLE = item("gr", "Fictional return grille 24x24", "ea", 41);
const WD3068 = item("wd", "Fictional wood door 3-0x6-8 solid core", "ea", 310);
const HM3068 = item("hm", "Fictional hollow metal door 3068", "ea", 420);
const WD3070 = item("wd7", "Fictional wood door 3070", "ea", 330);
const WIN = item("win", "Fictional vinyl window 3050 single hung", "ea", 280);
const CT = item("ct", "Fictional ceramic tile 12x12", "sf", 4.1);
const GWB = item("gwb", "Fictional 5/8\" gypsum board type X", "sf", 0.62);
const LABOR = { id: "lab", name: "Fictional duct install 8in round", unit: "lf", unit_cost: 9, category: "labor" };
const NOPRICE = item("np", "Fictional round duct 12in", "lf", null);
const book = [DUCT8, DUCT10, FLEX6, DIFF, GRILLE, WD3068, HM3068, WD3070, WIN, CT, GWB, LABOR, NOPRICE];

// ── what a line is ──
assert.deepEqual(lineKind("Round spiral duct 8in"), { kind: "round_duct", size: "8in", types: {} });
assert.equal(lineKind("Flex duct 6\"").kind, "flex_duct");
assert.equal(lineKind("Supply diffuser 24x24").size, "24x24");
assert.equal(lineKind("Rect duct 12x10").size, lineKind("Rectangular duct 10 x 12").size, "a 12x10 duct is a 10x12 one turned");
assert.equal(lineKind("DR-WD-3068").kind, "door");
assert.equal(lineKind("DR-WD-3068").size, lineKind("Wood door 3'-0\" x 6'-8\"").size, "3068 and 3'-0\" x 6'-8\" are one size");
assert.equal(lineKind("Door 3-0x6-8").size, "36x80");
assert.equal(lineKind("Door 36x80").size, "36x80");
assert.equal(lineKind("Door 3070").size, "36x84");
assert.equal(lineKind("FR-WD-SPLIT").kind, "frame", "FR is a frame");
assert.equal(lineKind("Lockset, passage").kind, "", "hardware is no door");
assert.equal(lineKind("Door hardware set 3").kind, "", "a hardware set is no door either");
assert.equal(lineKind("CT").kind, "ceramic_tile");
assert.equal(lineKind("GWB").kind, "gypsum_board");
assert.equal(lineKind("Carpet tile").kind, "", "a kind it does not know is not matched by words");

// ── the offer: one clear match ──
const cond = (o) => ({ id: o.id || "c", measure_kind: o.measure_kind, finish_tag: o.finish_tag || "", name: o.name || "", buildup: [] });
const duct = cond({ name: "Round spiral duct 8in", measure_kind: "linear" });
let m = libraryLineMatch(duct, book);
assert.equal(m.pick?.x.id, "d8", "8in round duct is priced by the 8\" spiral duct, not the 10in, the labor or the unpriced 12in");
assert.equal(m.pick.how, "kind");
assert.equal(libraryLineMatch(cond({ name: "Flex duct 6in", measure_kind: "linear" }), book).pick?.x.id, "f6");
assert.equal(libraryLineMatch(cond({ name: "Supply diffuser 24x24", measure_kind: "count" }), book).pick?.x.id, "df", "a diffuser is no grille");
assert.equal(libraryLineMatch(cond({ finish_tag: "DR-WD-3068", measure_kind: "count" }), book).pick?.x.id, "wd",
  "a wood 3068 door: the wood door of that size, never the hollow metal one or the 3070");
assert.equal(libraryLineMatch(cond({ finish_tag: "D2", name: "HM door 3'-0\" x 6'-8\"", measure_kind: "count" }), book).pick?.x.id, "hm");
assert.equal(libraryLineMatch(cond({ name: "Window 3-0x5-0 single hung", measure_kind: "count" }), book).pick?.x.id, "win");
assert.equal(libraryLineMatch(cond({ finish_tag: "CT", measure_kind: "area" }), book).pick?.x.id, "ct", "CT by its kind");
assert.equal(libraryLineMatch(cond({ finish_tag: "GWB", measure_kind: "area" }), book).pick?.x.id, "gwb", "GWB by its kind");
// a code still comes first: the item coded for it wins over a kind match
const coded = { id: "dc", code: "DR-WD-3068", name: "Fictional premium door", unit: "ea", unit_cost: 500, category: "material" };
assert.equal(libraryLineMatch(cond({ finish_tag: "DR-WD-3068", measure_kind: "count" }), [...book, coded]).pick?.x.id, "dc");

// ── ambiguous: a choice, never a guess ──
m = libraryLineMatch(cond({ name: "Door 3068", measure_kind: "count" }), book);
assert.equal(m.pick, undefined, "a door of no stated type: wood or hollow metal is the estimator's call");
assert.equal(m.why, "several");
assert.deepEqual(m.offer.map((c) => c.x.id).sort(), ["hm", "wd"]);
const GWB2 = item("gwb2", "Fictional 5/8\" gypsum board type X, moisture resistant", "sf", 0.81);
assert.equal(libraryLineMatch(cond({ finish_tag: "GWB", measure_kind: "area" }), [...book, GWB2]).why, "several");
// sold in another unit: an offer
m = libraryKindMatch(["Round duct 8in"], "count", book);
assert.equal(m.why, "unit");

// ── the reasons in one line ──
assert.deepEqual(libraryOfferWhy(cond({ name: "Round spiral duct 14in", measure_kind: "linear" }), book), { why: "none", kind: "round_duct", size: "14in" });
assert.deepEqual(libraryOfferWhy(cond({ name: "Door 3068", measure_kind: "count" }), book), { why: "several", n: 2 });
assert.deepEqual(libraryOfferWhy(cond({ name: "Round duct", measure_kind: "linear" }), book), { why: "none", kind: "round_duct", size: "" },
  "a duct with no size is never priced by one of a size");
assert.equal(libraryOfferWhy(duct, book), null, "offered: no reason");
assert.equal(libraryOfferWhy(cond({ name: "Mobilization" }), book), null, "a line that says no kind gets no reason");
assert.equal(libraryOfferWhy({ ...duct, assembly_id: "a1" }, book), null, "priced already");

// ── the one-click offer takes these lines, and still applies nothing by itself ──
const conds = [duct, cond({ id: "c2", name: "Door 3068", measure_kind: "count" }), cond({ id: "c3", finish_tag: "DR-WD-3068", measure_kind: "count" })];
const offer = libraryPriceOffer(conds.map((c, i) => ({ ...c, id: `c${i}` })), book);
assert.deepEqual(offer.map((o) => o.pick.x.id), ["d8", "wd"], "the clear ones only");
assert.ok(conds.every((c) => !c.assembly_id), "an offer changes no condition");
// the finish-code rules stand
assert.equal(libraryCodeMatch("CT", "area", book), null, "the code matcher alone still knows no CT code");

console.log("library line offer: ok");
