// Net room engine (OT #330/#334 port): rooms are FACES of the wall network,
// not a raster flood. Synthetic proof that the mechanism works end to end —
// two rooms sharing a wall with a doorway, at 18 px/ft — plus the ink slice's
// own contracts (polyline arcs get SEG_CURVE, a hatch lattice softens its
// interior rows and keeps its edges, a text-filled small box is a tag). The
// corpus is synthetic: it proves the mechanism, it does not set thresholds.
import assert from "node:assert/strict";
import { buildNet, netRoomAt, netRoomAtSealed, setNetOptions, alignRoomToWallFaces } from "../frontend/src/lib/netroom.js";
import { markPolylineArcs, classifyHatchSegs, classifyTagBoxSegs, SEG_CURVE, SEG_POLYARC, SEG_FILLONLY } from "../frontend/src/lib/ink.js";

let n = 0;
const test = (name, fn) => { fn(); n++; console.log("ok -", name); };

const FT = 18;                       // px per foot
const PEN = 2 << 4;                  // a 2-px pen in the meta high nibble
function seg(segs, meta, x1, y1, x2, y2, flags = PEN) { segs.push(x1, y1, x2, y2); meta.push(flags); }
function wall(segs, meta, x1, y1, x2, y2, t = 0.5 * FT) {
  // a DOUBLE-LINE wall: two parallel faces `t` apart (how a plan draws it)
  const dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy) || 1, nx = -dy / L * t / 2, ny = dx / L * t / 2;
  seg(segs, meta, x1 + nx, y1 + ny, x2 + nx, y2 + ny);
  seg(segs, meta, x1 - nx, y1 - ny, x2 - nx, y2 - ny);
}
// The engine admits walls through SUBPATHS (the drawn figure per segment) — a
// sheet with none admits nothing. Every segment here is its own stroked figure.
function subpathsFor(segs, meta) {
  const out = [];
  for (let i = 0; i < meta.length; i++) {
    const x1 = segs[i * 4], y1 = segs[i * 4 + 1], x2 = segs[i * 4 + 2], y2 = segs[i * 4 + 3];
    out.push({ i0: i, i1: i + 1, x0: Math.min(x1, x2), y0: Math.min(y1, y2), x1: Math.max(x1, x2), y1: Math.max(y1, y2), closed: false, flags: meta[i], fillLum: 0 });
  }
  return out;
}
function ringArea(r) { let a = 0; for (let i = 0; i < r.length; i++) { const p = r[i], q = r[(i + 1) % r.length]; a += p[0] * q[1] - q[0] * p[1]; } return Math.abs(a) / 2; }

// A 30 ft × 20 ft box split by a wall at x = 15 ft, with a 3 ft doorway in it.
function twoRooms() {
  const segs = [], meta = [];
  const W = 30 * FT, H = 20 * FT, X = 15 * FT;
  wall(segs, meta, 0, 0, W, 0); wall(segs, meta, W, 0, W, H); wall(segs, meta, W, H, 0, H); wall(segs, meta, 0, H, 0, 0);
  wall(segs, meta, X, 0, X, 8 * FT);           // partition, doorway 8..11 ft
  wall(segs, meta, X, 11 * FT, X, H);
  // the door: a leaf and a tessellated quarter-circle swing into the left room
  const cx = X, cy = 8 * FT, r = 3 * FT;
  seg(segs, meta, cx, cy, cx - r, cy, 1 << 4);
  let px = cx - r, py = cy;
  for (let k = 1; k <= 12; k++) { const a = Math.PI + (Math.PI / 2) * (k / 12); const qx = cx + r * Math.cos(a), qy = cy - r * Math.sin(a) * -1; seg(segs, meta, px, py, qx, qy, 1 << 4); px = qx; py = qy; }
  return { segs, meta: Uint8Array.from(meta), W, H, X };
}

