// lib/suggestions.js + buildupAccept.dismissBuildupRow — "Suggested by OpenTakeoff",
// Keep / Dismiss, job-wide Keep all, and the save status that replaced Send to Scope.
process.env.TZ = "America/New_York";
import assert from "node:assert/strict";
import * as SUGG from "../frontend/src/lib/suggestions.js";
import {
  isSuggestion, suggestionSummary, keepAllLabel, keptReceipt, nextSuggestionSheet,
  selectedSuggestions, suggestionKeyAction, clockLabel, lastSentAt, sendStatus,
  keepHerePlan, keepHereLabel, keepAllPlan, keepAllTitle, qtyText, suggestionEvidence, reviewQueue, suggestedOnlyConditionIds,
  arrivalAnnouncement, splitQtyText, buildupDiff, swapBuildup,
  reviewRowLabel, emptiedAssistantConditions, removeEmptyAssistantLabel,
} from "../frontend/src/lib/suggestions.js";
import { readFileSync } from "node:fs";
import { acceptAllBuildup, dismissBuildupRow } from "../frontend/src/lib/buildupAccept.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";
import { reconcileList } from "../frontend/src/lib/annReconcile.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const pencil = { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false, proposed_ts: "2026-09-25T10:00:00Z" };
const shp = (id, sheet, over = {}) => ({ id, sheet_id: sheet, condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 100 }, ...over });
const sug = (id, sheet) => shp(id, sheet, { origin: { ...pencil } });

// ── a deduct comes off its condition's area (Pass 2 sitework: a 191 SF footing strip read 3,628 SF in the Review walk) ──
t("a pending deduct reads negative, so a condition's suggested total is net of its holes", () => {
  const ring = sug("r", "p#1"); ring.computed = { area_sf: 1909.4 };
  const hole = sug("h", "p#1"); hole.measure_role = "deduct"; hole.computed = { area_sf: 1718.25 };
  const q = reviewQueue([ring, hole], [{ id: "c1", finish_tag: "FTG" }]);
  const g = (q.groups || q)[0];
  assert.ok(Math.abs(g.qty.SF - 191.15) < 0.01, JSON.stringify(g.qty));
});

// ── what counts as a suggestion ─────────────────────────────────────────────
t("only origin.reviewed === false is a suggestion (human ink and kept shapes are not)", () => {
  assert.equal(isSuggestion(sug("a", "p#1")), true);
  assert.equal(isSuggestion(shp("b", "p#1")), false);
  assert.equal(isSuggestion(shp("c", "p#1", { origin: { ...pencil, reviewed: true } })), false);
  assert.equal(isSuggestion(shp("d", "p#1", { origin: { method: "one_click_v1" } })), false);
});

// ── job-wide, never the visible slice (481 pending on 16 sheets) ─────
const bigJob = () => {
  const out = [];
  let n = 0;
  for (let sheet = 1; sheet <= 16; sheet++) {
    const per = sheet <= 1 ? 31 : 30;          // 31 + 15×30 = 481
    for (let i = 0; i < per; i++) out.push(sug(`s${n++}`, `A.pdf#${sheet}`));
  }
  for (let i = 0; i < 508; i++) out.push(shp(`ink${i}`, `A.pdf#${(i % 16) + 1}`, { origin: { ...pencil, reviewed: true } }));
  return out;
};
t("summary counts every sheet — 481 on 16 sheets, not the one on screen", () => {
  const sum = suggestionSummary(bigJob(), []);
  assert.equal(sum.shapes, 481);
  assert.equal(sum.sheets.length, 16);
  assert.equal(sum.total, 481);
  assert.deepEqual(sum.sheets.slice(0, 3).map((s) => s.key), ["A.pdf#1", "A.pdf#2", "A.pdf#3"]);   // natural order, #10 after #9
  assert.equal(sum.sheets[9].key, "A.pdf#10");
});
t("build-up suggestions ride in the same count", () => {
  const conds = [{ id: "c1", buildup: [{ key: "r1", origin: { ...pencil, op: "add" } }, { key: "r2" }] }, { id: "c2", buildup: [{ key: "r3", origin: { ...pencil, op: "patch", patch: { waste_pct: 0.1 } } }] }];
  const sum = suggestionSummary([sug("a", "p#1")], conds);
  assert.equal(sum.rows, 2);
  assert.equal(sum.total, 3);
});
t("keep-all label names the count and where", () => {
  assert.equal(keepAllLabel(suggestionSummary(bigJob(), [])), "Keep all 481 suggestions (16 sheets)");
  assert.equal(keepAllLabel({ total: 484, rows: 3, sheets: new Array(16).fill({}) }), "Keep all 484 suggestions (16 sheets, 3 materials)");
  assert.equal(keepAllLabel({ total: 1, rows: 0, sheets: [{}] }), "Keep all 1 suggestion (1 sheet)");
  assert.equal(keepAllLabel({ total: 1200, rows: 0, sheets: [{}, {}] }), "Keep all 1,200 suggestions (2 sheets)");
  assert.equal(keepAllLabel({ total: 0, rows: 0, sheets: [] }), "");
});
t("receipt names what moved and what still waits (Undo is the toast's own action now)", () => {
  assert.equal(keptReceipt({ shapes: 481, sheets: 16, rows: 3 }), "Kept 481 shapes on 16 sheets and 3 materials — they're yours now.");
  assert.equal(keptReceipt({ rows: 2 }), "Kept 2 materials — they're yours now.");
  assert.equal(keptReceipt({ shapes: 70, sheets: 2, flaggedLeft: 6 }), "Kept 70 shapes on 2 sheets — they're yours now. 6 flagged suggestions still wait for you.");
  assert.equal(keptReceipt({ flaggedLeft: 1 }), "Nothing kept — 1 flagged suggestion still waits for you.");
  assert.equal(keptReceipt({}), "Nothing left to keep.");
});

