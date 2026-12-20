// Project page navigation decisions (frontend/src/lib/projectNav.js): the set index of stages (redesign v2 §4), every
// old hash still landing where its content lives, the landing stage, the checklist, scope presentation, last stage.
import assert from "node:assert/strict";
import fs from "node:fs";
import {
  HASH_TABS, PRIMARY_TABS, MORE_TABS, RENAMED_TABS, STAGES, UTILITIES, LEGACY_HASHES, CANVAS_TAB, tabFromHash, stageFromHash, stageHash,
  hasMeasuredWork, landingTab, homeChecklist, moreAlerts, personRfis, rfiStage,
  hrefTarget, schedulePresentation, rememberTab, lastTabHash, scopeBasisLine, scopeQuantity, scopeQuantityCell, scopeRooms, scopeStatusKey,
  sheetsByKey, sheetKeyOf, sheetLabelForKey, sourceSheetLabel, sourceFileLine, sheetOrigin, sheetCloseStage, questionRfiLabel, questionPanelTab,
} from "../frontend/src/lib/projectNav.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

const measured = { scope_items: [{ id: "s1", measure: { area_sf: 120 } }], estimate_lines: [] };
const readOnly = { scope_items: [{ id: "s1", measure: {} }], estimate_lines: [] };

t("the set index: five numbered stages in the order a bid is built, then three utilities", () => {
  assert.deepEqual(STAGES.map((s) => `${s.number} ${s.id}`), ["00 overview", "01 documents", "02 takeoff", "03 estimate", "04 proposal"]);
  assert.deepEqual(UTILITIES.map((s) => s.id), ["questions", "purchasing", "settings"]);
  assert.deepEqual(PRIMARY_TABS, ["overview", "documents", "takeoff", "estimate", "proposal"]);
  assert.deepEqual(MORE_TABS, ["questions", "purchasing", "settings"]);
  for (const h of [...PRIMARY_TABS, ...MORE_TABS]) assert.equal(tabFromHash(`#${h}`), h);
  assert.ok(HASH_TABS.includes(CANVAS_TAB));
  assert.equal(tabFromHash("#nope"), null);
  assert.equal(tabFromHash(""), null);
});

t("a hash names a stage and the block in it", () => {
  assert.deepEqual(stageFromHash("#estimate/placeholder"), { stage: "estimate", section: "placeholder" });
  assert.deepEqual(stageFromHash("#proposal/compose/addenda"), { stage: "proposal", section: "compose/addenda" });
  assert.deepEqual(stageFromHash("#canvas"), { stage: "canvas", section: "" });
  assert.equal(stageHash("questions", "rfis"), "#questions/rfis");
  assert.equal(stageHash("overview"), "#overview");
  assert.deepEqual(stageFromHash("#questions%2Fq%2FQ-1"), { stage: "questions", section: "q/Q-1" });
});

t("every hash the old tab row linked opens where its content lives now", () => {
  const where = (h) => { const s = stageFromHash(`#${h}`); return s && `${s.stage}${s.section ? `/${s.section}` : ""}`; };
  assert.equal(where("home"), "overview");
  assert.equal(where("docs"), "documents");
  assert.equal(where("scope"), "takeoff/scope");
  assert.equal(where("materials"), "takeoff/materials");
  assert.equal(where("decisions"), "questions");
  assert.equal(where("rfis"), "questions/rfis");
  assert.equal(where("rfq"), "purchasing/rfq");
  assert.equal(where("changes"), "purchasing/changes");
  assert.equal(where("bid"), "proposal");
  assert.equal(where("audit"), "proposal/track");
  assert.equal(where("activity"), "overview/activity");
  assert.equal(where("comments"), "overview/comments");
  assert.equal(where("estimate-review"), "estimate/review");
  assert.equal(where("takeoff"), "takeoff");
  for (const old of ["overview", "walkthrough", "sitewalk", "compliance"]) assert.equal(tabFromHash(`#${old}`), "overview");
  for (const [stage] of Object.values(LEGACY_HASHES)) assert.ok(PRIMARY_TABS.includes(stage) || MORE_TABS.includes(stage));
  for (const target of Object.values(RENAMED_TABS)) assert.ok(HASH_TABS.includes(target));
});

