// Regression: opening the canvas must not write the annotations doc (it bumped `rev` on every open
// and 409'd a second seat editing the same plan). lib/autosaveGate.js is the decision; the wiring
// asserts below pin that the canvas actually consults it.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { contentSig, createSaveGate } from '../frontend/src/lib/autosaveGate.js';
import { diffAnnotations, applyCanvasOps } from '../frontend/src/lib/canvasOps.js';

const server = {
  schema: 'spline.takeoff_canvas.v1', project_id: 'p1', rev: 28,
  units: 'imperial', sheets: [{ sheet_id: 'a.pdf#1', units_per_px: 0.1 }],
  conditions: [{ id: 'c1', finish_tag: 'CPT-1', color: '#c33' }],
  shapes: [{ id: 's1', verts_norm: [[0, 0], [1, 0], [1, 1]], computed: { area_sf: 12.5 } }],
  markups: [], sheet_tabs: ['a.pdf#1'], sheet_levels: {},
  session: { id: 'ses_old', started_ts: 'then', last_canvas_put_ts: 'then' },
  agent_correction_history: [{ id: 'x' }],
};
// what buildPayload sends right after hydration: same content, new session, base_rev, other key order
const reopened = {
  sheet_levels: {}, sheet_tabs: ['a.pdf#1'], markups: [],
  shapes: [{ computed: { area_sf: 12.5 }, verts_norm: [[0, 0], [1, 0], [1, 1]], id: 's1' }],
  conditions: [{ color: '#c33', finish_tag: 'CPT-1', id: 'c1' }],
  sheets: [{ units_per_px: 0.1, sheet_id: 'a.pdf#1' }], units: 'imperial',
  session: { id: 'ses_new', started_ts: 'now', client: 'spline-canvas/2' }, base_rev: 28,
};

const g = createSaveGate();
assert.equal(g.unchanged(reopened), false, 'nothing known yet (not hydrated): never skip');
g.adopt(server);
assert.equal(g.unchanged(reopened), true, 'a re-opened, unedited doc is not a write');
assert.equal(contentSig(server), contentSig({ ...reopened, rev: 99, schema: 'x', project_id: 'y' }), 'rev/schema/project_id/session/base_rev never count');

// a real edit writes
const edited = { ...reopened, shapes: [...reopened.shapes, { id: 's2', verts_norm: [[0, 0]], computed: {} }] };
assert.equal(g.unchanged(edited), false, 'a drawn shape is a change');
assert.equal(g.unchanged({ ...reopened, conditions: [{ ...reopened.conditions[0], color: '#000' }] }), false, 'a condition edit is a change');
assert.equal(g.unchanged({ ...reopened, scale_reads: [{ a: 1 }] }), false, 'a newly added key is a change');
assert.equal(g.unchanged({ ...reopened, markups: [{ id: 'm1' }] }), false, 'a markup is a change');
const noShapes = { ...reopened }; delete noShapes.shapes;
assert.equal(g.unchanged(noShapes), false, 'deleting the last shape (key gone) is a change');

// after a save lands, THAT payload is the baseline
g.begin(); g.saved(edited); g.end();
assert.equal(g.unchanged(edited), true, 'the saved copy is the new baseline');
assert.equal(g.unchanged(reopened), false, 'undoing back to the old copy is a change vs what the server now holds');

// a PUT in the air: never skip, the in-flight state may land after the one we hold now
g.begin();
assert.equal(g.unchanged(edited), false, 'while a save is in flight nothing is skipped');
g.end();
assert.equal(g.unchanged(edited), true);

// switching project drops what we knew
g.adopt(null);
assert.equal(g.unchanged(edited), false);

