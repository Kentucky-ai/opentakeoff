// W10 g, h: the proposal's dates and contacts say what is wrong with them. Expiry dates in the past were accepted with no
// word; "Proposals are valid for" accepted 0, 45.5 and 1,000,000 days and dropped -5 with no word; an invalid GC email
// showed "Not saved" with no reason. Fictional data.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { proposalExpiry } from "../frontend/src/lib/clientReadiness.js";
import { previewDays, validDays } from "../frontend/src/lib/setupModel.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const en = JSON.parse(read("locales/en.json"));

// g: a typed expiry date before today has passed (the date the person typed is kept; the field says so)
const today = new Date(2026, 11, 16);
assert.equal(proposalExpiry({ bid_expiration_date: "2026-12-01" }, {}, today).past, true, "a past date has passed");
assert.equal(proposalExpiry({ bid_expiration_date: "2026-12-16" }, {}, today).past, false, "today has not passed");
assert.equal(proposalExpiry({ bid_expiration_date: "2027-01-30" }, {}, today).past, false);
assert.equal(proposalExpiry({}, { proposal_valid_days: 30 }, today).past, undefined, "the blank default never has");
const bid = read("pages/project/BidTab.jsx");
assert.match(bid, /exp\.past\s*\?/, "the Proposal expires field says when its date has passed");
const PAST = "This date has passed: the proposal would already have expired. Set a later date.";
assert.ok(bid.includes(`tx("${PAST}")`) && en[PAST] === PAST, "in the app's words, through tx()");

// g: a whole number of days from 1 to 365 (backend settings.valid_days, the same rule)
const MSG = "Enter a whole number of days from 1 to 365.";
assert.equal(en[MSG], MSG);
for (const ok of ["1", "30", "365", " 45 "]) assert.deepEqual(validDays(ok), { days: Number(ok), error: "" }, ok);
assert.deepEqual(validDays(""), { days: null, error: "" }, "blank: the company has no default of its own");
for (const bad of ["0", "45.5", "1000000", "1,000,000", "-5", "366", "abc", "3e2"]) {
  assert.deepEqual(validDays(bad), { days: null, error: MSG }, bad);
}
// the sheet's preview prints the last valid number of days: the one typed while it is valid, else the saved one (live
// check after W10 g: the field refused 2.5 and the preview read "VALID 2.5 DAYS")
assert.equal(previewDays("60", 45), 60, "a valid draft previews as typed");
for (const bad of ["2.5", "0", "-5", "1000000", "abc"]) assert.equal(previewDays(bad, 45), 45, `${bad}: the saved value`);
assert.equal(previewDays("", 45), 45, "blank keeps the saved value (a blank field saves nothing)");
assert.equal(previewDays("2.5", null), null, "nothing valid to show");
assert.equal(previewDays("2.5", 30.0), 30);
const sheet = read("pages/Setup/ProposalSheet.jsx");
assert.match(sheet, /<Tx k=\{"Proposal · valid <0\/> days"\} c=\{\[previewDays\(d\.proposal_valid_days, s\?\.proposal_valid_days\) \?\? "—"\]\} \/>/,
  "the preview never prints the draft text");
assert.match(sheet, /const \{ days, error: daysError \} = validDays\(d\.proposal_valid_days\);/, "the sheet checks before it saves");
assert.match(sheet, /if \(daysError\) \{ setFieldErrs\(\(f\) => \(\{ \.\.\.f, proposal_valid_days: daysError \}\)\);/,
  "a bad value is named on the field, not saved");
assert.match(sheet, /<Field id="g8-valid"[^>]*error=\{fieldErrs\.proposal_valid_days \? tx\(fieldErrs\.proposal_valid_days\) : ""\}/,
  "the field shows its message (also the server's, settings.VALID_DAYS_MESSAGE)");
assert.doesNotMatch(sheet, /Proposal validity is a number of days\./, "one message for the one rule");

// h: a refused save says why beside the field
const detail = read("pages/ProjectDetail.jsx");
assert.match(detail, /async function saveProjectInfo\(fields, \{ throws = false \} = \{\}\)/);
assert.match(detail, /catch \(e\) \{ if \(throws\) throw e; setErr\(e\.message\); return false; \}/,
  "the Proposal fields take the refusal themselves");
assert.match(bid, /saveProjectInfo\(\{ \[field\]: next \}, \{ throws: true \}\)/);
assert.match(bid, /catch \(e\) \{ ok = false; why = e\?\.message \|\| ""; \}/, "the save mark keeps the reason");
assert.match(bid, /tx\("Not saved: \{\{v1\}\}", \{ v1: why \}\)/, "and prints it under the field");
assert.ok(en["Not saved: {{v1}}"], "an existing message");
console.log("proposal field rules: ok");
