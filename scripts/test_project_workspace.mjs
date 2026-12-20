// The project workspace's decisions (frontend/src/lib/projectWorkspace.js, redesign v2 §4): the readiness checklist,
// stage marks, the honest bid total, address conflicts, question → line flags, question stages, the plan set by
// discipline, line states and grouping. Fictional fixtures only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  addressConflict, bidTotalState, plansJobsite, ackKey, loadAcks, saveAcks, checkAction, countdown, disciplineOf, groupRows, lifecycle, lineState, linesForQuestion,
  currentSheetCount, hasEstimateRows, openForDraft, questionLineFlags, questionStage, readinessChecks, readinessSummary, sheetsByDiscipline,
  stageStatuses, checksDoneText, sendAnywayText,
} from "../frontend/src/lib/projectWorkspace.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

const line = (id, extra = {}) => ({ id, line_key: `k-${id}`, item: `Item ${id}`, unit: "sf", qty: 10, unit_price: 2, extended: 20, finish_tag: "LV-1", ...extra });
const priced = (lines, totals = { cost: 100, bid_total: 130 }) => ({ lines, totals });

t("countdown: days to the bid, in words, amber in the last three days, coral once past", () => {
  const today = new Date(2026, 9, 31);
  assert.deepEqual(countdown("2026-11-20", today), { days: 20, text: "in 20 days", tone: "" });
  assert.equal(countdown("2026-11-01", today).text, "tomorrow");
  assert.equal(countdown("2026-10-31", today).text, "today");
  assert.equal(countdown("2026-11-02", today).tone, "needs");
  assert.deepEqual(countdown("2026-10-29", today), { days: -2, text: "2 days ago", tone: "error" });
  assert.equal(countdown("", today), null);
});

t("the bid total: a $1 placeholder or an unpriced line makes it a draft, never a bid", () => {
  assert.equal(bidTotalState(null).state, "none");
  assert.deepEqual(bidTotalState(priced([line("a")])), { priced: true, total: 130, placeholders: 0, unpriced: 0, noPrice: 0, noQty: 0, noOwner: 0, state: "priced" });
  const stub = bidTotalState(priced([line("a"), line("b", { matched_by: "stub", unit_price: 1 })]));
  assert.equal(stub.state, "draft"); assert.equal(stub.placeholders, 1); assert.equal(stub.priced, false);
  const open = bidTotalState(priced([line("a"), line("b", { unit_price: null, extended: null })]));
  assert.equal(open.state, "draft"); assert.equal(open.unpriced, 1);
  // supplied by others / owner is not "unpriced"
  assert.equal(bidTotalState(priced([line("a"), line("b", { by_owner: true, extended: null })])).state, "priced");
});

