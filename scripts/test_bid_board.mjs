// The Bids board's cards (frontend/src/lib/bidBoard.js): projects being bid plus unstarted invitations, one card per
// project, soonest due first. Fictional projects and companies only.
import assert from "node:assert/strict";
import { bidBoard, boardTotals, cardValue, normName, stageOf } from "../frontend/src/lib/bidBoard.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const today = new Date(2026, 9, 21);
const invite = (id, name, gc, due, extra = {}) => ({ id, subject: `ITB: ${name}`, triage: { category: "bid_invite", extract: { project_name: name, gc_company: gc, bid_due_date: due } }, ...extra });

t("names match across punctuation and filler words", () => {
  assert.equal(normName("Maple Street Clinic - Bid"), normName("maple street clinic"));
  assert.equal(normName("Harbor & Pine Offices"), normName("Harbor and Pine Offices"));
});

t("several GCs inviting the same project are one card, with the earliest date", () => {
  const cards = bidBoard({ today, messages: [invite("m1", "Maple Street Clinic", "Northgate Builders", "2026-11-03"), invite("m2", "Maple Street Clinic - ITB", "Harbor Build", "2026-10-30")] });
  assert.equal(cards.length, 1);
  assert.deepEqual(cards[0].gcs, ["Northgate Builders", "Harbor Build"]);
  assert.equal(cards[0].due, "2026-10-30"); assert.equal(cards[0].daysLeft, 9);
  assert.deepEqual(cards[0].inviteIds, ["m1", "m2"]); assert.equal(cards[0].stage, "invite");
});

t("an invitation for a project that exists joins its card and offers no Start", () => {
  const cards = bidBoard({ today, projects: [{ id: "p1", name: "Maple Street Clinic", gc: "Northgate Builders", status: "in_review" }],
    messages: [invite("m1", "Maple Street Clinic", "Harbor Build", "2026-11-03")] });
  assert.equal(cards.length, 1);
  assert.equal(cards[0].projectId, "p1"); assert.equal(cards[0].stage, "working");
  assert.deepEqual(cards[0].inviteIds, []);
  assert.deepEqual(cards[0].gcs, ["Northgate Builders", "Harbor Build"]);
});

t("won, lost and archived projects and started, archived or other mail stay off the board", () => {
  const cards = bidBoard({ today,
    projects: [{ id: "w", name: "Won Job", status: "won" }, { id: "l", name: "Lost Job", status: "lost" }, { id: "a", name: "Old", status: "intake", archived: true }, { id: "s", name: "Sent Job", status: "submitted" }],
    messages: [invite("d", "Done", "X", "", { action_done: { kind: "start_project" } }), invite("z", "Filed", "X", "", { archived: true }), { id: "q", triage: { category: "vendor_quote", extract: {} } }] });
  assert.deepEqual(cards.map((c) => c.name), ["Sent Job"]);
  assert.equal(cards[0].stage, "submitted");
});

t("soonest due first; no date last", () => {
  const cards = bidBoard({ today, projects: [{ id: "a", name: "Later", status: "intake", bid_due_date: "2026-12-01" }, { id: "b", name: "Undated", status: "intake" }, { id: "c", name: "Soon", status: "parsed", bid_due_date: "2026-10-22" }] });
  assert.deepEqual(cards.map((c) => c.name), ["Soon", "Later", "Undated"]);
  assert.equal(cards[0].daysLeft, 1); assert.equal(cards[2].daysLeft, null);
});

t("two projects that share a name are two cards; an invitation joins the first", () => {
  const cards = bidBoard({ today, projects: [{ id: "p1", name: "Harbor Clinic", status: "intake", owner: "Dana" }, { id: "p2", name: "Harbor Clinic", status: "in_review", owner: "Lee" }],
    messages: [invite("m1", "Harbor Clinic", "Northgate Builders", "2026-11-03")] });
  assert.equal(cards.length, 2);
  assert.deepEqual(cards.map((c) => c.projectId).sort(), ["p1", "p2"]);
  assert.ok(cards.find((c) => c.projectId === "p1").gcs.includes("Northgate Builders"));
  assert.ok(cards.every((c) => c.inviteIds.length === 0));
});