test("buildNet: two walled rooms with a doorway → two faces, each room its own area", () => {
  const g = twoRooms();
  const net = buildNet({ segs: g.segs, meta: g.meta, subpaths: subpathsFor(g.segs, g.meta) }, FT, []);
  assert.ok(net && net.arr && net.arr.faces.length >= 2, `faces=${net?.arr?.faces?.length}`);
  const left = netRoomAt(net, 5 * FT, 15 * FT, FT);
  const right = netRoomAt(net, 25 * FT, 15 * FT, FT);
  assert.ok(left && left.ring.length >= 4, "left room traced");
  assert.ok(right && right.ring.length >= 4, "right room traced");
  const lsf = ringArea(left.ring) / (FT * FT), rsf = ringArea(right.ring) / (FT * FT);
  // wall-to-wall on the finish face: 15 ft − half-walls ≈ 14.5 × 19.5 = 282.75 SF each
  assert.ok(Math.abs(lsf - 282.75) / 282.75 < 0.05, `left ${lsf.toFixed(1)} SF`);
  assert.ok(Math.abs(rsf - 282.75) / 282.75 < 0.05, `right ${rsf.toFixed(1)} SF`);
  assert.ok(Math.abs(left.areaPx / (FT * FT) - lsf) < 1, "areaPx agrees with the ring");
  // the two rooms never share floor
  const xs = left.ring.map((p) => p[0]);
  assert.ok(Math.max(...xs) <= g.X + 0.6 * FT, "left room stops at the partition");
});

// A 20 × 15 ft room whose east wall has a bare opening between two wall ends that do not line up (the lower run
// sits 1.2 ft east of the upper one, as an existing wall tied into a new jamb does): no leaf, no swing, no collinear
// pair for the line-end closure. The first trace leaves the room open; the sealed second try closes it and says so.
function leakyRoom(gapFt) {
  const segs = [], meta = [];
  const W = 24 * FT, H = 20 * FT, J = 1.2 * FT;
  wall(segs, meta, 0, 0, W, 0); wall(segs, meta, W + J, H, 0, H); wall(segs, meta, 0, H, 0, 0);
  wall(segs, meta, W, 0, W, 8 * FT);
  wall(segs, meta, W + J, (8 + gapFt) * FT, W + J, H);
  // a second, closed room beside it: the room under test must not span the whole drawing (the engine refuses that)
  const X0 = 40 * FT;
  wall(segs, meta, X0, 0, X0 + 20 * FT, 0); wall(segs, meta, X0 + 20 * FT, 0, X0 + 20 * FT, H);
  wall(segs, meta, X0 + 20 * FT, H, X0, H); wall(segs, meta, X0, H, X0, 0);
  const geometry = { segs, meta: Uint8Array.from(meta), subpaths: subpathsFor(segs, meta) };
  return { geometry, W, H };
}
test("netRoomAtSealed: a room open through a 3.5 ft jog-gap closes on the second try and says it bridged one gap", () => {
  const { geometry, W, H } = leakyRoom(3.5);
  setNetOptions({});
  const net = buildNet(geometry, FT, []);
  const x = W / 2, y = H / 2;
  assert.equal(netRoomAt(net, x, y, FT), null, "first trace: open");
  const r = netRoomAtSealed(geometry, FT, [], net, x, y);
  assert.ok(r && r.ring.length >= 4, "sealed trace closes the room");
  const sf = r.areaPx / (FT * FT);
  assert.ok(sf > 380 && sf < 500, `area ${sf.toFixed(1)} SF`);
  assert.ok(r.sealed_gaps >= 1 && r.sealed_lf >= 1, `reports its bridges (${r.sealed_gaps} gaps, ${r.sealed_lf} LF)`);
  setNetOptions({});
});
test("netRoomAtSealed: a gap wider than a door (9 ft) is an open plan, not a room: stays null", () => {
  const { geometry, W, H } = leakyRoom(9);
  setNetOptions({});
  const net = buildNet(geometry, FT, []);
  assert.equal(netRoomAtSealed(geometry, FT, [], net, W / 2, H / 2), null);
});

