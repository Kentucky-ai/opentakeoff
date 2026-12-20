import { resolveCalibration } from './calibration.js';
import { closedMetrics, ringSelfIntersects } from './geometry.js';
import { computeShapeMetrics, runOpeningsLf } from './shapeMetrics.js';
import {containedCutout} from './manualAssistance.js';
import { tx } from "../i18n/index.js";

// The shortest reference a calibration accepts, in baseline pixels (2 per PDF point: 10 points, 0.14 in of paper). A double
// click on one spot is two clicks 0-2 px apart: it read "40 ft" across 0.3 px as 38.6 ft per pixel and scaled the sheet
// about 1,400 times too large, silently (sweep-05, 2026-11-20). A 1 ft bar at 1/4" = 1'-0" is 36 px.
export const MIN_REFERENCE_PX = 20;
export function uniformScaleFromReference(feet, pixels, baselineFactor = 1) {
  if (![feet, pixels, baselineFactor].every(v => Number.isFinite(v) && v > 0)) throw Error('Use a positive known length and two distinct points on one sheet.');
  if (pixels / baselineFactor < MIN_REFERENCE_PX) throw Error('Those two points are too close together to calibrate from. Click both ends of a longer known dimension.');
  const upp = feet / pixels * baselineFactor;
  if (!Number.isFinite(upp) || upp <= 0) throw Error('The reference cannot produce a finite positive scale.');
  return upp;
}

// Authoring and distance inspection use the same physical frame as recompute.
// Validate before a gesture can become saved takeoff or erase existing work.
export function validateManualGeometry(shape) {
  const points = shape.verts_norm;
  const count = shape.measure_role === 'count';
  const run = ['linear', 'surface_area'].includes(shape.measure_role);
  if (!Array.isArray(points) || points.length < (count ? 1 : run ? 2 : 3)
    || points.some(p => !Array.isArray(p) || p.length !== 2 || p.some(v => !Number.isFinite(v) || v < 0 || v > 1))) {
    throw Error('Draw the complete measurement within one source sheet.');
  }
  if (count) { if (points.length !== 1) throw Error("Each count marker needs exactly one source point."); return; }
  if (run) {
    if (!points.some(p => p[0] !== points[0][0] || p[1] !== points[0][1])) throw Error('A run needs two distinct points.');
  } else {
    // Explicitly closing the boundary is equivalent to implicit closure.
    const end = points.at(-1), start = points[0];
    const ring = end[0] === start[0] && end[1] === start[1] ? points.slice(0, -1) : points;
    if (ringSelfIntersects(ring)) throw Error('The boundary crosses itself. Trace a simple area before finishing.');
    if (!(closedMetrics(ring).area > 0)) throw Error('An area needs a boundary with positive area.');
    const holes=shape.verts_norm_holes||[];
    for(let i=0;i<holes.length;i++){
      const h=holes[i];
      if(!Array.isArray(h)||h.length<3||h.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v)||v<0||v>1))||ringSelfIntersects(h)||!(closedMetrics(h).area>0)||!containedCutout(h,ring,holes.slice(0,i)))
        throw Error('Keep every cutout inside its room, without crossing or overlapping another cutout.');
    }
  }
}

export function manualMetrics(shape, dims, upp, condition, calibration) {
  validateManualGeometry(shape);
  const computed = computeShapeMetrics(shape, dims, upp, condition, calibration);
  if (Object.values(computed).some(v => typeof v === 'number' && (!Number.isFinite(v) || v < 0))) {
    throw Error('Measurement inputs must produce finite, nonnegative quantities.');
  }
  return computed;
}

