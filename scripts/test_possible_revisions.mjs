// Node tests for lib/possibleRevisions.js — Documents' "Record it as an addendum?" notice for a plain upload whose sheet
// numbers the set already has (live 2026-12-14: A101.pdf became an unlinked 46th sheet beside A-101).
// Run: node scripts/test_possible_revisions.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const mem = new Map();
globalThis.window = { localStorage: { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, String(v)), removeItem: (k) => mem.delete(k) } };
const { revisionNotices, loadDismissed, dismissFile } = await import("../frontend/src/lib/possibleRevisions.js");

const one = { file: "A101.pdf", sheet_id: "A101.pdf", sheet_no: "A101", matches: [{ sheet_id: "Set.pdf#2", sheet_no: "A-101", file: "Set.pdf" }] };

// the notice's words
const n = revisionNotices([one]);
assert.equal(n.length, 1);
assert.equal(n[0].file, "A101.pdf");
assert.equal(n[0].text, "A101 has the same sheet number as A-101. Record it as an addendum?");

// several pages of one file: one notice, naming them
const many = ["A101", "A102", "A103", "A104", "A105"].map((no, i) => ({ file: "Rev 2.pdf", sheet_id: `Rev 2.pdf#${i + 1}`, sheet_no: no,
  matches: [{ sheet_id: `Set.pdf#${i + 2}`, sheet_no: no.replace("A", "A-"), file: "Set.pdf" }] }));
const m = revisionNotices(many);
assert.equal(m.length, 1);
assert.equal(m[0].text, "5 sheets of Rev 2.pdf have the same sheet numbers as sheets already in this project (A101, A102, A103, A104 …). Record it as an addendum?");

// visibility: nothing to offer, a dismissed file, a file Addenda no longer offers (recorded meanwhile), no matches
assert.deepEqual(revisionNotices([]), []);
assert.deepEqual(revisionNotices(undefined), []);
assert.deepEqual(revisionNotices([one], { dismissed: ["A101.pdf"] }), []);
assert.deepEqual(revisionNotices([one], { offered: new Set(["other.pdf"]) }), []);
assert.equal(revisionNotices([one], { offered: new Set(["A101.pdf"]) }).length, 1);
assert.deepEqual(revisionNotices([{ ...one, matches: [] }]), []);

// dismiss is kept per file and per project, for the next visit
assert.deepEqual(loadDismissed("p1"), []);
assert.deepEqual(dismissFile("p1", "A101.pdf"), ["A101.pdf"]);
assert.deepEqual(dismissFile("p1", "A101.pdf"), ["A101.pdf"], "once");
assert.deepEqual(loadDismissed("p1"), ["A101.pdf"]);
assert.deepEqual(loadDismissed("p2"), []);
assert.deepEqual(revisionNotices([one, ...many], { dismissed: loadDismissed("p1") }).map((x) => x.file), ["Rev 2.pdf"]);
mem.set("ot:revision-offer-dismissed:p3", "not json");
assert.deepEqual(loadDismissed("p3"), [], "a broken entry reads as none");

// Documents wires it to the existing Record-an-addendum flow, preselected with the file (no new flow)
const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
assert.match(docs, /revisionNotices\(maybeRevisions, \{ dismissed: offerDismissed/, "Documents builds the notices from the summary");
assert.match(docs, /sendPrefill\(id, prefillFor\(\[n\.file\]\)\); setView\("addenda"\)/, "Record opens Addenda with the file ticked");
assert.match(docs, /setOfferDismissed\(dismissFile\(id, n\.file, offerDismissed\)\)/, "the dismiss is kept per file");
assert.match(docs, /setMaybeRevisions\(r\.possible_revisions \|\| \[\]\)/, "read from the plan index summary");
console.log("possible revisions: ok");
