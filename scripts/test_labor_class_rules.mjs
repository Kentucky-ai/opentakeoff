// One rule for a labor rate, read by Company setup › Labor and the Library's "Add labor class" drawer (W4): the drawer
// saved a wage of 0, a wage of 1e9 and a 400 % burden the setup sheet refused, and the setup sheet named 1e9 an error
// but still showed a $1.1B/hr loaded rate. An invalid rate is refused, and never computed.
import assert from "node:assert/strict";
import { laborClassProblems, checkedLoadedRate, loadedRate, MAX_HOURLY } from "../frontend/src/lib/setupModel.js";

const ok = { name: "Foreman", base_wage: "45", burden_pct: "30", fringe: "5", overtime_multiplier: 1 };
assert.deepEqual(laborClassProblems(ok), {});
assert.equal(checkedLoadedRate(ok), loadedRate(ok));
assert.equal(checkedLoadedRate(ok), 63.5);
// blanks are allowed where the setup sheet allows them: burden and fringe
assert.deepEqual(laborClassProblems({ name: "Helper", base_wage: 30, burden_pct: "", fringe: "" }), {});

for (const [what, row, field] of [
  ["a wage of 0", { ...ok, base_wage: "0" }, "base_wage"],
  ["no wage", { ...ok, base_wage: "" }, "base_wage"],
  ["a wage of 1e9 typed", { ...ok, base_wage: "1e9" }, "base_wage"],
  ["a wage of 1e9 as a number", { ...ok, base_wage: 1e9 }, "base_wage"],
  ["a wage over the ceiling", { ...ok, base_wage: MAX_HOURLY + 1 }, "base_wage"],
  ["a 400 % burden", { ...ok, burden_pct: "400" }, "burden_pct"],
  ["a negative burden", { ...ok, burden_pct: "-5" }, "burden_pct"],
  ["a fringe of 1e9", { ...ok, fringe: "1e9" }, "fringe"],
  ["a negative fringe", { ...ok, fringe: -1 }, "fringe"],
  ["an overtime multiplier of 0", { ...ok, overtime_multiplier: "0" }, "overtime_multiplier"],
  ["an overtime multiplier of 50", { ...ok, overtime_multiplier: "50" }, "overtime_multiplier"],
]) {
  const p = laborClassProblems(row);
  assert.ok(p[field], `${what} is refused (${JSON.stringify(p)})`);
  assert.equal(checkedLoadedRate(row), null, `${what} computes no loaded rate`);
}
// a rate not named yet is refused on save, but its figures still compute while it is typed
assert.ok(laborClassProblems({ ...ok, name: " " }).name);
assert.equal(checkedLoadedRate({ ...ok, name: "" }), 63.5);
assert.ok(MAX_HOURLY >= 500 && MAX_HOURLY < 1e6, "the ceiling is a real wage's, not a billion");
// the ceiling itself is a wage
assert.deepEqual(laborClassProblems({ ...ok, base_wage: MAX_HOURLY }), {});
console.log("labor rate: one rule for Setup and the Library, an invalid rate never computes");
