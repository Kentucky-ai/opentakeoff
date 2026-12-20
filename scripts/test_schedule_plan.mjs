import assert from 'node:assert/strict';
import { planRows, planWalk, selectedArea, measuredAreaWalk } from '../frontend/src/lib/schedulePlan.js';
import { rowReconcile } from '../frontend/src/lib/scheduleWorkspace.js';
const sheet = 'fiction.pdf';
const table = { index:1, sheet, kind:'room-finish', headers:['NAME','FLOOR'], region:[0,0,.9,.15],
  rows:['BEDROOM 2','WIC','CL','UNKNOWN'].map(name => ({key:name, cells:{NAME:{text:name},FLOOR:{text:'CPT'}}})) };
const word = (str,x,y) => ({str,x0:x,y0:y,x1:x+.025,y1:y+.01});
const box = x => [[x,.2],[x+.18,.2],[x+.18,.45],[x,.45]];
const area = (id,x,opts={}) => ({id,condition_id:'c',sheet_id:sheet,measure_role:'floor_area',
  verts_norm:box(x),computed:{area_sf:15},...opts});
const shapes = [area('a',.1,{origin:{reviewed:false}}),area('b',.4),area('c',.7,{condition_id:'d'}),
  area('d',.1,{sheet_id:sheet+'#2'}),area('e',.7,{measure_role:'deduct',cuts_shape_id:'c'})];
const annotations = {conditions:[{id:'c',finish_tag:'CPT'},{id:'d',finish_tag:'CPT-2'}],shapes};
const args = {sheet,table,tables:[table],rooms:[],annotations,excluded:()=>false,
  value:(row,col)=>row.cells[col]?.text, words:[word('BEDROOM 2',.15,.27),word('W.I.C.',.45,.26),
  word('CL',.73,.23),word('UNKNOWN',.06,.04)]};
const plan = planRows(args);
function here(walk) { return walk.spots[walk.i]; }
const bedroom = here(planWalk(plan,table,0,'FLOOR'));
assert.deepEqual(bedroom.plan.ids,['a']);
assert.deepEqual(bedroom.plan.other,['b']);
assert.equal(bedroom.plan.pending,true);
assert.equal(selectedArea(shapes,bedroom),15);
assert.equal(selectedArea([...shapes,area('cut',.1,{measure_role:'deduct'})],bedroom),null);
assert.equal(selectedArea(shapes,here(planWalk(plan,table,0,'FLOOR','material'))),30);
assert.equal(rowReconcile({plan,table,row:table.rows[0]}).takeoff.shapes,1);
assert.deepEqual(here(planWalk(plan,table,1,'NAME')).plan.ids,['b']);
assert.deepEqual(here(planWalk(plan,table,2,'FLOOR')).plan.ids,[]);
assert.equal(planWalk(plan,table,3,'FLOOR'),null);
assert.equal(planWalk(plan,table,0,'FLOOR','source'),null);
assert.deepEqual(here(planWalk(plan,table,3,'FLOOR','material')).plan.ids,['a','b']);
const tags = planRows({...args,annotations:{}});
assert.equal(here(planWalk(tags,table,0,'NAME')).hl.length,1);
assert.deepEqual(here(planWalk(tags,table,0,'NAME')).plan.ids,[]);
const hole = planRows({...args,annotations:{...annotations,shapes:[area('cutout',.1,{verts_norm_holes:[box(.1)]})]}});
assert.deepEqual(here(planWalk(hole,table,0,'NAME')).plan.ids,[]);
const labels = planRows({...args,words:[],annotations:{...annotations,shapes:[area('x',.1,{label:'CL'}),area('y',.4,{label:'CL'})]}});
assert.equal(labels.rows[2].targets.length,2);
assert.deepEqual(measuredAreaWalk(annotations,'CPT').spots.map(s=>s.plan.ids),[['b'],['d']]);
assert.equal(measuredAreaWalk(annotations,'CT'),null);
console.log('Schedule navigation, per-room counts, tag fallback, cuts and kept area links passed.');