t("measured work means a quantity or an estimate line, not a read scope row", () => {
  assert.equal(hasMeasuredWork(null), false);
  assert.equal(hasMeasuredWork(readOnly), false);
  assert.equal(hasMeasuredWork(measured), true);
  assert.equal(hasMeasuredWork({ scope_items: [{ excluded: true, measure: { area_sf: 5 } }] }), false);
  assert.equal(hasMeasuredWork({ scope_items: [], estimate_lines: [{ id: "l1" }] }), true);
});

t("landing: a hash wins; otherwise Overview; the canvas hash never becomes a panel", () => {
  assert.equal(landingTab({ hash: "#rfis" }), "questions");
  assert.equal(landingTab({ hash: "#rfq" }), "purchasing");
  assert.equal(landingTab({ hash: "" }), "overview");
  assert.equal(landingTab({ hash: "#unknown" }), "overview");
  assert.equal(landingTab({ hash: "#canvas" }), "overview");
  assert.equal(landingTab(), "overview");
});

const ids = (c) => c.steps.filter((s) => s.done).map((s) => s.id);

t("checklist: a new project starts at uploading the plans", () => {
  const c = homeChecklist({ project: {}, model: null, docs: 0 });
  assert.equal(c.next.id, "docs"); assert.equal(c.next.tab, "documents");
  assert.equal(c.done, 0); assert.equal(c.total, 8);
});

t("checklist: every step reads the project's own data, never a manual tick", () => {
  const model = { rev: 3, scope_items: [{ id: "s1", reviewed: true, measure: { area_sf: 100 } }, { id: "s2", excluded: true }], estimate_lines: [{ id: "e1" }] };
  const c = homeChecklist({ project: { status: "in_review", rfq_sent: [{}] }, model, docs: 2, indexReady: true, workflow: [{ id: "pricing", done: true }] });
  assert.deepEqual(ids(c), ["docs", "read", "scope", "takeoff", "price", "rfq"]);
  assert.equal(c.next.id, "proposal"); assert.equal(c.next.tab, "proposal"); assert.equal(c.next.section, "send");
});

t("checklist: an unreviewed scope row keeps Scope open; the takeoff step opens the Takeoff stage", () => {
  const c = homeChecklist({ project: {}, model: { scope_items: [{ id: "s1", reviewed: false }] }, docs: 1, indexReady: true });
  assert.ok(!ids(c).includes("scope"));
  assert.equal(c.next.id, "scope"); assert.equal(c.next.tab, "takeoff"); assert.equal(c.next.section, "scope");
  assert.equal(c.steps.find((s) => s.id === "takeoff").tab, "takeoff");
});
t("checklist: purchase orders join once the job is won, and count only when sent", () => {
  const base = { proposal_sent: [{}], rfq_sent: [{}] };
  assert.equal(homeChecklist({ project: { ...base, status: "submitted" } }).steps.some((s) => s.id === "po"), false);
  const won = homeChecklist({ project: { ...base, status: "won" }, orders: [{ status: "draft" }] });
  assert.equal(won.total, 9);
  assert.ok(!ids(won).includes("po"));
  assert.ok(ids(homeChecklist({ project: { ...base, status: "won" }, orders: [{ status: "acknowledged" }] })).includes("po"));
});

t("More alerts: a person's open RFIs behind it; never red, nothing is a blocker", () => {
  assert.deepEqual(moreAlerts(null), { count: 0, alert: false });
  assert.deepEqual(moreAlerts({ rfis: [{ status: "open", priority: "high" }, { status: "resolved", priority: "blocking" }] }), { count: 1, alert: false });
  assert.deepEqual(moreAlerts({ rfis: [{ status: "partial", priority: "blocking", source: "manual" }] }), { count: 1, alert: false });
  assert.deepEqual(moreAlerts({ questions: [{ status: "open" }] }), { count: 0, alert: false });
  // an engine's old unsent suggestion is not counted; once a person sent it, it is
  assert.deepEqual(moreAlerts({ rfis: [{ status: "open", source: "missing_spec" }] }), { count: 0, alert: false });
  assert.deepEqual(moreAlerts({ rfis: [{ status: "open", source: "missing_spec", sent_at: "2026-10-21" }] }), { count: 1, alert: false });
});