test("netRoomAt: a click outside every enclosed space refuses (null), never a phantom", () => {
  const g = twoRooms();
  const net = buildNet({ segs: g.segs, meta: g.meta, subpaths: subpathsFor(g.segs, g.meta) }, FT, []);
  assert.equal(netRoomAt(net, -5 * FT, -5 * FT, FT), null);
});

test("markPolylineArcs: a tessellated quarter-circle gets SEG_CURVE|SEG_POLYARC; straight runs don't", () => {
  const segs = [], meta = [];
  const cx = 100, cy = 100, r = 50;
  let px = cx + r, py = cy;
  for (let k = 1; k <= 10; k++) { const a = (Math.PI / 2) * (k / 10); const qx = cx + r * Math.cos(a), qy = cy + r * Math.sin(a); seg(segs, meta, px, py, qx, qy); px = qx; py = qy; }
  for (let k = 0; k < 6; k++) seg(segs, meta, 300 + k * 10, 300, 310 + k * 10, 300);   // a dashed straight line
  const m = Uint8Array.from(meta);
  const marked = markPolylineArcs(segs, m);
  assert.ok(marked >= 8, `marked ${marked} chords`);
  for (let i = 0; i < 10; i++) assert.ok(m[i] & SEG_CURVE && m[i] & SEG_POLYARC, `chord ${i} marked`);
  for (let i = 10; i < 16; i++) assert.equal(m[i] & SEG_CURVE, 0, `straight ${i} untouched`);
});

test("classifyHatchSegs: interior rows of an equal-pitch lattice soften, the outermost rows stay hard", () => {
  const segs = [], meta = [];
  for (let k = 0; k < 9; k++) seg(segs, meta, 0, 10 + k * 6, 200, 10 + k * 6, 1 << 4);   // 9 rows, pitch 6 px
  seg(segs, meta, 0, 400, 200, 400, 1 << 4);                                              // a lone line far away
  const soft = classifyHatchSegs(segs, Uint8Array.from(meta), 1, 24);
  assert.equal(soft[0], 0, "first row is an edge — hard"); assert.equal(soft[8], 0, "last row is an edge — hard");
  for (let k = 1; k < 8; k++) assert.equal(soft[k], 1, `row ${k} soft`);
  assert.equal(soft[9], 0, "a lone line is not hatch");
});

test("classifyTagBoxSegs: a small closed box FILLED with text softens; the same box empty stays hard", () => {
  const segs = [], meta = [];
  const box = (x, y, w, h) => { const i0 = meta.length; seg(segs, meta, x, y, x + w, y); seg(segs, meta, x + w, y, x + w, y + h); seg(segs, meta, x + w, y + h, x, y + h); seg(segs, meta, x, y + h, x, y); return { i0, i1: meta.length, x0: x, y0: y, x1: x + w, y1: y + h, closed: true, flags: PEN, fillLum: 0 }; };
  const a = box(10, 10, 30, 14), b = box(100, 100, 30, 14);
  const texts = [{ x: 12, y: 22, w: 26, h: 10 }];   // "101" sitting inside box a
  const soft = classifyTagBoxSegs(segs, Uint8Array.from(meta), [a, b], texts, 1, FT);
  for (let i = a.i0; i < a.i1; i++) assert.equal(soft[i], 1, "tag box soft");
  for (let i = b.i0; i < b.i1; i++) assert.equal(soft[i], 0, "empty box hard");
});

