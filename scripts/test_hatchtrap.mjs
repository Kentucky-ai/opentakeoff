// The whole-floor hatch trap — the calibrated
// sub-room escalation tier and the detect-drive legend-box guard.
//
// The live failure: a CMW finish plan hatches the ENTIRE floor with a running
// bond. The strict flood traps inside one tile cell (~1 SF), the cell's
// boundary reads moderately-hard (a door header caps one side), and the
// grow-but-verify cap rejects the ~80× escalation to the real room — so the
// tile cell SHIPS as a confident wrong room. When the sheet is calibrated, a
// bounded fill smaller than any real finished space is a pattern cell by
// definition: it escalates as trapped, and a result that STAYS sub-room
// reports tiny, never ok.
import assert from "node:assert/strict";
import {
  buildMask, floodRegion, minRoomCells, MIN_ROOM_SF,
} from "../frontend/src/lib/oneclick.js";
import { isLegendBox, LEGEND_MIN_ROWS } from "../mcp/detect.js";

let n = 0;
const t = (name, fn) => { fn(); n++; };

const M = (w, flags = 0) => ((flags & 0x0f) | ((w & 15) << 4));
function build(list) {
  const segs = [], meta = [];
  for (const [x0, y0, x1, y1, w, f] of list) { segs.push(x0, y0, x1, y1); meta.push(M(w, f || 0)); }
  return { segs, meta: Uint8Array.from(meta) };
}
const line = (x0, y0, x1, y1, w, f) => [x0, y0, x1, y1, w, f];

// One hatched room: heavy frame, light courses every 6 px, and a heavy header
// capping the seed's own cell so its strict boundary reads moderately hard —
// the exact band where grow-but-verify used to reject the escalation.
function hatchedRoom() {
  const list = [
    line(10, 10, 110, 10, 3), line(10, 110, 110, 110, 3),
    line(10, 10, 10, 110, 3), line(110, 10, 110, 110, 3),
    ...Array.from({ length: 8 }, (_, i) => line(150, 20 + i * 8, 220, 20 + i * 8, 3)), // heavy class ballast
    line(10, 58, 110, 58, 3),                       // full-width header — caps the seed's cell hard
  ];
  for (let y = 22; y < 110; y += 12) list.push(line(10, y, 110, y, 1)); // courses — cells thick enough to pass MIN_THICK
  for (let i = 0; i < 40; i++) list.push(line(160, 100 + i * 2, 175, 100 + i * 2, 1)); // short light filler
  return build(list);
}

t("minRoomCells converts the SF floor through the calibration, 0 when uncalibrated", () => {
  assert.equal(minRoomCells(0, 1), 0);
  assert.equal(minRoomCells(0.05, 0), 0);
  // 0.05 ft per mask cell ⇒ 0.0025 SF per cell ⇒ 5 SF = 2000 cells
  assert.equal(minRoomCells(0.05, 1), Math.ceil(MIN_ROOM_SF / 0.0025));
});

t("without the tier, the strict tile cell survives; with it, the room floods whole", () => {
  const room = hatchedRoom();
  const mo = buildMask(room.segs, 280, 200, 3000, room.meta);
  assert.ok(mo.softCount > 0, "courses must plot soft");
  const before = floodRegion(mo, 60, 64, 0.35);
  const after = floodRegion(mo, 60, 64, 0.35, 2000);
  assert.equal(after.status, "ok");
  assert.ok(after.hatchFiltered, "the tier must have escalated");
  assert.ok(after.count >= 2000, `escaped the cell (${after.count} cells)`);
  assert.ok(after.count > (before.count || 0), "the tier can only grow the answer");
  assert.ok((before.count || 0) < 2000, `without the tier the strict cell survives (${before.count} cells)`);
});

t("a result that STAYS sub-room reports tiny, never ok", () => {
  // seed inside the heavy ballast block top-right: a genuinely small cavity
  const room = hatchedRoom();
  const mo = buildMask(room.segs, 280, 200, 3000, room.meta);
  const r = floodRegion(mo, 180, 24, 0.35, 5000);
  assert.notEqual(r.status, "ok", `sub-room must not report ok (got ${r.status})`);
});

t("legend box: a ring enclosing finish-schedule rows is recognized", () => {
  const ring = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.2], [0.1, 0.2]];
  const rows = ["FLOOR", "CEILING", "WALL", "BASE", "SPECIAL"].map((w, i) => (
    { text: w, bbox: [0.12, 0.11 + i * 0.015, 0.16, 0.12 + i * 0.015] }));
  assert.equal(isLegendBox(ring, rows), true);
  assert.equal(LEGEND_MIN_ROWS <= rows.length, true);
});

t("legend box: a real room is not — keywords outside the ring, or too few", () => {
  const ring = [[0.5, 0.5], [0.7, 0.5], [0.7, 0.7], [0.5, 0.7]];
  const outside = ["FLOOR", "CEILING", "WALL", "BASE"].map((w, i) => (
    { text: w, bbox: [0.1, 0.1 + i * 0.02, 0.14, 0.11 + i * 0.02] }));
  assert.equal(isLegendBox(ring, outside), false);
  const sparse = [{ text: "FLOOR", bbox: [0.55, 0.55, 0.6, 0.56] },
                  { text: "TREATMENT", bbox: [0.55, 0.6, 0.62, 0.61] }];
  assert.equal(isLegendBox(ring, sparse), false);
  assert.equal(isLegendBox(ring, null), false);
});

console.log(`hatchTrap: ${n} tests passed`);