t("RFI stage: answered, sent, a draft in the mailbox, or a draft here", () => {
  assert.equal(rfiStage({ status: "resolved", sent_at: "x" }), "answered");
  assert.equal(rfiStage({ status: "open", sent_at: "x" }), "sent");
  assert.equal(rfiStage({ status: "open", drafted_at: "x" }), "drafted");
  assert.equal(rfiStage({ status: "open" }), "draft");
  // W12b: a draft resolved without being sent or answered is closed, never "answered"
  assert.equal(rfiStage({ status: "resolved" }), "closed");
  assert.equal(rfiStage({ status: "resolved", answer: "  " }), "closed");
  assert.equal(rfiStage({ status: "resolved", answer: "Included per the GC" }), "answered");
  assert.equal(rfiStage({ status: "resolved", drafted_at: "x" }), "answered");
  assert.equal(personRfis({ rfis: [{ source: "reconciliation", status: "open" }, { source: "decision", status: "open" }] }).length, 1);
});

t("step hrefs map onto the page's stages and the canvas", () => {
  assert.deepEqual(hrefTarget("/projects/p1#docs"), { canvas: false, tab: "documents", anchor: null });
  assert.deepEqual(hrefTarget("/projects/p1#bid"), { canvas: false, tab: "proposal", anchor: null });
  assert.deepEqual(hrefTarget("/projects/p1#estimate-review"), { canvas: false, tab: "estimate", anchor: "estimate-review" });
  assert.deepEqual(hrefTarget("/projects/p1/canvas"), { canvas: true, tab: null, anchor: null });
  assert.deepEqual(hrefTarget("/projects/p1/canvas?sheet=A101.pdf"), { canvas: true, tab: null, anchor: null });
});

t("scope: no parsed schedule → the canvas conditions are the scope, not alarms", () => {
  assert.deepEqual(schedulePresentation({ tags: [], counts: {} }), { mode: "empty" });
  const canvasOnly = schedulePresentation({ tags: [{ tag: "CPT-1", status: "scoped_not_scheduled" }, { tag: "X", status: "removed" }], counts: { scheduled: 0 } });
  assert.equal(canvasOnly.mode, "canvas-only");
  assert.deepEqual(canvasOnly.conditions.map((c) => c.tag), ["CPT-1"]);
  assert.equal(schedulePresentation({ tags: [{ tag: "CPT-1", status: "scheduled_not_scoped" }], counts: { scheduled: 1 } }).mode, "schedule");
});

t("scope: read from a legend (no schedule table) is a list to check against, worded for what is true", () => {
  const legend = { tags: [{ tag: "LVT-1", status: "scoped_not_scheduled" }], counts: { scheduled: 0 }, basis: { kind: "legend", pages: ["arch.pdf#17"] } };
  assert.equal(schedulePresentation(legend).mode, "documents");
  assert.equal(schedulePresentation({ ...legend, basis: { kind: "documents", pages: [] } }).mode, "documents");
  assert.equal(schedulePresentation({ tags: [], canvas_only: [{ tag: "X-9" }], counts: {}, basis: { kind: "canvas" } }).mode, "canvas-only");
  assert.equal(scopeBasisLine(legend.basis), "Scope read from the legend on arch.pdf p.17. No schedule table was read, so the canvas is checked against this list.");
  assert.match(scopeBasisLine({ kind: "documents", pages: ["arch.pdf", "arch.pdf#3"] }), /^Scope read from the documents on arch\.pdf p\.1, arch\.pdf p\.3\./);
  assert.match(scopeBasisLine({ kind: "documents", pages: ["a.pdf#2", "a.pdf#3", "a.pdf#4", "a.pdf#5"] }), /a\.pdf p\.4 and 1 more\./);
  assert.match(scopeBasisLine({ kind: "canvas", pages: [] }), /^No schedule or legend was read/);
  assert.equal(scopeBasisLine({ kind: "schedule", pages: [] }), "");
  assert.equal(scopeBasisLine(undefined), "");
  for (const b of [legend.basis, { kind: "documents", pages: ["arch.pdf#17"] }]) assert.doesNotMatch(scopeBasisLine(b), /No finish schedule found/);
});