t("readiness: the ten checks, each from the project's own data; the server's other blockers kept as rows", () => {
  const project = { gc: "Fictional Builders", gc_email: "", bid_due_date: "2026-11-20", work_packages: [{ id: "flooring", trade: "flooring", label: "Flooring" }], addenda: [] };
  const model = { scope_items: [{ id: "s1", work_package_id: "flooring", measure: { area_sf: 100 } }] };
  const gate = { blockers: [
    { key: "placeholder_prices", severity: "block", label: "Placeholder prices", detail: "", fix: { tab: "estimate" } },
    { key: "pending_suggestions", severity: "block", label: "Suggestions not reviewed", detail: "", fix: { route: "canvas" }, count: 75 },
  ], warnings: [] };
  const checks = readinessChecks({ project, model, pricing: priced([line("a", { matched_by: "stub" }), line("b", { review: { current: true } })]), gate,
    questions: [{ id: "q1", status: "open" }], addenda: [{ label: "Addendum 1", kind: "addendum" }], settings: { terms_text: "Net 30" } });
  const by = Object.fromEntries(checks.map((c) => [c.id, c]));
  assert.deepEqual(checks.slice(0, 10).map((c) => c.id), ["quantities", "priced", "sample", "reviewed", "questions", "addenda", "markups", "terms", "contact", "due"]);
  assert.equal(by.quantities.done, true);
  assert.equal(by.priced.done, false); assert.equal(by.priced.blocking, true); assert.deepEqual(by.priced.gate, ["placeholder_prices"]);
  assert.deepEqual(by.priced.target, { stage: "estimate", section: "placeholder" });
  assert.equal(by.reviewed.done, false); assert.equal(by.reviewed.count, 1); assert.equal(by.reviewed.blocking, false);
  assert.equal(by.questions.done, false); assert.equal(by.questions.count, 1);
  assert.equal(by.addenda.done, false, "an addendum recorded but not acknowledged keeps the check open");
  assert.equal(by.markups.done, true);
  assert.equal(by.terms.done, true);
  assert.equal(by.contact.done, false); assert.match(by.contact.detail, /email/);
  assert.equal(by.due.done, true);
  // the AI suggestions and the proposal header are checks of their own (never rows that come and go)
  assert.deepEqual(checks.map((c) => c.id).slice(10), ["suggestions", "header"]);
  const pending = by.suggestions;
  assert.ok(pending && pending.blocking && pending.target.canvas, "the server's suggestions blocker is visible, linked to the canvas");
  assert.deepEqual(pending.gate, ["pending_suggestions"]);
  assert.equal(checkAction(pending), "Review 75 suggestions");
  assert.equal(by.header.done, true, "the gate reports no blank header field");
  assert.equal(by.priced.action, "Price 1 open line");
  const sum = readinessSummary(checks);
  assert.equal(sum.total, 12); assert.equal(sum.blocking, 2); assert.equal(sum.next.id, "priced");
  // a server item none of the checks covers is still kept as its own row
  const extra = readinessChecks({ project, model, pricing: priced([line("b")]), gate: { blockers: [{ key: "bid_seal", severity: "block", label: "Submitted bid seal", detail: "", fix: { tab: "audit" } }], warnings: [] } });
  assert.ok(extra.find((c) => c.id === "gate:bid_seal")?.blocking);
  // acknowledging the addendum ticks it
  const acked = readinessChecks({ project: { ...project, addenda: ["Addendum 1 — 2026-10-30"] }, model, pricing: priced([line("b")]), addenda: [{ label: "Addendum 1", kind: "addendum" }] });
  assert.equal(acked.find((c) => c.id === "addenda").done, true);
});

t("readiness: a takeoff warning the quantities check absorbs keeps it open, as a warning to acknowledge", () => {
  // concrete trade check 2026-11-21: the server's "1 condition changed on the canvas since it was sent (GRC-050)" was a
  // warning the quantities check absorbed and dropped (only a block opened it), so the client copy went out without it
  const project = { gc: "Fictional Builders", gc_email: "bids@example.test", bid_due_date: "2026-11-20", work_packages: [{ id: "concrete", trade: "concrete", label: "Concrete" }], addenda: [] };
  const model = { scope_items: [{ id: "s1", work_package_id: "concrete", measure: { count: 16 } }] };
  const detail = "1 condition(s) changed on the canvas since they were sent (GRC-050) — the bid still carries their old quantities.";
  const gate = { blockers: [], warnings: [{ key: "takeoff_committed", severity: "warn", label: "Takeoff sent to scope", detail, fix: { route: "canvas" } }] };
  const q = readinessChecks({ project, model, pricing: priced([line("a")]), gate }).find((c) => c.id === "quantities");
  assert.equal(q.done, false); assert.equal(q.blocking, false); assert.equal(q.detail, detail); assert.deepEqual(q.gate, ["takeoff_committed"]);
  assert.equal(q.action, "Bring them in"); assert.deepEqual(q.target, { stage: "overview" });
  const clean = readinessChecks({ project, model, pricing: priced([line("a")]), gate: { blockers: [], warnings: [] } }).find((c) => c.id === "quantities");
  assert.equal(clean.done, true);
});

t("readiness: nothing priced is not ready; no ticks on a guess", () => {
  const checks = readinessChecks({ project: {}, model: null });
  assert.equal(checks.find((c) => c.id === "priced").done, false);
  assert.equal(checks.find((c) => c.id === "reviewed").done, false);
  assert.equal(checks.find((c) => c.id === "quantities").done, false);
  assert.equal(checks.find((c) => c.id === "markups").done, false);
});

