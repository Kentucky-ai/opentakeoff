// ONE readiness model (fix round F1 after the 2026-10-31 end-to-end review). The reviewer saw three answers at once:
// the title block said 7 of 10 · 3 to check, the Estimate's "Before you bid" block said READY TO SEND with its checks
// CLEAR, the drawer and Send listed 2 open items (with one click for all), and the pre-download dialog said "1 thing"
// — then downloaded a client PDF without the promised Internal draft mark. Every surface now reads
// lib/projectWorkspace.js readinessChecks (built over the server gate), and these tests pin that they agree: the title
// block count, the drawer, Overview, the Estimate block, Proposal › Send and the pre-download dialog list the same open
// items, and a client copy is offered only when nothing blocks and every warning is acknowledged.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  TERMS_HREF, ackKey, markupRatesSet, readinessChecks, readinessSummary, readinessVerdict,
} from "../frontend/src/lib/projectWorkspace.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

// the reviewer's project as it stood at the pre-download dialog: priced, 4 of 6 lines unreviewed, no terms, the GC set,
// and the server gate warning that four header fields would print blank
const line = (id, reviewed) => ({ id, line_key: `k-${id}`, item: `Item ${id}`, qty: 10, unit_price: 2, extended: 20, finish_tag: "R-100", ...(reviewed ? { review: { current: true } } : {}) });
const project = { gc: "Example Builders GC", gc_email: "estimating@builders.example", bid_due_date: "2026-11-14", addenda: [],
  work_packages: [{ id: "roofing", trade: "roofing", label: "Roofing" }, { id: "electrical", trade: "electrical", label: "Electrical" }] };
const model = { scope_items: [{ id: "r", work_package_id: "roofing", measure: { area_sf: 5146.5 } }, { id: "e", work_package_id: "electrical", measure: { count: 5 } }] };
const pricing = { lines: [line("1", true), line("2", true), line("3"), line("4"), line("5"), line("6")], totals: { cost: 16856.44, bid_total: 25313.82 } };
const gate = { blockers: [], warnings: [{ key: "header_fields", severity: "warn", label: "Proposal header", detail: "4 header fields would print blank: Jobsite address, Architect, Owner, Date of plans.", fix: { tab: "bid" }, fields: ["address", "architect", "building_owner", "plan_date"] }] };
const settings = { terms_text: "", default_labor_margin_pct: 30 };
const checks = readinessChecks({ project, model, pricing, gate, questions: [], addenda: [], settings });
const openIds = (list) => list.map((c) => c.id).sort();

t("every surface lists the same open items as the title block counts", () => {
  const sum = readinessSummary(checks);                                    // title block cell + drawer heading + Overview count
  const open = checks.filter((c) => !c.done);
  assert.equal(sum.total - sum.done, open.length);
  assert.deepEqual(openIds(open), ["header", "reviewed", "terms"], "unreviewed lines, terms and the header: three, everywhere");
  const dialog = readinessVerdict(checks, { document: "proposal" });       // the pre-download dialog
  const send = readinessVerdict(checks, { document: "send" });             // Proposal › Send
  const estimate = readinessVerdict(checks);                               // the Estimate's "Before you bid" block
  for (const v of [dialog, send, estimate]) {
    assert.deepEqual(openIds([...v.blocking, ...v.warnings]), openIds(open));
    assert.equal(v.blocking.length, sum.blocking);
    assert.equal(v.warnings.length, sum.warnings);
  }
  assert.notEqual(estimate.state, "ready", "the Estimate block can never read Ready while the title block has items open");
});

t("a client copy only when nothing blocks and every warning is acknowledged — one tick per item", () => {
  let acked = new Set();
  let v = readinessVerdict(checks, { acked, document: "proposal" });
  assert.equal(v.clientAllowed, false);
  assert.equal(v.primaryLabel, "Download internal draft", "the Internal draft is the default");
  for (const c of checks.filter((x) => !x.done && !x.blocking).slice(0, -1)) acked.add(ackKey(c));
  v = readinessVerdict(checks, { acked, document: "proposal" });
  assert.equal(v.clientAllowed, false, "one warning still unacknowledged");
  assert.equal(v.unacked.length, 1);
  for (const c of checks.filter((x) => !x.done && !x.blocking)) acked.add(ackKey(c));
  v = readinessVerdict(checks, { acked, document: "proposal", label: "proposal" });
  assert.equal(v.clientAllowed, true);
  assert.equal(v.primaryLabel, "Download proposal");
  // the same acknowledgements satisfy Send
  assert.equal(readinessVerdict(checks, { acked, document: "send" }).unacked.length, 0);
  // a check whose detail changed asks again
  const moved = readinessChecks({ project, model, pricing: { ...pricing, lines: pricing.lines.map((l, i) => (i === 2 ? { ...l, review: { current: true } } : l)) }, gate, settings });
  assert.equal(readinessVerdict(moved, { acked }).clientAllowed, false, "3 of 6 unreviewed is a new statement to acknowledge");
  // a blocker is never acknowledged away
  const blocked = readinessChecks({ project, model, pricing: { ...pricing, lines: [...pricing.lines, { ...line("7"), matched_by: "stub" }] }, gate, settings });
  const all = new Set(blocked.map(ackKey));
  assert.equal(readinessVerdict(blocked, { acked: all }).clientAllowed, false);
  assert.equal(readinessVerdict(blocked, { acked: all }).state, "block");
});

