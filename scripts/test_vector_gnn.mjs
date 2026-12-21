/**
 * Unit tests for VectorGraphNet (#628) JS inference and netroom integration.
 * Run: node scripts/test_vector_gnn.mjs
 */
import assert from "node:assert/strict";
import {
  classifyVectorGraph,
  GNN_CLASSES,
  CLS_WALL,
  CLS_DOOR,
  CLS_HATCH,
  CLS_FURN,
  DEFAULT_CONF_THRESHOLD,
} from "../frontend/src/lib/vectorGnn.js";
import { buildNet, netRoomAt, setNetOptions } from "../frontend/src/lib/netroom.js";

let passed = 0;
const test = (name, fn) => {
  fn();
  passed++;
  console.log("ok -", name);
};

const FT = 18;
const PEN_WALL = 3 << 4;
const PEN_LIGHT = 1 << 4;

function makeWall(segs, meta, subpaths, x0, y0, x1, y1, thick = 0.5 * FT, pen = PEN_WALL) {
  const dx = x1 - x0, dy = y1 - y0, L = Math.hypot(dx, dy) || 1;
  const nx = (-dy / L) * thick * 0.5, ny = (dx / L) * thick * 0.5;
  for (const [ax, ay, bx, by] of [
    [x0 + nx, y0 + ny, x1 + nx, y1 + ny],
    [x0 - nx, y0 - ny, x1 - nx, y1 - ny],
  ]) {
    const i0 = meta.length;
    segs.push(ax, ay, bx, by);
    meta.push(pen);
    subpaths.push({ i0, i1: i0 + 1, x0: Math.min(ax, bx), y0: Math.min(ay, by), x1: Math.max(ax, bx), y1: Math.max(ay, by), closed: false, flags: pen });
  }
}

function makeRect(segs, meta, subpaths, x0, y0, x1, y1, pen) {
  const i0 = meta.length;
  const pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
  for (let k = 0; k < 4; k++) {
    const [ax, ay] = pts[k], [bx, by] = pts[(k + 1) % 4];
    segs.push(ax, ay, bx, by);
    meta.push(pen);
  }
  subpaths.push({ i0, i1: meta.length, x0, y0, x1, y1, closed: true, flags: pen });
}

test("GNN_CLASSES has all 9 required classes", () => {
  assert.equal(GNN_CLASSES.length, 9);
  assert.equal(GNN_CLASSES[CLS_WALL], "wall_face");
  assert.equal(GNN_CLASSES[CLS_DOOR], "door_swing");
  assert.equal(GNN_CLASSES[CLS_HATCH], "hatch");
  assert.equal(GNN_CLASSES[CLS_FURN], "furniture_casework");
  assert.ok(DEFAULT_CONF_THRESHOLD > 0 && DEFAULT_CONF_THRESHOLD < 1);
});

test("classifyVectorGraph handles empty input gracefully", () => {
  const res = classifyVectorGraph({ segs: [], meta: new Uint8Array(0), subpaths: [] }, FT, []);
  assert.equal(res.classes.length, 0);
  assert.equal(res.confidences.length, 0);
});

test("classifyVectorGraph separates double-line walls from hatch without layer names", () => {
  const segs = [], meta = [], subpaths = [];
  // 20x15 ft room
  makeWall(segs, meta, subpaths, 0, 0, 20 * FT, 0, 0.5 * FT, PEN_LIGHT);
  makeWall(segs, meta, subpaths, 20 * FT, 0, 20 * FT, 15 * FT, 0.5 * FT, PEN_LIGHT);
  makeWall(segs, meta, subpaths, 20 * FT, 15 * FT, 0, 15 * FT, 0.5 * FT, PEN_LIGHT);
  makeWall(segs, meta, subpaths, 0, 15 * FT, 0, 0, 0.5 * FT, PEN_LIGHT);
  const nWallSegs = meta.length;

  // Dense parallel hatch inside
  for (let y = 1 * FT; y < 14 * FT; y += 0.7 * FT) {
    const i0 = meta.length;
    segs.push(1 * FT, y, 19 * FT, y);
    meta.push(PEN_LIGHT);
    subpaths.push({ i0, i1: i0 + 1, x0: 1 * FT, y0: y, x1: 19 * FT, y1: y, closed: false, flags: PEN_LIGHT });
  }

  const res = classifyVectorGraph({ segs, meta: Uint8Array.from(meta), subpaths }, FT, []);
  let wallHits = 0;
  for (let i = 0; i < nWallSegs; i++) {
    if (res.classes[i] === CLS_WALL) wallHits++;
  }
  let hatchHits = 0;
  for (let i = nWallSegs; i < meta.length; i++) {
    if (res.classes[i] === CLS_HATCH) hatchHits++;
  }
  assert.ok(wallHits >= nWallSegs - 1, `expected most wall segs classified as wall_face, got ${wallHits}/${nWallSegs}`);
  assert.ok(hatchHits >= (meta.length - nWallSegs) * 0.7, `expected most hatch segs classified as hatch, got ${hatchHits}/${meta.length - nWallSegs}`);
});

test("netroom.js with GNN traces a uniform-pen room with heavy furniture inside", () => {
  const segs = [], meta = [], subpaths = [];
  const W = 40 * FT, H = 16 * FT, X = 20 * FT;
  // Two-room building with uniform pen (no heavy-pen signal)
  makeWall(segs, meta, subpaths, 0, 0, W, 0, 0.5 * FT, PEN_WALL);
  makeWall(segs, meta, subpaths, W, 0, W, H, 0.5 * FT, PEN_WALL);
  makeWall(segs, meta, subpaths, W, H, 0, H, 0.5 * FT, PEN_WALL);
  makeWall(segs, meta, subpaths, 0, H, 0, 0, 0.5 * FT, PEN_WALL);
  makeWall(segs, meta, subpaths, X, 0, X, H, 0.5 * FT, PEN_WALL);
  // Furniture box + X inside left room
  makeRect(segs, meta, subpaths, 2 * FT, 2 * FT, 6 * FT, 5 * FT, PEN_WALL);
  for (const [ax, ay, bx, by] of [[2 * FT, 2 * FT, 6 * FT, 5 * FT], [6 * FT, 2 * FT, 2 * FT, 5 * FT]]) {
    const i0 = meta.length;
    segs.push(ax, ay, bx, by);
    meta.push(PEN_WALL);
    subpaths.push({ i0, i1: i0 + 1, x0: 2 * FT, y0: 2 * FT, x1: 6 * FT, y1: 5 * FT, closed: false, flags: PEN_WALL });
  }
  setNetOptions({});
  const net = buildNet({ segs, meta: Uint8Array.from(meta), subpaths }, FT, []);
  const r = netRoomAt(net, 10 * FT, 8 * FT, FT);
  assert.ok(r && r.ring.length >= 4, "room traced");
  const areaSf = r.areaPx / (FT * FT);
  const expected = 19.5 * 15.5;
  assert.ok(Math.abs(areaSf - expected) / expected < 0.05, `areaSf=${areaSf.toFixed(1)} expected~${expected}`);
});

console.log(`\n${passed} vector_gnn tests passed`);
