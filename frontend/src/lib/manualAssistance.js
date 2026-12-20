// Read-only evidence for the boundary under the cursor. Printed areas are
// comparisons, never a replacement for measured geometry or calibration.
// Read only explicit ROOM/# and ROOM/AREA columns. Occupant-load factors
// elsewhere in the same row are not room areas. Ambiguous/duplicate rows stay
// unresolved; source text never changes the measured boundary.
import { tx } from "../i18n/index.js";
export function roomScheduleReferences(marks) {
  const refs=new Map(),center=m=>m.x+m.w/2;
  const columns=(below)=>marks.filter(m=>String(m.str).trim()===below).flatMap(m=>{
    const room=marks.find(r=>String(r.str).trim()==='ROOM'&&Math.abs(center(r)-center(m))<Math.max(r.w,m.w)/2&&m.y>r.y&&m.y-r.y<3*Math.max(r.h,m.h));
    return room?[{...m,cx:center(m)}]:[];
  });
  for(const ids of columns('#'))for(const areas of columns('AREA')){
    if(areas.cx<=ids.cx||Math.abs(ids.y-areas.y)>Math.max(ids.h,areas.h))continue;
    const rows=[];
    for(const m of marks){
      if(!/^\d{3}[A-Z]?$/.test(m.str||'')||Math.abs(center(m)-ids.cx)>Math.max(ids.w*2,m.w)||m.y<=ids.y)continue;
      const candidates=marks.filter(a=>Math.abs(center(a)-areas.cx)<Math.max(areas.w,a.w)*.65&&Math.abs(a.y-m.y)<Math.max(m.h,a.h)*.4&&/^([\d,]+(?:\.\d+)?)\s*SF$/i.test(a.str||''));
      if(candidates.length===1)rows.push([m.str,Number(candidates[0].str.replace(/[^\d.]/g,''))]);
    }
    if(rows.length>=3)for(const [id,sf]of rows){if(!refs.has(id))refs.set(id,sf);else if(refs.get(id)!==sf)refs.set(id,null);}
  }
  return refs;
}