// Unlike a scalar ruler, this measures a diagonal correctly with separate X/Y
// scales and resolves a regional scale against the complete span.
export function measureSpan(verts_norm, dims, calibration) {
  const shape = { measure_role: 'linear', verts_norm };
  const resolved = resolveCalibration(calibration, 'linear', shape);
  if (resolved.status !== 'resolved') return resolved;
  if (!dims || ![dims.w, dims.h].every(v => Number.isFinite(v) && v > 0)) return { status: 'missing', reason: tx("Load the source sheet before measuring.") };
  if (!Array.isArray(verts_norm) || verts_norm.length !== 2
    || verts_norm.some(p => !Array.isArray(p) || p.length !== 2 || p.some(v => !Number.isFinite(v) || v < 0 || v > 1))) {
    return { status: 'unsupported', reason: tx("Measure within one source sheet.") };
  }
  const [a, b] = verts_norm;
  const x = resolved.axis_upp?.x ?? resolved.upp, y = resolved.axis_upp?.y ?? resolved.upp;
  const feet = Math.hypot((b[0] - a[0]) * dims.w * x, (b[1] - a[1]) * dims.h * y);
  return Number.isFinite(feet) ? { ...resolved, feet } : { status: 'unsupported', reason: tx("The span exceeds the supported numeric range.") };
}

// Opening locations and developed wall profiles need redistribution when a
// run is split. Refuse that ambiguous edit instead of copying deductions to
// every surviving piece or scaling an already-rounded net quantity.
export function requireSimpleRunCut(shape) {
  if (runOpeningsLf(shape) > 0 || shape.drywall_openings?.length || shape.wall) {
    throw Error('This run has openings or a wall profile. Review and retrace its surviving pieces before cutting.');
  }
}

// Copy physical setup along with geometry, never computed quantities or their
// source-bound evidence. Cutouts and legacy curves are part of the geometry.
export function copyManualShape(shape, frame = null) {
  const keys = ['condition_id', 'measure_role', 'verts_norm', 'verts_norm_holes', 'curved',
    'height_ft', 'height_override', 'label', 'stair', 'wall', 'drywall_openings'];
  let copy_frame;
  if(frame){
    const ruler=resolveCalibration(frame,'linear',shape);
    if(ruler.status==='resolved' && frame.w>0 && frame.h>0)copy_frame={
      x_ft:frame.w*(ruler.axis_upp?.x??ruler.upp),y_ft:frame.h*(ruler.axis_upp?.y??ruler.upp)};
    else if(shape.measure_role!=='count')throw Error(ruler.reason||'Open and calibrate the source sheet before copying its physical measurements.');
  }
  return structuredClone({ ...Object.fromEntries(keys.filter(k => Object.hasOwn(shape,k)).map(k => [k,shape[k]])),
    from: shape.sheet_id, ...(shape.gid ? { src_gid: shape.gid } : {}),
    ...(copy_frame?{copy_frame}:{}),
    ...(shape.origin?.derived || shape.origin?.openings ? { origin: { ...(shape.origin.derived ? { derived: shape.origin.derived } : {}),
      ...(shape.origin.openings ? { openings: shape.origin.openings } : {}) } } : {}) });
}

