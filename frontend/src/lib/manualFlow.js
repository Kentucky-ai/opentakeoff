// Read-only placement/drafting decisions. The canvas keeps the normal command
// and measurement gates; no quantity is taken from a preview or a source label.
export function closeDraftTarget({tool,points,cursor,scale,bowOpen=false,curve=false}) {
  if (!['area','deduct','zone'].includes(tool) || points.length < 3 || bowOpen || curve || !(scale > 0)) return null;
  return Math.hypot(cursor[0]-points[0][0],cursor[1]-points[0][1])*scale <= 9 ? points[0] : null;
}

export function copyAnchor(entries) {
  if (!entries.length) throw Error('Select a takeoff to place.');
  if (new Set(entries.map(e=>e.from)).size !== 1) throw Error('Place copies from one source sheet at a time.');
  const points=entries.flatMap(e=>[...e.verts_norm,...(e.verts_norm_holes||[]).flat()]);
  return [0,1].map(i=>(Math.min(...points.map(p=>p[i]))+Math.max(...points.map(p=>p[i])))/2);
}

// Ignore identity/provenance when comparing a placed physical copy. Respect
// condition, label and specialist settings so different work can overlap.
export function placementFingerprint(shape) {
  const ring=r=>r?.map(p=>p.map(v=>Math.round(v*1e7)/1e7));
  return JSON.stringify([shape.sheet_id,shape.condition_id,shape.measure_role,
    ring(shape.verts_norm),(shape.verts_norm_holes||[]).map(ring),shape.curved||false,
    shape.height_ft??null,shape.height_override||false,shape.label||'',shape.stair||null,
    shape.wall||null,shape.drywall_openings||null]);
}

export function duplicatePlacementCount(copies,shapes) {
  const present=new Set(shapes.map(placementFingerprint));
  return copies.reduce((n,s)=>n+Number(present.has(placementFingerprint(s))),0);
}
