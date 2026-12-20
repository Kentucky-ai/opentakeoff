// Live test #63: the default proposal expiry (today + 30 days) fell before the bid due date with no warning. The blank
// default counts from the due date; a typed date before it is flagged beside the field (and in the server's gate).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { proposalExpiry } from "../frontend/src/lib/clientReadiness.js";

const today = new Date(2026, 11, 14);
assert.deepEqual(proposalExpiry({ bid_due_date: "2027-01-15" }, { proposal_valid_days: 30 }, today), { date: "2027-02-14", typed: false, beforeDue: false });
assert.equal(proposalExpiry({ bid_due_date: "2026-12-01" }, {}, today).date, "2027-01-13", "a due date already past counts from today");
assert.equal(proposalExpiry({}, { proposal_valid_days: 45 }, today).date, "2027-01-28");
assert.equal(proposalExpiry({ bid_due_date: "2027-01-15T14:00:00", bid_expiration_date: "2027-01-13" }, {}, today).beforeDue, true);
assert.equal(proposalExpiry({ bid_due_date: "2027-01-15", bid_expiration_date: "2027-01-15" }, {}, today).beforeDue, false);
const bid = readFileSync(new URL("../frontend/src/pages/project/BidTab.jsx", import.meta.url), "utf8");
assert.match(bid, /const exp = proposalExpiry\(project, settings\)/);
assert.match(bid, /exp\.beforeDue/);
console.log("proposal expiry: ok");