t("stage marks: from real state — needs with a count, progress, done, none", () => {
  const lines = [line("a", { matched_by: "stub" }), line("b", { review: { current: true } })];
  const s = stageStatuses({ project: { work_packages: [{ id: "f" }] }, model: { scope_items: [{ id: "s", measure: { area_sf: 5 } }] }, docs: 1,
    index: { state: "ready", files: [] }, pending: 3, unsent: 1, pricing: priced(lines), checks: [], questions: [{ status: "open" }, { status: "decided" }], flags: 0 });
  assert.deepEqual(s.takeoff, { status: "needs", count: 4 });
  assert.deepEqual(s.estimate, { status: "needs", count: 1 });
  assert.deepEqual(s.documents, { status: "done" });
  assert.deepEqual(s.questions, { status: "needs", count: 1 });
  assert.deepEqual(s.purchasing, { status: "none" });
  assert.equal(stageStatuses({ project: { status: "submitted" } }).proposal.status, "done");
  assert.equal(stageStatuses({ docs: 2, index: { state: "indexing" } }).documents.status, "progress");
});

t("address: the plans' state against the project's flags a conflict, with the sheet", () => {
  const plans = { found: { address: { value: "3410 K STREET BAKER CITY, OR 97814", sheet: "set.pdf#1" } } };
  const c = addressConflict({ market: "Macclenny, FL" }, plans);
  assert.ok(c && /OR/.test(c.message) && /FL/.test(c.message) && c.sheet === "set.pdf#1");
  assert.equal(addressConflict({ address: "12 Main St, Set E City, OR 97814" }, plans), null);
  assert.equal(addressConflict({ market: "" }, plans), null);
  assert.equal(addressConflict({ market: "Macclenny, FL" }, { found: {} }), null);
});

t("jobsite from the plans: never an office the plans print, and Compose offers only a sure read", () => {
  // retest 2026-12-16, item 4 (fictional): Compose offered the architect's office in the title block, one click from the
  // Jobsite field ("The plans state 3765 S Sample St…"): an unlabeled cover read
  const weak = { found: { address: { value: "3765 S Sample St, Suite 102, San Luis Obispo, CA 93401", sheet: "set.pdf#1", strong: false } }, offices: [] };
  assert.equal(plansJobsite(weak, { sure: true }), null);
  assert.equal(plansJobsite(weak)?.value, weak.found.address.value);       // still read (the header gap shows it, unoffered)
  // an office the plans' directory prints is no jobsite, however sure the read (title_block.office_addresses keys)
  const office = { found: { address: { ...weak.found.address, strong: true } }, offices: ["3765SSAMPLEST"] };
  assert.equal(plansJobsite(office, { sure: true }), null);
  assert.equal(plansJobsite(office), null);
  assert.equal(addressConflict({ market: "Macclenny, FL" }, office), null);
  const site = { found: { address: { value: "12 Example Way, Sample City, OR 97814", sheet: "set.pdf#1", strong: true } }, offices: ["3765SSAMPLEST"] };
  assert.equal(plansJobsite(site, { sure: true }).value, "12 Example Way, Sample City, OR 97814");
  const bid = readFileSync(new URL("../frontend/src/pages/project/BidTab.jsx", import.meta.url), "utf8");
  assert.match(bid, /key === "address" \? plansJobsite\(fromPlans, \{ sure: true \}\)/);
});

