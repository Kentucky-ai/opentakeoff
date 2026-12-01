import assert from "node:assert/strict";
import { pendingByCondition, pendingForTag, reviewLink, takeoffStep, waitingText, waitingWithoutLines } from "../frontend/src/lib/estimateReviewQueue.js";

const sheets = [{ sheet_id: "set.pdf#13", sheet_no: "A101" }, { sheet_id: "set.pdf#14", sheet_no: "A102" }];
const suggested = (id, cond, sheet) => ({ id, condition_id: cond, sheet_id: sheet, origin: { reviewed: false } });
const ann = {
  conditions: [{ id: "c1", finish_tag: "RF-1" }, { id: "c2", finish_tag: "CPT-1" }, { id: "c3", finish_tag: "WB-1" }],
  shapes: [suggested("s1", "c1", "set.pdf#13"), suggested("s2", "c1", "set.pdf#13"), suggested("s3", "c1", "set.pdf#14"),
           { id: "k1", condition_id: "c2", sheet_id: "set.pdf#13" }, suggested("s4", "c3", "set.pdf#13")],
};
const pending = pendingByCondition(ann, sheets);
assert.equal(pending.get("c1").count, 3);
assert.deepEqual(pending.get("c1").sheets.map((s) => [s.label, s.count]), [["A101", 2], ["A102", 1]]);
assert.equal(pending.get("c2").count, 0);
assert.equal(pending.get("c2").kept, 1);
assert.equal(waitingText(pending.get("c1")), "3 suggestions on A101 and 1 more sheet waiting");
assert.equal(waitingText(pending.get("c3")), "1 suggestion on A101 waiting");
assert.equal(pendingForTag(pending, "rf1").id, "c1", "tags match the way the backend normalizes them");
assert.equal(pendingForTag(pending, "CPT-1"), null, "nothing waiting: no entry");
assert.deepEqual(waitingWithoutLines(pending, [{ finish_tag: "RF-1" }]).map((r) => r.tag), ["WB-1"]);

// The review link contract with the canvas (workstream C).
assert.equal(reviewLink("p 1", "c1", "set.pdf#13"), "/projects/p%201/canvas?review=c1&sheet=set.pdf%2313");
assert.equal(reviewLink("p1"), "/projects/p1/canvas?review=all");

// Home: never "Done" while suggestions wait or a condition has nothing kept.
const step = takeoffStep(ann, sheets, "p1");
assert.equal(step.done, false);
assert.equal(step.detail, "4 suggestions to review on 2 sheets");
assert.equal(step.href, "/projects/p1/canvas?review=all");
const kept = { conditions: ann.conditions.slice(0, 2), shapes: [{ condition_id: "c1", sheet_id: "x" }, { condition_id: "c2", sheet_id: "x" }] };
assert.deepEqual([takeoffStep(kept).done, takeoffStep(kept).detail], [true, "2 conditions measured and kept"]);
const empty = { conditions: ann.conditions.slice(0, 2), shapes: [{ condition_id: "c1", sheet_id: "x" }] };
assert.equal(takeoffStep(empty).detail, "1 condition with no kept quantity: CPT-1");
assert.equal(takeoffStep({ conditions: [], shapes: [] }).done, false);
console.log("estimate review queue: ok");
