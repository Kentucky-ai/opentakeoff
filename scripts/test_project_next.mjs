// A project's next action and total words for the Projects and Bids lists (frontend/src/lib/projectNext.js).
// Fictional projects only.
import assert from "node:assert/strict";
import { bidNumbers, isSample, nextAction, projectTag, stageStrip, stageWord, totalWords, tradeNames } from "../frontend/src/lib/projectNext.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const sum = (o) => ({ currency: "USD", lines: 10, bid_total: 1200, unreviewed_lines: 0, ...o });

t("placeholder or unpriced lines ask for prices, by count", () => {
  assert.deepEqual(nextAction({ id: "p", estimate_summary: sum({ state: "placeholder", placeholder_lines: 5 }) }).label, "Price 5 lines");
  assert.equal(nextAction({ id: "p", estimate_summary: sum({ state: "incomplete", unpriced_lines: 1 }) }).label, "Price 1 line");
  assert.equal(nextAction({ id: "p", estimate_summary: sum({ state: "placeholder", placeholder_lines: 2 }) }).href, "/projects/p#estimate");
});

t("priced lines not reviewed ask for review; reviewed ones go to the proposal", () => {
  assert.equal(nextAction({ id: "p", estimate_summary: sum({ state: "priced", unreviewed_lines: 3 }) }).label, "Review 3 lines");
  const send = nextAction({ id: "p", estimate_summary: sum({ state: "priced" }) });
  assert.equal(send.label, "Send proposal"); assert.equal(send.href, "/projects/p#bid");
});

t("no estimate lines start the takeoff on the canvas", () => {
  assert.equal(nextAction({ id: "p" }).href, "/projects/p/canvas");
  assert.equal(nextAction({ id: "p", estimate_summary: { state: "empty", lines: 0 } }).label, "Start the takeoff");
});

t("the bid stage decides first: invitations start, sent bids record a result, decided bids open", () => {
  assert.equal(nextAction({ projectId: null, status: "invite" }, "invite").kind, "start");
  assert.equal(nextAction({ projectId: "p", status: "submitted", summary: sum({ state: "priced" }) }, "submitted").label, "Record result");
  assert.equal(nextAction({ projectId: "p", status: "won" }, "won").label, "Open job");
  assert.equal(nextAction({ id: "p", status: "error" }).kind, "fix");
});

t("totals: words for nothing, never a placeholder total as a bid; the award once won", () => {
  assert.equal(totalWords(null).text, "Not priced yet");
  assert.equal(totalWords({ state: "empty", lines: 0 }).text, "No lines yet");
  const ph = totalWords(sum({ state: "placeholder", bid_total: 3.5 }));
  assert.equal(ph.text, "No total yet"); assert.equal(ph.money, false); assert.match(ph.title, /placeholder/);
  assert.equal(totalWords(sum({ state: "priced", bid_total: 48250 })).text, "$48,250.00");
  assert.equal(totalWords(sum({ state: "priced" }), { total: 50000 }).text, "$50,000.00");
});

t("tags and trades tell same-named projects apart", () => {
  assert.equal(projectTag("county-eoc-20a187"), "20a187");
  assert.equal(projectTag("demo"), "demo");
  assert.deepEqual(tradeNames({ work_packages: [{ label: "Flooring" }, { trade: "drywall" }, { label: "Flooring" }] }), ["Flooring", "drywall"]);
  assert.deepEqual(tradeNames({}), []);
});

t("stage strip: where a bid stands, from what the list carries", () => {
  const st = (p) => stageStrip(p).marks.map((m) => m.status).join(" ");
  assert.equal(st({ name: "A", status: "intake" }), "progress none none none none");
  const ph = { name: "A", gc: "G", bid_due_date: "2026-11-01", source_files: [{}], status: "parsed", estimate_summary: sum({ state: "placeholder" }) };
  assert.equal(st(ph), "done done progress needs none"); assert.equal(stageStrip(ph).current, "Estimate");   // what needs you first
  assert.equal(st({ ...ph, status: "in_review", estimate_summary: sum({ state: "priced" }) }), "done done done done progress");
  assert.equal(st({ name: "A", source_files: [{}], status: "error" }).split(" ")[1], "needs");
  assert.equal(stageStrip({ name: "A", status: "submitted" }).current, "Sent");   // the same word as the Sent stamp (H1)
  assert.equal(stageStrip({ name: "A", status: "won" }).marks[4].status, "done");
});

t("one stage word per job, wherever it is listed (e2e round 3)", () => {
  const ph = { name: "A", gc: "G", bid_due_date: "2026-11-01", source_files: [{}], status: "in_review", estimate_summary: sum({ state: "placeholder" }) };
  assert.equal(stageWord(ph), "Estimate");   // not "In review" or "Bidding \u00b7 in review"
  assert.equal(stageWord(ph), stageStrip(ph).current);
  assert.equal(stageWord({ name: "A", status: "intake" }), "New", "the word its Settings show (retest G13)");
  assert.equal(stageWord({ name: "A", status: "parsed" }), "Setting up");
  assert.equal(stageWord({ status: "generating" }), "Reading plans");
  assert.equal(stageWord({ status: "won" }), "Won");
});

t("the sample project is recognised by its flag or its id", () => {
  assert.ok(isSample({ id: "demo-tour" }) && isSample({ id: "x", is_demo: true }) && isSample({ projectId: "demo-tour" }));
  assert.ok(!isSample({ id: "county" }) && !isSample(null));
});

t("bid numbers only for same-named projects, in created order", () => {
  const m = bidNumbers([{ id: "b", name: "Harbor Clinic", created_at: "2026-10-02" }, { id: "a", name: "harbor  clinic", created_at: "2026-10-01" }, { id: "c", name: "Elm School" }]);
  assert.equal(m.get("a"), 1); assert.equal(m.get("b"), 2); assert.equal(m.has("c"), false);
});

console.log(`${pass} passed`);
