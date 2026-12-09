// Node tests for the revision delta ledger helpers (frontend/src/lib/revisionLedger.js, OpenTakeoff #677): quantities in
// the project's units (metric too), the estimator's approval of an entry as an approval seal (found again for the same
// pair and entry, never for another pair; the seal's add/delete round-trips through lib/approvals.js, so ⌘Z undoes it),
// and the CSV export (every touched takeoff, the reconciliation, the approval).
// Run: node scripts/test_revision_ledger.mjs — exits non-zero on any failure.
import { approvalForEntry, entryApproval, entrySummary, ledgerCsv, ledgerQty, signed } from "../frontend/src/lib/revisionLedger.js";
import { applyApprovalCommand, sanitizeApprovals } from "../frontend/src/lib/approvals.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const pair = { base: "Bid Set.pdf", incoming: "ADD1.pdf" };
const ledger = {
  base: "Bid Set.pdf", incoming: "ADD1.pdf", measured: true, pending: 0,
  entries: [
    { id: "crg-1", key: "modified:150:60", kind: "linework", change_type: "modified", segment_count: 4, bounds_norm: [0.69, 0.17, 0.74, 0.53],
      at_incoming: [0.715, 0.35], text_changes: [], status: "changed", reasons: ["area", "linear"],
      lines: [{ key: "room2", shape_id: "sug-1", condition: "CPT-1", label: "", unit: "SF", before: 400, after: 450, delta: 50, state: "replaced", shared: false }],
      quantities: [{ unit: "SF", before: 400, after: 450, delta: 50, exposure: 0 }] },
    { id: "crg-t-1", key: "modified:180:190", kind: "text", change_type: "modified", segment_count: 0, bounds_norm: [0.9, 0.95, 0.95, 0.96],
      at_incoming: [0.92, 0.95], text_changes: [{ type: "modified", before: "11/15/24", after: "07/16/2025" }], status: "no_takeoff",
      reasons: ["text", "no_takeoff"], lines: [], quantities: [] },
    { id: "unattributed", key: "unattributed", kind: "unattributed", change_type: "unattributed", segment_count: 0, bounds_norm: null,
      at_incoming: null, text_changes: [], status: "unattributed", reasons: ["unattributed"],
      lines: [{ key: "room9", shape_id: "room9", condition: "CPT-1, \"Lobby\"", unit: "SF", before: 200.5, after: 195.38, delta: -5.12, state: "moved", shared: false }],
      quantities: [{ unit: "SF", before: 200.5, after: 195.38, delta: -5.12, exposure: 0 }] },
  ],
  reconciliation: [{ unit: "SF", before: 600.5, after: 645.38, delta: 44.88, attributed: 50, unattributed: -5.12, reconciles: true, exposure: 0 }],
};

console.log("quantities");
ok(eq(ledgerQty(100, "SF"), { value: 100, unit: "SF" }), "imperial SF as is");
ok(eq(ledgerQty(100, "SF", "metric"), { value: 9.29, unit: "m²" }), "metric: 100 SF = 9.29 m²");
ok(eq(ledgerQty(10, "LF", "metric"), { value: 3.05, unit: "m" }), "metric: 10 LF = 3.05 m");
ok(eq(ledgerQty(4, "EA", "metric"), { value: 4, unit: "EA" }), "counts stay EA");
ok(ledgerQty(null, "SF").value === null && ledgerQty(NaN, "LF").value === null, "missing / bad values stay empty, never 0");
ok(signed(12.34, "en") === "+12.34" && signed(-5.12, "en") === "−5.12" && signed(0, "en") === "0" && signed(null) === "", "signed deltas");

console.log("summaries");
ok(entrySummary(ledger.entries[1]) === "“11/15/24” → “07/16/2025”", "retyped text before → after", entrySummary(ledger.entries[1]));
ok(entrySummary(ledger.entries[0]) === "4 changed lines", "linework");

console.log("approval of an entry");
const rec = approvalForEntry(ledger.entries[0], pair);
ok(rec.actor === "estimator" && rec.sheet_id === "ADD1.pdf" && eq(rec.at, [0.715, 0.35]) && rec.revision_change.key === "modified:150:60", "a seal on the new sheet at the change");
ok(eq(approvalForEntry(ledger.entries[2], pair).at, [0.04, 0.04]), "an entry with no place goes in the margin");
let threw = false;
try { approvalForEntry({}, pair); } catch { threw = true; }
ok(threw, "an approval without an entry is refused");
const added = applyApprovalCommand([], { type: "add", approvals: [{ ...rec, by: "Dana" }] });
ok(sanitizeApprovals(added.approvals).length === 1, "the seal passes the approvals load gate");
const found = entryApproval(added.approvals, pair, ledger.entries[0]);
ok(found && found.by === "Dana", "found again for the same pair and entry");
ok(entryApproval(added.approvals, { base: "Bid Set.pdf#1", incoming: "ADD1.pdf#1" }, ledger.entries[0]), "page-1 keys with #1 are the same sheet");
ok(!entryApproval(added.approvals, { base: "Other.pdf", incoming: "ADD1.pdf" }, ledger.entries[0]), "not for another pair");
ok(!entryApproval(added.approvals, pair, ledger.entries[1]), "not for another entry");
const undone = applyApprovalCommand(added.approvals, added.inverse);
ok(undone.approvals.length === 0 && !entryApproval(undone.approvals, pair, ledger.entries[0]), "undo takes the approval back");
const redone = applyApprovalCommand(undone.approvals, undone.inverse);
ok(entryApproval(redone.approvals, pair, ledger.entries[0])?.id === found.id, "redo restores the same seal");

console.log("CSV");
const csv = ledgerCsv(ledger, { approvals: added.approvals, labelOf: (k) => k.replace(".pdf", "") });
const rows = csv.trim().split("\n");
ok(rows[0] === "Earlier sheet,Bid Set,New sheet,ADD1", "names both sheets", rows[0]);
ok(rows.some((r) => r.startsWith("1,linework,changed,4 changed lines,CPT-1,SF,400,450,50,") && r.includes(",Dana,")), "a touched takeoff row with its approval");
ok(rows.some((r) => r.startsWith("2,text,no takeoff,") && r.includes("07/16/2025")), "a text change with no takeoff");
ok(rows.some((r) => r.startsWith("—,unattributed,") && r.includes("\"CPT-1, \"\"Lobby\"\"\"") && r.includes("-5.12")), "the unattributed row, quoted");
// the reconciliation rows lead with their condition and end with possible new items since the ledger is per condition
// (revisions plan 2.5); this fixture's row names no condition
ok(rows.at(-1) === ",SF,600.5,645.38,44.88,50,-5.12,yes,0,", "reconciliation row", rows.at(-1));
const metric = ledgerCsv(ledger, { units: "metric" });
ok(metric.trim().split("\n").at(-1).startsWith(",m²,55.79,"), "metric CSV in m²");
ok(ledgerCsv(null) === "", "no ledger, no CSV");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