t("decided: won and lost stay on the board for results; archived still does not", () => {
  const projects = [{ id: "w", name: "Won Job", status: "won", award: { total: 50000 } }, { id: "l", name: "Lost Job", status: "lost" },
    { id: "a", name: "Old", status: "won", archived: true }, { id: "s", name: "Sent Job", status: "submitted" }];
  const cards = bidBoard({ today, projects, decided: true });
  assert.deepEqual(cards.map((c) => [c.name, c.stage]).sort(), [["Lost Job", "lost"], ["Sent Job", "submitted"], ["Won Job", "won"]]);
  assert.equal(stageOf("won"), null); assert.equal(stageOf("won", { decided: true }), "won"); assert.equal(stageOf(undefined), "working");
});

t("board totals: open count, due this week, pipeline without placeholder totals, win rate", () => {
  const priced = (v) => ({ state: "priced", bid_total: v, currency: "USD" });
  const cards = bidBoard({ today, decided: true, projects: [
    { id: "a", name: "A", status: "intake", bid_due_date: "2026-10-23", estimate_summary: priced(1000) },
    { id: "b", name: "B", status: "in_review", bid_due_date: "2026-10-19", estimate_summary: { state: "placeholder", bid_total: 3, placeholder_lines: 3 } },
    { id: "c", name: "C", status: "submitted", bid_due_date: "2026-10-20", estimate_summary: priced(2500) },
    { id: "d", name: "D", status: "won", award: { total: 9000 }, estimate_summary: priced(8000) },
    { id: "e", name: "E", status: "lost", estimate_summary: priced(4000) },
    { id: "f", name: "F", status: "lost" },
  ], messages: [invite("m1", "G", "Harbor Build", "2026-10-28")] });
  const t1 = boardTotals(cards);
  assert.deepEqual(t1.counts, { invite: 1, working: 2, submitted: 1, won: 1, lost: 2 });
  assert.equal(t1.open, 4);
  assert.equal(t1.dueThisWeek, 2);          // A (2 days) and the invitation (7 days); C is past its date but sent
  assert.equal(t1.overdue, 1);              // B: not sent and its date has passed
  assert.equal(t1.pipeline, 3500);          // A + C; B still carries $1 placeholders, the invite has no estimate
  assert.equal(t1.pipelineUnpriced, 2);
  assert.equal(t1.winRate, 1 / 3); assert.equal(t1.decided, 3);
  assert.equal(cardValue(cards.find((c) => c.projectId === "d")), 9000);   // the award, not the bid
  assert.equal(boardTotals([]).winRate, null);
});

t("the fictional sample is listed last and counts in no figure (e2e round 3, P0-1)", () => {
  const priced = { state: "priced", bid_total: 9000, lines: 4, currency: "USD" };
  const cards = bidBoard({ today, decided: true, projects: [
    { id: "demo-tour", is_demo: true, name: "SAMPLE \u2014 Fictional Clinic", status: "in_review", bid_due_date: "2026-10-22", estimate_summary: priced },
    { id: "p1", name: "Fictional Library", status: "parsed", bid_due_date: "2026-11-02", estimate_summary: { state: "placeholder", lines: 3 } },
  ] });
  assert.deepEqual(cards.map((c) => c.projectId), ["p1", "demo-tour"]);
  assert.equal(cards[1].sample, true);
  const tot = boardTotals(cards);
  assert.equal(tot.open, 1); assert.equal(tot.pipeline, 0); assert.equal(tot.pipelineUnpriced, 1); assert.equal(tot.dueThisWeek, 0);
});

console.log(`${pass} passed`);
