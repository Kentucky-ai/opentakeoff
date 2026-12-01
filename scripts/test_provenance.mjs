import assert from "node:assert/strict";
import { kindLabel, provenanceRows, UNKNOWN } from "../frontend/src/lib/provenance.js";
import { KINDS, noticeTitle, prefRows, SNOOZES } from "../frontend/src/lib/notificationRules.js";

// ── line provenance ────────────────────────────────────────────────────────────────────────────────────────────
const mixed = {
  source: "mixed", shapes: 5, ai_drafts: 2, unknown: 1,
  measured_by: [{ name: "Pat Manager", user_id: "pat@x", count: 3, actor_kind: "user", at: "2026-11-01T10:00:00Z" }],
  accepted: [{ name: "Sam", user_id: "sam@x", count: 1, at: "2026-11-01T11:00:00Z", unknown: false }, { name: "x", count: 2, unknown: true }],
  reviewed: { by: "Lee", at: "2026-11-01T12:00:00Z", current: false },
  sheets: [{ label: "A101", revision: "Addendum 1", superseded: false }, { label: "A102", revision: "", superseded: true }],
};
const rows = provenanceRows(mixed);
assert.deepEqual(rows.map((r) => r.key), ["kind", "measured", "accepted", "drafts", "reviewed", "sheets"]);
assert.equal(rows[0].text, "Hand + AI drafts");
const measured = rows.find((r) => r.key === "measured").people;
assert.equal(measured.at(-1).name, UNKNOWN, "work from before tracking is said to be unknown, never given a name");
assert.equal(measured.at(-1).count, 1);
const accepted = rows.find((r) => r.key === "accepted").people;
assert.deepEqual(accepted.map((p) => p.name), ["Sam", UNKNOWN]);
assert.equal(rows.find((r) => r.key === "drafts").text, "2 of 5 areas — accept them on the canvas");
const reviewed = rows.find((r) => r.key === "reviewed");
assert.equal(reviewed.text, "Lee · Nov 1, 2026 — changed since");
assert.equal(reviewed.tone, "needs");
const sheets = rows.find((r) => r.key === "sheets");
assert.equal(sheets.label, "Source sheets");
assert.equal(sheets.text, "A101 · Addendum 1, A102 (superseded by an addendum)");
assert.equal(sheets.tone, "needs");

const typed = provenanceRows({ source: "allowance", added_by: null, sheets: [] });
assert.deepEqual(typed.map((r) => [r.key, r.text]), [["kind", "Allowance / plug"], ["added", UNKNOWN], ["reviewed", "Not reviewed yet"]]);
const byPat = provenanceRows({ source: "typed", added_by: { name: "Pat", user_id: "pat@x" } });
assert.equal(byPat[1].kind, "people");
assert.equal(byPat[1].people[0].name, "Pat");
const imported = provenanceRows({ source: "imported", measured_by: [], unknown: 0 }, { review: { by: "Dana", at: 1793534400, current: true } });
assert.equal(imported.find((r) => r.key === "measured").text, "No drawing behind it — read from the documents");
assert.match(imported.find((r) => r.key === "reviewed").text, /^Dana · /);
assert.deepEqual(provenanceRows(null), []);
assert.equal(kindLabel("nope"), "Unknown");
assert.equal(kindLabel("ai_draft"), "AI draft");

// ── notification words and preferences ─────────────────────────────────────────────────────────────────────────
assert.equal(noticeTitle({ kind: "mention", ref: { author_name: "Lee", anchor_label: "CPT-1" } }), "Lee mentioned you on CPT-1.");
assert.equal(noticeTitle({ kind: "bid_status", ref: { title: "Pat submitted the bid for Maple Clinic" } }), "Pat submitted the bid for Maple Clinic.");
assert.equal(noticeTitle({ kind: "job_alert", ref: { title: "Bid due tomorrow!" } }), "Bid due tomorrow!");
assert.equal(noticeTitle({ kind: "conflict", ref: {} }), "Activity on a project.");
assert.deepEqual(KINDS.map((k) => k.kind), ["mention", "assignment", "review_request", "conflict", "bid_status"]);
const pref = prefRows({ prefs: { bid_status: { on: false, email: true }, conflict: { on: true, email: false }, bogus: { on: false } } });
assert.equal(pref.length, 5);
assert.deepEqual(pref.find((r) => r.kind === "bid_status"), { ...KINDS[4], on: false, email: false }, "an off kind never emails");
assert.equal(pref.find((r) => r.kind === "conflict").email, false);
assert.equal(pref.find((r) => r.kind === "mention").on, true, "defaults on");
assert.ok(SNOOZES.every((s) => s.minutes > 0 && s.minutes <= 60 * 24 * 14));

console.log("provenance + notification rules ok");
