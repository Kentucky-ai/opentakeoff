// Node tests for the room-binder pure core (no browser, no pdfjs).
// Run: node scripts/test_roombinder.mjs   — exits non-zero on any failure.
import {
  canonRoomNo, buildRoomIndex, findRoomLabels, dedupeBindings, ringCentroid,
  unitOf, unitMultiplierPlan,
} from "../frontend/src/lib/roombinder.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

console.log("1. canonRoomNo — case, whitespace, trailing punctuation, leading zeros");
{
  ok(canonRoomNo(" a101 ") === "A101", "uppercases and trims");
  ok(canonRoomNo("1   01") === "1 01", "collapses internal whitespace to one space");
  ok(canonRoomNo("101.") === "101" && canonRoomNo("101 ,;") === "101", "strips trailing .,:; (and space before it)");
  ok(canonRoomNo("0101") === "0101", "keeps leading zeros");
  ok(canonRoomNo("1-01") === "1-01" && canonRoomNo("A-101") === "A-101", "keeps hyphens and letters");
  ok(canonRoomNo(null) === "" && canonRoomNo(undefined) === "" && canonRoomNo("  ") === "", "empty-ish input → empty string");
}

console.log("2. buildRoomIndex — scope-surface classification");
{
  const rooms = [
    { id: "R1", number: "101", finish_tags: ["LVT-1", "WT-1X", "BASE-X", "ST-1", "TR-1"] },
  ];
  const scopes = [
    { id: "S1", finish_tag: "lvt - 1", surface: "floor", flooring_type: "lvt", room_ids: ["R1"] },   // case/space-insensitive match
    { id: "S2", finish_tag: "WT-1X", surface: "wall", flooring_type: "tile", room_ids: ["R1"] },
    { id: "S3", finish_tag: "BASE-X", surface: "floor", flooring_type: "base", room_ids: ["R1"] },
    { id: "S4", finish_tag: "ST-1", surface: "floor", flooring_type: "stairs", room_ids: ["R1"] },
    { id: "S5", finish_tag: "TR-1", surface: "floor", flooring_type: "transition", room_ids: ["R1"] },
  ];
  const { index, unnumbered } = buildRoomIndex(rooms, scopes);
  const e = index.get("101");
  ok(!!e, "room indexed under its canonical number");
  ok(eq(e.floorTags, ["LVT-1"]), "floor scope → floorTags", JSON.stringify(e.floorTags));
  ok(eq(e.wallTags, ["WT-1X"]), "surface=wall scope → wallTags", JSON.stringify(e.wallTags));
  ok(eq(e.baseTags, ["BASE-X"]), "flooring_type=base scope → baseTags", JSON.stringify(e.baseTags));
  ok(eq(e.otherTags, ["ST-1", "TR-1"]), "stairs/transition scopes → otherTags", JSON.stringify(e.otherTags));
  ok(unnumbered.length === 0, "no unnumbered rooms reported");
}

console.log("3. buildRoomIndex — room_ids preference between scopes sharing a tag");
{
  const rooms = [{ id: "R7", number: "205", finish_tags: ["PT-9"] }];
  const scopes = [
    { id: "SA", finish_tag: "PT-9", surface: "wall", flooring_type: "tile", room_ids: ["R99"] },  // other room's scope says wall
    { id: "SB", finish_tag: "PT-9", surface: "floor", flooring_type: "tile", room_ids: ["R7"] },  // THIS room's scope says floor
  ];
  const e = buildRoomIndex(rooms, scopes).index.get("205");
  ok(eq(e.floorTags, ["PT-9"]) && e.wallTags.length === 0, "the scope listing this room wins", JSON.stringify(e));
}

console.log("4. buildRoomIndex — regex fallback with no matching scope");
{
  const rooms = [{ id: "R2", number: "102", finish_tags: ["RB-1", "WB2", "B-3", "WT-1", "WC-2", "LVT-9"] }];
  const e = buildRoomIndex(rooms, []).index.get("102");
  ok(eq(e.baseTags, ["RB-1", "WB2", "B-3"]), "RB-/WB/B- tags → baseTags", JSON.stringify(e.baseTags));
  ok(eq(e.wallTags, ["WT-1", "WC-2"]), "WT-/WC- tags → wallTags", JSON.stringify(e.wallTags));
  ok(eq(e.floorTags, ["LVT-9"]), "everything else defaults to floorTags", JSON.stringify(e.floorTags));
}

console.log("5. buildRoomIndex — new split fields override scopes");
{
  const rooms = [{
    id: "R3", number: "103", finish_tags: ["XX-1", "YY-1"],
    finish_wall: ["XX-1"],       // extraction says wall …
    finish_floor: ["YY-1"],
  }];
  const scopes = [{ id: "S9", finish_tag: "XX-1", surface: "floor", flooring_type: "lvt", room_ids: ["R3"] }]; // … scope says floor
  const e = buildRoomIndex(rooms, scopes).index.get("103");
  ok(eq(e.wallTags, ["XX-1"]), "finish_wall beats the scope's surface", JSON.stringify(e.wallTags));
  ok(eq(e.floorTags, ["YY-1"]), "finish_floor classifies directly", JSON.stringify(e.floorTags));
}