t("the terms link lands on the terms field, highlighted; the contact link on the empty field", () => {
  const terms = checks.find((c) => c.id === "terms");
  assert.equal(terms.target.href, TERMS_HREF);
  assert.match(TERMS_HREF, /section=proposal/);
  assert.match(TERMS_HREF, /field=g8-terms/);
  assert.match(src("pages/Setup/ProposalSheet.jsx"), /id="g8-terms"/, "the field the link names exists");
  assert.match(src("pages/Setup/CompanyArea.jsx"), /get\("field"\)/, "Settings › Company lands on ?field=");
  const contact = readinessChecks({ project: { ...project, gc_email: "" }, model, pricing, gate, settings }).find((c) => c.id === "contact");
  assert.deepEqual(contact.target, { stage: "proposal", section: "compose/recipient", focus: "pp-gc_email" });
  assert.equal(checks.find((c) => c.id === "header").target.focus, "pp-address");
  // project-level terms count (the proposal prints record.terms_text first)
  assert.equal(readinessChecks({ project: { ...project, terms_text: "Net 30" }, model, pricing, gate, settings }).find((c) => c.id === "terms").done, true);
});

t("markups: not yet applicable before the estimate has lines, then judged from the estimate", () => {
  const empty = readinessChecks({ project, model, pricing: { lines: [], totals: { cost: 0, bid_total: 0 } }, gate, settings });
  const mk = empty.find((c) => c.id === "markups");
  assert.equal(mk.done, false, "an empty estimate does not count markups as done (e2e round 3)");
  assert.equal(mk.na, true, "… nor as open: company margins are set, so it is not yet applicable");
  assert.match(mk.detail, /margins are set/);
  assert.equal(markupRatesSet({}, { default_labor_margin_pct: 0, default_profit_pct: 0 }), false);
  assert.equal(markupRatesSet({ markup_stack: [{ kind: "sell", rate_pct: 5 }] }, null), true);
  const none = readinessChecks({ project, model, pricing: { lines: [], totals: { cost: 0, bid_total: 0 } }, gate, settings: { default_labor_margin_pct: 0 } });
  assert.equal(none.find((c) => c.id === "markups").done, false);
  const priced = readinessChecks({ project, model, pricing: { ...pricing, totals: { cost: 100, bid_total: 100 } }, gate, settings });
  assert.equal(priced.find((c) => c.id === "markups").done, false, "once priced, the estimate itself is the evidence");
});