t("scope basis: agrees with Documents' schedule count and names pages by their sheets (fix round F3, P1-12)", () => {
  const sheets = sheetsByKey([{ sheet_id: "set.pdf#15", sheet_no: "A121", title: "ROOF PLAN" }, { sheet_id: "set.pdf#1", sheet_no: "G000", title: "Cover sheet" }]);
  // 45 schedules were read (Documents says so): the canvas basis never claims none were
  const line = scopeBasisLine({ kind: "canvas", pages: [] }, { sheets, schedules: 45 });
  assert.match(line, /^45 schedules were read from the documents/);
  assert.doesNotMatch(line, /No schedule/);
  assert.match(scopeBasisLine({ kind: "canvas" }, { schedules: 1 }), /^1 schedule was read/);
  assert.match(scopeBasisLine({ kind: "canvas" }, { schedules: 0 }), /^No schedule or legend was read/);
  // a legend basis names its page as the sheet, and the schedule count is the index's
  assert.equal(scopeBasisLine({ kind: "legend", pages: ["set.pdf#15"] }, { sheets, schedules: 45 }),
    "Scope read from the legend on A121 · Roof plan. None of the 45 schedules read from the documents lists these tags, so the canvas is checked against this list.");
  assert.match(scopeBasisLine({ kind: "legend", pages: ["set.pdf"] }, { sheets }), /on G000 · Cover sheet\. No schedule table was read/);
});

t("source sheet labels: the sheet number and title, never file.pdf p.N when the index names the page", () => {
  const sheets = sheetsByKey([{ sheet_id: "bid.pdf#15", sheet_no: "A121", title: "ROOF PLAN" }, { sheet_id: "bid.pdf", sheet_no: "G000", title: "" },
    { sheet_id: "bid.pdf#20", sheet_no: "", title: "Electrical site plan" }]);
  assert.equal(sheetKeyOf("bid.pdf", 1), "bid.pdf");
  assert.equal(sheetKeyOf("bid.pdf", 15), "bid.pdf#15");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 15 }, sheets), "A121 · Roof plan");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 1 }, sheets), "G000");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf" }, sheets), "G000", "no page is page 1");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 20 }, sheets), "Electrical site plan");
  // the index has not named it: the item's own sheet number, else the file and page
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 30, source_sheet: "E-101" }, sheets), "E-101");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 30 }, sheets), "bid.pdf p.30");
  assert.equal(sourceSheetLabel({ source_file: "bid.pdf", source_page: 30 }, null), "bid.pdf p.30");
  assert.equal(sourceSheetLabel({ source_file: "a.pdf, b.pdf" }, sheets), "a.pdf, b.pdf", "several files name no single sheet");
  assert.equal(sourceSheetLabel({}, sheets), "");
  assert.equal(sourceFileLine({ source_file: "bid.pdf", source_page: 15 }), "bid.pdf, page 15");
  assert.equal(sheetLabelForKey("bid.pdf#15", sheets), "A121 · Roof plan");
  assert.equal(sheetLabelForKey("bid.pdf#1", sheets), "G000");
  assert.equal(sheetLabelForKey("bid.pdf#31", sheets), "bid.pdf p.31");
  // a title already in sentence or mixed case is kept as written
  assert.equal(sheetsByKey([{ sheet_id: "x.pdf#2", sheet_no: "M1", title: "HVAC Plan" }]).get("x.pdf#2").title, "HVAC Plan");
});

t("scope row: the Status agrees with the document check", () => {
  // a measured tag no document names never reads "On plans"
  assert.equal(scopeStatusKey({ status: "present" }, { check: "not_in_documents" }), "canvas_only");
  // "Nothing measured" IS on the plans: the item's own status stands
  assert.equal(scopeStatusKey({ status: "present" }, { check: "nothing_measured" }), "present");
  assert.equal(scopeStatusKey({ status: "missing" }, { check: "" }), "missing");
  assert.equal(scopeStatusKey({ status: "conflict" }, undefined), "conflict");
  // a removed row keeps its own status (the check is not shown on it either)
  assert.equal(scopeStatusKey({ status: "present", excluded: true }, { check: "not_in_documents" }), "present");
  assert.equal(scopeStatusKey({}, null), "present");
});

