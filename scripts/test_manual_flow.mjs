import assert from 'node:assert/strict';
import {parsePlanLength} from '../frontend/src/lib/units.js';
import {closeDraftTarget,copyAnchor,duplicatePlacementCount} from '../frontend/src/lib/manualFlow.js';
import {buildSnapGrid,nearestSnap} from '../frontend/src/lib/geometry.js';
import {copyManualShape,placePhysicalCopies,manualMetrics} from '../frontend/src/lib/manualTakeoff.js';

const near=(a,b)=>assert(Math.abs(a-b)<1e-9,`${a} vs ${b}`);
for(const [raw,ft]of [["12'-6 1/2\"",12+6.5/12],["12′ 6½″",12+6.5/12],['24"',2],['3/4 in',.75/12],["7-4 3/8",7+4.375/12],["12.5",12.5]])near(parsePlanLength(raw),ft);
near(parsePlanLength('2.5 m','metric'),2.5/.3048);
for(const raw of ['12\'13','12\'6 trailing','6 1/0"','6 5/4"','6 1.5/2"','1/2','12 ft x 6 ft','Infinity','9'.repeat(400)+'ft'])assert(Number.isNaN(parsePlanLength(raw)),raw);
const points=[[100,100],[200,100],[200,200]],input={tool:'area',points,cursor:[103,104],scale:1};
assert.deepEqual(closeDraftTarget(input),points[0]);
assert(!closeDraftTarget({...input,cursor:[110,110]}));
assert(!closeDraftTarget({...input,scale:2}));
for(const patch of [{tool:'linear'},{points:points.slice(0,2)},{curve:true},{bowOpen:true}])assert(!closeDraftTarget({...input,...patch}));

// Snap results agree with an exhaustive distance oracle even past 40 points
// in a bucket and with a screen radius spanning several source-space cells.
const dense=Array.from({length:100},(_,i)=>[i/10,1]);dense.push([50,50],[60,52]);
const grid=buildSnapGrid([...dense,...dense],12);
assert.equal([...grid.map.values()].reduce((n,a)=>n+a.length,0),dense.length);
assert.deepEqual(nearestSnap(grid,9.9,1,.01),[9.9,1]);
for(const [x,y,r]of [[5,5,30],[25,25,40],[60,45,30],[0,0,200],[49,49,3]]){
 const expected=dense.filter(p=>Math.hypot(p[0]-x,p[1]-y)<r).sort((a,b)=>Math.hypot(a[0]-x,a[1]-y)-Math.hypot(b[0]-x,b[1]-y))[0]||null;
 assert.deepEqual(nearestSnap(grid,x,y,r),expected);
}

const source={w:1000,h:500,units_per_px:.1},destination={w:2000,h:1000,units_per_px:.025};
const room={id:'room',gid:'room-gid',sheet_id:'a',condition_id:'floor',measure_role:'floor_area',verts_norm:[[.1,.1],[.3,.1],[.3,.5],[.1,.5]],verts_norm_holes:[[[.12,.15],[.14,.15],[.14,.2],[.12,.2]]]};
const entries=[copyManualShape(room,source)],anchor=copyAnchor(entries);
assert.deepEqual(anchor,[.2,.3]);
assert.throws(()=>copyAnchor([...entries,{...entries[0],from:'another'}]),/one source sheet/);
const made=placePhysicalCopies(entries,'b',destination,{anchor,target:[.5,.5]});
near(manualMetrics(made[0],destination,.025,{},destination).area_sf,395);
near(manualMetrics(room,source,.1,{},source).area_sf,395);
assert.equal(duplicatePlacementCount(made,[]),0);
assert.equal(duplicatePlacementCount(made,[{...made[0],id:'fresh',gid:'new',computed:{area_sf:9999}}]),1);
assert.equal(duplicatePlacementCount(made,[{...made[0],condition_id:'other'}]),0);
assert.equal(duplicatePlacementCount(made,[{...made[0],verts_norm_holes:[]}]),0);
console.log('Architectural fractions, click closure, dense/multi-cell snapping, physical copy placement and duplicate protection passed.');

assert(Number.isNaN(parsePlanLength('Infinity','metric')));
