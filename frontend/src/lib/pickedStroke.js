import { SEG_CLIP, SEG_FILLONLY } from './oneclick.js';
import { buildSegmentIndex, nearestSegment, hitTolerancePx } from './linetrace/index.ts';
import { tx } from "../i18n/index.js";

// Explicit human selection of ONE drawn segment. Automatic tracing keeps its
// hatch exclusions; this lets an estimator review a real stripe that happens
// to look like repetitive hatch ink, without guessing any continuation.
export function buildPickedStrokeIndex(segs, meta, roles = null) {
  const n = segs.length >> 2, candidate = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    if ((meta?.[i] || 0) & (SEG_CLIP | SEG_FILLONLY) || [2,3,6].includes(roles?.[i])) continue;
    const pts = segs.slice(i*4,i*4+4);
    if (pts.every(Number.isFinite) && Math.hypot(pts[2]-pts[0],pts[3]-pts[1]) > 0) candidate[i]=1;
  }
  return buildSegmentIndex(segs,meta || new Uint8Array(n),{candidate});
}

export function pickedStrokeProposal(index, point, zoom = 1, bounds = null) {
  const hit = nearestSegment(index,point[0],point[1],hitTolerancePx(zoom,0));
  if (!hit) return { refusal: 'No eligible drawn stroke under the cursor. Hidden, annotation, clip and fill-only paths remain excluded.' };
  const i=hit.seg*4;
  let a=[index.segs[i],index.segs[i+1]], b=[index.segs[i+2],index.segs[i+3]];
  let clipped=false;
  if (bounds) {
    const lo=[bounds.minX,bounds.minY],hi=[bounds.maxX,bounds.maxY],delta=[b[0]-a[0],b[1]-a[1]];
    if (![...lo,...hi].every(Number.isFinite) || lo.some((v,k)=>v>=hi[k])) return {refusal:'Load a valid source frame before picking a stroke.'};
    let start=0,end=1;
    for(let k=0;k<2;k++) {
      if (delta[k]===0) { if(a[k]<lo[k] || a[k]>hi[k]) return {refusal:'The stroke lies outside the source sheet.'}; }
      else {
        const p=(lo[k]-a[k])/delta[k],q=(hi[k]-a[k])/delta[k];
        start=Math.max(start,Math.min(p,q));end=Math.min(end,Math.max(p,q));
      }
    }
    if(start>=end) return {refusal:'The stroke has no visible length within the source sheet.'};
    clipped=start>0 || end<1;
    const origin=a;
    a=origin.map((v,k)=>Math.max(lo[k],Math.min(hi[k],v+start*delta[k])));
    b=origin.map((v,k)=>Math.max(lo[k],Math.min(hi[k],v+end*delta[k])));
  }
  const stops={backward:{reason:tx("picked segment end"),x:a[0],y:a[1]},forward:{reason:tx("picked segment end"),x:b[0],y:b[1]}};
  return { points:[a,b],length_px:Math.hypot(b[0]-a[0],b[1]-a[1]),vertices:[],stops,segs:[hit.seg],
    dash_bridges:0,partial:true,
    origin:{method:'traced',reviewed:false,confidence:.5,confidence_factors:['picked_segment_only'],
      trace:{seed:{seg:hit.seg,x:hit.px,y:hit.py},segs:[hit.seg],selection:'picked_segment',...(clipped?{clipped_to_sheet:true}:{}),stops}} };
}
