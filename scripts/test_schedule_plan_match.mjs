import assert from 'node:assert/strict';
import {schedulePlanMatch} from '../frontend/src/lib/schedulePlanMatch.mjs';
const schedule={kind:'equipment',sheet:'A601',title:{text:'FIXTURE SCHEDULE'},headers:['MARK','QTY'],region:[.1,.1,.3,.2],
  rows:[{key:'EF-1',sheet:'A601',cells:{MARK:{text:'EF-1',bbox:[.1,.1,.2,.2]},QTY:{text:'1',bbox:[.2,.1,.3,.2]}}},
        {key:'EF-2',sheet:'A601',cells:{MARK:{text:'EF-2',bbox:[.1,.2,.2,.3]},QTY:{text:'2',bbox:[.2,.2,.3,.3]}}}]};
const graph={available:true,sheets:[{key:'A101',role:'plan'}],tables:[schedule],tags:[]};
const context={key:'A101',role:'plan',width:400,height:400,spans:[{str:'EF-1',x0:96,y0:98,x1:124,y1:108},
  {str:'EF-2',x0:296,y0:298,x1:324,y1:308}],
  segs:[90,90,130,90,130,90,130,116,130,116,90,116,90,116,90,90,90,90,130,116,130,90,90,116]};
const result=schedulePlanMatch(graph,[context]);
assert.equal(result.rows[0].found_count,1);assert.equal(result.rows[0].scheduled_count,1);
assert.deepEqual(result.rows[0].locations[0].bbox,[.24,.245,.31,.27]);
assert.equal(result.rows[1].found_count,0);assert.equal(result.rows[1].text_only.length,1);
assert.equal(result.rows[1].schedule_citation.row_sheet,'A601');
const other={...context,key:'A102'};
const duplicates=schedulePlanMatch({...graph,sheets:[...graph.sheets,{key:'A102',role:'plan'}]},[context,other]);
assert.equal(duplicates.rows[0].found_count,null);
assert.equal(duplicates.rows[0].status,'review_duplicates');
const current=schedulePlanMatch(graph,[context,{...other,current:false}]);
assert.equal(current.rows[0].found_count,1);
assert.equal(current.coverage.not_searched[0].reason,'superseded');
const failed=schedulePlanMatch(graph,[{...context,error:'refused'}]);
assert.equal(failed.coverage.complete,false);assert.equal(failed.rows[0].status,'incomplete_search');
const limited=schedulePlanMatch(graph,[context],{maxRows:1});assert.equal(limited.coverage.complete,false);
assert.throws(()=>schedulePlanMatch(graph,[context],{maxRows:0}));
// An authored shape incompatible with the rectangular body is a question, not an installation.
const shape=schedulePlanMatch({...graph,tables:[{...schedule,headers:[...schedule.headers,'SHAPE'],rows:[{
  ...schedule.rows[0],cells:{...schedule.rows[0].cells,SHAPE:{text:'ROUND'}}}]}]},[context]);
assert.equal(shape.rows[0].found_count,0);assert.equal(shape.rows[0].text_only[0].reason,'shape_incompatible_or_unknown');
// Group identity and physical instance count are separate. A shared label at
// one body cannot allocate that body independently to two schedule rows.
for(const label of ['EF-1, 2','EF-1/2','EF-1 & 2','EF-1 THRU 2']) {
  const grouped={...context,spans:[{...context.spans[0],str:label}]};
  const perMark=schedulePlanMatch(graph,[grouped]);
  assert.equal(perMark.rows[0].found_count,null,label);
  assert.equal(perMark.rows[1].found_count,null,label);
  assert.equal(perMark.rows[0].status,'review_grouped_marks',label);
  assert.deepEqual(perMark.rows[0].text_only[0].grouped_marks,['EF1','EF2']);
  const collective={...schedule,rows:[{...schedule.rows[0],cells:{...schedule.rows[0].cells,MARK:{text:label}}}]};
  const total=schedulePlanMatch({...graph,tables:[collective]},[grouped]);
  assert.equal(total.rows[0].found_count,1,label); // One attached drawn body, never two from text.
}
console.log('schedule-to-plan: actual geometry, text-only, citations, shape, duplicate, current-sheet and coverage checks passed');