// A change received from another seat advances the baseline: the document the canvas rebuilds from it is
// not an edit, so it is not written back (the push/poll echo), while an edit on top of it still is.
{
  const gate = createSaveGate();
  gate.adopt(server);
  const pushed = { ...server, rev: 29, shapes: [...server.shapes, { id: 's2', verts_norm: [[0, 0], [1, 1], [0, 1]] }] };
  const rebuilt = { ...reopened, shapes: [...reopened.shapes, { id: 's2', verts_norm: [[0, 0], [1, 1], [0, 1]] }] };
  assert.equal(gate.unchanged(rebuilt), false, 'before the baseline advances the received shape reads as an unsaved edit');
  gate.advance(pushed);
  assert.equal(gate.unchanged(rebuilt), true, 'after the push the rebuilt state diffs to nothing');
  assert.equal(gate.unchanged({ ...rebuilt, units: 'metric' }), false, 'an edit made on top of the push still saves');
  // a save built before the push is dropped, not diffed against the new baseline
  const e = gate.epoch(); gate.advance(pushed);
  assert.notEqual(gate.epoch(), e, 'every adoption moves the epoch');
  const e2 = gate.epoch(); gate.saved(rebuilt);
  assert.equal(gate.epoch(), e2, 'our own landed save does not');
}
// Collab mode: the canvas diffs against the intent doc, which a push sets to the received document; the same
// state rebuilt from it yields no ops, and a stale payload (built before the push) would read as a delete.
{
  const intent = applyCanvasOps({ shapes: [{ id: 's1', sheet_id: 'a' }] }, [{ kind: 'shape', id: 's2', op: 'create', after: { id: 's2', sheet_id: 'a' }, order_key: 'a1' }], { 'shape:s1': 'a0' });
  assert.deepEqual(diffAnnotations(intent, { shapes: [{ id: 's1', sheet_id: 'a' }, { id: 's2', sheet_id: 'a' }] }), [], 'received state diffs to nothing');
  assert.deepEqual(diffAnnotations(intent, { shapes: [{ id: 's1', sheet_id: 'a' }] }).map((o) => o.op), ['delete'], 'a payload built before the push would delete it: it must be dropped');
}

// wiring: the autosave effect consults the gate and the hydrate adopts the doc
const src = fs.readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'utf8');
// the SERVER's copy: a tail save taken over from a canvas that was left (offline) is folded into what hydrates as
// unsaved work, so adopting the merged doc would read it as already saved and never write it
assert.match(src, /saveGateRef\.current\.adopt\(server\)/, 'hydration adopts the loaded (server) doc');
// leaving the canvas: the tail flush waits for the save in the air, retries, and a re-opened canvas takes it over
assert.match(src, /inflightSaveRef\.current = \{ payload, promise \}/, 'the save in the air is known to the unmount flush');
assert.match(src, /inflight: inflightSaveRef\.current, revRef: serverRevRef, ownRef: ownAdvanceRef/, 'the unmount flush waits for it');
assert.match(src, /const tail = await takeOverTail|takeOverTail\(id\)\.then/, 'a re-opened canvas takes over a tail save that has not landed');
assert.match(src, /r\.ann_rev_from === serverRevRef\.current\) serverRevRef\.current = r\.ann_rev/, 'a send adopts the rev its stamp wrote (no 409 on the next save)');
assert.match(src, /saveGateRef\.current\.unchanged\(payload\)/, 'autosave asks the gate before writing');
assert.match(src, /saveGateRef\.current\.saved\(payload\)/, 'a landed save moves the baseline');
assert.match(src, /saveGateRef\.current\.advance\(server\)/, 'a poll/409 merge advances the baseline');
assert.match(src, /saveGateRef\.current\.advance\(next\)/, 'a pushed document advances the baseline');
assert.match(src, /saveGateRef\.current\.epoch\(\) !== epoch/, 'a save built before an adoption is dropped');
// owed is now what THIS canvas sends (collab: this person's own unsent conditions); a teammate's unsent work is
// `others` (a calm note, never "Saving…"). A read-only seat still has neither.
// a pending delete or undone delete is owed too (bug 79: Undo after a priced delete read "In estimate ✓" over no lines)
assert.match(src, /owed: readOnly \? 0 : ownedOwed \+ pendingRemovals, others: readOnly \? 0 : dirtyConds\.size - ownedOwed/, 'a read-only seat never reads Saving…');
assert.match(src, /const ownedOwed = collabModeRef\.current \? ownedConditionIds\(dirtyConds, ownConds\)\.size : dirtyConds\.size;/, 'collab: Saving… is only this person\'s own work');
assert.match(src, /if \(!roleKnownRef\.current\) return;/, 'no autosave before the seat role is known');
console.log('autosave gate: all green');
