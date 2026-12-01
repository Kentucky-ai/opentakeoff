// Node tests for the PDF-layer (OCG) port — OpenTakeoff #85 brought into
// this app's engine (lib/layers.js + the marked-content stack in oneclick.js +
// buildMask opts.roles). Run: node scripts/test_layers.mjs — exits non-zero
// on any failure. The invariants:
//   - only POSITIVE name identifications earn a role (unknown costs nothing);
//   - DEMO beats WALL, PATT beats FLOR (confident wrong numbers are the enemy);
//   - the marked-content stack NESTS; non-OC marked content pushes but never
//     claims; unbalanced pops never throw; unlayered ⇒ empty table, all −1;
//   - a roleless buildMask is BYTE-IDENTICAL to the pre-port mask;
//   - the discriminator: a 4-line tile grid (far below HATCH_MIN_RUN) traps
//     the heuristic flood in one cell; stated layers free the whole room;
//     an included demolition wall splits it.
import { extractVectorGeometry, buildMask, floodRegion } from "../frontend/src/lib/oneclick.js";
import { classifyLayerName, layerNameTokens, layerRoleCodes, segRoles, ROLE_CODE, ROLE_HIDDEN } from "../frontend/src/lib/layers.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// a fake OPS table — only what the walk consults (the test_oneclick idiom)
const OPS = {
  save: 1, restore: 2, transform: 3, setLineWidth: 4, setGState: 5,
  constructPath: 10, moveTo: 11, lineTo: 12, curveTo: 13, curveTo2: 14, curveTo3: 15, closePath: 16, rectangle: 17,
  endPath: 20, clip: 21, eoClip: 22, fill: 23, eoFill: 24, stroke: 25,
  beginMarkedContent: 30, beginMarkedContentProps: 31, endMarkedContent: 32,
  paintFormXObjectBegin: 33, paintFormXObjectEnd: 34,
};
const ID = [1, 0, 0, 1, 0, 0];
const opList = (ops) => ({ fnArray: ops.map((o) => o[0]), argsArray: ops.map((o) => o[1]) });
const oc = (id) => [OPS.beginMarkedContentProps, ["OC", { type: "OCG", id }]];
const line = (x1, y1, x2, y2) => [OPS.constructPath, [[OPS.moveTo, OPS.lineTo], [x1, y1, x2, y2]]];
const END = [OPS.endMarkedContent, null];

// ── name classification ──────────────────────────────────────────────────────
console.log("classifyLayerName");
const role = (n) => classifyLayerName(n).role;
ok(role("A-WALL-FULL") === "boundary", "A-WALL-FULL → boundary");
ok(role("A-FLOR-PATT") === "finish-pattern", "A-FLOR-PATT → finish-pattern");
ok(role("A-ANNO-TEXT") === "annotation", "A-ANNO-TEXT → annotation");
ok(role("S-COLS") === "structure", "S-COLS → structure");
ok(role("A-WALL-DEMO") === "demolition", "DEMO beats WALL");
ok(role("A-GLAZ") === "boundary" && role("A-WNDW") === "boundary", "glazing + windows bound rooms");
ok(role("A-DOOR") === "door" && role("A-N-DOOR") === "door", "doors carry their OWN role — swing arcs yield to chords in the mask");
ok(role("A-DOOR-DEMO") === "demolition", "demolition still beats door");
ok(role("ARCH-FLOOR|A-WALL-FULL") === "boundary", "xref prefix strips");
ok(role("A-WALL FULL HT") === "boundary", "space-separated variant");
ok(role("WALL") === "boundary" && classifyLayerName("WALL").confidence < classifyLayerName("A-WALL-FULL").confidence,
  "bare word identifies at lower confidence than a conforming AIA name");
for (const n of ["0", "", "Layer 1", "XYZ-99", "MISC"]) ok(role(n) === "unknown", `degenerate "${n}" → unknown`);
ok(JSON.stringify(layerNameTokens("arch|A-Wall_full ht")) === JSON.stringify(["A", "WALL", "FULL", "HT"]), "tokenizer folds separators");

// ── role tables ──────────────────────────────────────────────────────────────
console.log("layerRoleCodes + segRoles");
{
  const codes = layerRoleCodes(["w", "p", "d"], new Map([
    ["w", { role: "boundary", visible: true }],
    ["p", { role: "finish-pattern", visible: true }],
    ["d", { role: "demolition", visible: false }],
  ]));
  ok(codes[0] === ROLE_CODE.boundary && codes[1] === ROLE_CODE["finish-pattern"] && codes[2] === ROLE_HIDDEN,
    "hidden wins over role in the code table");
  const roles = segRoles(Int32Array.from([0, 1, 2, -1]), codes);
  ok(roles[0] === 1 && roles[1] === 2 && roles[2] === ROLE_HIDDEN && roles[3] === 0, "per-seg mapping; −1 stays unknown");
  ok(segRoles(Int32Array.from([0, 1]), layerRoleCodes(["a", "b"], new Map())) === null,
    "nothing classified → null (whole sheet short-circuits to heuristics)");
}

