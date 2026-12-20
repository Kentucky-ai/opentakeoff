// The Precise matcher's ink raster must be a superset: wherever a sheet segment could answer for a stroke sample (within
// the tolerance and inside the six-degree direction gate) or an endpoint lies within the tolerance, the raster says so.
// scoreAt skips and bounds placements on its word; one missed bit would silently change a sweep.
import assert from 'node:assert/strict';
import {InkMask} from '../frontend/src/lib/symbolsweep.ts';
let s=20261215;const rnd=()=>{s=(s*1103515245+12345)%2147483648;return s/2147483648;};
const dist=(px,py,ax,ay,bx,by)=>{const dx=bx-ax,dy=by-ay,L2=dx*dx+dy*dy,t=L2?Math.max(0,Math.min(1,((px-ax)*dx+(py-ay)*dy)/L2)):0;return Math.hypot(px-(ax+t*dx),py-(ay+t*dy));};
const angleCos=Math.cos(Math.PI/30);
let checked=0;
for(const tol of [2,2.0000000000000004,1.5,3]){
  const segs=[];
  for(let i=0;i<400;i++){const x=rnd()*300,y=rnd()*200,L=rnd()<.1?0:rnd()*80,a=rnd()<.5?Math.floor(rnd()*4)*Math.PI/2:rnd()*2*Math.PI;segs.push(x,y,x+L*Math.cos(a),y+L*Math.sin(a));}
  const lengths=Float64Array.from({length:segs.length/4},(_,i)=>Math.hypot(segs[i*4+2]-segs[i*4],segs[i*4+3]-segs[i*4+1]));
  const ink=new InkMask(segs,lengths,tol);
  for(let q=0;q<20000;q++){
    const j=Math.floor(rnd()*lengths.length),u=rnd();
    // a point near segment j (sometimes right at the tolerance), and a stroke direction near its own
    const ax=segs[j*4],ay=segs[j*4+1],bx=segs[j*4+2],by=segs[j*4+3];
    const r=tol*(rnd()<.3?1:rnd()),t=rnd()*2*Math.PI;
    const x=ax+(bx-ax)*u+r*Math.cos(t),y=ay+(by-ay)*u+r*Math.sin(t);
    const th=Math.atan2(by-ay,bx-ax)+(rnd()-.5)*Math.PI/14+(rnd()<.5?Math.PI:0);
    const sdx=Math.cos(th),sdy=Math.sin(th);
    if(lengths[j]&&dist(x,y,ax,ay,bx,by)<=tol&&Math.abs((sdx*(bx-ax)+sdy*(by-ay))/lengths[j])>=angleCos){
      assert.ok(ink.dirAt(x,y)&InkMask.gateBits(sdx,sdy),`segment ${j} answers at ${x},${y} (tol ${tol}) but the raster is clear`);checked++;
    }
    for(const [ex,ey] of [[ax,ay],[bx,by]])if(Math.hypot(x-ex,y-ey)<=tol){assert.ok(ink.endAt(x,y),`endpoint of ${j} within ${tol} of ${x},${y}`);checked++;}
  }
}
assert.equal(InkMask.gateBits(0,0),0,'a zero-length stroke is covered by nothing');
assert.ok(checked>10000);
console.log(`ink raster is a superset on ${checked} answering samples`);