// ── Keep all through the SAME review command the old Accept used ────────────
t("one review command keeps shapes on every sheet; origin KEPT with reviewed:true (the poll/409 rule)", () => {
  const shapes = bigJob();
  const ids = shapes.filter(isSuggestion).map((s) => s.id);
  const { shapes: next, inverse } = applyShapeCommand(shapes, { type: "review", ids, ts: "2026-09-27T12:04:00Z", labelValue: null });
  assert.equal(next.filter(isSuggestion).length, 0);
  const k = next.find((s) => s.id === "s480");
  assert.equal(k.origin.reviewed, true);
  assert.equal(k.origin.method, "mcp_agent_v1");     // origin kept, not stripped
  assert.equal(k.origin.accepted_ts, "2026-09-27T12:04:00Z");
  assert.equal(k.label, undefined);                    // no active label stamped onto an unseen sheet
  // ⌘Z puts all 481 back to suggestions in one step
  const back = applyShapeCommand(next, inverse).shapes;
  assert.equal(back.filter(isSuggestion).length, 481);
});
t("a kept shape survives the live poll against the server's stale pencil (isAcceptedHere)", () => {
  const server = [sug("a", "p#1")];
  const kept = applyShapeCommand(server, { type: "review", ids: ["a"], ts: "now" }).shapes;
  const r = reconcileList(kept, server, new Set(["a"]));
  assert.equal(r.list[0].origin.reviewed, true);
});
t("labelById stamps the on-screen ones only; a hand label always wins", () => {
  const shapes = [sug("a", "p#1"), sug("b", "p#2"), { ...sug("c", "p#1"), label: "Mine" }];
  const { shapes: next } = applyShapeCommand(shapes, { type: "review", ids: ["a", "b", "c"], ts: "now", labelValue: null, labelById: { a: "Level 2", c: "Level 2" } });
  assert.equal(next.find((s) => s.id === "a").label, "Level 2");
  assert.equal(next.find((s) => s.id === "b").label, undefined);
  assert.equal(next.find((s) => s.id === "c").label, "Mine");
});

// ── review sheet by sheet ───────────────────────────────────────────────────
t("next sheet is after the one on screen, wraps, skips the open ones", () => {
  const sum = { sheets: [{ key: "A.pdf#2" }, { key: "A.pdf#9" }, { key: "A.pdf#10" }] };
  assert.equal(nextSuggestionSheet(sum, "A.pdf#2"), "A.pdf#9");
  assert.equal(nextSuggestionSheet(sum, "A.pdf#9"), "A.pdf#10");
  assert.equal(nextSuggestionSheet(sum, "A.pdf#10"), "A.pdf#2");
  assert.equal(nextSuggestionSheet(sum, "A.pdf#1"), "A.pdf#2");
  assert.equal(nextSuggestionSheet(sum, ["A.pdf#2", "A.pdf#9"]), "A.pdf#10");
  assert.equal(nextSuggestionSheet({ sheets: [{ key: "A.pdf#2" }] }, "A.pdf#2"), null);
  assert.equal(nextSuggestionSheet({ sheets: [] }, "A.pdf#2"), null);
});

