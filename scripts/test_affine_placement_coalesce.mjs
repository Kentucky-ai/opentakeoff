import assert from 'node:assert/strict';
import {placementMergeRadius,mergeProposals} from '../frontend/src/lib/symbolsweep.ts';
const box=(w,h)=>[[0,0,w,0,w],[w,0,w,h,h],[w,h,0,h,w],[0,h,0,0,h]];
const p=(x,y,score=1)=>({at:[x,y],score,xf:0,rotation:0,mirrored:false});
// Recorded manual Precise M1.0 peaks, two pairs on the same visible fixtures.
const peaks=[p(2035.1,806.3),p(2358.9,806.3),p(2313.7,1494.4),p(2475.7,1494.4),p(2306.7,1495.1,.933),p(1771.3,1912.9),p(1771.3,1919.9)];
assert.equal(mergeProposals(peaks,placementMergeRadius(box(54,58),2,true)).length,5);
assert.equal(mergeProposals([p(0,0),p(25,0)],placementMergeRadius(box(54,58),2,true)).length,2);
assert.equal(placementMergeRadius(box(200,2),2,true),6);
assert.equal(placementMergeRadius(box(54,58),2,false),6);
assert.equal(placementMergeRadius([],2,true),6);
console.log('Affine same-fixture peaks coalesce; adjacent distinct and thin fixtures survive.');