t("acknowledgements: a reload keeps the ticks of the project's checks as they read", () => {
  // retest 2026-12-16, item 10: the Download PDF dialog's ticks read "0 of 7" on the Send tab after a reload
  const mem = new Map();
  const storage = { getItem: (k) => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: (k) => mem.delete(k) };
  const checks = [{ id: "terms", label: "Terms", detail: "No terms on file.", status: "warn" }, { id: "tax", label: "Tax", detail: "6% vs 7%", status: "warn" }];
  const ticked = new Set(checks.map(ackKey));
  saveAcks("p1", ticked, storage);
  const back = loadAcks("p1", storage);                       // the page reloaded: the ticks come back
  assert.deepEqual([...back], [...ticked]);
  assert.equal(loadAcks("p2", storage).size, 0);              // per project
  // a check that changed since it was ticked comes back unticked
  const changed = [checks[0], { ...checks[1], detail: "6% vs 8%" }];
  assert.equal([...back].filter((k) => changed.map(ackKey).includes(k)).length, 1);
  saveAcks("p1", new Set(), storage);
  assert.equal(loadAcks("p1", storage).size, 0);
  // storage that is missing or refuses: no ticks kept, nothing thrown
  const refusing = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); }, removeItem: () => {} };
  saveAcks("p1", ticked, refusing);
  assert.equal(loadAcks("p1", refusing).size, 0);
  assert.equal(loadAcks("p1", null).size, 0);
  const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
  assert.match(detail, /useState\(\(\) => loadAcks\(id\)\)/);
  assert.match(detail, /saveAcks\(id, n\)/);
});

t("questions: an answer flags the lines it touches until each is reviewed after the answer", () => {
  const q = { id: "q1", title: "Adhesive for RF-1", status: "decided", choice: "B", answered_at: "2026-10-31T10:00:00", options: [{ key: "B", label: "By others" }],
    relates_to: { finish_tags: ["RF-1"] } };
  const lines = [line("a", { finish_tag: "RF-1" }), line("b", { finish_tag: "rf 1", review: { current: true, at: "2026-10-31T11:00:00" } }), line("c", { finish_tag: "LV-1" })];
  assert.deepEqual(linesForQuestion(q, lines).map((l) => l.id), ["a", "b"]);
  const flags = questionLineFlags([q], lines);
  assert.deepEqual([...flags.keys()], ["a"]);
  assert.equal(flags.get("a")[0].answer, "By others");
  const before = questionLineFlags([q], [line("b", { finish_tag: "RF-1", review: { current: true, at: "2026-10-30T09:00:00" } })]);
  assert.equal(before.size, 1, "reviewed before the answer still needs a look");
  assert.equal(questionLineFlags([{ ...q, status: "open" }], lines).size, 0, "an open question flags nothing");
  assert.equal(questionStage(q, { lines }), "answered");
  assert.equal(questionStage(q, { lines: [lines[1]] }), "resolved");
  assert.equal(questionStage({ id: "q2", status: "open", rfi_id: "R1" }, { rfis: [{ id: "R1", sent_at: "x" }] }), "sent");
  assert.equal(questionStage({ id: "q3", status: "open" }), "open");
  // W12d: a draft saved in the person's mailbox was not sent: the Questions page's Sent stage does not count it
  assert.equal(questionStage({ id: "q6", status: "open", rfi_id: "R4" }, { rfis: [{ id: "R4", drafted_at: "x" }] }), "open");
  // W12b: an RFI draft resolved without being sent or answered leaves its question open, not "Answered"
  assert.equal(questionStage({ id: "q4", status: "open", rfi_id: "R2" }, { rfis: [{ id: "R2", status: "resolved" }] }), "open");
  assert.equal(questionStage({ id: "q5", status: "open", rfi_id: "R3" }, { rfis: [{ id: "R3", status: "resolved", sent_at: "x" }] }), "answered");
});

t("lines: Draft · Needs review · Reviewed", () => {
  assert.equal(lineState({ review: { current: true } }), "reviewed");
  assert.equal(lineState({ review: { current: true } }, { flagged: true }), "needs");
  assert.equal(lineState({ review: { current: false } }), "needs");
  assert.equal(lineState({}, { attention: true }), "needs");
  assert.equal(lineState({}), "draft");
});

