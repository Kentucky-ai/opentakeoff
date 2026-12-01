import assert from 'node:assert/strict';
import { computeShapeMetrics } from '../frontend/src/lib/shapeMetrics.js';
import { reconcileTransitions } from '../frontend/src/lib/derivedTransitions.js';
import { applyShapeCommand } from '../frontend/src/lib/shapeCommands.js';
import { parseSchedule } from '../frontend/src/lib/scheduleParse.js';

const conds=[{id:'a',finish_tag:'A'},{id:'b',finish_tag:'B'},{id:'t',finish_tag:'T',flooring_type:'transition'}];
const floors=[{id:'left',condition_id:'a',sheet_id:'sheet',verts_norm:[[0,0],[.5,0],[.5,1],[0,1]],computed:{area_sf:50}},
  {id:'right',condition_id:'b',sheet_id:'sheet',verts_norm:[[.5,0],[1,0],[1,1],[.5,1]],computed:{area_sf:50}}];
const geo={sheet:{w:10,h:10,upp:1}};
let changes=reconcileTransitions(floors,conds,geo,{targetId:'t',sheetId:'sheet'});
assert.equal(changes.upserts.length,1);assert.equal(changes.upserts[0].computed.perimeter_lf,10);
let initial=applyShapeCommand(floors,{type:'derived',...changes});
assert.deepEqual(reconcileTransitions(initial.shapes,conds,geo),{upserts:[],removeIds:[],held:[]});
const edit={type:'geom',targets:[{id:'right',verts_norm:[[.5,0],[1,0],[1,.6],[.5,.6]],computed:{area_sf:30}}]};
const moved=applyShapeCommand(initial.shapes,edit);
changes=reconcileTransitions(moved.shapes,conds,geo);
assert.equal(changes.upserts[0].id,initial.shapes[2].id);assert.equal(changes.upserts[0].computed.perimeter_lf,6);
const deps=applyShapeCommand(moved.shapes,{type:'derived',...changes});
const inverse={type:'derived',restore:true,commands:[deps.inverse,moved.inverse]};
assert.deepEqual(applyShapeCommand(deps.shapes,inverse).shapes,initial.shapes,'one undo restores source and linked quantity');
const extra={id:'unrelated',sheet_id:'sheet',condition_id:'a',measure_role:'count',verts_norm:[[.1,.1]],computed:{count:1}};
assert(applyShapeCommand([...deps.shapes,extra],inverse).shapes.includes(extra),'undo preserves another writer\'s addition');
const deleted=applyShapeCommand(initial.shapes,{type:'delete',ids:['left']});
assert.deepEqual(reconcileTransitions(deleted.shapes,conds,geo).removeIds,[initial.shapes[2].id]);
const legacy={...initial.shapes[2],origin:{method:'derive_transitions_v1',reviewed:true}};
changes=reconcileTransitions([...floors,legacy,{...legacy,id:'duplicate'}],conds,geo,{targetId:'t',sheetId:'sheet'});
assert.equal(changes.upserts[0].id,legacy.id);assert.deepEqual(changes.removeIds,['duplicate']);

const wall={id:'wall',condition_id:'tile',sheet_id:'sheet',measure_role:'surface_area',height_ft:8,verts_norm:[[0,0],[1,0]],wall:{openings:[
  {id:'door',kind:'door',u_ft:2,width_ft:3,sill_ft:0,head_ft:7},
  {id:'overlap',kind:'door',u_ft:3,width_ft:2,sill_ft:0,head_ft:7}]}};
const tile={id:'tile',flooring_type:'ceramic'};
assert.deepEqual(computeShapeMetrics(wall,{w:20,h:10},1,tile),{area_sf:139,gross_area_sf:160,deduction_sf:21,perimeter_lf:20});
const old={...wall,computed:{area_sf:139}};
const cleared=applyShapeCommand([old],{type:'wall',rows:[{id:'wall',computed:{area_sf:160}}]});
assert.deepEqual(applyShapeCommand(cleared.shapes,cleared.inverse).shapes,[old]);