t("each surface renders the one list (source guard)", () => {
  const dialog = src("components/ReadinessPanel.jsx");
  assert.match(dialog, /export function ReadinessDialog\(\{ request, checks = \[\], acked/, "the dialog takes the workspace's checks");
  assert.match(dialog, /readinessVerdict\(checks/);
  assert.match(src("pages/ProjectDetail.jsx"), /<ReadinessDialog request=\{readinessRequest\} checks=\{checks\} acked=\{acked\}/);
  const send = src("pages/project/BidTab.jsx");
  assert.match(send, /<ReadinessChecks checks=\{checks\} acked=\{acked\} onAck=\{onAck\}/);
  assert.doesNotMatch(send, /checked them all/, "no one-click acknowledge-all");
  const est = src("components/EstimateReview.jsx").replace(/^\s*\/\/.*$/gm, "");   // the code, not its history notes
  assert.match(est, /<ReadinessChecks checks=\{checks\}/);
  assert.doesNotMatch(est, /Ready to send|Saved-state checks/);
  assert.match(src("pages/project/ReadinessDrawer.jsx"), /readinessSummary\(checks/);
  // the Overview lists the open checks and folds the done ones under "N checks done" — both from the same list
  const home = src("pages/project/HomeTab.jsx");
  assert.match(home, /const openChecks = checks\.filter\(\(c\) => !c\.done && !c\.na\)/);
  assert.match(home, /const done = checks\.filter\(\(c\) => c\.done\)/);
  assert.match(home, /const notYet = checks\.filter\(\(c\) => c\.na\)/);
  assert.match(home, /openChecks\.map/);
  assert.match(home, /done\.map/);
  assert.doesNotMatch(src("pages/project/HomeTab.jsx"), /<Section id="steps"/, "Overview has one tracker");
  // the drawer counts and steps through the same applicable list; the not-yet-applicable ones are listed apart
  const drawer = src("pages/project/ReadinessDrawer.jsx");
  assert.match(drawer, /const openItems = openChecks\(checks\)/);
  assert.match(drawer, /applicable\(checks\)\.map/);
  assert.match(drawer, /notYet\.map/);
  // the action sits under the title, not beside it (a long action wrapped the title to three lines, e2e round 3)
  assert.match(drawer, /<div className="pw-rd-text">[\s\S]*?<span className="pw-rd-act"><button[\s\S]*?<\/span>}\s*<\/div>/);
});

// e2e round 3: on an empty project the readiness read "6 of 10 done" ("No sample prices", "Markups set", "Terms set"
// passing with nothing measured), then 6 of 11 once the plans were read, then back to 10 when the header was filled.
const emptyProject = { gc: "Kessler Bros. (fictional)", gc_email: "", bid_due_date: "2026-11-14", addenda: [],
  work_packages: project.work_packages };
const ids = (list) => list.map((c) => c.id);

t("an empty project counts no vacuous check as done; they are not yet applicable", () => {
  const empty = readinessChecks({ project: emptyProject, model: null, pricing: null, gate: null, settings: { ...settings, terms_text: "Net 30" } });
  const sum = readinessSummary(empty);
  const na = empty.filter((c) => c.na).map((c) => c.id).sort();
  assert.deepEqual(na, ["addenda", "markups", "questions", "sample", "suggestions", "terms"]);
  assert.ok(empty.filter((c) => c.na).every((c) => !c.done && !c.blocking && c.detail), "listed with a reason, never done");
  assert.equal(sum.na, 6);
  assert.equal(sum.total, empty.length - 6, "not counted in the total");
  assert.equal(sum.done, 1, "only the due date — a real fact — is done");
  // every surface leaves them out
  for (const v of [readinessVerdict(empty), readinessVerdict(empty, { document: "send" })]) {
    assert.ok(![...v.blocking, ...v.warnings].some((c) => c.na));
    assert.equal(v.blocking.length + v.warnings.length, sum.total - sum.done);
  }
  // a vacuous check that FAILS is a real open item: an unacknowledged addendum, an open question
  const open = readinessChecks({ project: emptyProject, model: null, questions: [{ id: "q", status: "open" }], addenda: [{ label: "Addendum 1", kind: "addendum" }] });
  assert.equal(open.find((c) => c.id === "questions").na, undefined);
  assert.equal(open.find((c) => c.id === "addenda").na, undefined);
  assert.equal(open.find((c) => c.id === "addenda").done, false);
});

t("the set of checks is stable: reading the plans and filling the header change states, not the total", () => {
  const settingsT = { ...settings, terms_text: "Net 30" };
  // 1. just created: the gate has not answered yet
  const s1 = readinessChecks({ project: emptyProject, model: null, gate: null, settings: settingsT });
  // 2. the gate answered, while the plans are read: the header would print blank
  const headerGate = { blockers: [{ key: "estimate", severity: "block", label: "Estimate", detail: "There is no estimate yet.", fix: { tab: "estimate" } }],
    warnings: [{ key: "header_fields", severity: "warn", label: "Proposal header", detail: "4 header fields would print blank: Jobsite address, Architect, Owner, Date of plans.", fix: { tab: "bid" }, fields: ["address", "architect", "building_owner", "plan_date"] }] };
  const s2 = readinessChecks({ project: emptyProject, model: null, gate: headerGate, settings: settingsT });
  // 3. the header filled in: the gate no longer reports it
  const filled = { ...emptyProject, address: "1 Fictional Way", architect: "Cole (fictional)", building_owner: "County (fictional)", plan_date: "2025-05-16" };
  const s3 = readinessChecks({ project: filled, model: null, gate: { blockers: headerGate.blockers, warnings: [] }, settings: settingsT });
  assert.deepEqual(ids(s1), ids(s2)); assert.deepEqual(ids(s2), ids(s3));
  const totals = [s1, s2, s3].map((c) => readinessSummary(c).total);
  assert.deepEqual(totals, [totals[0], totals[0], totals[0]], `the total never jumps (${totals.join(" → ")})`);
  assert.equal(s1.find((c) => c.id === "header").done, false, "before the gate answers, the project's blank fields count");
  assert.equal(s2.find((c) => c.id === "header").count, 4);
  assert.equal(s3.find((c) => c.id === "header").done, true);
  // 4. the first lines arrive: the not-yet-applicable checks become counted — the same checks, now judged
  const s4 = readinessChecks({ project: filled, model, pricing, gate: { blockers: [], warnings: [] }, settings: settingsT });
  assert.deepEqual(ids(s4), ids(s1), "the same checks, whatever the estimate holds");
  assert.equal(s4.filter((c) => c.na).length, 0);
  assert.equal(readinessSummary(s4).total, s4.length);
  // AI suggestions waiting are their own check, never a row that comes and goes
  const sugg = readinessChecks({ project: filled, model, pricing, settings: settingsT,
    gate: { blockers: [{ key: "pending_suggestions", severity: "block", label: "Suggestions not reviewed", detail: "3 shapes …", fix: { route: "canvas" }, count: 3 }], warnings: [] } });
  assert.deepEqual(ids(sugg), ids(s4));
  assert.equal(sugg.find((c) => c.id === "suggestions").blocking, true);
});

console.log(`${pass} passed`);
