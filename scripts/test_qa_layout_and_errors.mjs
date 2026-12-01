// node scripts/test_qa_layout_and_errors.mjs — QA 2026-11-30 "also fix while here": Settings is not blank between 761
// and 900 px, the condition's Duplicate / Merge / Delete row wraps instead of clipping Delete, the company email names its
// field, and the Assistant says "sign in again" / "Kentucky AI had a problem" (server: backend/tests/test_chat_error_words.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { errorView, ERROR_TEXT } from "../frontend/src/lib/assistantTurns.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
let n = 0;

// Settings: where the section list runs across the top (≤ 900 px), the frame stacks into one column
const platform = read("styles/platform.css");
const narrow = platform.slice(platform.indexOf("@media (max-width: 900px) {\n  /* the list runs across the top"));
assert.ok(narrow.length > 0, "the ≤ 900 px Settings block"); n++;
assert.match(narrow.slice(0, 600), /\.st \.set-frame-body\[data-index\] \{ grid-template-columns: minmax\(0, 1fr\); \}/); n++;

// the condition action row
const canvas = read("pages/TakeoffCanvas.jsx");
const row = canvas.slice(canvas.indexOf('className="cv-cond-actions"'), canvas.indexOf("deleteCondition(aCond.id)") + 400);
assert.match(row, /flexWrap: "wrap"/, "wraps"); n++;
assert.equal((row.match(/minWidth: "max-content"/g) || []).length, 3, "no button squeezed below its label"); n++;
assert.doesNotMatch(row, /style=\{\{ flex: 1 \}\}/); n++;

// the company email
const proposal = read("pages/Setup/ProposalSheet.jsx");
assert.match(proposal, /const fields = e\?\.detail\?\.fields;/); n++;
assert.match(proposal, /error=\{fieldErrs\.company_email \? tx\(fieldErrs\.company_email\) : ""\}/); n++;

// the Assistant's words
assert.equal(errorView({ code: "signed_out" }).title, "Your Kentucky AI sign-in ended"); n++;
assert.ok(ERROR_TEXT.signed_out.settings, "signed_out leads to Settings"); n++;
assert.equal(errorView({ code: "service_error" }).title, "Kentucky AI had a problem"); n++;
assert.ok(ERROR_TEXT.service_error.retry, "service_error offers a retry"); n++;
assert.equal(errorView({ code: "service_error", message: "Kentucky AI had a problem. Try again in a moment; your work is saved." }).detail,
  "Kentucky AI had a problem. Try again in a moment; your work is saved."); n++;
console.log(`test_qa_layout_and_errors: ${n} assertions passed`);
