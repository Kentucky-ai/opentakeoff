// The canvas's reading screen (TakeoffCanvas's index walk) ends when the read is over (lib/indexWalk.js readOver). A read
// whose summary carries an error and has no live progress is over: a failed Plan Indexer start the status route is trying
// again answered "indexing" with the error and no progress, and the reading screen stayed up for good, hiding the tool
// row, the zoom bar and the Conditions column (live 2026-12-15).
import assert from 'node:assert/strict';
import { readOver, readingNow } from '../frontend/src/lib/indexWalk.js';

for (const state of ['ready', 'error', 'stopped', 'locked']) {
  assert.equal(readOver({ state }), true, state);
  assert.equal(readingNow({ state }), false, state);
}
// a read going on: its progress is live
const reading = { state: 'indexing', progress: { stage: 'indexer', done: 0, total: 0 } };
assert.equal(readOver(reading), false);
assert.equal(readingNow(reading), true);
assert.equal(readingNow({ state: 'stale' }), true, 'a stale set is about to be read');
// the bug: "indexing" with the start's error and no progress is not a read going on
const failed = { state: 'indexing', error: 'The Plan Indexer could not read the set (no recorded job). It tries again in a minute, or use Index again.', progress: null, indexer: { state: 'pending' } };
assert.equal(readOver(failed), true);
assert.equal(readingNow(failed), false);
assert.equal(readOver({ ...failed, state: 'stale' }), true);
// an error with live progress is a retry actually reading: it plays
assert.equal(readingNow({ ...failed, progress: { stage: 'indexer', done: 1, total: 4 } }), true);
// a set locked before sign-in: "indexing" with no progress while the Plan Indexer says locked and the free reader has read it
const lockedPass = { state: 'indexing', files_indexed: 0, progress: null, free_reading: { source: 'open_source_reader', state: 'ready' },
  indexer: { state: 'locked', title: 'Add Plan Indexer', signed_in: true } };
assert.equal(readOver(lockedPass), true);
assert.equal(readingNow(lockedPass), false);
for (const state of ['needs_card', 'needs_ok', 'stopped', 'error']) assert.equal(readOver({ ...lockedPass, indexer: { state } }), true, state);
// a pass just starting while the Plan Indexer could read (pending) is a read going on, even before its first progress
assert.equal(readingNow({ ...lockedPass, indexer: { state: 'pending' } }), true);
assert.equal(readingNow({ ...lockedPass, progress: { stage: 'indexer', done: 0, total: 0 } }), true);
// a poll blipping mid-read is not the end of it
for (const state of ['reconnecting', 'unavailable', '']) assert.equal(readOver({ state }), false, state);
assert.equal(readOver(null), false);
console.log('index walk read-over: ok');