t("grouping: by trade (default), cost code, area, sheet or condition, in first-seen order", () => {
  const rows = [line("a", { package_label: "Flooring", cost_code: "09", scope_item_ref: "s1" }), line("b", { package_label: "Paint", scope_item_ref: "s2" }), line("c", { package_label: "Flooring", scope_item_ref: "s1" })];
  const scopeById = new Map([["s1", { source_sheet: "A631", measure_by: [{ room: "Lobby" }] }], ["s2", { measure_by: [{ room: "A" }, { room: "B" }] }]]);
  assert.deepEqual(groupRows(rows).map((g) => [g.key, g.rows.length]), [["Flooring", 2], ["Paint", 1]]);
  assert.deepEqual(groupRows(rows, "code").map((g) => g.key), ["09", "No cost code"]);
  assert.deepEqual(groupRows(rows, "area", { scopeById }).map((g) => g.key), ["Lobby", "2 areas"]);
  assert.deepEqual(groupRows(rows, "sheet", { scopeById }).map((g) => g.key), ["A631", "No sheet"]);
  assert.deepEqual(groupRows(rows, "condition").map((g) => g.key), ["LV-1"]);
});

t("the plan set by discipline, in drawing-set order", () => {
  assert.equal(disciplineOf("A-101"), "Architectural");
  assert.equal(disciplineOf("FP1.1"), "Fire protection");
  assert.equal(disciplineOf("E0.02"), "Electrical");
  assert.equal(disciplineOf(""), "Unnumbered");
  // e2e round 4: ESC1 (Erosion & Sediment Control) was filed under Electrical, the sample's roof plan under "Resource"
  assert.equal(disciplineOf("ESC1", "EROSION & SEDIMENT CONTROL PLAN"), "Civil");
  assert.equal(disciplineOf("ESC-2"), "Civil");
  assert.equal(disciplineOf("EC1.0", "EROSION CONTROL DETAILS"), "Civil");
  assert.equal(disciplineOf("E1.4", "SWPPP NOTES"), "Civil", "an erosion-control title on an E sheet");
  assert.equal(disciplineOf("ES1.1", "ELECTRICAL SITE PLAN"), "Electrical");
  assert.equal(disciplineOf("E1.01", "POWER PLAN"), "Electrical");
  assert.equal(disciplineOf("R1.01", "ROOF PLAN"), "Architectural");
  // live e2e: Title 24 energy-compliance sheets were filed under Telecommunications
  for (const no of ["T24-1", "T24-2", "T24-3", "T-24.1", "T24.1"]) assert.equal(disciplineOf(no, "TITLE 24 ENERGY COMPLIANCE"), "General", no);
  for (const no of ["T-101", "T1.01", "TN-001", "T0.01"]) assert.equal(disciplineOf(no), "Telecommunications", no);
  assert.equal(disciplineOf("R1.01", "RESOURCE INVENTORY"), "Resource");
  assert.deepEqual(sheetsByDiscipline([{ sheet_no: "R1.01", title: "ROOF PLAN" }, { sheet_no: "E1.01", title: "POWER PLAN" },
    { sheet_no: "ESC1", title: "EROSION & SEDIMENT CONTROL" }]).map((x) => x.name), ["Civil", "Architectural", "Electrical"]);
  const g = sheetsByDiscipline([{ sheet_no: "E1.1" }, { sheet_no: "A102" }, { sheet_no: "G000" }, { sheet_no: "A101" }, { sheet_no: "A9", superseded_by: "x" }, { sheet_no: "" }]);
  assert.deepEqual(g.map((x) => x.name), ["General", "Architectural", "Electrical", "Unnumbered"]);
  assert.deepEqual(g[1].sheets.map((s) => s.sheet_no), ["A101", "A102"]);
});

