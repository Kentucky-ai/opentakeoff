import { pointInPoly, distToSeg } from './geometry.js';

// Only enclosed items. In a concave room, even a line with both ends inside
// may cross the corridor. Test each interval between boundary crossings.
export function enclosed(points, ring, closed = false) {
  if (!points.length || ring.length < 3) return false;
  const edges = ring.map((a, i) => [a, ring[(i + 1) % ring.length]]);
  const inside = ([x,y]) => pointInPoly(x,y,ring) ||
    edges.some(([a,b]) => distToSeg(x,y,...a,...b) < 1e-6);
  if (!points.every(inside)) return false;
  const sub = (a,b) => [a[0]-b[0], a[1]-b[1]];
  const cross = (a,b) => a[0]*b[1] - a[1]*b[0];
  for (let i = 0; i < points.length - (closed ? 0 : 1); i++) {
    const a = points[i], v = sub(points[(i+1)%points.length], a);
    const cuts = [0,1];
    for (const [c,d] of edges) {
      const w = sub(d,c), denom = cross(v,w);
      if (!denom) continue;
      const t = cross(sub(c,a),w)/denom, u = cross(sub(c,a),v)/denom;
      if (t > 0 && t < 1 && u >= 0 && u <= 1) cuts.push(t);
    }
    cuts.sort((x,y) => x-y);
    for (let j=1; j<cuts.length; j++) {
      const t = (cuts[j-1]+cuts[j])/2;
      if (!inside([a[0]+v[0]*t,a[1]+v[1]*t])) return false;
    }
  }
  return true;
}

export function corners([[x,y],[u,v]]) {
  return [[x,y],[u,y],[u,v],[x,v]];
}
