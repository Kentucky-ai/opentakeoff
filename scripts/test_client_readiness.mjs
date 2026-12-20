// lib/clientReadiness.js — the one reading of the server's client-document gate (backend/bid_gate.py): every
// client-facing export and Send say the same thing, link each open item to its fix, and never offer a client document
// while a blocker is open (UI rewrite 2026-10-30, audit #5, #6, #7, #38, #75).
import assert from "node:assert/strict";
import {
  CLIENT_DOCUMENTS, canFillFromPlans, docLabel, counts, decide, downloadedMessage, fixHref, fixStaysOnPage, headerGapRows,
  humanDate, internalDraftName, isClientDocument, overrideReasonOk,
} from "../frontend/src/lib/clientReadiness.js";

const blocker = { key: "unpriced", severity: "block", label: "Unpriced lines", detail: "2 line(s)…", fix: { tab: "estimate", label: "Open the estimate" } };
const pending = { key: "pending_suggestions", severity: "block", label: "Suggestions not reviewed", detail: "…", fix: { route: "canvas", label: "Review on the takeoff" } };
const warn = { key: "header_fields", severity: "warn", label: "Proposal header", detail: "…", fix: { tab: "bid", anchor: "bid-build", label: "Fill it in" } };

// every client document is gated; internal files are not (W11 exports: the gate asked for the client contact, terms and
// proposal header before the Estimate CSV/XLSX, bid sheet, budget and takeoff data — files for the estimator's team)
for (const key of ["proposal", "send"]) assert.ok(isClientDocument(key), key);
for (const key of ["bid_sheet", "estimate", "bid_summary", "accounting"]) assert.equal(isClientDocument(key), false, key);
assert.equal(docLabel("bid_sheet"), "Bid sheet");
assert.equal(isClientDocument("marked_set"), false);
assert.equal(isClientDocument("toString"), false);
assert.equal(Object.isFrozen(CLIENT_DOCUMENTS), true);

// loading: nothing is offered yet, and it says so
assert.equal(decide(null, { loading: true }).state, "loading");
assert.equal(decide(null, { loading: true }).clientAllowed, false);

// a failed check never yields an unchecked client document
const failed = decide(null, { error: "network" });
assert.equal(failed.state, "error");
assert.equal(failed.clientAllowed, false);
assert.equal(failed.internalOnly, true);

// blockers: Internal draft only, the same words on every export
const blocked = decide({ blockers: [blocker, pending], warnings: [warn] }, { document: "proposal" });
assert.equal(blocked.state, "block");
assert.equal(blocked.clientAllowed, false);
assert.equal(blocked.internalOnly, true);
assert.equal(blocked.primaryLabel, "Download internal draft");
assert.equal(blocked.headline, "2 open items keep the proposal from going to a client");
assert.equal(decide({ blockers: [blocker] }, { document: "bid_sheet" }).headline, "1 open item keeps the bid sheet from going to a client");

// Send: blocked for everyone; only an admin may override (with a typed reason)
const sendEstimator = decide({ blockers: [blocker] }, { document: "send", isAdmin: false });
assert.equal(sendEstimator.canOverride, false);
assert.equal(sendEstimator.headline, "1 open item blocks sending this bid to the GC");
assert.equal(sendEstimator.clientAllowed, false);
assert.equal(sendEstimator.internalOnly, false);       // Send never sends an Internal draft
assert.equal(decide({ blockers: [blocker] }, { document: "send", isAdmin: true }).canOverride, true);
assert.equal(decide({ blockers: [] }, { document: "send", isAdmin: true }).canOverride, false);
assert.equal(overrideReasonOk("short"), false);
assert.equal(overrideReasonOk("   The GC asked for the number   "), true);
assert.equal(overrideReasonOk("a        b"), false);    // whitespace does not count

// warnings only: the client document, with the count named
const warned = decide({ blockers: [], warnings: [warn] }, { document: "estimate" });
assert.equal(warned.state, "warn");
assert.equal(warned.clientAllowed, true);
assert.equal(warned.primaryLabel, "Download estimate spreadsheet");
assert.equal(warned.headline, "Ready for the client · 1 thing to check first");
assert.equal(decide({ blockers: [], warnings: [] }).headline, "Ready for the client");
assert.deepEqual(counts({ blockers: [blocker], warnings: [warn, warn] }), { blockers: 1, warnings: 2 });

// each item links to its fix
assert.equal(fixHref(blocker, "p1"), "#estimate");
assert.equal(fixHref(pending, "p 1"), "/projects/p%201/canvas");
assert.equal(fixHref({ fix: { route: "library" } }, "p1"), "/library?project=p1");
assert.equal(fixHref({ fix: { tab: "estimate", anchor: "estimate-review" } }, "p1"), "#estimate-review");
assert.equal(fixHref(warn, "p1"), "#bid");
assert.equal(fixHref({}, "p1"), "#estimate");
assert.equal(fixStaysOnPage(blocker), true);
assert.equal(fixStaysOnPage(pending), false);

// header gaps: a preview of what the plans state, and whether Fill from plans would write anything
const gate = { header_gaps: [
  { field: "architect", label: "Architect", fillable: true, from_plans: { value: "Fictional Studio", sheet: "G001", strong: true } },
  { field: "address", label: "Jobsite address", fillable: true, from_plans: { value: "1 Example Rd", sheet: "G001", strong: false } },
  { field: "gc_email", label: "GC email", fillable: false },
] };
assert.deepEqual(headerGapRows(gate).map((r) => [r.field, r.preview?.value || null, r.preview?.confident ?? null]),
  [["architect", "Fictional Studio", true], ["address", "1 Example Rd", false], ["gc_email", null, null]]);
assert.equal(canFillFromPlans(gate), true);
assert.equal(canFillFromPlans({ header_gaps: [gate.header_gaps[1]] }), false);

// names and messages
assert.equal(internalDraftName("Clinic Estimate.xlsx"), "INTERNAL DRAFT - Clinic Estimate.xlsx");
assert.equal(internalDraftName("INTERNAL DRAFT - x.pdf"), "INTERNAL DRAFT - x.pdf");
assert.equal(downloadedMessage("proposal", { name: "Clinic Proposal.pdf" }), "Proposal downloaded (Clinic Proposal.pdf).");
assert.match(downloadedMessage("proposal", { internal: true }), /^Internal draft downloaded: not for the client\.$/);

// dates in the header table read as everywhere else ("May 16, 2025"), never 05/16/2025; non-dates are left alone
assert.equal(humanDate("05/16/2025"), "May 16, 2025");
assert.equal(humanDate("5-16-25"), "May 16, 2025");
assert.equal(humanDate("2026-11-14"), "Nov 14, 2026");
assert.equal(humanDate("02/30/2025"), "02/30/2025", "not a real date: unchanged");
assert.equal(humanDate("3410 K STREET"), "3410 K STREET");
assert.equal(headerGapRows({ header_gaps: [{ field: "plan_date", label: "Date of the plans", from_plans: { value: "05/16/2025" } }] })[0].preview.shown, "May 16, 2025");

console.log("client readiness: ok");