const tokens=[['FLOORING SCHEDULE',0,0],['TAG',0,20],['MANUFACTURER',80,20],['PRODUCT DESCRIPTION',200,20],['REMARKS',400,20],
  ['EPX-1',0,40],['Fictional manufacturer',80,40],['Epoxy coating',200,40],['Finish specification',200,54]].map(([str,x,y])=>({str,x,y,h:10}));
const parsed=parseSchedule(tokens);assert.equal(parsed.length,1);assert.equal(parsed[0].finish_tag,'EPX-1');
assert.equal(parsed[0].description,'Epoxy coating Finish specification');assert.equal(parsed[0].category,'floor');
console.log('Manual assistance: linked identity/edit/delete/atomic undo, overlapping openings, and TAG schedules passed.');

const {roomEvidence,coincidentCount,containedCutout}=await import('../frontend/src/lib/manualAssistance.js');
const boundary=[[0,0],[20,0],[20,20],[0,20]];
const marks=[{str:'OFFICE',x:3,y:4,w:5,h:2},{str:'161',x:4,y:7,w:2,h:2},{str:'98 SF',x:4,y:10,w:4,h:2}];
assert.deepEqual(roomEvidence(marks,boundary,79.61),{label:'OFFICE 161',printedSf:98,difference:100*(79.61-98)/98,mismatch:true,referenceSource:'Nearby plan label',spansRooms:false,roomCount:1});
assert.equal(roomEvidence([...marks,{str:'50 SF',x:12,y:10,w:4,h:2}],boundary,79).printedSf,null,'ambiguous labels never choose an arbitrary reference');
assert(containedCutout([[2,2],[4,2],[4,4],[2,4]],boundary));
assert(!containedCutout([[2,2],[4,2],[4,4],[2,4]],boundary,[[[3,3],[5,3],[5,5],[3,5]]]),'overlapping deductions refused');
assert(!containedCutout([[1,1],[9,1],[9,8],[1,8]],[[0,0],[10,0],[10,10],[6,10],[6,3],[4,3],[4,10],[0,10]]),'rectangle crossing a concave recess refused');
assert(coincidentCount([extra],'sheet','a',[1,1],{w:10,h:10},.1));
const replay={type:'derived',commands:[edit],...reconcileTransitions(moved.shapes,conds,geo)};
const applied=applyShapeCommand(initial.shapes,replay);
assert.deepEqual(applyShapeCommand(applyShapeCommand(applied.shapes,applied.inverse).shapes,replay).shapes,applied.shapes,'redo restores source and dependent together');
console.log('Cursor evidence, ambiguous labels, cutout containment/overlap, duplicate markers and atomic redo passed.');

const {copyManualShape,placePhysicalCopies,manualMetrics}=await import('../frontend/src/lib/manualTakeoff.js');
const srcFrame={w:1000,h:500,units_per_px:.1},destFrame={w:500,h:1000,units_per_px:.2};
const room={id:'room',gid:'source-room',sheet_id:'source',condition_id:'a',measure_role:'floor_area',verts_norm:[[.1,.1],[.3,.1],[.3,.4],[.1,.4]],
 verts_norm_holes:[[[.15,.2],[.2,.2],[.2,.3],[.15,.3]]]};
