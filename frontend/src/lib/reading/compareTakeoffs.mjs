// Saved-snapshot comparison written against premium's persisted canvas format.
import {conditionTotals,grandTotals} from '../totals.js';
const fields=['floor_sf','wall_sf','border_sf','lf','ea','total_sf','total_sf_net'];
const quantity=row=>Object.fromEntries(fields.map(field=>[field,Number(row?.[field]||0)]));
const difference=(before,after)=>Object.fromEntries(fields.map(field=>[field,Math.round(((after?.[field]||0)-(before?.[field]||0))*100)/100]));
const pending=shape=>!!shape.proposed_ts || (shape.origin?.method==='mcp_agent_v1'&&shape.origin.reviewed!==true);
const stairUnits={steps:'ea',treads:'ea',risers:'ea',nosing_lf:'lf',stringer_lf:'lf',stair_sf:'sf',landing_sf:'sf'};

function typedQuantities(row,condition) {
  if(!row)return [];
  const output=Object.entries(row.stair||{}).map(([basis,value])=>({basis,unit:stairUnits[basis]||'unknown',value}));
  const savedDepth=condition?.params?.depth_ft;
  const depth=typeof savedDepth==='number'&&Number.isFinite(savedDepth)?savedDepth:null;
  const volumeNamed=(condition?.buildup||[]).some(item=>item.basis==='volume_cy');
  if(depth>0||volumeNamed)output.push({basis:'volume_cy',unit:'cy',value:depth>0?row.floor_sf*depth/27:null,
    source:'saved_condition_depth'});
  return output;
}

function typedDifferences(left,right,{leftExists=true,rightExists=true}={}) {
  const identifiers=[...new Set([...left,...right].map(item=>item.basis+'|'+item.unit))];
  return identifiers.map(key=>{
    const before=left.find(item=>item.basis+'|'+item.unit===key),after=right.find(item=>item.basis+'|'+item.unit===key);
    const [basis,unit]=key.split('|');
    const a=before?before.value:leftExists?null:0,b=after?after.value:rightExists?null:0;
    return {basis,unit,before:a,after:b,delta:a===null||b===null?null:Math.round((b-a)*100)/100};
  });
}

export function compareTakeoffs(before,after,{include_pending=false}={}) {
  if (!before?.payload||!after?.payload) throw new Error('both saved takeoff payloads are required');
  const omissions=[];
  const read=revision=>{
    const payload=revision.payload;
    const shapes=(payload.shapes||[]).filter(shape=>include_pending||!pending(shape));
    const excluded=(payload.shapes||[]).length-shapes.length;
    if(excluded)omissions.push({snapshot:revision.id,reason:'pending_proposals',count:excluded});
    const metrics=['area_sf','length_ft','perimeter_lf','volume_cy','count'];
    const unknown=shapes.filter(shape=>shape.measure_role!=='count'&&(!shape.computed
      || !(metrics.some(metric=>typeof shape.computed[metric]==='number'&&Number.isFinite(shape.computed[metric]))
        || Object.values(shape.computed.stair||{}).some(value=>typeof value==='number'&&Number.isFinite(value)))
      || metrics.some(metric=>shape.computed[metric]!=null&&(typeof shape.computed[metric]!=='number'||!Number.isFinite(shape.computed[metric])))));
    if(unknown.length)omissions.push({snapshot:revision.id,reason:'measurement_unavailable',shape_ids:unknown.map(shape=>shape.id)});
    return {rows:conditionTotals(payload.conditions||[],shapes.filter(shape=>!unknown.includes(shape))),shapes,unknown};
  };
  const left=read(before),right=read(after),matched=new Set(),changes=[];
  for(const row of right.rows) {
    let previous=left.rows.find(candidate=>candidate.id===row.id);
    if(!previous&&row.finish_tag) {
      const candidates=left.rows.filter(candidate=>candidate.finish_tag===row.finish_tag&&!matched.has(candidate.id));
      const next=right.rows.filter(candidate=>candidate.finish_tag===row.finish_tag);
      if(candidates.length===1&&next.length===1)previous=candidates[0];
      else if(candidates.length)omissions.push({condition_id:row.id,reason:'ambiguous_condition_identity',finish_tag:row.finish_tag});
    }
    if(previous)matched.add(previous.id);
    const unknown=[...left.unknown,...right.unknown].some(shape=>[previous?.id,row.id].includes(shape.condition_id));
    const delta=unknown?null:difference(previous,row);
    const typed=unknown?[]:typedDifferences(typedQuantities(previous,before.payload.conditions.find(item=>item.id===previous?.id)),
      typedQuantities(row,after.payload.conditions.find(item=>item.id===row.id)),{leftExists:!!previous});
    if(typed.some(item=>item.delta===null))omissions.push({condition_id:row.id,reason:'typed_measurement_unavailable'});
    changes.push({condition_id:row.id,finish_tag:row.finish_tag,before:!unknown&&previous?quantity(previous):null,after:unknown?null:quantity(row),delta,
      typed_quantity_deltas:typed,
      status:unknown||typed.some(item=>item.delta===null)?'unverifiable':!previous?'added':Object.values(delta).some(value=>value!==0)||typed.some(item=>item.delta!==null&&item.delta!==0)?'changed':'unchanged',
      citations:[...left.shapes.filter(shape=>shape.condition_id===previous?.id),...right.shapes.filter(shape=>shape.condition_id===row.id)]
        .map(shape=>({sheet:shape.sheet_id,shape_id:shape.id,source:'saved_takeoff'}))});
  }
  for(const row of left.rows)if(!matched.has(row.id)) {
    const unknown=left.unknown.some(shape=>shape.condition_id===row.id);
    const typed=unknown?[]:typedDifferences(typedQuantities(row,before.payload.conditions.find(item=>item.id===row.id)),[],{rightExists:false});
    if(typed.some(item=>item.delta===null))omissions.push({condition_id:row.id,reason:'typed_measurement_unavailable'});
    changes.push({condition_id:row.id,finish_tag:row.finish_tag,
      before:unknown?null:quantity(row),after:null,delta:unknown?null:difference(row,null),typed_quantity_deltas:typed,
      status:unknown||typed.some(item=>item.delta===null)?'unverifiable':'removed',
      citations:left.shapes.filter(shape=>shape.condition_id===row.id).map(shape=>({sheet:shape.sheet_id,shape_id:shape.id,source:'saved_takeoff'}))});
  }
  return {before:{id:before.id,name:before.name},after:{id:after.id,name:after.name},changes,
    totals:left.unknown.length||right.unknown.length?null:{before:grandTotals(left.rows),after:grandTotals(right.rows)},
    quantity_basis:'saved_snapshot_canvas_totals',include_pending,
    coverage:{complete:!omissions.some(item=>item.reason!=='pending_proposals'),searched:[before.id,after.id],not_searched:omissions,
      failed:[],absence_claimed:false}};
}
