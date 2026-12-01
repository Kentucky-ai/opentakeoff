// Node tests for the tile-pyramid math (lib/tiles.js, ported from
// OpenTakeoff #86): level construction, level selection, tile-grid math,
// visible-tile coverage, and the byte-budgeted LRU (onEvict + the
// visible-set protect provider). No browser, no pdfjs.
// Run: node scripts/test_tiles.mjs   — exits non-zero on any failure.
import {
  TILE_SIZE, MAX_DENSITY, buildLevels, pickLevel, levelDims, tileGrid,
  tileKey, tileRect, visibleTiles, requiredDensity, TileLRU,
} from "../frontend/src/lib/tiles.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

console.log("1. buildLevels — pyramid shape");
{
  const levels = buildLevels(5000, 3000);
  ok(levels.includes(1), "always includes the native 1.0 level");
  ok(levels[levels.length - 1] === MAX_DENSITY, "tops out at MAX_DENSITY");
  ok(levels.every((d, i) => i === 0 || d === levels[i - 1] * 2), "strict powers of two");
}
{
  // the oversized ingested-image case: 7920x5280pt page at RENDER_SCALE=2
  const levels = buildLevels(15840, 10560);
  const { w, h } = levelDims(15840, 10560, levels[0]);
  ok(Math.max(w, h) <= 1536 && Math.max(w, h) >= 384, `coarsest level long edge near MIN_LEVEL_PX (got ${w}x${h})`);
  ok(buildLevels(200, 100)[0] <= 1, "tiny sheet never starts denser than native");
}

console.log("2. pickLevel — least-dense level that covers the request");
{
  const levels = [0.25, 0.5, 1, 2, 4, 8];
  ok(pickLevel(levels, 0.1) === 0, "below the floor -> coarsest");
  ok(pickLevel(levels, 0.25) === 0, "exact match");
  ok(pickLevel(levels, 0.6) === 2, "between levels -> next level up");
  ok(pickLevel(levels, 1.15) === 3, "just past native -> the 2x level");
  ok(pickLevel(levels, 100) === 5, "past the ceiling -> clamps to top");
}

console.log("3. tile-grid math");
{
  const d = levelDims(5000, 3000, 1), g = tileGrid(5000, 3000, 1);
  ok(g.w === d.w && g.h === d.h, "levelDims and tileGrid agree on level px");
  ok(g.cols === Math.ceil(d.w / TILE_SIZE) && g.rows === Math.ceil(d.h / TILE_SIZE), "cols/rows from TILE_SIZE");
  ok(tileKey("A-201", 2, 3, 4) === "A-201:2:3:4" && tileKey("A-201", 2, 3, 4) !== tileKey("A-201", 2, 4, 3), "tileKey stable and distinct");
  const r = tileRect(0, 1, 0, 700, 400);
  ok(r.x === 512 && r.w === 188 && r.h === 400, "edge tiles clip to level bounds");
}

console.log("4. visibleTiles — exact coverage");
{
  const tiles = visibleTiles(2000, 2000, [1], 0, 500, 500, 600, 600);
  const keys = tiles.map((t) => `${t.tx},${t.ty}`).sort();
  ok(JSON.stringify(keys) === JSON.stringify(["0,0", "0,1", "1,0", "1,1"]), "region straddling a tile boundary takes all four neighbors", keys.join(" "));
  ok(visibleTiles(2000, 2000, [1], 0, 3000, 3000, 3100, 3100).length === 0, "out-of-bounds region -> no tiles");
  ok(visibleTiles(2000, 2000, [1], 0, 100, 100, 100, 100).length === 0, "degenerate region -> no tiles");
  ok(requiredDensity(0.575, 2) === 1.15, "requiredDensity = stageScale x dpr");
}

console.log("5. TileLRU — byte budget, protect, onEvict");
{
  const lru = new TileLRU(300);
  lru.set("a", "A", 100); lru.set("b", "B", 100); lru.set("c", "C", 100);
  lru.get("a"); // touch -> MRU
  lru.set("d", "D", 100); // over budget -> evicts b (LRU)
  ok(!lru.has("b") && lru.has("a") && lru.has("c") && lru.has("d"), "evicts least-recently-used once over budget");
}
{
  const lru = new TileLRU(150);
  lru.set("a", "A", 100); lru.set("b", "B", 100);
  lru.evictToBudget(new Set(["b"]));
  ok(lru.has("b") && !lru.has("a"), "explicit protect shields a key from eviction");
}
{
  const lru = new TileLRU(1000);
  lru.set("a", "v1", 100); lru.set("a", "v2", 250);
  ok(lru.size === 250 && lru.get("a") === "v2", "replacing a key replaces its byte accounting");
}
{
  const closed = [];
  const lru = new TileLRU(200, (v) => closed.push(v));
  lru.set("a", "A", 100); lru.set("b", "B", 100); lru.set("c", "C", 100); // evicts A
  lru.set("b", "B2", 100);                                               // replace releases B
  lru.clear();                                                           // releases the rest
  ok(JSON.stringify(closed.slice(0, 2)) === JSON.stringify(["A", "B"]) && closed.length === 4, "onEvict fires for evict, replace, and clear", closed.join(","));
}
{
  const lru = new TileLRU(150, undefined, () => new Set(["visible"]));
  lru.set("visible", "V", 100); lru.set("offscreen", "O", 100);
  ok(lru.has("visible") && !lru.has("offscreen"), "protect provider shields the visible set by default");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