t("scope row: its own committed quantity and the rooms the canvas puts it in, never re-summed", () => {
  assert.equal(scopeQuantity({ measure: { area_sf: 3278.1, source: "canvas" } }), "3,278.1 SF from canvas");
  assert.equal(scopeQuantity({ measure: { area_sf: 120, wall_sf: 120, source: "canvas" } }), "120 SF from canvas");
  assert.equal(scopeQuantity({ measure: { wall_sf: 64.5, source: "canvas" } }), "64.5 SF wall from canvas");
  assert.equal(scopeQuantity({ measure: { perimeter_lf: 212, source: "canvas" } }), "212 LF from canvas");
  assert.equal(scopeQuantity({ measure: { area_sf: null, source: "extracted" } }), "");
  assert.equal(scopeQuantity({}), "");
  const x = { active_item_ids: ["s1"], canvas: { room_count: 3 } };
  assert.deepEqual(scopeRooms({ id: "s1", room_ids: ["r1", "r2"] }, x), { n: 2, from: "documents" });
  assert.deepEqual(scopeRooms({ id: "s1", room_ids: [], measure_by: [{ room: "Lobby" }, { room: "Lobby" }, { room: "Unassigned" }, { room: "Office" }] }, x), { n: 2, from: "canvas" });
  assert.deepEqual(scopeRooms({ id: "s1", room_ids: [] }, x), { n: 3, from: "canvas" });
  // two items share the tag: the tag's canvas rooms are not handed to either (no double count)
  assert.deepEqual(scopeRooms({ id: "s1", room_ids: [] }, { ...x, active_item_ids: ["s1", "s2"] }), { n: 0, from: "" });
});

t("last tab: remembered per project, only real tabs, and storage failures are harmless", () => {
  const box = new Map(), storage = { getItem: (k) => box.get(k) ?? null, setItem: (k, v) => box.set(k, v) };
  assert.equal(lastTabHash("p1", storage), "");
  rememberTab("p1", "rfis", storage); rememberTab("p2", "bid", storage); rememberTab("p1", "bogus", storage); rememberTab("p3", "canvas", storage);
  assert.equal(lastTabHash("p1", storage), "#questions");   // an old tab name is stored as its stage
  assert.equal(lastTabHash("p2", storage), "#proposal");
  assert.equal(lastTabHash("p3", storage), "");   // the canvas is never a remembered stage
  box.set("otp:project-tab:p4", "home"); assert.equal(lastTabHash("p4", storage), "#overview");   // stored before the redesign
  const broken = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  assert.doesNotThrow(() => rememberTab("p1", "bid", broken));
  assert.equal(lastTabHash("p1", broken), "");
  assert.equal(lastTabHash("p1", null), "");
});

t("checklist: the takeoff is not done while suggestions wait or a condition has nothing kept (audit #29)", () => {
  const waiting = { done: false, detail: "74 suggestions to review on 2 sheets", href: "/projects/p1/canvas?review=all" };
  const step = homeChecklist({ project: {}, model: measured, docs: 1, indexReady: true, takeoff: waiting }).steps.find((s) => s.id === "takeoff");
  assert.equal(step.done, false);
  assert.equal(step.detail, "74 suggestions to review on 2 sheets");
  assert.equal(step.href, "/projects/p1/canvas?review=all");
  const kept = homeChecklist({ project: {}, model: measured, docs: 1, takeoff: { done: true, detail: "3 conditions measured and kept" } }).steps.find((s) => s.id === "takeoff");
  assert.equal(kept.done, true);
  assert.equal(homeChecklist({ project: {}, model: readOnly, takeoff: { done: true } }).steps.find((s) => s.id === "takeoff").done, false, "nothing measured is never done");
});