// ── keyboard: ↵ keep, ⌫ dismiss — drawing always wins ───────────────────────
t("Enter keeps / Backspace dismisses only when the whole selection is suggestions", () => {
  assert.equal(suggestionKeyAction("Enter", { selected: 1, suggestions: 1 }), "keep");
  assert.equal(suggestionKeyAction("Backspace", { selected: 2, suggestions: 2 }), "dismiss");
  assert.equal(suggestionKeyAction("Delete", { selected: 1, suggestions: 1 }), "dismiss");
  assert.equal(suggestionKeyAction("Enter", { selected: 2, suggestions: 1 }), null);   // mixed selection
  assert.equal(suggestionKeyAction("Enter", { selected: 0, suggestions: 0 }), null);
  assert.equal(suggestionKeyAction("Enter", { selected: 1, suggestions: 1, drafting: true }), null);   // Enter finishes the polygon
  assert.equal(suggestionKeyAction("x", { selected: 1, suggestions: 1 }), null);
});
t("selectedSuggestions picks the suggestions out of a selection", () => {
  const shapes = [sug("a", "p#1"), shp("b", "p#1"), sug("c", "p#2")];
  assert.deepEqual(selectedSuggestions(shapes, ["a", "b"]).map((s) => s.id), ["a"]);
});

// ── Dismiss a suggested material — survives the merge, never applied ────────
const fam = () => [
  { id: "c1", finish_tag: "LVT-1", buildup: [
    { key: "keep", item: "Adhesive", coverage: 200 },
    { key: "add1", item: "Primer", origin: { ...pencil, op: "add" } },
    { key: "p1", item: "Thinset", waste_pct: 0.08, origin: { ...pencil, op: "patch", patch: { waste_pct: 0.12 } } },
    { key: "rm1", item: "Old sealer", origin: { ...pencil, op: "remove" } },
  ] },
];
t("dismissing an add drops the row and tombstones its key", () => {
  const { conds, tombstones, dismissed } = dismissBuildupRow(fam(), "c1", "add1", { now: "T" });
  assert.equal(dismissed, true);
  assert.equal(conds[0].buildup.some((r) => r.key === "add1"), false);
  assert.deepEqual(tombstones, [{ cond_id: "c1", key: "add1", removed_ts: "T", actor: "human:dismiss" }]);
});
t("dismissing a patch leaves the live fields untouched and KEEPS the origin, reviewed:true", () => {
  const { conds } = dismissBuildupRow(fam(), "c1", "p1", { now: "T" });
  const r = conds[0].buildup.find((x) => x.key === "p1");
  assert.equal(r.waste_pct, 0.08);                 // the 12% never applied
  assert.equal(r.origin.reviewed, true);
  assert.equal(r.origin.dismissed_ts, "T");
  assert.equal("patch" in r.origin, false);
  assert.equal(isSuggestion(r), false);
});
t("dismissing a remove keeps the row, counted as before", () => {
  const { conds, tombstones } = dismissBuildupRow(fam(), "c1", "rm1", { now: "T" });
  const r = conds[0].buildup.find((x) => x.key === "rm1");
  assert.ok(r); assert.equal(r.origin.reviewed, true); assert.equal(tombstones.length, 0);
});
t("a dismissed row is not taken back by the poll merge (the old reject stripped origin and was)", () => {
  const server = fam()[0].buildup;
  const local = dismissBuildupRow(fam(), "c1", "p1", { now: "T" }).conds[0].buildup;
  const r = reconcileList(local, server, new Set(server.map((x) => x.key)), "key");
  assert.equal(r.list.find((x) => x.key === "p1").origin.reviewed, true);
  // and the stripped-origin form WOULD have been reverted — the bug this fixes
  const stripped = local.map((x) => (x.key === "p1" ? (({ origin, ...rest }) => rest)(x) : x));
  const r2 = reconcileList(stripped, server, new Set(server.map((x) => x.key)), "key");
  assert.equal(r2.list.find((x) => x.key === "p1").origin?.reviewed, false);
});
t("dismissing something that isn't pending is a no-op", () => {
  const cs = fam();
  const r = dismissBuildupRow(cs, "c1", "keep");
  assert.equal(r.dismissed, false); assert.equal(r.conds, cs);
});
t("Keep all materials still runs the one accept (origin kept, reviewed:true)", () => {
  const { conds, accepted } = acceptAllBuildup(fam(), { now: "T", mintKey: () => "k" });
  assert.equal(accepted, 3);
  assert.equal(conds[0].buildup.find((x) => x.key === "p1").waste_pct, 0.12);
  assert.equal(conds[0].buildup.find((x) => x.key === "p1").origin.reviewed, true);
});

