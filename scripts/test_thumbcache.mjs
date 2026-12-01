// Thumbnail cache — the point of it is that it OUTLIVES a canvas mount, so that is what
// this pins. The cache was a useRef inside TakeoffCanvas: leaving the canvas threw away every
// thumbnail, and coming back re-rasterized all 96 pages of a large set through pdf.js one
// at a time. Everything here is the behaviour that makes the second visit free.
import assert from "node:assert";
import { thumbCacheFor, sheetShaSig, _resetThumbCaches } from "../frontend/src/lib/thumbCache.js";

let n = 0;
const test = (name, fn) => { fn(); n++; };

const SHEETS = [
  { name: "arch.pdf", sha256: "aaa" },
  { name: "specs.pdf", sha256: "bbb" },
];

test("the same project+revision gets the SAME map back — a remount keeps its thumbnails", () => {
  _resetThumbCaches();
  const sig = sheetShaSig(SHEETS);
  thumbCacheFor("p1", sig).set("arch.pdf", "data:jpeg,one");
  // ...canvas unmounts, estimator goes to the project page, comes back: fresh mount, same call
  const again = thumbCacheFor("p1", sig);
  assert.equal(again.get("arch.pdf"), "data:jpeg,one");
  assert.equal(again.size, 1);
});

test("a re-uploaded sheet changes the signature and mints an EMPTY map", () => {
  _resetThumbCaches();
  thumbCacheFor("p1", sheetShaSig(SHEETS)).set("arch.pdf", "data:jpeg,old");
  const revised = sheetShaSig([{ name: "arch.pdf", sha256: "ZZZ" }, SHEETS[1]]);
  const fresh = thumbCacheFor("p1", revised);
  assert.equal(fresh.size, 0, "a revision must never show yesterday's paper");
  assert.equal(fresh.get("arch.pdf"), undefined);
});

test("a superseded revision's map is dropped, not left to leak", () => {
  _resetThumbCaches();
  thumbCacheFor("p1", "sig-a").set("k", "v");
  thumbCacheFor("p1", "sig-b");                  // supersedes sig-a
  // going back to sig-a must NOT resurrect the stale thumbnails
  assert.equal(thumbCacheFor("p1", "sig-a").size, 0);
});

test("projects are isolated", () => {
  _resetThumbCaches();
  thumbCacheFor("p1", "s").set("arch.pdf", "one");
  thumbCacheFor("p2", "s").set("arch.pdf", "two");
  assert.equal(thumbCacheFor("p1", "s").get("arch.pdf"), "one");
  assert.equal(thumbCacheFor("p2", "s").get("arch.pdf"), "two");
});

test("capacity is bounded — the least recently USED project is evicted", () => {
  _resetThumbCaches();
  for (const p of ["a", "b", "c", "d"]) thumbCacheFor(p, "s").set("k", p);
  thumbCacheFor("a", "s");                       // touch "a" so "b" is now the coldest
  thumbCacheFor("e", "s").set("k", "e");         // 5th project — one must go
  assert.equal(thumbCacheFor("a", "s").get("k"), "a", "recently used must survive");
  assert.equal(thumbCacheFor("b", "s").get("k"), undefined, "coldest project evicted");
});

test("the signature ignores file ORDER but not file identity", () => {
  assert.equal(sheetShaSig(SHEETS), sheetShaSig([...SHEETS].reverse()));
  assert.notEqual(sheetShaSig(SHEETS), sheetShaSig([SHEETS[0]]));
});

// ── the remount path, which is the whole point ──────────────────────────────
test("an unversioned call never evicts the real cache", () => {
  _resetThumbCaches();
  const sig = sheetShaSig(SHEETS);
  thumbCacheFor("p1", sig).set("arch.pdf", "kept");
  thumbCacheFor("p1");                       // canvas remounts before the sheet list arrives
  assert.equal(thumbCacheFor("p1", sig).get("arch.pdf"), "kept",
    "mounting the canvas must not throw away the previous visit's thumbnails");
});

test("project -> canvas -> project -> canvas keeps every thumbnail", () => {
  _resetThumbCaches();
  const sig = sheetShaSig(SHEETS);
  const visit = () => { thumbCacheFor("p1"); return thumbCacheFor("p1", sig); };   // mount, then sheets load
  const first = visit();
  for (let i = 1; i <= 19; i++) first.set(`arch.pdf#${i}`, `thumb${i}`);
  const second = visit();
  assert.equal(second.size, 19, "all 19 sheets should still be cached on the return visit");
  assert.equal(second.get("arch.pdf#7"), "thumb7");
});

test("a superseded or evicted map releases its blob URLs; a live one keeps them", () => {
  _resetThumbCaches();
  const revoked = [];
  const original = URL.revokeObjectURL;
  URL.revokeObjectURL = (url) => revoked.push(url);
  try {
    thumbCacheFor("p1", "rev1").set("arch.pdf", "blob:one");
    thumbCacheFor("p1", "rev1").set("specs.pdf", "data:image/jpeg;base64,AA");
    thumbCacheFor("p1", "rev2").set("arch.pdf", "blob:two");   // revision 2 supersedes revision 1
    assert.deepEqual(revoked, ["blob:one"]);
    for (const project of ["p2", "p3", "p4"]) thumbCacheFor(project, "r").set("a", `blob:${project}`);
    assert.deepEqual(revoked, ["blob:one"]);
    thumbCacheFor("p5", "r");   // a fifth project evicts the least recently used: p1
    assert.deepEqual(revoked, ["blob:one", "blob:two"]);
  } finally { URL.revokeObjectURL = original; }
});

console.log(`thumbCache: ${n} tests passed`);
