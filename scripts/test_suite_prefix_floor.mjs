// node scripts/test_suite_prefix_floor.mjs — a General floor condition tagged RF-1 (Resilient Flooring) is not a roof:
// the tag prefix guess yields to the condition's own flooring type or words (beta.2 2026-11-21).
import assert from "node:assert/strict";
import { conditionSuite } from "../frontend/src/suites/trades/tradeSuites.js";

let n = 0;
const eq = (c, want, msg) => { assert.equal(conditionSuite(c), want, msg); n++; };
eq({ finish_tag: "RF-1", trade: "general", name: "Resilient Flooring", measure_kind: "area" }, null, "RF-1 resilient flooring");
eq({ finish_tag: "RF-1", trade: "", flooring_type: "resilient", measure_kind: "area" }, null, "RF-1 with a flooring type");
eq({ finish_tag: "RF-1", trade: "general", measure_kind: "area" }, "roofing", "a bare RF-1 still guesses roofing");
eq({ finish_tag: "RF-EAVE", trade: "general", product: "rubber base", measure_kind: "linear" }, "roofing", "edge tags stay roof edges");
eq({ finish_tag: "RF-1", trade: "roofing", name: "TPO membrane", measure_kind: "area" }, "roofing", "a roofing RF-1");
eq({ finish_tag: "P-1", trade: "general", name: "Rubber base", measure_kind: "linear" }, null, "P-1 rubber base is not plumbing");
eq({ finish_tag: "E-1", trade: "general", measure_kind: "count" }, "electrical", "a bare E-1 count");
console.log(`test_suite_prefix_floor: ${n} assertions passed`);