// ── the save status that replaced the Send to Scope button ──────────────────
t("clock label is a receipt time", () => {
  assert.equal(clockLabel("2026-09-27T16:04:00Z"), "12:04 PM");
  assert.equal(clockLabel("2026-09-27T13:05:00Z"), "9:05 AM");
  assert.equal(clockLabel(""), "");
  assert.equal(clockLabel("nope"), "");
});
t("last sent = the newest committed_at on any condition", () => {
  assert.equal(lastSentAt([{ committed_at: "2026-09-27T10:00:00Z" }, { committed_at: "2026-09-27T16:04:00Z" }, {}]), "2026-09-27T16:04:00Z");
  assert.equal(lastSentAt([]), "");
});
t("status: kept quantities in the estimate with the time; saving while owed or in flight", () => {
  const s = sendStatus({ sentAt: "2026-09-27T16:04:00Z" });
  assert.equal(s.tone, "ok"); assert.equal(s.action, null);
  assert.equal(s.text, "Kept quantities in estimate ✓ 12:04 PM");
  assert.equal(s.short, "In estimate ✓");
  assert.equal(sendStatus({}).text, "Kept quantities in estimate ✓");
  assert.equal(sendStatus({ owed: 2, sentAt: "2026-09-27T16:04:00Z" }).text, "Takeoff changed, not in the estimate yet");
  assert.equal(sendStatus({ committing: true }).text, "Saving…");
  assert.equal(sendStatus({ owed: 2 }).action, null);   // nothing to press while it saves itself
});
t("status: teammates' unsent work is a calm note with a Send, never a perpetual Saving… (FINAL2 run)", () => {
  const s = sendStatus({ owed: 0, others: 2, sentAt: "2026-09-27T16:04:00Z" });
  assert.equal(s.tone, "note"); assert.notEqual(s.text, "Saving…");
  assert.equal(s.text, "Teammates' changes to 2 items not sent yet"); assert.equal(s.short, "2 teammate edits unsent");   // the narrow top bar (max 220px with its Send)
  assert.equal(s.action, "send"); assert.equal(s.actionLabel, "Send");
  assert.equal(sendStatus({ owed: 0, others: 1 }).text, "Teammates' changes to 1 item not sent yet");
  assert.equal(sendStatus({ owed: 1, others: 3 }).text, "Takeoff changed, not in the estimate yet", "this person's own work is what goes in by itself");
  assert.equal(sendStatus({ others: 0 }).tone, "ok");
  assert.equal(sendStatus({ others: 2, locked: true }).tone, "locked", "a submitted bid stays locked");
});
t("status: the held reconcile question is the one thing that asks for a click", () => {
  const s = sendStatus({ owed: 1, held: ["CPT7"] });
  assert.equal(s.tone, "ask"); assert.equal(s.action, "answer"); assert.equal(s.actionLabel, "Answer");
  assert.equal(s.text, "1 question before CPT7 is in the estimate");
  assert.equal(sendStatus({ held: ["A", "B", "C", "D"] }).text, "1 question before A, B +2 is in the estimate");
  assert.equal(sendStatus({ held: ["A"], reconcileOpen: true }).action, null);   // the dialog is already up
});
t("status: a failed send offers Retry and is never silent", () => {
  const s = sendStatus({ owed: 1, failed: "503" });
  assert.equal(s.tone, "error"); assert.equal(s.action, "retry"); assert.equal(s.detail, "503");
});
t("status: held outranks failed outranks saving", () => {
  assert.equal(sendStatus({ held: ["X"], failed: "e", owed: 3 }).tone, "ask");
  assert.equal(sendStatus({ failed: "e", owed: 3 }).tone, "error");
});

