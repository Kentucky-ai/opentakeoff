import { sharedRuns } from './transitions.js';
import { resolveCalibration } from './calibration.js';

const METHOD = 'derive_transitions_v1';
const linked = s => s.origin?.method === METHOD && s.origin?.derived?.source_shape_ids?.length === 2 && !s.origin.derived.detached;
const round = x => +x.toFixed(7);
const pathKey = path => {
  const forward = JSON.stringify(path.map(p => p.map(round)));
  const reverse = JSON.stringify(path.slice().reverse().map(p => p.map(round)));
  return forward < reverse ? forward : reverse;
};
const keyOf = (target, ids, index) => JSON.stringify([target, ids.slice().sort(), index]);

// Derivation is a relation between two authored regions and a target condition.
// Repeating it reconciles that relation. A user-edited derived line is detached
// explicitly and is then ordinary authored geometry.
export function transitionCandidates(shapes, conditions, sheetGeo, targetId, sheetId, sourcePairs = null) {
  const byCond = new Map(conditions.map(c => [c.id, c]));
  const target = byCond.get(targetId), g = sheetGeo[sheetId];
  if (!target || target.flooring_type !== "transition") return { candidates: [], held: [] };
  if (!g?.w || !g?.h || resolveCalibration(g).status !== 'resolved' || g.calibration_regions?.length || g.calibration_axes) return { candidates: [], held: [], unsupported: true };
  const upp = g.units_per_px || g.upp;
  if (!(upp > 0)) return { candidates: [], held: [] };
  const floors = shapes.filter(s => s.sheet_id === sheetId && (s.measure_role || 'floor_area') === 'floor_area'
    && s.condition_id !== targetId && byCond.has(s.condition_id)
    && (byCond.get(s.condition_id).work_package_id || '') === (target.work_package_id || '')
    && s.origin?.reviewed !== false).sort((a,b) => a.id.localeCompare(b.id));
  const toFt = s => s.verts_norm.map(([x,y]) => [x*g.w*upp,y*g.h*upp]);
  const candidates = [], held = [];
  for (let i=0;i<floors.length;i++) for (let j=i+1;j<floors.length;j++) {
    const a=floors[i], b=floors[j];
    if(sourcePairs && !sourcePairs.has(JSON.stringify([a.id,b.id].sort()))) continue;
    if (a.condition_id===b.condition_id) continue;
    const runs=sharedRuns(toFt(a),toFt(b),{step_ft:.25,touch_ft:1/12,max_gap_ft:1,min_len_ft:1});
    const butt = runs.filter(r=>r.kind==='butt').sort((a,b)=>pathKey(a.path).localeCompare(pathKey(b.path)));
    for (const r of runs.filter(r=>r.kind==='wall')) held.push({a:byCond.get(a.condition_id).finish_tag,b:byCond.get(b.condition_id).finish_tag,lf:+r.length_ft.toFixed(2),gap_in:+(r.gap_ft*12).toFixed(1)});
    for (const [index,r] of butt.entries()) candidates.push({
      sheet_id:sheetId,condition_id:targetId,measure_role:'linear',
      verts_norm:r.path.map(([x,y])=>[x/(g.w*upp),y/(g.h*upp)]),
      computed:{perimeter_lf:+r.length_ft.toFixed(2),area_sf:0},
      derived:{link_version:1,key:keyOf(targetId,[a.id,b.id],index),source_shape_ids:[a.id,b.id],
        between:[byCond.get(a.condition_id).finish_tag,byCond.get(b.condition_id).finish_tag],gap_in:+(r.gap_ft*12).toFixed(1)},
    });
  }
  return {candidates,held};
}

export function reconcileTransitions(shapes, conditions, sheetGeo, {targetId, sheetId, mint = () => ({id:crypto.randomUUID(),gid:crypto.randomUUID()}), now = new Date().toISOString(), editedIds = []} = {}) {
  const edited = new Set(editedIds), upserts = [], removeIds = [], pairs = new Map();
  for (const s of shapes.filter(linked)) {
    if (edited.has(s.id)) {
      upserts.push({...s,origin:{...s.origin,derived:{...s.origin.derived,detached:true}}});
    } else pairs.set(JSON.stringify([s.condition_id,s.sheet_id]),[s.condition_id,s.sheet_id]);
  }
  if (targetId && sheetId) pairs.set(JSON.stringify([targetId,sheetId]),[targetId,sheetId]);
  let held = [];
  for (const [target,sheet] of pairs.values()) {
    if (!sheetGeo[sheet]) continue; // unloaded frames remain untouched
    const sourcePairs = target===targetId&&sheet===sheetId ? null : new Set(shapes.filter(s=>linked(s)&&s.condition_id===target&&s.sheet_id===sheet)
      .map(s=>JSON.stringify(s.origin.derived.source_shape_ids.slice().sort())));
    const calculated=transitionCandidates(shapes,conditions,sheetGeo,target,sheet,sourcePairs);
    if(calculated.unsupported)continue;
    if(target===targetId&&sheet===sheetId)held=calculated.held;
    const existing=shapes.filter(s=>s.sheet_id===sheet&&s.condition_id===target&&s.origin?.method===METHOD&&!s.origin?.derived?.detached&&!edited.has(s.id));
    const used=new Set();
    for(const candidate of calculated.candidates){
      const matches=existing.filter(s=>s.origin?.derived?.key===candidate.derived.key
        || (!linked(s)&&pathKey(s.verts_norm)===pathKey(candidate.verts_norm)));
      const prior=matches[0];matches.forEach(s=>used.add(s.id));
      removeIds.push(...matches.slice(1).map(s=>s.id));
      const same=prior&&pathKey(prior.verts_norm)===pathKey(candidate.verts_norm)
        &&JSON.stringify(prior.computed)===JSON.stringify(candidate.computed)
        &&JSON.stringify(prior.origin.derived)===JSON.stringify(candidate.derived);
      if(same)continue;
      const {derived,...geometry}=candidate;
      upserts.push({...prior,...(!prior?mint():{}),...geometry,origin:{...prior?.origin,method:METHOD,
        reviewed:prior?.origin?.reviewed??false,proposed_ts:prior?.origin?.proposed_ts||now,derived,
        proposed_verts_norm:geometry.verts_norm.map(p=>p.slice()),proposed_condition_id:target}});
    }
    for(const old of existing)if(linked(old)&&!used.has(old.id))removeIds.push(old.id);
  }
  return {upserts,removeIds:[...new Set(removeIds)],held};
}

export const linkedTransitionIds = shapes => shapes.filter(linked).map(s=>s.id);