test("filled PDF text masks and underlines never become wall material", () => {
  const g=twoRooms(),segs=g.segs.slice(),meta=Array.from(g.meta),paths=subpathsFor(segs,meta);
  const before=netRoomAt(buildNet({segs:g.segs,meta:g.meta,subpaths:subpathsFor(g.segs,g.meta)},FT,[]),5*FT,15*FT,FT);
  const mask=(x,y,w,h)=>{
    const i0=meta.length,flags=PEN|SEG_FILLONLY;
    for(const [a,b] of [[[x,y],[x+w,y]],[[x+w,y],[x+w,y+h]],[[x+w,y+h],[x,y+h]],[[x,y+h],[x,y]]])seg(segs,meta,...a,...b,flags);
    paths.push({i0,i1:meta.length,x0:x,y0:y,x1:x+w,y1:y+h,closed:true,flags,fillLum:0});
  };
  mask(20,150,30,14);mask(20,164,30,1);
  // Same fractional-origin mismatch as the real OFFICE label's PDF mask.
  const texts=[{x:19.9992,y:162,w:30,h:12,str:'OFFICE'}];
  const net=buildNet({segs,meta:Uint8Array.from(meta),subpaths:paths},FT,texts);
  const after=netRoomAt(net,5*FT,15*FT,FT);
  assert.deepEqual(after.ring,before.ring,'a room with a masked label has exactly the same boundary as its unlabeled version');
  assert.equal(net.poche.length,0,'filled annotation masks are not poché');
  assert.equal(net.diag.tagbox.at(-1),1,'underline is annotation too');
});

test("a narrow wall behind a wider text run stays wall evidence",()=>{
  const segs=[0,0,5,0,5,0,5,150,5,150,0,150,0,150,0,0],meta=Uint8Array.from([PEN,PEN,PEN,PEN]);
  const path={i0:0,i1:4,x0:0,y0:0,x1:5,y1:150,closed:true,flags:PEN|SEG_FILLONLY};
  const flags=classifyTagBoxSegs(segs,meta,[path],[{x:-12,y:80,w:30,h:12}],1,FT);
  assert(flags.every(v=>v===0),'text crossing a wall does not erase the wall');
});

test("room alignment uses actual wall faces and keeps a simple boundary",()=>{
  const lines=[[0,0,100,0],[100,0,100,100],[100,100,0,100],[0,100,0,0]];
  const ring=alignRoomToWallFaces([[1,2],[99,1],[98,99],[1,98]],{lines},20);
  assert.deepEqual(ring,[[0,0],[100,0],[100,100],[0,100]]);
});

test("manual split is a real barrier in the line-wall engine",()=>{
  const g=twoRooms(),geometry={segs:g.segs,meta:g.meta,subpaths:subpathsFor(g.segs,g.meta)};
  setNetOptions({});const whole=netRoomAt(buildNet(geometry,FT,[]),3*FT,15*FT,FT);
  setNetOptions({SPLITS:[[[7*FT,-FT],[7*FT,21*FT]]]});
  const piece=netRoomAt(buildNet(geometry,FT,[]),3*FT,15*FT,FT);
  setNetOptions({});
  assert(piece&&ringArea(piece.ring)<.6*ringArea(whole.ring),'the explicit split cannot be merged back into its neighboring room');
});

test("large numeric code-plan masks soften without erasing a small utility room",()=>{
  const segs=[],meta=[],paths=[];
  const box=(x,y,w,h)=>{const i0=meta.length,flags=PEN|SEG_FILLONLY;
    for(const [a,b]of [[[x,y],[x+w,y]],[[x+w,y],[x+w,y+h]],[[x+w,y+h],[x,y+h]],[[x,y+h],[x,y]]])seg(segs,meta,...a,...b,flags);
    const p={i0,i1:meta.length,x0:x,y0:y,x1:x+w,y1:y+h,closed:true,flags};paths.push(p);return p;};
  const tag=box(10,10,3.5*FT,2.43*FT),utility=box(200,10,3*FT,4*FT);
  const texts=[{str:'150',x:10,y:10+1.93*FT,w:3.53*FT,h:2.13*FT},{str:'12 SF',x:208,y:40,w:30,h:12}];
  const soft=classifyTagBoxSegs(segs,Uint8Array.from(meta),paths,texts,1,FT);
  assert(soft.slice(tag.i0,tag.i1).every(v=>v===1),'the actual 8.5 SF code-plan number mask is annotation');
  assert(soft.slice(utility.i0,utility.i1).every(v=>v===0),'a 12 SF room with a normal area label remains bounded');
});

console.log(`\n${n} netroom tests passed`);
