// node scripts/test_bid_result.mjs — recording a bid's result (QA 2026-11-30): the award reads as one amount or the dialog
// says why ("4O,500.25" saved 4500.25; "abc" recorded a win with no amount); Lost from the board asks why and offers
// Undo, like the project; with mail off the board never points to forwarding or the Inbox. The server half (back to sent
// without a second freeze) is backend/tests/test_bid_freeze.py::test_a_result_goes_back_to_sent_without_a_second_freeze.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { awardProblem, lostReasonProblem, parseAward } from "../frontend/src/lib/bidResult.js";

let n = 0;
assert.deepEqual(parseAward(""), { value: null, error: "" }, "blank: the win now, the amount later"); n++;
assert.deepEqual(parseAward("  "), { value: null, error: "" }); n++;
assert.equal(parseAward("48,250").value, 48250); n++;
assert.equal(parseAward("$48,250.75").value, 48250.75); n++;
assert.equal(parseAward("40500,25").value, 40500.25, "a decimal comma"); n++;
assert.equal(parseAward("0").value, 0); n++;
for (const bad of ["4O,500.25", "abc", "4,50,0", "-5", "12 abc", "$", "1e400"]) {
  assert.equal(parseAward(bad).value, null, bad); assert.ok(parseAward(bad).error, `${bad} says why`); assert.ok(awardProblem(bad)); n++;
}
assert.equal(awardProblem("48,250"), ""); n++;
assert.ok(lostReasonProblem("")); assert.ok(lostReasonProblem("   ")); assert.equal(lostReasonProblem("Price"), ""); n++;

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
for (const file of ["pages/Bids.jsx", "pages/ProjectDetail.jsx"]) {
  const src = read(file);
  assert.doesNotMatch(src, /parseFloat\(String\(raw\)\.replace/, `${file}: no digit-scraping award`); n++;
  assert.match(src, /validate: awardProblem/, `${file}: the award dialog validates`); n++;
  assert.match(src, /validate: lostReasonProblem/, `${file}: lost asks why`); n++;
}
const bids = read("pages/Bids.jsx");
const lost = bids.slice(bids.indexOf("async function markLost"), bids.indexOf("async function backToSent"));
assert.match(lost, /setProjectStatus\(c\.projectId, "lost", \{ reason: reason\.trim\(\) \}\)/); n++;
assert.match(lost, /action: \{ label: tx\("Undo"\), onClick: \(\) => backToSent\(c\) \}/, "Undo on the board"); n++;
assert.match(bids, /setProjectStatus\(c\.projectId, "submitted"\)/, "Undo goes back to sent"); n++;
assert.match(bids, /mailOn\s*\n?\s*\? \{ title: tx\("No open bids"\)/, "the empty board's copy follows the mail state"); n++;
const offCopy = bids.slice(bids.indexOf(": { title: tx(\"No open bids\")"), bids.indexOf("invite: mailOn"));
assert.doesNotMatch(offCopy, /forward|Inbox/, "mail off: no forwarding address, no Inbox"); n++;
assert.match(read("pages/project/BidTab.jsx"), /data-testid="back-to-sent"/, "a real Back to sent on the project"); n++;
assert.doesNotMatch(read("components/MailboxSettings.jsx"), /upload bid invites from New project/); n++;
// the prompt dialog keeps itself open with the message
const host = read("components/DialogHost.jsx");
assert.match(host, /const why = d\.validate\(value\) \|\| ""/); n++;
assert.match(host, /role="alert"/); n++;
console.log(`test_bid_result: ${n} assertions passed`);
