// The Schedules dock appears live once the Plan Indexer has read the set (lib/schedulesDock.js). Timed run 2026-12-15: it
// stayed away until a page reload. The account view (GET /api/ka/account) is asked once per page load; an answer taken
// while the account check failed for a moment said "no Plan Indexer" and stood, and the summary's raw "locked" (the same
// blink) hid the dock while the platform was still reading the set.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { accountRecheckDue, schedulesDockOn } from '../frontend/src/lib/schedulesDock.js';

const has = { loaded: true, features: { plan_indexer: true } };
const hasNot = { loaded: true, features: { plan_indexer: false } };
const reading = { state: 'indexing', files_indexed: 0, progress: { stage: 'indexer', done: 0, total: 0 }, indexer: { state: 'pending', job: 'job_1' } };
const blink = { state: 'locked', files_indexed: 0, locked: { code: 'paid_feature_locked' }, indexer: { state: 'pending', job: 'job_1' } };
const read = { state: 'ready', files_indexed: 1, indexer: { state: 'ready' }, graph: { tables: 1 } };
const noIndexer = { state: 'locked', files_indexed: 0, locked: { code: 'paid_feature_locked' }, indexer: { state: 'locked' } };

// the dock: while it reads, once it is read; never without the Plan Indexer
assert.equal(schedulesDockOn(has, reading), true);
assert.equal(schedulesDockOn(has, blink), true, 'the platform is reading the set: the dock stays');
assert.equal(schedulesDockOn(has, read), true);
assert.equal(schedulesDockOn(has, noIndexer), false);
assert.equal(schedulesDockOn(has, { ...noIndexer, locked: { code: 'cost_ok_required' }, indexer: { state: 'needs_ok' } }), false);
assert.equal(schedulesDockOn(has, { state: 'stale', files_indexed: 0 }), false, 'nothing read yet, no pass running');
assert.equal(schedulesDockOn(hasNot, read), false, 'the account view gates it');
assert.equal(schedulesDockOn(has, null), false);

// the account is asked again when the read ends, so a stale "no Plan Indexer" does not keep the dock away
assert.equal(accountRecheckDue(reading, read, hasNot), true, 'indexing -> ready');
assert.equal(accountRecheckDue(reading, read, has), true, 'asked on the transition whatever the view says');
assert.equal(accountRecheckDue({ state: 'stale', files_indexed: 0 }, read, has), true, 'stale -> ready');
assert.equal(accountRecheckDue(blink, read, hasNot), true, 'read on the platform through the blink -> ready');
// the set shows the Plan Indexer's read while the view says the company has none (the read ended before this page saw it)
assert.equal(accountRecheckDue({ ...read, files_indexed: 0, state: 'error' }, read, hasNot), true);
// not on every poll, not for nothing
assert.equal(accountRecheckDue(read, { ...read }, hasNot), false, 'no change: not asked again');
assert.equal(accountRecheckDue(reading, { ...reading, progress: { stage: 'indexer', done: 1, total: 2 } }, has), false);
assert.equal(accountRecheckDue(reading, noIndexer, hasNot), false, 'a refusal is not a finished read');
assert.equal(accountRecheckDue(null, null, has), false);

// the canvas uses them: the dock from schedulesDockOn, the account asked again (refreshNow) on accountRecheckDue
const canvas = fs.readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'latin1');
assert.ok(canvas.includes('const schedulesOn = schedulesDockOn(kaView, planIndex);'));
assert.ok(/accountRecheckDue\(prev, planIndex, kaView\)\) refreshNow\(\)/.test(canvas));
console.log('schedules dock live: ok');
