import {parsePlanLength} from './units.js';
import {manualMetrics,requireSimpleRunCut} from './manualTakeoff.js';
import {resolveCalibration} from './calibration.js';
import {eraseAcross} from './cutout.js';
import {volumeFromArea} from './genericConditions.js';

export const translateGeometry=(shape,[dx,dy])=>({verts_norm:shape.verts_norm.map(([x,y])=>[x+dx,y+dy]),
 ...(shape.verts_norm_holes?{verts_norm_holes:shape.verts_norm_holes.map(r=>r.map(([x,y])=>[x+dx,y+dy]))}:{})});
export function mirrorGeometry(shape,bounds,axis){
 const move=ring=>ring.map(([x,y])=>axis==='h'?[bounds[0]+bounds[2]-x,y]:[x,bounds[1]+bounds[3]-y]);
 return {verts_norm:move(shape.verts_norm),...(shape.verts_norm_holes?{verts_norm_holes:shape.verts_norm_holes.map(move)}:{})};
}
export function rotateGeometry(shape,bounds,dims,quarterTurns=1){
 const turns=((quarterTurns%4)+4)%4;
 if(!turns)return {verts_norm:shape.verts_norm,...(shape.verts_norm_holes?{verts_norm_holes:shape.verts_norm_holes}:{})};
 const w=dims?.w||1,h=dims?.h||1;
 const cx=((bounds[0]+bounds[2])/2)*w,cy=((bounds[1]+bounds[3])/2)*h;
 const rot=([nx,ny])=>{
  let dx=nx*w-cx,dy=ny*h-cy;
  for(let t=0;t<turns;t++){const ox=dx;dx=-dy;dy=ox;}
  return [(cx+dx)/w,(cy+dy)/h];
 };
 return {verts_norm:shape.verts_norm.map(rot),...(shape.verts_norm_holes?{verts_norm_holes:shape.verts_norm_holes.map(r=>r.map(rot))}:{})};
}
export function clampMove(rows,delta){
 const lo=[-Infinity,-Infinity],hi=[Infinity,Infinity];
 for(const {shape,dims}of rows)for(const p of [...shape.verts_norm,...(shape.verts_norm_holes||[]).flat()])for(let i=0;i<2;i++){
  const size=i?dims.h:dims.w;lo[i]=Math.max(lo[i],-p[i]*size);hi[i]=Math.min(hi[i],(1-p[i])*size);
 }
 return delta.map((v,i)=>Math.max(lo[i],Math.min(hi[i],v)));
}
// Exact entries are in physical feet and degrees, including legacy X/Y scales.
// Coordinates remain on the original sheet; the normal authoring gate validates
// the complete result against regional boundaries and supported topology.
export function exactGeometry({points,dims,calibration,length,width,angle=0,rectangle=false}){
 if(!points.length)throw Error('Place the first point on the plan.');
 const anchor=rectangle?points[0]:points.at(-1);
 const ruler=resolveCalibration(calibration,'linear',{verts_norm:[anchor]});
 if(ruler.status!=='resolved')throw Error(ruler.reason||'Set the sheet scale first.');
 if(!(length>0)||!Number.isFinite(length)||!Number.isFinite(angle)||(rectangle&&(!(width>0)||!Number.isFinite(width))))throw Error('Enter positive dimensions and a finite angle.');
 const sx=dims.w*(ruler.axis_upp?.x??ruler.upp),sy=dims.h*(ruler.axis_upp?.y??ruler.upp),a=angle*Math.PI/180;
 if(!(sx>0&&sy>0))throw Error('Open the source sheet before entering dimensions.');
 const u=[Math.cos(a)/sx,Math.sin(a)/sy],v=[-Math.sin(a)/sx,Math.cos(a)/sy];
 const add=(du,dv)=>[anchor[0]+du*u[0]+dv*v[0],anchor[1]+du*u[1]+dv*v[1]];
 return rectangle?[anchor,add(length,0),add(length,width),add(0,width)]:[...points,add(length,0)];
}
/** The condition a Cut takes area from: the active one unless the person picked "All conditions". The cut once
 * defaulted to every condition under it, so an exterior soffit cut around the building footprint deleted every ceiling,
 * demo and control-joint takeoff inside it (drywall trade check 2026-11-21). With no active condition it cuts all. */
