// Stop indexing in the plan-reading line (frontend/src/lib/planIndexStatus.js, components/PlanIndexProgress.jsx): while a
// Plan Indexer job is queued or running the set can be stopped (it is billed per page), behind a confirm in the page; a
// stopped set reads "Indexing stopped — not charged" with Index again, never as files that failed to read.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { planIndexStatus, quietInBar } from "../frontend/src/lib/planIndexStatus.js";

let failed = 0;
function test(name, fn) {
  try { fn(); console.log("ok", name); } catch (e) { failed++; console.log("FAIL", name, "\n ", e?.stack || e); }
}

const files = [{ name: "WRONG-SET.pdf", sha256: "a".repeat(64), indexed: false }];

test("a set at the Plan Indexer stage can be stopped", () => {
  const s = planIndexStatus({ state: "indexing", files, pages_total: 40, pages_read: 0, progress: { stage: "indexer", done: 0, total: 0 } });
  assert.equal(s.stoppable, true);
  assert.equal(s.busy, true);
});

test("pages read here (not the Plan Indexer) offer no stop", () => {
  for (const stage of ["pages", "tables", "legends", "record"]) {
    const s = planIndexStatus({ state: "indexing", files, pages_total: 40, pages_read: 3, progress: { stage, done: 3, total: 40 } });
    assert.equal(s.stoppable, false, stage);
  }
  assert.equal(planIndexStatus({ state: "ready", files: [{ ...files[0], indexed: true }], pages_total: 40, graph: { tables: 2 } }).stoppable, false);
});

test("a stopped set says not charged, is not red, keeps its line in the bar", () => {
  const index = { state: "stopped", pages_total: 40, files: [{ ...files[0],
    error: "indexing stopped before this file was read (not charged); index the set again to read it" }] };
  const s = planIndexStatus(index);
  assert.equal(s.title, "Indexing stopped — not charged");
  assert.match(s.message, /Index again/);
  assert.equal(s.stopped, true);
  assert.equal(s.warning, false);
  assert.deepEqual(s.failed, []);
  assert.equal(s.busy, false);
  assert.equal(s.noSchedules, false);
  assert.equal(quietInBar(s, index), false);
});

test("the actions: Stop indexing behind an in-page confirm, Index again after a stop", () => {
  const src = readFileSync(new URL("../frontend/src/components/PlanIndexProgress.jsx", import.meta.url), "utf8");
  assert.match(src, /api\.planIndexStop\(pid\)/);
  assert.match(src, /api\.planIndexRebuild\(pid\)/);
  assert.match(src, />\{tx\("Stop indexing"\)\}</);
  assert.match(src, />\{tx\("Index again"\)\}</);
  assert.match(src, /Keep reading/);
  assert.doesNotMatch(src, /window\.confirm|\bconfirm\(/);              // the confirm is in the page, not a browser dialog
  assert.match(src, /e\.status === 409/);                              // already finished: the result shows
  const api = readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
  assert.match(api, /planIndexStop: \(id\) => sendRequest\(`\/projects\/\$\{id\}\/plan-index\/stop`, \{ method: "POST" \}\)/);
});

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("plan index stop: all passed");