t("a sheet a person renamed keeps the discipline of the number it showed before", () => {
  // backend/sheet_names.py apply_to_rows: a rename blanks sheet_no and keeps the number shown before as sheet_no_before_name
  const renamed = { sheet_no: "", sheet_no_before_name: "M-102", sheet_no_read: "M-102", title: "Boiler room", named_by_estimator: true };
  const g = sheetsByDiscipline([{ sheet_no: "M-103" }, renamed, { sheet_no: "M-101" }, { sheet_no: "" }]);
  assert.deepEqual(g.map((x) => [x.name, x.sheets.length]), [["Mechanical", 3], ["Unnumbered", 1]], "not filed under Unnumbered");
  assert.deepEqual(g[0].sheets.map((s) => s.sheet_no_before_name || s.sheet_no), ["M-101", "M-102", "M-103"], "in number order");
  // the number came from the drawing index (the reader missed it, sheet_no_read ""): still filed by the number shown
  assert.equal(sheetsByDiscipline([{ sheet_no: "", sheet_no_before_name: "A101", sheet_no_read: "", title: "Level 1" }])[0].name, "Architectural");
  // a title the project record corrected is the one the title rules read, not the raw title_read
  assert.equal(sheetsByDiscipline([{ sheet_no: "R1.01", title: "ROOF PLAN", title_read: "FICTIONAL ARCHITECTS" }])[0].name, "Architectural");
});

t("a sheet a person renamed keeps the discipline its title gave it before", () => {
  // backend/sheet_names.py apply_to_rows keeps the title shown before the name as title_before_name: the title rules read it
  const name = (row) => sheetsByDiscipline([row])[0].name;
  assert.equal(name({ sheet_no: "", sheet_no_before_name: "R1.01", title: "Penthouse", title_before_name: "ROOF PLAN" }), "Architectural");
  assert.equal(name({ sheet_no: "", sheet_no_before_name: "E1.0", title: "Site", title_before_name: "EROSION CONTROL PLAN" }), "Civil");
  // a blank title before: the rules do not fire, and the person's name never decides
  assert.equal(name({ sheet_no: "", sheet_no_before_name: "R1.01", title: "Roof deck", title_before_name: "" }), "Resource");
  // a sheet with its number shown is filed by the title it shows, never a stale title_before_name
  assert.equal(name({ sheet_no: "R1.01", title: "Penthouse", title_before_name: "ROOF PLAN" }), "Resource");
  // "Add a title" keeps the number: the title the person gave is the sheet's title
  assert.equal(name({ sheet_no: "R1.01", title: "Roof plan", title_added: true }), "Architectural");
});

t("lifecycle: the project list's own status word until it goes out, then Submitted / Won / Lost", () => {
  assert.equal(lifecycle({ status: "intake" }).word, "New", "the same word the project lists show (e2e: \"Bidding\" here, \"New\" there)");
  assert.equal(lifecycle({ status: "in_review" }).word, "In review");
  assert.equal(lifecycle({ status: "submitted" }).stamp, "sent");
  assert.equal(lifecycle({ status: "won" }).word, "Won");
});

t("an Internal draft is sent each open check with its detail", () => {
  const open = openForDraft([{ label: "Every line reviewed", detail: "12 of 12 lines not reviewed." }, { label: "Due date", detail: "" }]);
  assert.deepEqual(open, ["Every line reviewed::12 of 12 lines not reviewed.", "Due date"]);
});

t("an Internal draft does not name a check the server already names on its banner (tester: \"Unpriced lines; No unpriced…\")", () => {
  const gate = { blockers: [{ key: "unpriced", severity: "block", label: "Unpriced lines", detail: "1 line has no price and is not in the total (Fictional tile).", fix: { tab: "estimate" } }], warnings: [] };
  const checks = readinessChecks({ project: { id: "p", bid_due_date: "" }, model: { scope_items: [] }, gate, settings: { terms_text: "Net 30" },
    pricing: priced([line("a"), line("b", { unit_price: null, extended: null })]) });
  const open = checks.filter((c) => !c.done && !c.na && (c.blocking || c.id === "due"));
  assert.ok(open.some((c) => c.id === "priced"), "the check stays open in the workspace");
  const sent = openForDraft(open);
  assert.ok(!sent.some((x) => x.startsWith("No unpriced or placeholder lines")), sent.join(" | "));
  assert.ok(sent.some((x) => x.startsWith("Due date")), "a check the server does not report is still named");
});

t("an estimate typed line by line (Estimate › Add line: addons) counts as lines to price (sweep-10)", () => {
  assert.equal(hasEstimateRows({ estimate_lines: [], addons: [{ id: "a0" }] }), true);
  assert.equal(hasEstimateRows({ estimate_lines: [{ id: "EL1" }], addons: [] }), true);
  assert.equal(hasEstimateRows({ estimate_lines: [], addons: [] }), false);
  assert.equal(hasEstimateRows(null), false);
});

