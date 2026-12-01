// Written against premium's graph and clean exact-tag geometry helper.
import {groundExactTagsToVectorGeometry} from './taggedVectorGrounding.ts';
import {expandGroupedMarks} from './groupedMarks.mjs';
import {IDENTITY_HEADER_RE} from './scheduleIdentity.js';
import {cellText} from './scheduleGridShapes.mjs';
import {scheduleRowLocation} from './planLocation.mjs';
import {scheduleTableView} from './scheduleTableView.js';
import {scheduleCountMultiplier} from './scheduleCount.mjs';

const titleOf = table => typeof table.title === 'string' ? table.title : table.title?.text || '';
const intersects = (a,b) => Math.min(a[2],b[2])>Math.max(a[0],b[0]) && Math.min(a[3],b[3])>Math.max(a[1],b[1]);
const area = box => Math.max(0,box[2]-box[0])*Math.max(0,box[3]-box[1]);
const duplicateBody = (a,b) => {
  const overlap=area([Math.max(a[0],b[0]),Math.max(a[1],b[1]),Math.min(a[2],b[2]),Math.min(a[3],b[3])]);
  return overlap >= .8*Math.min(area(a),area(b));
};

function compatibleShape(row,match) {
  const explicit=cellText(row,/^(?:SHAPE|SYMBOL SHAPE)$/i);
  if (!explicit) return true; // generic distinctive body; no trade/family inference
  const rel=match.fingerprint.rel;
  if (/^(?:RECTANGULAR|RECTANGLE|SQUARE)$/i.test(explicit)) {
    const aligned=rel.filter(([ax,ay,bx,by])=>Math.abs(ax-bx)<.5||Math.abs(ay-by)<.5);
    return rel.length>=4 && aligned.length/rel.length>=.75;
  }
  if (/^(?:ROUND|CIRCLE|CIRCULAR)$/i.test(explicit)) {
    const box=match.geometry_bbox;
    const ratio=(box[2]-box[0])/Math.max(.001,box[3]-box[1]);
    return rel.length>=8 && ratio>=.75 && ratio<=1.33;
  }
  return false; // unknown authored shape remains a question
}

/** Inputs use page fractions in the graph and render pixels in vector contexts.
 * Current sheets only. Text alone never increases a physical count.
 * Cross-view duplicates remain unresolved without registration evidence.
 */