export const DEFAULT_CUT_TARGET='active';
export function cutConditionId(target,activeCond){return target==='all'||!activeCond?null:activeCond;}
export function planErase({shapes,panel,ring,conditions,frame,conditionId=null}){
 const byId=new Map(shapes.map(s=>[s.id,s])),conds=new Map(conditions.map(c=>[c.id,c]));
 const norm=r=>r.map(([x,y])=>[(x-panel.xOffset)/panel.img.w,y/panel.img.h]);
 const toPx=r=>r.map(([x,y])=>[x*panel.img.w+panel.xOffset,y*panel.img.h]);
 const xs=ring.map(p=>p[0]),ys=ring.map(p=>p[1]);
 const candidates=shapes.filter(s=>s.sheet_id===panel.key&&(!conditionId||s.condition_id===conditionId)&&['floor_area','linear','surface_area'].includes(s.measure_role)).map(s=>({id:s.id,run:s.measure_role!=='floor_area',outerPx:toPx(s.verts_norm),holesPx:(s.verts_norm_holes||[]).map(toPx)}))
  .filter(c=>c.outerPx.some(p=>p[0]>=Math.min(...xs)&&p[0]<=Math.max(...xs)&&p[1]>=Math.min(...ys)&&p[1]<=Math.max(...ys))||!(Math.max(...c.outerPx.map(p=>p[0]))<Math.min(...xs)||Math.min(...c.outerPx.map(p=>p[0]))>Math.max(...xs)||Math.max(...c.outerPx.map(p=>p[1]))<Math.min(...ys)||Math.min(...c.outerPx.map(p=>p[1]))>Math.max(...ys)));
 const hits=eraseAcross(candidates,ring),targets=[],deleteIds=[],mint=[],refused=[],retained=[],affected=[],removed={floor_sf:0,wall_sf:0,linear_lf:0,volume_cy:0};
 for(const hit of hits){
  const src=byId.get(hit.id),cond=conds.get(src.condition_id);let pieces=[];
  try{
   if(src.curved)throw Error('Curved geometry needs a new trace.');
   const prior=manualMetrics(src,frame,frame.units_per_px,cond,frame);
   if(hit.kind==='erased')deleteIds.push(src.id);
   else if(hit.kind==='cut'){
    if(src.stair)throw Error('Edit this stair in the stair card.');
    if(hit.run){requireSimpleRunCut(src);pieces=hit.runs.map(r=>({...src,verts_norm:norm(r)}));}
    else pieces=[{...src,verts_norm:norm(hit.outer),verts_norm_holes:hit.holes.map(norm)}];
    pieces=pieces.map(s=>({...s,computed:manualMetrics(s,frame,frame.units_per_px,cond,frame)}));
    const [first,...rest]=pieces;
    targets.push({id:src.id,next:{verts_norm:first.verts_norm,...(!hit.run?{verts_norm_holes:first.verts_norm_holes}:{}),computed:first.computed}});
    for(const piece of rest){const {id,gid,...carry}=piece;mint.push(carry);}
   }else throw Error('This cut would split a room into separate areas.');
   const after=pieces.reduce((t,s)=>({area_sf:t.area_sf+s.computed.area_sf,perimeter_lf:t.perimeter_lf+s.computed.perimeter_lf}),{area_sf:0,perimeter_lf:0});
   if(src.measure_role==='linear')removed.linear_lf+=prior.perimeter_lf-after.perimeter_lf;
   else if(src.measure_role==='surface_area')removed.wall_sf+=prior.area_sf-after.area_sf;
   else {removed.floor_sf+=prior.area_sf-after.area_sf;removed.volume_cy+=volumeFromArea(prior.area_sf-after.area_sf,cond?.params?.depth_ft??cond?.depth_ft,cond?.parameter_metadata?.depth_ft)||0;}
   retained.push(...pieces);affected.push(src);
  }catch(error){refused.push({id:src.id,reason:error.message});}
 }
 return {targets,deleteIds,mint,refused,retained,affected,removed};
}

export function parseExactLength(raw,units='imperial'){
 return parsePlanLength(raw,units);
}