console.log("6. buildRoomIndex — unnumbered rooms reported, duplicate numbers keep the first");
{
  const rooms = [
    { id: "Ra", number: "", name: "Corridor", finish_tags: ["LVT-1"] },
    { id: "Rb", number: "300", finish_tags: ["CPT-1"] },
    { id: "Rc", number: "300", finish_tags: ["PT-1"] },   // duplicate number
  ];
  const { index, unnumbered } = buildRoomIndex(rooms, []);
  ok(unnumbered.length === 1 && unnumbered[0].id === "Ra", "room without a number lands in unnumbered");
  ok(index.get("300").room.id === "Rb", "duplicate room number keeps the first room");
}

console.log("7. findRoomLabels — projection, exact match, title-block exclusion");
{
  const { index } = buildRoomIndex([
    { id: "R1", number: "101", finish_tags: [] },
    { id: "R2", number: "A-201", finish_tags: [] },
  ], []);
  const W = 2000, H = 1600;
  const vt = [2, 0, 0, -2, 0, H];   // typical flipped viewport at scale 2
  const items = [
    { str: " 101 ", transform: [1, 0, 0, 1, 100, 700] },   // → (200, 200): match, canonicalized
    { str: "a-201.", transform: [1, 0, 0, 1, 300, 200] },  // → (600, 1200): match after canon
    { str: "101", transform: [1, 0, 0, 1, 800, 300] },     // → (1600, 1000): title block (x>1100 && y>800) — excluded
    { str: "A-201", transform: [1, 0, 0, 1, 800, 750] },   // → (1600, 100): right side but TOP — kept
    { str: "999", transform: [1, 0, 0, 1, 100, 700] },     // not an index key
    { str: "101" },                                        // no transform — skipped
  ];
  const hits = findRoomLabels(items, vt, index, W, H);
  ok(hits.length === 3, "matches only index keys outside the title block", `got ${hits.length}`);
  ok(hits[0].num === "101" && hits[0].x === 200 && hits[0].y === 200, "vt projection: x=vt·e, y=vt·f", JSON.stringify(hits[0]));
  ok(hits[1].num === "A-201" && hits[1].x === 600 && hits[1].y === 1200, "canonicalizes the item text before matching");
  ok(hits.some((h) => h.x === 1600 && h.y === 100), "lower-right exclusion needs BOTH x and y in the corner");
}

console.log("8. ringCentroid — shoelace centroid");
{
  const [cx, cy] = ringCentroid([[0, 0], [100, 0], [100, 50], [0, 50]]);
  ok(Math.abs(cx - 50) < 1e-9 && Math.abs(cy - 25) < 1e-9, "rectangle centroid at its center", `got ${cx},${cy}`);
  const [dx, dy] = ringCentroid([[10, 20], [10, 20], [10, 20]]);
  ok(dx === 10 && dy === 20, "degenerate ring falls back to the vertex mean");
}

console.log("9. dedupeBindings — same-region collapse, conflicts, distinct regions");
{
  const ring = [[0, 0], [100, 0], [100, 100], [0, 100]];
  const A = { num: "101", ring, areaPx: 10000, cx: 50, cy: 50, x: 40, y: 40 };
  const A2 = { num: "101", ring, areaPx: 10050, cx: 55, cy: 52, x: 60, y: 60 };  // same region, re-found
  const r1 = dedupeBindings([A, A2]);
  ok(r1.kept.length === 1 && r1.dropped.length === 1 && r1.dropped[0].reason === "duplicate",
    "same num + same region collapses to one", JSON.stringify({ k: r1.kept.length, d: r1.dropped.length }));

  // conflict: two numbers claim one region — the label closest to the centroid wins
  const B = { num: "101", ring, areaPx: 10000, cx: 50, cy: 50, x: 120, y: 120 };  // label far from centroid
  const C = { num: "102", ring, areaPx: 10000, cx: 50, cy: 50, x: 52, y: 55 };    // label basically on it
  const r2 = dedupeBindings([B, C]);
  ok(r2.kept.length === 1 && r2.kept[0].num === "102", "conflict keeps the closest label", JSON.stringify(r2.kept.map((b) => b.num)));
  ok(r2.dropped.length === 1 && r2.dropped[0].reason === "conflict" && r2.dropped[0].kept_num === "102",
    "conflict loser reported with the number that kept the region");

  // and the same conflict in the other arrival order resolves identically
  const r2b = dedupeBindings([C, B]);
  ok(r2b.kept[0].num === "102" && r2b.dropped[0].num === "101", "conflict resolution is order-independent");

  // distinct regions both survive: centroids apart …
  const D = { num: "103", ring, areaPx: 10000, cx: 500, cy: 500, x: 500, y: 500 };
  const r3 = dedupeBindings([A, D]);
  ok(r3.kept.length === 2 && r3.dropped.length === 0, "far-apart regions both kept");
  // … or same centroid but areas >2% apart (a room and the lobby around it)
  const E = { num: "104", ring, areaPx: 15000, cx: 52, cy: 51, x: 52, y: 51 };
  const r4 = dedupeBindings([A, E]);
  ok(r4.kept.length === 2, "near centroids with >2% area difference are different regions");
}

