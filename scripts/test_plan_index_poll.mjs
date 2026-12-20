import assert from 'node:assert/strict';
import {pollPlanIndex} from '../frontend/src/lib/planIndexPoll.js';

// A fake server: a settled 300-sheet set; the full summary carries the sheet list, the light one does not.
let state = {state: 'ready', files: [{sha256: 'a', indexed: true, pages: 300}], pages_total: 300};
const calls = [];
const api = {planIndex: async (id, sheets) => { calls.push(sheets); return sheets ? {...state, sheets: Array(300).fill({sheet_id: 'A'})} : {...state}; }};

let out = await pollPlanIndex(api, 'p', true, null);
assert.ok(out.index.sheets.length === 300, 'first poll is the full summary');
assert.deepEqual(calls, [true]);
// Idle ready ticks download only the small summary, report no change, and back off to once a minute.
const delays = [];
for (let i = 0; i < 5; i++) {
  out = await pollPlanIndex(api, 'p', true, out.memo);
  assert.equal(out.index, null);
  delays.push(out.delay);
}
assert.deepEqual(delays, [20000, 40000, 60000, 60000, 60000], 'a settled set backs off to 60 s');
assert.deepEqual(calls, [true, false, false, false, false, false], 'no full list re-downloaded while nothing changed');
// Another seat uploads a PDF: the small summary changes, so the full one is fetched again.
state = {...state, files: [...state.files, {sha256: 'b', indexed: false, pages: 0}], state: 'indexing'};
out = await pollPlanIndex(api, 'p', true, out.memo);
assert.equal(out.index.state, 'indexing');
assert.equal(out.delay, 2500);
assert.deepEqual(calls.slice(-2), [false, true]);
// While indexing, every tick is the full summary (progress and sheet labels), as before.
out = await pollPlanIndex(api, 'p', true, out.memo);
assert.equal(calls.at(-1), true);
assert.equal(calls.length, 9);
// Settling again starts the backoff over at 10 s.
state = {...state, state: 'ready', files: state.files.map(f => ({...f, indexed: true}))};
out = await pollPlanIndex(api, 'p', true, out.memo);
assert.equal(out.index.state, 'ready');
assert.equal(out.delay, 10000);
// The project page asks for the small summary only: once in full, then only changes, with the same backoff.
const n = calls.length;
let light = await pollPlanIndex(api, 'p', false, null);
assert.ok(light.index);
light = await pollPlanIndex(api, 'p', false, light.memo);
assert.equal(light.index, null);
assert.equal(light.delay, 20000);
state = {...state, pages_total: 301};
light = await pollPlanIndex(api, 'p', false, light.memo);
assert.equal(light.index.pages_total, 301);
assert.equal(light.delay, 10000);
assert.deepEqual(calls.slice(n), [false, false, false], 'the project page never asks for the sheet list');
{ // read, search still finishing (the early result): asked again every 2.5 s, not backed off, until the search is in
  let st = {state: 'ready', search: 'indexing', files: [], pages_total: 11};
  const api2 = {planIndex: async () => ({...st})};
  let o = await pollPlanIndex(api2, 'p', false, null);
  assert.equal(o.delay, 2500);
  o = await pollPlanIndex(api2, 'p', false, o.memo);
  assert.equal(o.index, null); assert.equal(o.delay, 2500, 'unchanged but finishing: not backed off');
  st = {state: 'ready', files: [], pages_total: 11};
  o = await pollPlanIndex(api2, 'p', false, o.memo);
  assert.equal(o.index.search, undefined); assert.equal(o.delay, 10000, 'the search is in: settled as before');
}
console.log('plan index poll: idle ticks stay small and back off, changes refetch the full list');
