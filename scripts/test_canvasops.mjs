import assert from 'node:assert/strict';
import { diffAnnotations, applyCanvasOps, sameCanvasValue } from '../frontend/src/lib/canvasOps.js';

const before = { schema: 'canvas/1', project_id: 'p1', rev: 8, shapes: [{ id: 's1', verts_norm: [[0, 0], [1, 1]], label: 'Entry', origin: { reviewed: true } }, { id: 's2', area_sf: 20 }],
  conditions: [{ id: 'c1', name: 'Floor', buildup: [{ key: 'b1', qty: 1 }], roll_setup_revision: 'server-1' }], sheets: [{ sheet_id: 'A101', units_per_px: 1 }], markups: [], approvals: [], units: 'imperial', sheet_levels: { A101: 'Ground' } };
const desired = structuredClone(before);
desired.rev = 99; desired.base_rev = 8; desired.shapes[0].label = 'Lobby'; desired.conditions[0].buildup[0].qty = 2;
desired.conditions[0].roll_setup_revision = 'forged'; desired.units = 'metric'; desired.sheet_levels.A101 = 'First';
const changes = diffAnnotations(before, desired);
assert.deepEqual(changes.find(op=>op.kind==='shape'), {kind:'shape',id:'s1',op:'update',fields:{label:'Lobby'}});
assert.deepEqual(changes.find(op=>op.kind==='condition').fields,{buildup:[{key:'b1',qty:2}]});
assert.ok(!changes.some(op=>['rev','base_rev'].includes(op.id)));
const keys = { 'shape:s1': 'a0V', 'shape:s2': 'a1V', 'condition:c1': 'a0V', 'sheet:A101': 'a0V' };
const events = changes.map((change,index)=>({...change,seq:index+1,after:change.fields||null}));
const applied = applyCanvasOps(before, events, {...keys});
assert.equal(applied.shapes[0].label,'Lobby'); assert.equal(applied.shapes[1].area_sf,20);
assert.equal(applied.conditions[0].buildup[0].qty,2); assert.equal(applied.conditions[0].roll_setup_revision,'server-1');
assert.equal(applied.units,'metric'); assert.equal(applied.sheet_levels.A101,'First');
assert.deepEqual(before.shapes[0].verts_norm, [[0,0],[1,1]]); assert.equal(before.shapes[0].label,'Entry');
assert.deepEqual(diffAnnotations(applied,{...applied,base_rev:9}),[]);

const edited = structuredClone(before); delete edited.shapes[0].origin; edited.shapes.pop(); edited.shapes.push({id:'s3',area_sf:30}); delete edited.sheet_levels.A101; delete edited.units;
const ops = diffAnnotations(before,edited);
const packets = ops.map(change=>({...change,after:change.op==='delete'?null:{...change.fields,...(change.unset?.length?{__unset_fields:change.unset}: {})}}));
const next = applyCanvasOps(before,packets,{...keys});
assert.equal(next.shapes.find(row=>row.id==='s1').origin,undefined);
assert.equal(next.shapes.find(row=>row.id==='s2'),undefined); assert.equal(next.shapes.find(row=>row.id==='s3').area_sf,30);
assert.equal(next.units,undefined); assert.deepEqual(next.sheet_levels,{});
assert.deepEqual(applyCanvasOps(next,packets,{...keys}),next); // duplicate delivery is harmless even before channel filtering

// The condition list is the order a person sets (the rail): a reorder moves rows. A canvas's local array of shapes is
// in whatever order it learned them, never a person's choice: a different order is no write (2026-11-01, ~145 shape
// moves in the drawer's name per new shape).
const twoConds = structuredClone(before); twoConds.conditions.push({ id: 'c2', name: 'Base' });
const reversed = structuredClone(twoConds); reversed.conditions.reverse();
const moves = diffAnnotations(twoConds,reversed);
assert.equal(moves.length,2); assert.ok(moves.every(change=>change.op==='move'));
assert.deepEqual(applyCanvasOps(twoConds,moves.map(change=>({...change,after:{order_key:change.order_key}})),{...keys,'condition:c2':'a1V'}).conditions.map(row=>row.id),['c2','c1']);
const shuffled = structuredClone(before); shuffled.shapes.reverse();
assert.deepEqual(diffAnnotations(before,shuffled),[], 'shape array order is not an edit');
assert.deepEqual(applyCanvasOps(before,[{kind:'addon',id:'a',op:'create',after:{qty:3}}],{...keys}),before);
assert.throws(()=>applyCanvasOps(before,[{kind:'shape',id:'s1',op:'update',after:{'__proto__.polluted':true}}],{...keys}));
assert.equal({}.polluted,undefined);
console.log('Canvas ops: minimal field patches, create/delete/unset, immutable input, replay, order and protected fields passed');

assert.equal(sameCanvasValue({a:1,b:[{qty:3,name:"Finish"}]},{b:[{name:"Finish",qty:3}],a:1}),true);
assert.deepEqual(diffAnnotations({conditions:[{id:"c1",buildup:[{key:"b1",qty:3}]}]}, {conditions:[{buildup:[{qty:3,key:"b1"}],id:"c1"}]}),[]);

const tied={shapes:[{id:"a"},{id:"A"},{id:"😀"},{id:""}]};
assert.deepEqual(applyCanvasOps(tied,[],{"shape:a":"V","shape:A":"V","shape:😀":"V","shape:":"V"}).shapes.map(row=>row.id),["A","a","","😀"]);

// Reopening a live (Postgres) canvas must diff to NO ops. A snapshot carries server-owned ledgers the canvas
// never builds (`_agent_receipts`, proposal idempotency receipts); read as "absent from the payload" they became
// `delete _agent_receipts` plus a session stamp on every unedited open, and wiped the ledger on a real edit.
{
  const snapshot = { units: "imperial", shapes: [{ id: "s1", kind: "area" }], conditions: [], sheet_levels: {},
    _agent_receipts: { "op-1": { owner: "x", request_hash: "h", result: { ok: true } } },
    session: { id: "ses_old", started_ts: "then" }, rev: 3, schema: "s", project_id: "p" };
  const reopened = { units: "imperial", shapes: [{ id: "s1", kind: "area" }], conditions: [], sheet_levels: {},
    session: { id: "ses_new", started_ts: "now", client: "spline-canvas/2" }, base_rev: 3 };
  assert.deepEqual(diffAnnotations(snapshot, reopened), [], "an unedited reopen is no write of any kind");
  const edited = diffAnnotations(snapshot, { ...reopened, shapes: [...reopened.shapes, { id: "s2", kind: "area" }] });
  assert.deepEqual(edited.map((change) => `${change.kind}:${change.id}:${change.op}`), ["shape:s2:create"], "a real edit still writes — only itself: the session stamp is per-canvas, never shared state (2026-11-01) — and never touches the ledger");
  assert.ok(!edited.some((change) => change.id === "_agent_receipts"));
  assert.deepEqual(diffAnnotations(snapshot, { ...reopened, _agent_receipts: {} }), [], "a client value for a server ledger is ignored, not written");
}