// ── UI rewrite 2026-10-30 (workstream C): honest totals, per-sheet keep, review ──────────────────────────────
t("status never says 'saved' over suggestions: they are counted as not included (audit #4)", () => {
  const s = sendStatus({ sentAt: "2026-09-27T16:04:00Z", pending: 76, kept: 12 });
  assert.equal(s.tone, "ok");
  assert.equal(s.text, "Kept quantities in estimate ✓ 12:04 PM · 76 AI suggestions to review");
  assert.equal(s.short, "In estimate ✓ · 76 to review");
  assert.match(s.detail, /76 suggestions are left out until you keep them/);
  const none = sendStatus({ pending: 76, kept: 0 });
  assert.equal(none.tone, "busy");                                 // no green tick over an empty estimate
  assert.equal(none.text, "76 AI suggestions to review");
  assert.equal(sendStatus({ kept: 0 }).text, "Nothing kept yet");
  assert.equal(sendStatus({ kept: 0 }).idle, true);   // the top bar shows no status for it
  assert.equal(!!sendStatus({ kept: 0, pending: 2 }).idle, false);
  assert.equal(sendStatus({ pending: 70, kept: 0, reviewedKept: 2, reviewedDismissed: 4 }).text, "6 of 76 reviewed · 2 kept");
  assert.equal(sendStatus({ pending: 0, kept: 0, reviewedKept: 0, reviewedDismissed: 76 }).text, "All 76 reviewed · 0 kept");
  assert.match(sendStatus({ sentAt: "2026-09-27T16:04:00Z", pending: 0, kept: 12, reviewedKept: 12, reviewedDismissed: 64 }).text, /· All 76 reviewed$/);
  assert.equal(sendStatus({ owed: 2, pending: 5, kept: 3 }).text, "Takeoff changed, not in the estimate yet");   // in-flight still wins
});

