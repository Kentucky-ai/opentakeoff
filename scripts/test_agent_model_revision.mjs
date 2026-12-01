import assert from "node:assert/strict";
import { conflictMessage, estimateProjectPath, estimateReadPath, NotReadError, revisionBook } from "../mcp/modelRevision.js";

// which requests are estimate writes / estimate reads
for (const [method, path] of [
  ["POST", "/rfi"], ["PATCH", "/rfi/r"], ["DELETE", "/rfi/r"],
  ["POST", "/questions"], ["PATCH", "/questions/q"], ["DELETE", "/questions/q"],
  ["POST", "/alternates"], ["POST", "/estimate"], ["POST", "/corrections"], ["POST", "/scope/merge"],
  ["POST", "/canvas/commit"], ["POST", "/conditions/doc-buildup"], ["POST", "/canvas/rebuild-from-documents"],
]) assert.equal(estimateProjectPath(method, `/api/projects/p%20one${path}`), "/api/projects/p%20one");
for (const [method, path] of [
  ["GET", "/rfi"], ["GET", "/model"], ["GET", "/model/rev"], ["POST", "/canvas/agent-shapes"],
  ["POST", "/canvas/propose-condition-edit"], ["PUT", "/canvas/annotations"], ["POST", "/priced-estimate"],
]) assert.equal(estimateProjectPath(method, `/api/projects/p1${path}`), null);
assert.equal(estimateProjectPath("POST", "/api/login"), null);
for (const [method, path] of [["GET", "/model"], ["GET", "/cross-reference"], ["GET", "/alternates"],
  ["GET", "/questions"], ["GET", "/scope/duplicates"], ["POST", "/priced-estimate"], ["GET", "/questions?x=1"]]) {
  assert.equal(estimateReadPath(method, `/api/projects/p1${path}`), "/api/projects/p1", `${method} ${path}`);
}
for (const [method, path] of [["GET", "/model/rev"], ["POST", "/alternates"], ["GET", "/canvas/annotations"]]) {
  assert.equal(estimateReadPath(method, `/api/projects/p1${path}`), null, `${method} ${path}`);
}

// #44: a write carries the revision the agent READ — never one fetched at write time
const book = revisionBook();
const P = "/api/projects/p%20one";
assert.throws(() => book.base(P), (e) => e instanceof NotReadError && /Read the estimate first/.test(e.message));
book.read(P, { rev: 1, rfis: [] });                 // the agent reads: rev 1
// … a person edits the estimate (rev 2) — nothing the agent did tells the book …
assert.equal(book.base(P), 1, "the write is checked against what the agent saw");
book.wrote(P, "p one:3");                           // its write landed as 3: rev 2 was somebody else's
assert.equal(book.base(P), 1, "never advances past a revision it did not make");
book.read(P, { rev: 3 });                           // re-read
book.wrote(P, "p one:4,p one:5");                   // a write that saved twice, both its own
assert.equal(book.base(P), 5);
book.wrote(P, "other:6");                           // another project's revision is not ours here
assert.equal(book.base(P), 5);
for (const bad of [null, {}, { rev: "7" }, { rev: -1 }, { rev: 1.5 }]) { book.read(P, bad); assert.equal(book.base(P), 5); }
assert.throws(() => book.base("/api/projects/never-read"), NotReadError);

// the 409 is actionable: re-read, show the person, never retry on its own
const stale = conflictMessage({ error: "stale_model_rev", base_rev: 1, current_rev: 2 });
assert.match(stale, /changed since you read it \(you read revision 1; it is now 2\)/);
assert.match(stale, /Nothing was written/); assert.match(stale, /Re-read/); assert.match(stale, /do not retry/);
assert.match(conflictMessage({ error: "field_conflict", base_rev: 4, current_rev: 6 }), /both values/);
console.log("agent revisions: write/read classification, read-revision baseline, own-save advance and actionable conflicts passed");