export function roomEvidence(marks, poly, measuredSf, seed=null) {
  const inside = ([x,y]) => {
    let hit=false;
    for(let i=0,j=poly.length-1;i<poly.length;j=i++) {
      const a=poly[i],b=poly[j];
      if((a[1]>y)!==(b[1]>y) && x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])hit=!hit;
    }
    return hit;
  };
  const xs=poly.map(p=>p[0]),ys=poly.map(p=>p[1]);
  const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
  const bounded=marks.filter(m=>m.x+m.w/2>=x0&&m.x+m.w/2<=x1&&m.y-m.h/2>=y0&&m.y-m.h/2<=y1);
  // A bad trace can detour around the room label itself. Nearby printed text
  // inside the boundary's bounds remains comparison evidence in that case;
  // multiple area labels deliberately leave the reference unresolved.
  const local=bounded.some(m=>/\d\s*(?:SF|SQ\.?\s*FT\.?)\s*$/i.test(m.str||''))?bounded:marks.filter(m=>inside([m.x+m.w/2,m.y-m.h/2]));
  const areas=local.map(m=>String(m.str||'').match(/^\s*([\d,]+(?:\.\d+)?)\s*(?:SF|SQ\.?\s*FT\.?)\s*$/i))
    .filter(Boolean).map(m=>Number(m[1].replaceAll(',',''))).filter(n=>n>0);
  const refs=roomScheduleReferences(marks);
  const roomTags=marks.filter(m=>refs.get(m.str)>0&&inside([m.x+m.w/2,m.y-m.h/2]));
  const roomIds=[...new Set(roomTags.map(m=>m.str))];
  const reference=seed?roomTags.toSorted((a,b)=>Math.hypot(a.x+a.w/2-seed[0],a.y-a.h/2-seed[1])-Math.hypot(b.x+b.w/2-seed[0],b.y-b.h/2-seed[1]))[0]:roomIds.length===1?roomTags[0]:null;
  const interiorAreas=marks.filter(m=>inside([m.x+m.w/2,m.y-m.h/2])).map(m=>String(m.str||'').match(/^\s*([\d,]+(?:\.\d+)?)\s*(?:SF|SQ\.?\s*FT\.?)\s*$/i)).filter(Boolean).map(m=>Number(m[1].replaceAll(',',''))).filter(n=>n>0);
  const comparisons=interiorAreas.length?interiorAreas:areas;
  const printedSf=reference?refs.get(reference.str):comparisons.length===1?comparisons[0]:null;
  const spansRooms=roomIds.length>1||interiorAreas.length>1;

  const names=local.filter(m=>/^[A-Z][A-Z /&'-]{2,35}$/.test(m.str||'')&&!/^(?:SF|SQ FT|GRAIN|TYP|VIF)$/.test(m.str));
  const tags=[...new Set(local.filter(m=>/^\d{2,4}[A-Z]?$/.test(m.str||'')).map(m=>m.str))];
  const label=names.slice(0,2).map(m=>m.str).join(' ') + (tags.length===1?` ${tags[0]}`:'');
  const difference=printedSf?100*(measuredSf-printedSf)/printedSf:null;
  return {label:reference?tx("Room {{str}}", { str: reference.str }):label.trim(),printedSf,difference,referenceSource:reference?"Room schedule":"Nearby plan label",spansRooms,roomCount:Math.max(roomIds.length,interiorAreas.length),mismatch:spansRooms||(difference!==null&&Math.abs(difference)>5)};
}

export function coincidentCount(shapes,key,conditionId,point,dims,tolerancePx) {
  return shapes.find(s=>s.sheet_id===key&&s.condition_id===conditionId&&s.measure_role==='count'
    &&s.verts_norm?.some(p=>Math.hypot(p[0]*dims.w-point[0],p[1]*dims.h-point[1])<=tolerancePx));
}

// A count marker moved onto another marker of its own condition (tester W15: a drag stacked two, where placing one there is
// refused): the marker it would land on, or null. `targets`: the move's [{ id, verts_norm }] (new positions); markers that
// move together never block each other. `dimsOf(sheetId)`: that sheet's image { w, h }.
export function stackedCountMove(shapes,targets,dimsOf,tolerancePx) {
  const moving=new Set((targets||[]).map(t=>t.id));
  const still=(shapes||[]).filter(s=>!moving.has(s.id));
  for(const t of targets||[]){
    const shape=(shapes||[]).find(s=>s.id===t.id);
    const p=t.verts_norm?.[0];
    if(!shape||shape.measure_role!=='count'||!p)continue;
    const dims=dimsOf(shape.sheet_id);
    if(!dims?.w||!dims?.h)continue;
    const hit=coincidentCount(still,shape.sheet_id,shape.condition_id,[p[0]*dims.w,p[1]*dims.h],dims,tolerancePx);
    if(hit)return hit;
  }
  return null;
}

// All corners inside is insufficient for concave rooms: an edge can cross a
// recess. Reject crossings, overlaps and nested deductions before staging one.
export function containedCutout(ring, parent, others = []) {
  const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  const intersects=(a,b,c,d)=>cross(a,b,c)*cross(a,b,d)<0&&cross(c,d,a)*cross(c,d,b)<0;
  const inside=(p,poly)=>{
    let hit=false;
    for(let i=0,j=poly.length-1;i<poly.length;j=i++){
      const a=poly[i],b=poly[j];
      if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])hit=!hit;
    }return hit;
  };
  const crossing=(a,b)=>a.some((p,i)=>b.some((q,j)=>intersects(p,a[(i+1)%a.length],q,b[(j+1)%b.length])));
  return ring.every(p=>inside(p,parent))&&!crossing(ring,parent)
    &&!others.some(h=>crossing(ring,h)||ring.some(p=>inside(p,h))||h.some(p=>inside(p,ring)));
}