// ── marked-content attribution ───────────────────────────────────────────────
console.log("marked-content stack");
{
  const geo = extractVectorGeometry(opList([
    line(0, 0, 5, 0),                        // before any marked content → −1
    oc("wall"),
    line(0, 0, 10, 0),                       // wall
    [OPS.beginMarkedContent, null],          // plain BMC nests but never claims
    line(0, 1, 10, 1),                       // still wall
    oc("hatch"),
    line(0, 2, 10, 2),                       // hatch (inner OC wins)
    END, line(0, 3, 10, 3), END, END,        // back out
    line(0, 4, 10, 4),                       // −1
    END,                                     // UNBALANCED extra pop — must not throw
    line(0, 5, 10, 5),
  ]), ID, OPS);
  ok(JSON.stringify(geo.layerIds) === JSON.stringify(["wall", "hatch"]), "id table in first-seen order");
  ok(JSON.stringify([...geo.layerOf]) === JSON.stringify([-1, 0, 0, 1, 0, -1, -1]),
    "nearest enclosing OC attributes", JSON.stringify([...geo.layerOf]));
}
{
  const geo = extractVectorGeometry(opList([
    [OPS.beginMarkedContentProps, ["OC", { type: "OCMD", ids: ["only"], policy: "AnyOn", expression: null }]],
    line(0, 0, 1, 0), END,
    [OPS.beginMarkedContentProps, ["OC", { type: "OCMD", ids: ["a", "b"], policy: "AnyOn", expression: null }]],
    line(0, 1, 1, 1), END,
    [OPS.beginMarkedContentProps, ["OC", null]],
    line(0, 2, 1, 2), END,
  ]), ID, OPS);
  ok(JSON.stringify(geo.layerIds) === JSON.stringify(["only"]) && JSON.stringify([...geo.layerOf]) === JSON.stringify([0, -1, -1]),
    "one-id OCMDs attribute; multi-id + null stay unclaimed");
}
{
  const geo = extractVectorGeometry(opList([line(0, 0, 50, 0), line(20, 0, 20, 10)]), ID, OPS);
  ok(geo.layerIds.length === 0 && [...geo.layerOf].every((v) => v === -1), "unlayered: empty table, all −1");
  const a = buildMask(geo.segs, 60, 20, 3000, geo.meta, {});
  const b = buildMask(geo.segs, 60, 20, 3000, geo.meta, { roles: null });
  ok(Buffer.compare(Buffer.from(a.mask), Buffer.from(b.mask)) === 0, "roleless mask byte-identical (invisible fallback)");
}

// ── the discriminator scene ──────────────────────────────────────────────────
// A 300×300 room; a 3×3 tile grid inside (FOUR lines — far under
// HATCH_MIN_RUN, heuristics keep them hard); an annotation leader crossing;
// a hidden demolition wall bisecting at y=250.
console.log("discriminator: stated layers vs pitch heuristics");
const scene = () => extractVectorGeometry(opList([
  oc("wall"), [OPS.constructPath, [[OPS.rectangle], [100, 100, 300, 300]]], END,
  oc("patt"), line(200, 100, 200, 400), line(300, 100, 300, 400), line(100, 200, 400, 200), line(100, 300, 400, 300), END,
  oc("anno"), line(110, 110, 390, 390), END,
  oc("demo"), line(100, 250, 400, 250), END,
]), ID, OPS);
const NAMES = { wall: "A-WALL-FULL", patt: "A-FLOR-PATT", anno: "A-ANNO-TEXT", demo: "A-WALL-DEMO" };
const infoFor = (visibleDemo, demoRole) => {
  const m = new Map();
  for (const [id, name] of Object.entries(NAMES)) {
    m.set(id, { role: id === "demo" && demoRole ? demoRole : classifyLayerName(name).role, visible: id === "demo" ? visibleDemo : true });
  }
  return m;
};
{
  const geo = scene();
  const naive = buildMask(geo.segs, 1200, 1200, 3000, geo.meta, {});
  const fNaive = floodRegion(naive, 150, 150);
  ok(fNaive.status === "ok", "heuristic flood bounded (trapped in a tile cell)", fNaive.status);
  const roles = segRoles(geo.layerOf, layerRoleCodes(geo.layerIds, infoFor(false)));
  const layered = buildMask(geo.segs, 1200, 1200, 3000, geo.meta, { roles });
  const fLayered = floodRegion(layered, 150, 150);
  ok(fLayered.status === "ok", "layered flood bounded", fLayered.status);
  const nCell = fNaive.count || 0, nRoom = fLayered.count || 0;
  ok(nRoom > 5 * nCell, `stated layers free the flood (cell=${nCell}, room=${nRoom})`);
  ok(nRoom > 280 * 280, `the whole 300×300 room, not a slice (${nRoom})`);
}
{
  const geo = scene();
  const roles = segRoles(geo.layerOf, layerRoleCodes(geo.layerIds, infoFor(true, "boundary")));
  const mask = buildMask(geo.segs, 1200, 1200, 3000, geo.meta, { roles });
  const f = floodRegion(mask, 150, 150);   // seed above the y=250 demo wall
  const n = (f.status === "ok" && f.count) || 0;
  ok(f.status === "ok" && n > 280 * 130 && n < 300 * 170, `an INCLUDED demolition wall splits the room (${n})`);
}

process.exit(failed ? 1 : 0);
