import assert from 'node:assert/strict';
import { buildPickedStrokeIndex, pickedStrokeProposal } from '../frontend/src/lib/pickedStroke.js';
import { buildLineIndex, traceLine, committedTraceOrigin } from '../frontend/src/lib/linetrace/lineTrace.js';
import { SEG_CLIP, SEG_FILLONLY } from '../frontend/src/lib/oneclick.js';

const segs=[];
for(let i=0;i<12;i++) segs.push(i*6,0,i*6+60,60);
const meta=new Uint8Array(12).fill(32),seed=[66,30];
const original=traceLine(buildLineIndex(segs,meta),seed,{zoom:1,ppf:10});
assert(original.refusal,'Default trace must retain its hatch exclusions');
const picked=pickedStrokeProposal(buildPickedStrokeIndex(segs,meta),seed,1);
assert.equal(picked.partial,true);assert.equal(picked.segs.length,1);
assert(Math.abs(picked.length_px-Math.hypot(60,60))<1e-9);
assert.equal(picked.origin.reviewed,false);assert.equal(picked.origin.trace.selection,'picked_segment');
assert.equal(committedTraceOrigin(picked).reviewed,true);
assert.equal(committedTraceOrigin(picked).trace.seg_count,1);
for(const [bits,role] of [[SEG_CLIP,0],[SEG_FILLONLY,0],[0,2],[0,3],[0,6]]) {
  const index=buildPickedStrokeIndex([0,0,100,0],Uint8Array.of(bits),Uint8Array.of(role));
  assert(pickedStrokeProposal(index,[50,0]).refusal);
}
assert(pickedStrokeProposal(buildPickedStrokeIndex([0,0,0,0],Uint8Array.of(0)),[0,0]).refusal);
assert(pickedStrokeProposal(buildPickedStrokeIndex([0,0,100,0],Uint8Array.of(32)),[50,100]).refusal);
const clipped=pickedStrokeProposal(buildPickedStrokeIndex([-50,0,150,0],Uint8Array.of(32)),[50,0],1,{minX:0,minY:0,maxX:100,maxY:100});
assert.deepEqual(clipped.points,[[0,0],[100,0]]);assert.equal(clipped.length_px,100);assert.equal(clipped.origin.trace.clipped_to_sheet,true);
assert(pickedStrokeProposal(buildPickedStrokeIndex([0,0,100,0],Uint8Array.of(32)),[50,0],1,{minX:0,minY:0,maxX:Infinity,maxY:100}).refusal);
console.log('Picked-stroke review measures one explicit segment; automatic hatch exclusions, hidden/annotation/clip/fill exclusions and partial-review origin stay intact.');