t("the Plan set tab counts the sheets it lists: a revised-away sheet is kept but not counted", () => {
  const sheets = [{ sheet_id: "A101.pdf", superseded_by: "A101-2.pdf" }, { sheet_id: "A101-2.pdf" }];
  assert.equal(currentSheetCount(sheets), 1);
  assert.equal(currentSheetCount(sheets), sheetsByDiscipline(sheets).reduce((n, g) => n + g.sheets.length, 0), "the same number the grid lists");
  assert.equal(currentSheetCount(null), 0);
});

console.log(`${pass} passed`);

// opening the Estimate brings unsent canvas work in first (owner decision 2026-11-21), once per unsent set
{
  const { estimateFlushKey } = await import("../frontend/src/lib/projectWorkspace.js");
  const unsent = [{ id: "c2", tag: "E-EMT" }, { id: "c1", tag: "E-REC" }];
  assert.equal(estimateFlushKey({ stage: "estimate", unsent }), "c1,c2");
  assert.equal(estimateFlushKey({ stage: "estimate", unsent, last: "c1,c2" }), "", "the same set is not sent twice");
  assert.equal(estimateFlushKey({ stage: "overview", unsent }), "");
  assert.equal(estimateFlushKey({ stage: "estimate", unsent, locked: true }), "", "a bid that went out keeps its estimate");
  assert.equal(estimateFlushKey({ stage: "estimate", unsent, sending: true }), "");
  assert.equal(estimateFlushKey({ stage: "estimate", unsent: [] }), "");
  console.log("estimate flush ok");
}

// one wording for the readiness count on the overview, the header and the Send tab; a ticked-but-open problem is asked, never silent
t("readiness words are shared", () => {
  assert.equal(checksDoneText({ done: 8, total: 12 }), "8 of 12 checks done");
  assert.equal(checksDoneText(readinessSummary([{ id: "a", done: true }, { id: "b", done: false }, { id: "c", na: true }])), "1 of 2 checks done");
  assert.equal(sendAnywayText(2), "2 items still have problems. Send anyway?");
  assert.equal(sendAnywayText(1), "1 item still has a problem. Send anyway?");
});

t("readiness: every Pass 2 check reaches the one 'N of M checks' count; a voided-sheet note is not a check", () => {
  // siding (same material priced twice), insulation (slope counted once), sitework (concrete not priced), addenda (pages
  // not paired, takeoff on a replaced sheet) arrive as the server's gate warnings; voided items are a note, never a problem
  const w = (key, label) => ({ key, severity: "warn", label, detail: `${label}.`, fix: { route: "estimate" } });
  const gate = { level: "warn", client_ready: true, blockers: [],
    warnings: [w("same_material_twice", "Same material priced twice"), w("slope_twice", "Slope counted once"),
      w("concrete_unpriced", "Concrete priced"), w("addenda_unpaired", "Addendum pages not paired"),
      w("takeoff_on_superseded", "Takeoff on replaced sheets")],
    notes: [{ key: "voided_excluded", severity: "note", label: "Items on voided sheets, not counted", detail: "", count: 3 }] };
  const checks = readinessChecks({ project: { id: "p" }, gate });
  for (const k of ["same_material_twice", "slope_twice", "concrete_unpriced", "addenda_unpaired", "takeoff_on_superseded"]) {
    const c = checks.find((x) => (x.gate || []).includes(k));
    assert.ok(c && !c.done && !c.blocking, `${k} is an open, non-blocking check`);
  }
  assert.ok(!checks.some((x) => (x.gate || []).includes("voided_excluded")), "the voided note is not a check");
  const without = readinessSummary(readinessChecks({ project: { id: "p" }, gate: { ...gate, warnings: [] } }));
  const sum = readinessSummary(checks);
  assert.equal(sum.total, without.total + 5);
  assert.equal(checksDoneText(sum), `${sum.done} of ${sum.total} checks done`);
});
