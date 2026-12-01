import assert from 'node:assert/strict';
import {exactGeometry,translateGeometry,mirrorGeometry,clampMove,planErase} from '../frontend/src/lib/manualEditing.js';
import {manualMetrics,validateManualGeometry} from '../frontend/src/lib/manualTakeoff.js';
import {applyShapeCommand,geomSnapshot} from '../frontend/src/lib/shapeCommands.js';
const near=(a,b)=>assert(Math.abs(a-b)<1e-8,`${a} vs ${b}`),frame={w:1000,h:500,units_per_px:.1};
const rect=exactGeometry({points:[[.2,.2]],dims:frame,calibration:frame,length:20,width:10,angle:30,rectangle:true});
const m=manualMetrics({measure_role:'floor_area',verts_norm:rect},frame,.1,{},frame);near(m.area_sf,200);near(m.perimeter_lf,60);
const p=rect.map(([x,y])=>[x*100,y*50]),u=[p[1][0]-p[0][0],p[1][1]-p[0][1]],v=[p[3][0]-p[0][0],p[3][1]-p[0][1]];near(u[0]*v[0]+u[1]*v[1],0);near(Math.hypot(...u),20);near(Math.hypot(...v),10);
assert.throws(()=>exactGeometry({points:[[.1,.1]],dims:frame,calibration:frame,length:NaN}),/positive/);
const room={id:'floor',gid:'floor-gid',sheet_id:'sheet',condition_id:'floor',measure_role:'floor_area',verts_norm:[[.1,.1],[.3,.1],[.3,.4],[.1,.4]],verts_norm_holes:[[[.12,.15],[.16,.15],[.16,.2],[.12,.2]]]};
room.computed=manualMetrics(room,frame,.1,{},frame);
const moved={...room,...translateGeometry(room,[.2,.2])};near(moved.verts_norm_holes[0][0][0],.32);assert.deepEqual(manualMetrics(moved,frame,.1,{},frame),room.computed);
const flipped={...room,...mirrorGeometry(room,[.1,.1,.3,.4],'h')};near(flipped.verts_norm_holes[0][0][0],.28);assert.deepEqual(manualMetrics(flipped,frame,.1,{},frame),room.computed);
const forward=applyShapeCommand([moved],{type:'geom',targets:[{id:room.id,...geomSnapshot(moved),prev:geomSnapshot(room)}]});
assert.deepEqual(applyShapeCommand(forward.shapes,forward.inverse).shapes,[room],'undo uses the pre-drag rings even when the live preview already changed them');
const back=applyShapeCommand(forward.shapes,forward.inverse);assert.deepEqual(applyShapeCommand(back.shapes,back.inverse).shapes,[moved],'redo restores all rings and identity');
const noHole={...room};delete noHole.verts_norm_holes;
const added=applyShapeCommand([noHole],{type:'geom',targets:[{id:room.id,...geomSnapshot(room)}]});assert(!Object.hasOwn(applyShapeCommand(added.shapes,added.inverse).shapes[0],'verts_norm_holes'),'undo is presence-aware for newly attached holes');
assert.throws(()=>validateManualGeometry({...room,verts_norm:[[.1,.1],[.13,.1],[.13,.4],[.1,.4]]}),/cutout inside/);
assert.deepEqual(clampMove([{shape:room,dims:frame}],[1000,-1000]),[700,-50]);
const f={w:1000,h:1000,units_per_px:.01},conditions=[{id:'floor'},{id:'wall',height_ft:8},{id:'line'}];
const shapes=[{...room,verts_norm:[[.1,.1],[.9,.1],[.9,.9],[.1,.9]],verts_norm_holes:[]},
 {id:'wall',gid:'wall-gid',sheet_id:'sheet',condition_id:'wall',measure_role:'surface_area',height_ft:8,verts_norm:[[.1,.4],[.9,.4]]},
 {id:'line',sheet_id:'sheet',condition_id:'line',measure_role:'linear',verts_norm:[[.1,.4],[.9,.4]]}];
for(const s of shapes)s.computed=manualMetrics(s,f,.01,conditions.find(c=>c.id===s.condition_id),f);
const input={shapes,panel:{key:'sheet',img:{w:1000,h:1000},xOffset:0},ring:[[300,300],[500,300],[500,500],[300,500]],conditions,frame:f},plan=planErase(input);
assert.deepEqual(plan.removed,{floor_sf:4,wall_sf:16,linear_lf:2,volume_cy:0});assert.equal(plan.targets.length,3);assert.equal(plan.mint.length,2);assert.equal(plan.refused.length,0);
const cut=applyShapeCommand(shapes,{type:'erase',targets:plan.targets,deleteIds:plan.deleteIds,mint:plan.mint});
assert.deepEqual(applyShapeCommand(cut.shapes,cut.inverse).shapes,shapes,'previewed multi-condition cut is one exact undo');
const scoped=planErase({...input,conditionId:'floor'});
// drywall trade check 2026-11-21: the cut defaulted to every condition, so a soffit cut around the footprint deleted the
// ceilings inside it. By default it cuts the active condition; "All conditions" (or none active) cuts every one.
{const {cutConditionId,DEFAULT_CUT_TARGET}=await import('../frontend/src/lib/manualEditing.js');
 assert.equal(cutConditionId(DEFAULT_CUT_TARGET,'floor'),'floor');assert.equal(cutConditionId('all','floor'),null);assert.equal(cutConditionId(DEFAULT_CUT_TARGET,''),null);
 const byDefault=planErase({...input,conditionId:cutConditionId(DEFAULT_CUT_TARGET,'floor')});assert.equal(byDefault.targets.length,1);assert.equal(byDefault.removed.linear_lf,0);}assert.equal(scoped.targets.length,1);assert.equal(scoped.mint.length,0);assert.equal(scoped.removed.wall_sf,0);
const protectedWall={...shapes[1],wall:{openings:[{id:'door',u_ft:1,width_ft:2,sill_ft:0,head_ft:7}]}};
const guarded=planErase({...input,shapes:[shapes[0],protectedWall]});assert.equal(guarded.refused.length,1);assert.equal(guarded.targets.length,1,'a protected wall cannot be silently clipped');
console.log('Exact rotated dimensions, hole-safe movement/mirroring, live-preview undo, edit validation, eraser impact/condition scope and protected walls passed.');

const {parseExactLength}=await import('../frontend/src/lib/manualEditing.js');
near(parseExactLength('24"'),2);near(parseExactLength("12'6"),12.5);near(parseExactLength('2.5 m','metric'),2.5/.3048);
const {parseStairNote}=await import('../frontend/src/lib/stairs.js');assert.equal(parseStairNote('19 R @ ~ 6 3/4"').risers,19);assert.equal(parseStairNote('19 R @ ~ 6 3/4"').riser_in,6.75);

const curved=planErase({...input,shapes:[{...shapes[2],curved:true}],ring:[[0,0],[1000,0],[1000,1000],[0,1000]]});assert.equal(curved.deleteIds.length,0);assert.equal(curved.refused.length,1,'eraser must not use control-point bounds to delete a bowed run');
