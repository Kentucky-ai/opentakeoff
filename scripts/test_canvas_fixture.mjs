import assert from 'node:assert/strict';
import { waitForCanvasSeed } from '../e2e/lib/canvasSeed.mjs';

let elapsed = 0, calls = 0;
// The UI can already say Saved while a delayed initial repair remains unstored.
await waitForCanvasSeed(async () => {
  calls++;
  return { annotations: { shapes: calls < 3 ? [{ id: 's1' }] : [{ id: 's1', gid: 'stored-group' }] } };
}, ['s1'], { now: () => elapsed, wait: async () => { elapsed += 100; } });
assert.equal(calls, 3, 'a resting UI status cannot replace persisted repair proof');
assert.equal(elapsed, 200);

elapsed = 0;
await assert.rejects(waitForCanvasSeed(async () => ({ annotations: { shapes: [{ id: 'other', gid: 'stored' }] } }),
  ['s1'], { timeoutMs: 200, now: () => elapsed, wait: async () => { elapsed += 100; } }), /not stored/);
console.log('PASS canvas fixture waits for the correct stored repair and fails closed on timeout');
