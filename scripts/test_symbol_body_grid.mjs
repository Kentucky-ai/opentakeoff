// Dense CAD linework must retain each nearby segment once, in discovery order.
import assert from 'node:assert/strict';
import {performance} from 'node:perf_hooks';
import {BodyGrid,EndpointGrid} from '../frontend/src/lib/symbolsweep.ts';
const grid=new BodyGrid([1,1,2,2,-3,-3,-2,-2],4);
assert.deepEqual(grid.near(0,0),[1,0]);
const reused=[];
assert.strictEqual(grid.near(.1,.1,reused),reused);
reused.splice(0,reused.length,999);
assert.deepEqual(grid.near(.2,.2,reused),[1,0], 'callers cannot poison cached neighborhoods');
// The spatial hash may conservatively return distant collision candidates.
for(let i=1;i<5000;i++)grid.near(i*8,0);
assert.deepEqual(grid.near(0,0),[1,0], 'cache eviction preserves discovery order');
const endpoints=new EndpointGrid([1,1,2,2,-3,-3,-2,-2],2),scratchEndpoints=[];
const first=endpoints.near(0,0,scratchEndpoints).slice();
scratchEndpoints.length=0;
assert.deepEqual(endpoints.near(.1,.1,scratchEndpoints),first);
for(let i=1;i<5000;i++)endpoints.near(i*8,0,scratchEndpoints);
assert.deepEqual(endpoints.near(0,0,scratchEndpoints),first);
assert.deepEqual(grid.near(100,100),[]);
assert.deepEqual(grid.near(0,0),[1,0]);
const n=6000,segs=[];
for(let i=0;i<n;i++)segs.push(-2,-2,6,6);
const dense=new BodyGrid(segs,4),expected=Array.from({length:n},(_,i)=>i),scratch=[];
const start=performance.now();
for(let i=0;i<30;i++)assert.deepEqual(dense.near(0,0,scratch),expected);
console.log(JSON.stringify({dense_segments:n,queries:30,milliseconds:Math.round(performance.now()-start)}));