t("a drawn item not in the estimate says so and offers to bring it in (drywall trade test, coordinator 2)", () => {
  const drawn = scopeQuantityCell({ measure: {} }, { canvas: { shape_count: 3 } });
  assert.equal(drawn.text, "Measured, not in the estimate yet");
  assert.equal(drawn.bringIn, true);
  assert.doesNotMatch(drawn.text, /not sent/);
  const measuredCell = scopeQuantityCell({ measure: { area_sf: 120 } }, { canvas: { shape_count: 3 } });
  assert.equal(measuredCell.bringIn, false);
  assert.match(measuredCell.text, /^120 SF/);
  assert.deepEqual(scopeQuantityCell({ measure: {} }, null), { text: "—", bringIn: false, drawn: false });
});

t("a page asked for from the canvas closes back to the canvas (live test r30, item 12a)", () => {
  // the canvas, then Questions from the project menu: it opens on the Estimate, and its close goes to the canvas
  let origin = sheetOrigin("", { base: "canvas", sheet: "" }, { base: "estimate", sheet: "questions" });
  assert.equal(origin, "canvas");
  assert.equal(sheetCloseStage(origin), "");
  // Settings from there keeps the way back to the canvas
  origin = sheetOrigin(origin, { base: "estimate", sheet: "questions" }, { base: "estimate", sheet: "settings" });
  assert.equal(sheetCloseStage(origin), "");
  // opened from the Estimate, or by address, it closes to the Estimate as before
  assert.equal(sheetCloseStage(sheetOrigin("", { base: "estimate", sheet: "" }, { base: "estimate", sheet: "proposal" })), "estimate");
  assert.equal(sheetCloseStage(sheetOrigin("", null, { base: "estimate", sheet: "proposal" })), "estimate");
  // nothing open: no origin
  assert.equal(sheetOrigin("canvas", { base: "estimate", sheet: "proposal" }, { base: "canvas", sheet: "" }), "");
});

t("a question sent as an RFI reads out · waiting only once the RFI is sent (live test r30, item 13a)", () => {
  assert.equal(questionRfiLabel("draft"), "RFI draft · not sent");
  assert.equal(questionRfiLabel(""), "RFI draft · not sent");
  assert.equal(questionRfiLabel("drafted"), "RFI drafted in your mail · not sent");
  assert.equal(questionRfiLabel("sent"), "RFI out · waiting");
  assert.equal(questionRfiLabel("answered"), "RFI answered");
  assert.equal(questionRfiLabel("closed"), "RFI closed · never sent");
  const rfis = fs.readFileSync(new URL("../frontend/src/pages/project/RfisTab.jsx", import.meta.url), "utf8");
  assert.match(rfis, /closed: \{ label: tx\("Resolved · never sent"\)/, "the RFIs list says so too");
  const panel = fs.readFileSync(new URL("../frontend/src/components/CanvasQuestionsPanel.jsx", import.meta.url), "utf8");
  assert.doesNotMatch(panel, /tx\("RFI out · waiting"\)/, "the panel never says it on its own");
  assert.equal((panel.match(/questionRfiLabel\(q\.rfi_stage\)/g) || []).length, 2);
});

t("the canvas's Sent as RFI tab counts only RFIs that went out, never drafts (retest W12d)", () => {
  const q = (rfi_stage, extra = {}) => ({ id: rfi_stage || "none", status: "open", rfi_id: rfi_stage ? "R1" : "", rfi_stage, ...extra });
  assert.equal(questionPanelTab(q("")), "open");
  assert.equal(questionPanelTab(q("draft")), "open", "a draft here was not sent");
  assert.equal(questionPanelTab(q("drafted")), "open", "a draft in the mailbox was not sent either");
  assert.equal(questionPanelTab(q("closed")), "open", "closed without being sent: still open, on what it carries");
  assert.equal(questionPanelTab(q("sent")), "rfi");
  assert.equal(questionPanelTab(q("answered")), "rfi", "the GC answered: waiting on the option to pick");
  assert.equal(questionPanelTab(q("sent", { status: "decided" })), "answered");
  const panel = fs.readFileSync(new URL("../frontend/src/components/CanvasQuestionsPanel.jsx", import.meta.url), "utf8");
  assert.match(panel, /const tabOf = questionPanelTab;/, "the panel's tabs and their counts use it");
});

console.log(`${pass} passed`);
