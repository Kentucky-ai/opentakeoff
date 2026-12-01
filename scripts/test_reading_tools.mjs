import assert from 'node:assert/strict';
import {compareTakeoffs} from '../frontend/src/lib/reading/compareTakeoffs.mjs';
const condition={id:'c1',finish_tag:'TEST',params:{depth_ft:1},buildup:[]};
const snapshot=(id,depth,pending=false)=>({id,name:id,payload:{conditions:[{...condition,params:{depth_ft:depth}}],shapes:[{
 id:'s1',sheet_id:'plan.pdf',condition_id:'c1',measure_role:'floor_area',computed:{area_sf:270},
 ...(pending?{origin:{method:'mcp_agent_v1',reviewed:false},proposed_ts:'fixture'}:{})}]}});
const volume=compareTakeoffs(snapshot('a',1),snapshot('b',2));
assert.equal(volume.changes[0].delta.floor_sf,0);assert.equal(volume.changes[0].typed_quantity_deltas[0].delta,10);
assert.equal(volume.changes[0].typed_quantity_deltas[0].unit,'cy');assert.equal(volume.changes[0].status,'changed');
const missingDepth=snapshot('c',0);missingDepth.payload.conditions[0].buildup=[{role:'finish',basis:'volume_cy',unit:'cy',coverage:1}];
const unknown=compareTakeoffs(missingDepth,snapshot('d',1));assert.equal(unknown.changes[0].typed_quantity_deltas[0].delta,null);
assert.equal(unknown.coverage.complete,false);
const proposals=compareTakeoffs(snapshot('a',1,true),snapshot('b',1,true));
assert.equal(proposals.changes[0].before.floor_sf,0);assert.equal(proposals.coverage.not_searched[0].reason,'pending_proposals');
console.log('reading tools: volume deltas, missing dimensions and pending-proposal exclusion passed');

const empty=snapshot('empty',1);empty.payload.conditions=[];empty.payload.shapes=[];
const removed=compareTakeoffs(snapshot('before',1),empty);
assert.equal(removed.changes[0].typed_quantity_deltas[0].delta,-10);
assert.equal(removed.changes[0].status,'removed');
const badDepth=snapshot('bad',true);badDepth.payload.conditions[0].buildup=[{basis:'volume_cy'}];
assert.equal(compareTakeoffs(badDepth,snapshot('valid',1)).changes[0].typed_quantity_deltas[0].delta,null);