// A batch shares one physical origin and translation, so holes, wall openings,
// profiles, stair setup and distances between different conditions all survive.
export function placePhysicalCopies(entries, sheet_id, frame, {anchor, target, offset=.03} = {}) {
  if(!entries.length)return [];
  if(new Set(entries.map(e=>e.from)).size!==1)throw Error('Copy one source sheet at a time to preserve physical spacing.');
  const points=entries.flatMap(e=>[...e.verts_norm,...(e.verts_norm_holes||[]).flat()]);
  const bounds=axis=>[Math.min(...points.map(p=>p[axis])),Math.max(...points.map(p=>p[axis]))];
  const x=bounds(0),y=bounds(1),origin=anchor||[(x[0]+x[1])/2,(y[0]+y[1])/2];
  const at=target||origin.map(v=>v+(entries[0].from===sheet_id?offset:0));
  const ruler=resolveCalibration(frame,'linear',{verts_norm:[at]});
  const physical=entries.some(e=>e.measure_role!=='count');
  const source=entries.find(e=>e.copy_frame)?.copy_frame;
  if(physical&&!source)throw Error('Copy again from an open, calibrated source sheet.');
  // The destination has no scale a person stands behind (none, or one only suggested): say so with a code, so the
  // canvas can offer that sheet's suggested scale instead of a dead end.
  if(physical&&ruler.status!=='resolved')throw Object.assign(Error(ruler.reason||'Set and confirm the destination sheet\'s scale before placing this takeoff.'),
    {code:'destination_scale',status:ruler.status,sheet_id});
  if(source&&entries.some(e=>e.copy_frame && (e.copy_frame.x_ft!==source.x_ft||e.copy_frame.y_ft!==source.y_ft)))
    throw Error('Copy one calibration region at a time to preserve physical spacing.');
  const sx=source&&ruler.status==='resolved'?source.x_ft/(frame.w*(ruler.axis_upp?.x??ruler.upp)):1;
  const sy=source&&ruler.status==='resolved'?source.y_ft/(frame.h*(ruler.axis_upp?.y??ruler.upp)):1;
  if(![sx,sy].every(n=>Number.isFinite(n)&&n>0))throw Object.assign(Error('Open the destination sheet before placing this takeoff.'),{code:'destination_frame',sheet_id});
  const move=ring=>ring.map(([px,py])=>[at[0]+(px-origin[0])*sx,at[1]+(py-origin[1])*sy]);
  let made=entries.map(entry=>{
    const {from,copy_frame,...s}=structuredClone(entry);
    return {...s,sheet_id,verts_norm:move(s.verts_norm),...(s.verts_norm_holes?{verts_norm_holes:s.verts_norm_holes.map(move)}:{})};
  });
  const all=made.flatMap(s=>[...s.verts_norm,...(s.verts_norm_holes||[]).flat()]);
  const extent=[0,1].map(axis=>[Math.min(...all.map(p=>p[axis])),Math.max(...all.map(p=>p[axis]))]);
  if(extent.some(([a,b])=>b-a>1+1e-9))throw Error('The copied takeoff is larger than this sheet at its physical scale.');
  if(target&&extent.some(([a,b])=>a<0||b>1))throw Error('Place the entire copied takeoff within the destination sheet.');
  const shift=extent.map(([a,b])=>a<0?-a:b>1?1-b:0);
  if(shift.some(Boolean))made=made.map(s=>({...s,verts_norm:s.verts_norm.map(p=>p.map((v,i)=>v+shift[i])),
    ...(s.verts_norm_holes?{verts_norm_holes:s.verts_norm_holes.map(r=>r.map(p=>p.map((v,i)=>v+shift[i])))}:{})}));
  return made;
}

// What a copy can offer for a destination sheet whose scale stopped it: the sheet's scale that is only suggested.
// confirm: a scale is set but not confirmed (carried, same-size, agent-set) — confirming it is the Scale menu's confirm.
// use: no scale, but one read off the sheet (printed or read) — the Scale menu's "Use …".
// null: nothing to offer; the person calibrates.
export function destinationScaleOffer({ upp, origin, detected } = {}) {
  if (upp > 0) return origin && origin.confirmed === false ? { kind: 'confirm', upp } : null;
  return detected?.upp > 0 ? { kind: 'use', upp: detected.upp, label: detected.label, ai: !!detected.ai } : null;
}

export function placeManualCopy(entry, sheet_id, offset = .03) {
  const { from, ...shape } = structuredClone(entry);
  const all = [...shape.verts_norm, ...(shape.verts_norm_holes || []).flat()];
  // A whole-shape translation preserves dimensions near the page edge;
  // clamping each vertex separately silently shrinks a copied measurement.
  const dx = from === sheet_id ? Math.max(0, Math.min(offset, 1 - Math.max(...all.map(p => p[0])))) : 0;
  const dy = from === sheet_id ? Math.max(0, Math.min(offset, 1 - Math.max(...all.map(p => p[1])))) : 0;
  const move = ring => ring.map(([x,y]) => [x+dx,y+dy]);
  return { ...shape, sheet_id, verts_norm: move(shape.verts_norm),
    ...(shape.verts_norm_holes ? { verts_norm_holes: shape.verts_norm_holes.map(move) } : {}) };
}