const flagged = (id, sheet, cond = "c1") => ({ ...sug(id, sheet), condition_id: cond, origin: { ...pencil, raster_traced: true } });
t("summary counts flagged suggestions per sheet", () => {
  const sum = suggestionSummary([sug("a", "A#1"), flagged("b", "A#1"), sug("c", "A#2")], []);
  assert.equal(sum.flagged, 1);
  assert.deepEqual(sum.sheets.map((s) => [s.key, s.count, s.flagged]), [["A#1", 2, 1], ["A#2", 1, 0]]);
});
t("keep here: the sheets on screen only, flagged ones left for a look; button and menu share one plan (audit #2)", () => {
  const shapes = [sug("a", "A#1"), flagged("b", "A#1"), sug("c", "A#2"), shp("ink", "A#1")];
  const plan = keepHerePlan(shapes, ["A#1"]);
  assert.deepEqual(plan, { ids: ["a"], flagged: 1, total: 2 });
  assert.equal(keepHereLabel(plan), "Keep 1 on this sheet");
  assert.equal(keepHereLabel(keepHerePlan(shapes, ["A#1", "A#2"]), { sheets: 2 }), "Keep 2 on these sheets");
  assert.equal(keepHereLabel(keepHerePlan([flagged("b", "A#1")], ["A#1"])), "Review 1 flagged");
  assert.equal(keepHereLabel(keepHerePlan(shapes, ["A#9"])), "");
});
t("keep everywhere is a plan first: per sheet, per condition quantity, flagged left out unless included", () => {
  const conds = [{ id: "c1", finish_tag: "CPT-1" }, { id: "c2", finish_tag: "RB-1", buildup: [{ key: "r", origin: { ...pencil, op: "add" } }] }];
  const shapes = [sug("a", "A#1"), flagged("b", "A#1"), { ...sug("c", "A#2"), condition_id: "c2", measure_role: "linear", computed: { perimeter_lf: 40 } }];
  const plan = keepAllPlan(shapes, conds);
  assert.equal(plan.total, 3); assert.equal(plan.flagged, 1); assert.equal(plan.rows, 1);
  assert.deepEqual(plan.keepIds, ["a", "c"]);
  assert.deepEqual(plan.sheets.map((s) => [s.key, s.count, s.flagged, s.conds.map((c) => `${c.tag}:${qtyText(c.qty)}`)]),
    [["A#1", 2, 1, ["CPT-1:200 SF"]], ["A#2", 1, 0, ["RB-1:40 LF"]]]);
  assert.deepEqual(keepAllPlan(shapes, conds, { includeFlagged: true }).keepIds, ["a", "b", "c"]);
  assert.equal(qtyText({ SF: 1940.4, LF: 715.1, EA: 7 }), "1,940 SF · 715 LF · 7 EA");
});
t("keep-everything title reads the plan the body lists and the Keep runs (live 2026-11-05: '1 sheet' over 38 on 2)", () => {
  const conds = [{ id: "c1", finish_tag: "TL2" }, { id: "c2", finish_tag: "D", buildup: [{ key: "r", origin: { ...pencil, op: "add" } }] }];
  const shapes = [sug("a", "A#1"), sug("b", "A#1"), { ...flagged("d", "A#2"), condition_id: "c2" }];
  const plan = keepAllPlan(shapes, conds);
  assert.equal(plan.keepSheets, 1);   // A#2 holds only a flagged one: nothing is kept there
  assert.equal(keepAllTitle(plan), "Keep 2 suggestions on 1 sheet and 1 suggested material?");
  assert.equal(keepAllTitle(keepAllPlan(shapes, conds, { includeFlagged: true })), "Keep 3 suggestions on 2 sheets and 1 suggested material?");
  assert.equal(plan.sheets[1].conds[0].flagged, 1, "each listed row says how many of its suggestions stay flagged");
  // only materials left: never "Keep suggestions on 0 sheets?"
  assert.equal(keepAllTitle(keepAllPlan([], conds)), "Keep 1 suggested material?");
  assert.equal(keepAllTitle(keepAllPlan([{ ...flagged("d", "A#2") }], [])), "Nothing to keep yet: 1 flagged suggestion to look at");
});
t("evidence: Supported only with a cited source region; flags say Needs review; otherwise not source-checked (#24, #64)", () => {
  const cited = { id: "c1", finish_tag: "CPTT-1", buildup: [{ key: "f", role: "finish", src: "document",
    source: { kind: "schedule", ref: "A631 legend · CPTT-1", sheet_label: "A631", sheet_id: "set.pdf#27", bbox_norm: [0.2, 0.06, 0.28, 0.09] } }] };
  const room = { ...sug("a", "set.pdf#13"), label: "105" };
  const e = suggestionEvidence(room, [cited]);
  assert.equal(e.band, "supported");
  assert.equal(e.reason, "Room 105 outlined from the drawing → A631 legend · CPTT-1");
  assert.equal(e.citation.sheet_id, "set.pdf#27");
  const uncited = { id: "c1", finish_tag: "CPTT-1", buildup: [{ key: "f", role: "finish", source: { kind: "schedule", ref: "A631" } }] };
  const u = suggestionEvidence(room, [uncited]);
  assert.equal(u.band, "unchecked"); assert.equal(u.citation, null);
  assert.match(u.reason, /no schedule row cited/);
  const f = suggestionEvidence({ ...room, origin: { ...pencil, raster_traced: true } }, [cited]);
  assert.equal(f.band, "review"); assert.deepEqual(f.flags, ["Traced from the image, not the drawing's lines"]);
  assert.equal(suggestionEvidence({ ...sug("t", "p"), label: "RF-2/CPTT-1", measure_role: "linear", origin: { ...pencil, derived: { between_shape_ids: ["x", "y"] } } }, [cited]).reason,
    "Where RF-2 meets CPTT-1 → A631 legend · CPTT-1");
  assert.equal(suggestionEvidence({ ...sug("s", "p"), measure_role: "count", origin: { ...pencil, sweep: { score: 0.9 } } }, []).reason,
    "Same symbol as the one you boxed → Unassigned (no schedule row cited)");
  // the review list names a door mark by its tag, a room outline by its room
  assert.equal(reviewRowLabel({ label: "118", measure_role: "count", origin: { sweep: { method: "schedule_tag" } } }, "DR-1", 1), "Tag 118");
  assert.equal(reviewRowLabel({ label: "105", measure_role: "floor_area" }, "CPT-1", 1), "Room 105");
  assert.equal(reviewRowLabel({ label: "Lobby", measure_role: "floor_area" }, "CPT-1", 1), "Lobby");
  assert.equal(reviewRowLabel({ measure_role: "count" }, "HW-05", 3), "HW-05 #3");
  // a mark the Assistant placed at a schedule row's tag says so, never "the one you boxed" (doors trade check 2026-11-21)
  for (const method of ["schedule_tag", "door_schedule_tag"]) {
    assert.equal(suggestionEvidence({ ...sug("d", "p"), label: "118", measure_role: "count", origin: { ...pencil, sweep: { method } } }, []).reason,
      "Tag 118 read on the sheet, a row of the schedule → Unassigned (no schedule row cited)");
  }
  // an agent fix to a kept shape says what it changes, before and after (audit #27)
  const fix = { ...room, computed: { area_sf: 1150 }, origin: { ...pencil, replaces_shape_id: "k1",
    agent_correction: { reason: "outline crossed the corridor", before: { computed: { area_sf: 1200.4 } } } } };
  assert.equal(suggestionEvidence(fix, [cited]).reason, "A fix to your kept room 105: 1,200 SF → 1,150 SF (outline crossed the corridor) → A631 legend · CPTT-1");
});
t("review queue: grouped by condition in condition order, walked sheet by sheet, top to bottom (#25)", () => {
  const conds = [{ id: "c2", finish_tag: "RB-1", color: "#123" }, { id: "c1", finish_tag: "CPT-1" }];
  const at = (id, sheet, cond, y) => ({ ...sug(id, sheet), condition_id: cond, verts_norm: [[0.1, y], [0.2, y], [0.2, y + 0.01]] });
  const q = reviewQueue([at("low", "A#2", "c1", 0.8), at("high", "A#2", "c1", 0.1), at("first", "A#1", "c1", 0.5), at("rb", "A#1", "c2", 0.3), shp("ink", "A#1")], conds);
  assert.deepEqual(q.groups.map((g) => [g.tag, g.items.length]), [["RB-1", 1], ["CPT-1", 3]]);
  assert.deepEqual(q.items.map((s) => s.id), ["rb", "first", "high", "low"]);
  assert.deepEqual(reviewQueue([at("a", "A#1", "c1", 0.1), at("b", "A#1", "c2", 0.1)], conds, { condId: "c1" }).items.map((s) => s.id), ["a"]);
  assert.equal(q.groups[1].qty.SF, 300);
});
t("conditions with only suggestions stay out of the list until review (#23)", () => {
  const ids = suggestedOnlyConditionIds([{ ...sug("a", "p"), condition_id: "auto" }, { ...sug("b", "p"), condition_id: "mine" }, { ...shp("c", "p"), condition_id: "mine" }]);
  assert.deepEqual([...ids], ["auto"]);
});
t("arrivals are announced once, in words", () => {
  assert.equal(arrivalAnnouncement({ shapes: 76, sheets: ["A101"], conditions: 7 }), "OpenTakeoff suggested 76 takeoffs on A101 · 7 new conditions");
  assert.equal(arrivalAnnouncement({ shapes: 3, sheets: ["A101", "A102", "A103"] }), "OpenTakeoff suggested 3 takeoffs on A101 and 2 more sheets");
  assert.equal(arrivalAnnouncement({ rows: 1 }), "OpenTakeoff suggested 1 material");
  assert.equal(arrivalAnnouncement({}), "");
});
t("takeoffs a slip-sheet carried across changed linework are the person's check, not an OpenTakeoff suggestion", () => {
  assert.equal(arrivalAnnouncement({ shapes: 2, checks: 2, sheets: ["A1.1"] }), "2 takeoffs need a check after the revision");
  assert.equal(arrivalAnnouncement({ shapes: 1, checks: 1 }), "1 takeoff needs a check after the revision");
  assert.equal(arrivalAnnouncement({ shapes: 5, checks: 2, sheets: ["A101"] }),
    "2 takeoffs need a check after the revision · OpenTakeoff suggested 3 takeoffs on A101");
});
t("rail readout splits kept from suggested (#4)", () => {
  assert.deepEqual(splitQtyText("", "1,940 SF"), { kept: "0 SF kept", suggested: "1,940 SF suggested" });
  assert.deepEqual(splitQtyText("120 SF", "40 SF"), { kept: "120 SF kept", suggested: "40 SF suggested" });
  assert.deepEqual(splitQtyText("120 SF", ""), { kept: "120 SF", suggested: "" });
});
t("suggested materials undo with their shapes: the diff swaps back only where nothing changed since (#2)", () => {
  const before = fam();
  const { conds: after } = acceptAllBuildup(before, { now: "T", mintKey: () => "k" });
  const d = buildupDiff(before, after);
  assert.deepEqual(Object.keys(d.before), ["c1"]);
  const undone = swapBuildup(after, d.after, d.before);
  assert.equal(undone.restored, 1);
  assert.deepEqual(undone.conds[0].buildup, before[0].buildup);
  const redone = swapBuildup(undone.conds, d.before, d.after);
  assert.deepEqual(redone.conds[0].buildup, after[0].buildup);
  // a condition edited after the keep is left alone and reported
  const edited = after.map((c) => ({ ...c, buildup: [...c.buildup, { key: "mine" }] }));
  const r = swapBuildup(edited, d.after, d.before);
  assert.equal(r.restored, 0); assert.equal(r.skipped, 1); assert.equal(r.conds, edited);
});

