// Node tests for lib/sheetcache.js — the sheet-switch retention LRU.
// Run: node scripts/test_sheetcache.mjs — exits non-zero on any failure.
import { retainRecent, pruneMap, RETAINED_SHEETS } from "../frontend/src/lib/sheetcache.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

{
  // the current group always survives, even past the cap
  const group = ["a", "b", "c", "d", "e", "f", "g", "h"];
  const { keep } = retainRecent([], group, 4);
  ok(group.every((k) => keep.has(k)), "current group always survives, cap or not");
}
{
  // flipping back inside the cap keeps the old sheet's caches
  let st = retainRecent([], ["A"], 3);
  st = retainRecent(st.recent, ["B"], 3);
  ok(st.keep.has("A") && st.keep.has("B"), "the sheet you just left is retained");
  st = retainRecent(st.recent, ["A"], 3);
  ok(st.keep.has("B"), "and flipping back retains the other direction too");
}
{
  // browsing a long set is bounded: old sheets fall off
  let st = { recent: [] };
  for (const k of "abcdefghijklmnop") st = retainRecent(st.recent, [k], 3);
  ok(!st.keep.has("a") && !st.keep.has("b"), "sheets browsed long ago are dropped");
  ok(st.keep.has("p") && st.keep.has("o") && st.keep.has("n"), "the recent tail is kept");
  ok(st.recent.length <= 12, "the recency list itself stays bounded", `${st.recent.length}`);
}
{
  // revisiting refreshes recency rather than duplicating
  let st = retainRecent([], ["A"], 3);
  st = retainRecent(st.recent, ["B"], 3);
  st = retainRecent(st.recent, ["A"], 3);
  ok(st.recent.filter((k) => k === "A").length === 1, "revisit refreshes, never duplicates");
}
{
  // pruneMap with a keyOf for prefixed cache keys (the mask cache's `${key}|…`)
  const m = new Map([["A|1|L", 1], ["A|2|", 2], ["B|1|", 3]]);
  pruneMap(m, new Set(["A"]), (k) => k.split("|")[0]);
  ok([...m.keys()].join() === "A|1|L,A|2|", "mask-style prefixed keys prune by sheet");
  const p = new Map([["A", 1], ["B", 2]]);
  pruneMap(p, new Set(["B"]));
  ok([...p.keys()].join() === "B", "plain keys prune directly");
}
ok(RETAINED_SHEETS >= 4 && RETAINED_SHEETS <= 10, "cap stays in a sane band");

if (failed) { console.error(`\n${failed} FAILED`); process.exit(1); }
console.log("\nall sheetcache tests passed");
