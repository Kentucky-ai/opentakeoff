// Node tests for lib/sheetDraft.js — a setup sheet never drops text typed while its save was in flight.
// Run: node scripts/test_sheet_draft.mjs   — exits non-zero on any failure.
import { draftAfterSave, sameDraft } from "../frontend/src/lib/sheetDraft.js";

let failed = 0;
const ok = (cond, name) => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name}`); } };

const sent = { company_name: "Fictional Co", company_region: "us", currency: "" };
ok(draftAfterSave({ ...sent }, sent) === null, "a draft unchanged since Save settles to the saved settings");
const typed = { ...sent, company_name: "Fictional Co, typed during the save" };
ok(draftAfterSave(typed, sent) === typed, "a field typed while the save was in flight stays in the draft");
ok(draftAfterSave({ ...sent, company_region: "ca" }, sent)?.company_region === "ca", "a choice changed during the save stays");
ok(draftAfterSave(null, sent) === null, "no draft stays no draft");
ok(draftAfterSave(typed, undefined) === null, "callers that pass nothing keep the old settle-everything behaviour");
ok(sameDraft({ a: [1, 2] }, { a: [1, 2] }) && !sameDraft({ a: [1, 2] }, { a: [2, 1] }), "list fields compare by value");
ok(!sameDraft({ a: 1 }, { a: 1, b: 2 }), "an added key is a change");

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("sheet draft: all passed");