console.log("10. unitOf — mirrors backend unit_types.unit_of");
{
  ok(unitOf("A101G") === "A101", "strips the space suffix");
  ok(unitOf("a 101") === "A101" && unitOf("A-101") === "A101", "case, spaces, hyphens");
  ok(unitOf("101") === "101", "bare numbers are their own unit");
  ok(unitOf("2-114A") === "2114", "floor-room separators collapse (same as Python)");
  ok(unitOf("Two Bed Unit") === "" && unitOf("") === "" && unitOf(null) === "", "prose and empties → \"\"");
}

console.log("11. unitMultiplierPlan — stated counts only, never a double count");
{
  const oneBed = { name: "ONE BED", instances: ["A101", "A102", "A103"], exemplar: "A101" };
  // happy path: enlarged unit plan, exemplar rooms only
  const p1 = unitMultiplierPlan([oneBed], ["A101A", "A101G"], []);
  ok(eq(p1.byNum.get("A101A"), { count: 3, name: "ONE BED" }) && p1.byNum.size === 2,
    "exemplar rooms get the stated count", JSON.stringify([...p1.byNum]));
  ok(eq(p1.applied, [{ name: "ONE BED", count: 3 }]) && p1.suppressed.length === 0, "applied, nothing suppressed");
  // whole-floor bind in one run: siblings present → no multiplier for anyone
  const p2 = unitMultiplierPlan([oneBed], ["A101A", "A102A", "A103A"], []);
  ok(p2.byNum.size === 0 && p2.suppressed.length === 1 && /A102|A103/.test(p2.suppressed[0].reason),
    "sibling rooms in the same run suppress the type, naming the unit", JSON.stringify(p2.suppressed));
  // an earlier run already traced a sibling somewhere on the canvas
  const p3 = unitMultiplierPlan([oneBed], ["A101A"], ["A103H"]);
  ok(p3.byNum.size === 0 && p3.suppressed.length === 1, "previously bound siblings suppress too");
  // a borrowed exemplar never multiplies — the room set is assumed
  const borrowed = { name: "THREE BED", instances: ["B101", "B102"], exemplar: "A101", exemplar_borrowed: true };
  const p4 = unitMultiplierPlan([borrowed], ["A101A"], []);
  ok(p4.byNum.size === 0 && p4.suppressed.length === 1 && /another type/.test(p4.suppressed[0].reason),
    "borrowed exemplar suppressed by name", JSON.stringify(p4.suppressed));
  // no instances stated → parse already named the gap; the plan stays silent
  const unknown = { name: "TWO BED", instances: [], exemplar: "" };
  const p5 = unitMultiplierPlan([unknown], ["A101A"], []);
  ok(p5.byNum.size === 0 && p5.suppressed.length === 0 && p5.applied.length === 0, "unstated count = no plan, no noise");
  // two types claiming one exemplar is ambiguity, not a coin flip
  const clash = { name: "ONE BED B", instances: ["A101", "A104"], exemplar: "A101" };
  const p6 = unitMultiplierPlan([oneBed, clash], ["A101A"], []);
  ok(p6.byNum.size === 0 && p6.suppressed.length === 2 && /claim unit A101/.test(p6.suppressed[0].reason),
    "shared exemplar suppresses both types", JSON.stringify(p6.suppressed));
  // a single-instance type is a no-op, not a suppression
  const single = { name: "PENTHOUSE", instances: ["A501"], exemplar: "A501" };
  const p7 = unitMultiplierPlan([single], ["A501A"], []);
  ok(p7.byNum.size === 0 && p7.suppressed.length === 0, "×1 types pass through silently");
  // rooms outside any type bind plain even when a type applies beside them
  const p8 = unitMultiplierPlan([oneBed], ["A101A", "201"], []);
  ok(p8.byNum.size === 1 && !p8.byNum.has("201"), "corridor rooms stay unmultiplied");
  // a run that never touches the type's rooms hears nothing about it
  const p9 = unitMultiplierPlan([oneBed], ["201", "202"], ["A102A"]);
  ok(p9.byNum.size === 0 && p9.suppressed.length === 0, "irrelevant runs stay quiet", JSON.stringify(p9.suppressed));
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
