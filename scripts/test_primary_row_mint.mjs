// Opening the canvas on a linear-only condition used to mint a finish row named after the tag (unit sf, basis area_sf,
// src "schedule") that a run of LF can never quantify: on send it became an unquantified line at the $1.00 placeholder and
// the readiness gate blocked ("placeholder prices: RB-1"). lib/buildup.js shouldMintPrimary decides; sweep-03 / sweep-10.
import assert from "node:assert/strict";
import { shouldMintPrimary, primarySpecRow, hasFinishLine } from "../frontend/src/lib/buildup.js";

const baseRows = [{ item: "Rubber Base", role: "base", unit: "lf", basis: "perimeter_lf" }, { item: "Base Labor", role: "labor", unit: "lf", basis: "perimeter_lf" }];
const oldRule = (rows, ft) => !(primarySpecRow(rows, ft) || !hasFinishLine(ft));
// the reported condition: a rubber-typed run with base + labor rows and no finish row
assert.equal(oldRule(baseRows, "rubber"), true, "the old rule minted the area_sf ghost row");
assert.equal(shouldMintPrimary({ finish_tag: "RB-1", measure_kind: "linear" }, baseRows, "rubber"), false, "a linear condition");
assert.equal(shouldMintPrimary({ finish_tag: "RB-1" }, baseRows, "rubber"), false, "no measure_kind: the rows say linear / a base row is the material");
assert.equal(shouldMintPrimary({ finish_tag: "RB-1" }, [{ item: "Rubber strip", role: "finish-x", unit: "lf", basis: "perimeter_lf" }], "rubber"), false, "LF-only rows");
assert.equal(shouldMintPrimary({ finish_tag: "T-1", measure_kind: "count" }, [], "ceramic"), false, "a counted condition has no area");
assert.equal(shouldMintPrimary({ finish_tag: "T-1" }, [{ item: "Piece", role: "material", unit: "ea", basis: "count" }], "ceramic"), false, "EA-only rows");
// base-role row present: it is the principal material, never a second one
assert.equal(shouldMintPrimary({ finish_tag: "X-1", measure_kind: "area" }, [{ item: "Base", role: "base", unit: "lf", basis: "perimeter_lf" }], "lvt"), false);
// the cases that keep working: an area condition with no finish row still gets its spec-carrying row
assert.equal(shouldMintPrimary({ finish_tag: "LVT-1", measure_kind: "area" }, [], "lvt"), true);
assert.equal(shouldMintPrimary({ finish_tag: "LVT-1" }, [], "lvt"), true, "nothing says otherwise");
assert.equal(shouldMintPrimary({ finish_tag: "LVT-1" }, [{ item: "Adhesive", role: "adhesive", unit: "gal", basis: "area_sf" }], "lvt"), true, "supporting rows do not stand in for the finish");
// already has one / types with no finish line
assert.equal(shouldMintPrimary({ finish_tag: "LVT-1" }, [{ item: "LVT", role: "finish", unit: "sf", basis: "area_sf" }], "lvt"), false);
assert.equal(shouldMintPrimary({ finish_tag: "RB-4" }, [], "base"), false);
assert.equal(shouldMintPrimary({ finish_tag: "ST-1" }, [], "stairs"), false);
console.log("primary row mint: ok");
