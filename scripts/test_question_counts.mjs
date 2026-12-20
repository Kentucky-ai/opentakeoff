// Live test 2026-12-15 (item 35b): the Questions chip said 1 beside a list of 12. One count now (lib/projectWorkspace
// questionCounts): waiting on an answer = not decided, out of the same list the Questions page shows; the project panel,
// the readiness check, the workspace stage and the canvas's Questions button all read it.
import assert from "node:assert/strict";
import fs from "node:fs";
import { questionCounts, readinessChecks, stageStatuses } from "../frontend/src/lib/projectWorkspace.js";

const qs = [{ id: "a", status: "open" }, { id: "b", status: "open", rfi_id: "R1" }, ...Array.from({ length: 10 }, (_, i) => ({ id: `d${i}`, status: "decided" }))];
assert.deepEqual(questionCounts(qs), { open: 2, total: 12 });
assert.equal(stageStatuses({ questions: qs }).questions.count, 2);
assert.equal(readinessChecks({ questions: qs }).find((c) => c.id === "questions").count, 2);
assert.deepEqual(questionCounts(undefined), { open: 0, total: 0 });
const detail = fs.readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /tx\("\{\{n\}\} open of \{\{total\}\}", \{ n: openQs, total: questionCounts\(questions\)\.total \}\)/, "the chip says the list's total beside it");
const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /const openQuestionCount = questionCounts\(projectQuestions\.data\?\.questions\)\.open;/);
console.log("question counts ok");