const copied=copyManualShape(room,srcFrame),placed=placePhysicalCopies([copied],'destination',destFrame)[0];
assert.deepEqual(manualMetrics(placed,destFrame,.2,{},destFrame),manualMetrics(room,srcFrame,.1,{},srcFrame),'different dimensions and scales preserve physical area/perimeter and holes');
assert.equal(manualMetrics(placed,destFrame,.2,{},destFrame).area_sf,275,'20 by 15 ft, minus a 5 by 5 ft hole');
assert.equal(manualMetrics(placed,destFrame,.2,{},destFrame).perimeter_lf,90,'70 ft outside plus 20 ft hole boundary');
assert(!Object.hasOwn(placed,'copy_frame')&&!Object.hasOwn(placed,'from'),'clipboard context is never stored as source geometry');
const run={...wall,id:'run',sheet_id:'source',condition_id:'tile',verts_norm:[[.1,.6],[.3,.6]]};
const batch=placePhysicalCopies([copied,copyManualShape(run,srcFrame)],'destination',destFrame,{target:[.5,.5]});
assert.deepEqual(batch[1].wall,run.wall);assert.equal(batch[1].height_ft,8);
assert.deepEqual(manualMetrics(batch[1],destFrame,.2,tile,destFrame),manualMetrics(run,srcFrame,.1,tile,srcFrame),'copied wall openings preserve actual net SF');
const stair=copyManualShape({...room,stair:{kind:'landing',tread_depth_in:12}},srcFrame);
assert.deepEqual(placePhysicalCopies([stair],'destination',destFrame)[0].stair,stair.stair);
assert.throws(()=>placePhysicalCopies([copied],'destination',{w:10,h:10,units_per_px:.001}),/larger than this sheet/);
assert.throws(()=>placePhysicalCopies([copied],'destination',destFrame,{target:[0,0]}),/entire copied/);
assert.throws(()=>placePhysicalCopies([copied],'destination',{w:500,h:1000}),/scale/i);
const noScaleCount=copyManualShape({...extra,sheet_id:'source'},{w:100,h:100});
assert.equal(placePhysicalCopies([noScaleCount],'destination',{w:100,h:100})[0].measure_role,'count');
console.log('Physical copy: different sheet frames/scales, holes, wall openings, stairs, count-without-scale and atomic refusal passed.');

const {extractTextMarks}=await import('../frontend/src/lib/sheets.js');
const mark=extractTextMarks({items:[{str:'DOOR',transform:[0,10,-10,0,20,30],width:30,height:10}]},{transform:[1,0,0,-1,0,100]});
assert.deepEqual(mark,[{str:'DOOR',x:10,y:70,w:10,h:30}],'rotated text uses its actual enclosure, never horizontal advance');
const {buildLineIndex,traceLine}=await import('../frontend/src/lib/linetrace/lineTrace.js');
const paths=[];for(let k=0;k<12;k++)paths.push(0,10+k*6,200,10+k*6);paths.push(20,0,25,5);
const meta=new Uint8Array(paths.length/4).fill(16),index=buildLineIndex(paths,meta);
const trace=traceLine(index,[20,40],{zoom:.25,ppf:10});
assert(trace.refusal&&trace.blockedInk,'a farther eligible line cannot steal a click on excluded hatch ink');
console.log('Rotated text and exact source-ink refusal passed.');

const {roomScheduleReferences}=await import('../frontend/src/lib/manualAssistance.js');
const schedule=[['ROOM',100,10,20],['#',108,20,4],['ROOM',300,10,20],['AREA',300,20,20],
 ['161',102,40,16],['98 SF',294,40,32],['162',102,60,16],['140 SF',294,60,32],['163',102,80,16],['192 SF',294,80,32],
 // Occupancy factors in a neighboring column cannot become the room area.
 ['150 SF',250,40,32],['150 SF',250,60,32],['150 SF',250,80,32]].map(([str,x,y,w])=>({str,x,y,w,h:8}));
assert.deepEqual([...roomScheduleReferences(schedule)],[['161',98],['162',140],['163',192]]);
const coded=[...schedule,{str:'161',x:4,y:7,w:2,h:2},{str:'162',x:14,y:7,w:2,h:2}];
const leak=roomEvidence(coded,boundary,238,[5,6]);
assert.equal(leak.printedSf,98);assert.equal(leak.referenceSource,'Room schedule');assert(leak.spansRooms&&leak.mismatch,'a leak crossing room IDs stays visibly flagged, even with no area labels on the floor plan');
console.log('Room schedule evidence and multiple-room boundary warnings passed.');

const corridor=[[0,0],[20,0],[20,5],[5,5],[5,20],[0,20]];
const corridorEvidence=roomEvidence([{str:'175 SF',x:0,y:3,w:4,h:2},{str:'50 SF',x:10,y:12,w:4,h:2}],corridor,175);
assert.equal(corridorEvidence.printedSf,175);assert.equal(corridorEvidence.spansRooms,false,'room labels in a concave corridor bounding box are outside its actual floor');

assert.equal(roomEvidence(coded,boundary,238,[15,6]).printedSf,140,'moving within the same ambiguous outline refreshes the room reference at the new pointer');
