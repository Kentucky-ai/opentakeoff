import assert from "node:assert/strict";
import { setReadStarters } from "../frontend/src/lib/setReadStarters.js";

assert.deepEqual(setReadStarters(null), { facts: [], starters: [] });
assert.deepEqual(setReadStarters({ trades: [] }), { facts: [], starters: [] });
const r = setReadStarters({ tables_read: 3, trades: [
  { trade: "doors", label: "Doors", bid: true, tables: [{ title: "DOOR SCHEDULE", sheet_number: "A601", rows: [{}, {}, {}] }] },
  { trade: "finishes", label: "Finishes", bid: false, tables: [{ title: "ROOM FINISH SCHEDULE", sheet_number: "A602", rows: [{}, {}, {}, {}, {}] },
    { title: "WINDOW SCHEDULE", rows: [{}] }] }] });
assert.equal(r.facts[0], "3 schedules read from your plans");
assert.equal(r.facts[1], "DOOR SCHEDULE (A601): 3 rows");          // a trade the company bids comes first
assert.equal(r.starters.length, 3);
assert.equal(r.starters[0].title, "Check the DOOR SCHEDULE");
assert.match(r.starters[0].prompt, /on sheet A601/);
assert.equal(r.starters[2].title, "Scope flags for Doors");
console.log("set read starters: ok");