t("a failing canvas save is the header's word too, over 'Saving…'", () => {
  const s = sendStatus({ owed: 2, saveFailed: "Not saved — the disk is full; retrying", saveFailedDetail: "Free some space." });
  assert.equal(s.tone, "error"); assert.equal(s.text, "Not saved — the disk is full; retrying"); assert.equal(s.detail, "Free some space.");
  assert.equal(sendStatus({ owed: 2 }).text, "Takeoff changed, not in the estimate yet");   // not failing: unchanged
});

t("only suggested rows: the main button opens their condition, never an empty walker (concrete trade check 2026-11-21)", () => {
  const { mainReviewTarget } = SUGG;
  const rowsOnly = { shapes: 0, rows: 4, total: 4 };
  assert.deepEqual(mainReviewTarget(rowsOnly, [{ id: "sog", tag: "SOG-5", count: 4 }]), { kind: "rows", condId: "sog", tag: "SOG-5" });
  assert.deepEqual(mainReviewTarget({ shapes: 3, rows: 4, total: 7 }, [{ id: "sog", tag: "SOG-5", count: 4 }]), { kind: "walk" });
  assert.deepEqual(mainReviewTarget(rowsOnly, []), { kind: "walk" });
});

console.log(`\n${pass} passed`);

// The Assistant's own conditions left empty by a dismissal are offered for removal in one click (coordinator decision
// 2026-11-21, doors trade check: ten empty "DR-..." conditions stayed after every suggestion was dismissed)
{
  const conds = [{ id: "a1", finish_tag: "DR-HM-1", created_via: "assistant" }, { id: "a2", finish_tag: "DR-WD-1", created_via: "assistant" },
    { id: "a3", finish_tag: "DR-AL-1", created_via: "assistant" }, { id: "m1", finish_tag: "HM-1", created_via: "library" }, { id: "m2", finish_tag: "F9" }];
  const shapes = [{ id: "s1", condition_id: "a1", origin: { reviewed: false } }, { id: "s2", condition_id: "a1", origin: { reviewed: false } },
    { id: "s3", condition_id: "a2", origin: { reviewed: false } }, { id: "s4", condition_id: "a3" }, { id: "s5", condition_id: "m1" }];
  assert.deepEqual(emptiedAssistantConditions(conds, shapes, [shapes[0]]), [], "a1 still has a suggestion: nothing offered");
  assert.deepEqual(emptiedAssistantConditions(conds, shapes, [shapes[0], shapes[1]]).map((c) => c.id), ["a1"],
    "the last suggestion on a1 dismissed: a1 offered; a2 still has one, a3 has a kept takeoff, a person's empty F9 is never offered");
  assert.deepEqual(emptiedAssistantConditions(conds, shapes, shapes.slice(0, 3)).map((c) => c.id), ["a1", "a2"]);
  assert.deepEqual(emptiedAssistantConditions(conds, [...shapes, { id: "s6", condition_id: "m2", origin: { reviewed: false } }],
    [{ id: "s6", condition_id: "m2" }]), [], "emptying a person's condition offers nothing");
  assert.equal(removeEmptyAssistantLabel(10), "Remove 10 empty conditions the Assistant made");
  assert.equal(removeEmptyAssistantLabel(1), "Remove 1 empty condition the Assistant made");
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  assert.match(canvas, /offerAssistantCleanup\(doomed\);\n\s*return doomed\.length;/, "the review's Dismiss offers it");
  assert.match(canvas, /offerAssistantCleanup\(doomed\.filter\(\(s\) => s\.origin && s\.origin\.reviewed === false\)\)/, "the delete key's dismissal offers it");
  assert.match(canvas, /removeConditionsNowRef\.current\(new Set\(empty\.map\(\(c\) => c\.id\)\)/, "one undoable condition delete");
  console.log("  ok  the Assistant's emptied conditions are offered for removal");
}