export function schedulePlanMatch(graph, contexts, {table:query='',maxRows=2000}={}) {
  if (!graph?.available) return {rows:[],coverage:{complete:false,searched:[],not_searched:[],failed:['sheet_graph_unavailable']}};
  if (!Number.isInteger(maxRows)||maxRows<1||maxRows>2000) throw new Error('maxRows must be between 1 and 2000');
  const searched=[],notSearched=[],failed=[],active=[];
  for (const context of contexts) {
    if (context.current===false || context.superseded_by) {notSearched.push({sheet:context.key,reason:'superseded'});continue;}
    if (!['plan','unknown'].includes(context.role||'unknown')) {notSearched.push({sheet:context.key,reason:'not_plan'});continue;}
    if (context.error || !Array.isArray(context.segs) || !context.segs.length || !(context.width>0&&context.height>0)) {
      failed.push({sheet:context.key,reason:context.error||'vectors_unavailable'});continue;
    }
    active.push(context);searched.push(context.key);
  }
  const expected=(graph.sheets||[]).filter(sheet=>['plan','unknown'].includes(sheet.role||'unknown'));
  for (const sheet of expected) if (!contexts.some(context=>context.key===sheet.key))
    notSearched.push({sheet:sheet.key,reason:'not_loaded'});
  if(!searched.length)notSearched.push({reason:'no_plan_sheets_searched'});
  const complete=searched.length>0&&!failed.length&&!notSearched.some(item=>item.reason==='not_loaded');
  const rows=[];let truncated=false;
  for (const original of graph.tables||[]) {
    const tableContext=contexts.find(context=>context.key===original.sheet);
    if(tableContext&&(tableContext.current===false||tableContext.superseded_by)) {
      notSearched.push({sheet:original.sheet,table:titleOf(original),reason:'superseded_schedule'});continue;
    }
    if (query&&!titleOf(original).toLowerCase().includes(query.toLowerCase())) continue;
    const table=scheduleTableView(original);
    const identity=table.headers.find(header=>IDENTITY_HEADER_RE.test(header)||/^(?:MARK|TAG|ID|DOOR NO|WINDOW NO|ROOM(?: NO| NUMBER)?)$/i.test(header));
    if (!identity) {notSearched.push({sheet:table.sheet,table:titleOf(table),reason:'no_identity_column'});continue;}
    for (const row of table.rows) {
      const rowContext=contexts.find(context=>context.key===row.sheet);
      if(rowContext&&(rowContext.current===false||rowContext.superseded_by))continue;
      if (rows.length>=maxRows) {truncated=true;break;}
      const tag=String(row.cells?.[identity]?.text||row.key||'').trim();
      if (!tag) continue;
      const keys=new Set(expandGroupedMarks(tag)),locations=[],textOnly=[],duplicates=[];
      const unresolvedGroups=[];
      const countText=cellText(row,/^(?:QTY|QUANTITY|COUNT|NUMBER OF)$/i);
      const scheduled=/^\d+$/.test(countText)?Number(countText):null;
      for (const context of active) {
        const spans=context.spans||[];
        const tableBoxes=(graph.tables||[]).filter(candidate=>candidate.sheet===context.key&&Array.isArray(candidate.region)).map(candidate=>candidate.region);
        const occurrenceMap=new Map();
        for (const span of spans) {
          const members=expandGroupedMarks(span.str);
          if (!members.some(member=>keys.has(member))) continue;
          const bbox=[span.x0,span.y0,span.x1,span.y1];
          const normalized=bbox.map((value,i)=>value/(i%2?context.height:context.width));
          if (tableBoxes.some(box=>intersects(box,normalized))) continue;
          occurrenceMap.set(bbox.join(','),{bbox,cx:(bbox[0]+bbox[2])/2,cy:(bbox[1]+bbox[3])/2,h:Math.max(1,bbox[3]-bbox[1]),
            grounding_tag:span.str,grouped_marks:members.length>1?members:null,grouped_unassigned:members.some(member=>!keys.has(member))});
        }
        for (const drawn of graph.tags||[]) {
          const members=expandGroupedMarks(drawn.text||drawn.key);
          if (drawn.sheet!==context.key||!members.some(member=>keys.has(member))||drawn.in_table||drawn.sheet_callout) continue;
          const bbox=drawn.bbox.map((value,i)=>value*(i%2?context.height:context.width));
          occurrenceMap.set(bbox.join(','),{bbox,cx:(bbox[0]+bbox[2])/2,cy:(bbox[1]+bbox[3])/2,h:Math.max(1,bbox[3]-bbox[1]),
            grounding_tag:drawn.text||drawn.key,grouped_marks:members.length>1?members:null,grouped_unassigned:members.some(member=>!keys.has(member))});
        }
        const batches=new Map(),result={matches:[],text_only:[]};
        for(const occurrence of occurrenceMap.values()) {
          const drawn=occurrence.grounding_tag;
          if(!batches.has(drawn))batches.set(drawn,[]);
          batches.get(drawn).push(occurrence);
        }
        for(const [drawn,occurrences] of batches) {
          const grounded=groundExactTagsToVectorGeometry({tag:drawn,occurrences,spans,
            segs:context.segs,width:context.width,height:context.height,occurrenceTokens:true});
          result.matches.push(...grounded.matches);result.text_only.push(...grounded.text_only);
        }
        for (const match of result.matches) {
          const citation={sheet:context.key,bbox:match.occurrence.bbox.map((value,i)=>value/(i%2?context.height:context.width)),
            geometry_bbox:match.geometry_bbox.map((value,i)=>value/(i%2?context.height:context.width)),
            source:'tag_attached_vector',level:context.level||null,
            quantity:scheduleCountMultiplier(spans,match.occurrence.bbox)};
          if(match.occurrence.grouped_unassigned) {
            const ambiguity={...citation,reason:'grouped_mark_assignment_unresolved',grouped_marks:match.occurrence.grouped_marks};
            textOnly.push(ambiguity);unresolvedGroups.push(ambiguity);continue;
          }
          if (!compatibleShape(row,match)) {textOnly.push({...citation,reason:'shape_incompatible_or_unknown'});continue;}
          const duplicate=locations.find(location=>location.sheet===citation.sheet&&duplicateBody(location.geometry_bbox,citation.geometry_bbox));
          if (duplicate) {duplicates.push({reason:'same_drawn_body',locations:[duplicate,citation]});continue;}
          locations.push(citation);
        }
        textOnly.push(...result.text_only.map(item=>({sheet:context.key,
          bbox:item.occurrence.bbox.map((value,i)=>value/(i%2?context.height:context.width)),reason:item.reason})));
      }
      const possibleViews=locations.filter((location,i)=>locations.some((other,j)=>i!==j&&location.sheet!==other.sheet&&(!location.level||!other.level||location.level===other.level)));
      if (possibleViews.length) duplicates.push({reason:'possible_overlapping_or_enlarged_views',locations:possibleViews});
      const found=possibleViews.length||unresolvedGroups.length?null:locations.reduce((count,location)=>count+location.quantity,0);
      rows.push({tag,table:titleOf(table),kind:table.kind,scheduled_count:scheduled,found_count:found,
        observed_instances:locations.length,locations,text_only:textOnly,duplicates,
        schedule_citation:scheduleRowLocation(row,table.sheet),
        grouped_marks:[...keys],
        status:possibleViews.length?'review_duplicates':unresolvedGroups.length?'review_grouped_marks':locations.length?'found':complete?'no_grounded_instance':'incomplete_search'});
    }
  }
  return {rows,coverage:{complete:complete&&!truncated,searched,not_searched:notSearched,failed,
    ...(truncated?{truncated:true,reason:'row_limit'}:{}),absence_claimed:false}};
}
