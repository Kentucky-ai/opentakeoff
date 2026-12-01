// Node tests for the click-to-count upgrades (2026-08-27) — the three
// extensions this app leads OT on, born from a field report: grilles / vents /
// registers mislabeled and missed by the marquee sweep.
//
//   1. extractVectorGeometry `forms` — form-XObject spans hashed to a
//      placement-invariant identity (same CAD block ⇒ same id, different
//      block ⇒ different id, nesting included).
//   2. formAt / sweepStamped — exact counting by block identity.
//   3. clusterFromPoint — click → connected-cluster seed rect, refusing
//      region-scale linework instead of absorbing the wall network.
//   4. matchSymbol's SWEEP_EXTRA_MAX precision term — a RICHER variant
//      (register = grille + louvers) reproduces 100% of a grille seed and
//      used to commit as a match; now it is withheld with the variant
//      reason. Coincident duplicate ink and background runs CROSSING the
//      footprint must NOT demote.
//
// Run: node scripts/test_symbolclick.mjs   — exits non-zero on any failure.
import { extractVectorGeometry } from "../frontend/src/lib/oneclick.js";
import {
  sweepSymbols, clusterFromPoint, formAt, sweepStamped, SWEEP_EXTRA_MAX,
} from "../frontend/src/lib/symbolsweep.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const throws = (fn, re, name) => {
  try { fn(); failed++; console.error(`  ✗ ${name} (did not throw)`); }
  catch (e) { ok(re.test(e.message), name, e.message); }
};

// The stub OPS table (test_oneclick.mjs pattern), extended with the form ops.
const OPS = {
  save: 1, restore: 2, transform: 3, constructPath: 4,
  paintFormXObjectBegin: 5, paintFormXObjectEnd: 6,
  moveTo: 10, lineTo: 11, curveTo: 12, curveTo2: 13, curveTo3: 14, closePath: 15, rectangle: 16,
};
const IDENT = [1, 0, 0, 1, 0, 0];

// A "grille": 20×20 square + one diagonal, drawn form-local at origin. The
// coords are FRESH arrays per emission (hash must key on values, not object
// identity — pdf.js re-parses the stream per placement).
const grillePath = () => [
  [OPS.moveTo, OPS.lineTo, OPS.lineTo, OPS.lineTo, OPS.closePath, OPS.moveTo, OPS.lineTo],
  [0, 0, 20, 0, 20, 20, 0, 20, 0, 0, 20, 20],
];
// A "register": the grille plus two louver lines — a DIFFERENT block.
const registerPath = () => [
  [OPS.moveTo, OPS.lineTo, OPS.lineTo, OPS.lineTo, OPS.closePath, OPS.moveTo, OPS.lineTo, OPS.moveTo, OPS.lineTo, OPS.moveTo, OPS.lineTo],
  [0, 0, 20, 0, 20, 20, 0, 20, 0, 0, 20, 20, 0, 7, 20, 7, 0, 14, 20, 14],
];

/** Emit one form placement at (tx, ty): save · cm · Begin · content · End · restore. */
function placeForm(fns, args, tx, ty, contentFns, contentArgs) {
  fns.push(OPS.save); args.push(null);
  fns.push(OPS.transform); args.push([1, 0, 0, 1, tx, ty]);
  fns.push(OPS.paintFormXObjectBegin); args.push([[1, 0, 0, 1, 0, 0], [0, 0, 20, 20]]);
  for (let i = 0; i < contentFns.length; i++) { fns.push(contentFns[i]); args.push(contentArgs[i]); }
  fns.push(OPS.paintFormXObjectEnd); args.push([]);
  fns.push(OPS.restore); args.push(null);
}

console.log("forms identity (extractVectorGeometry)");
{
  const fns = [], args = [];
  placeForm(fns, args, 100, 100, [OPS.constructPath], [grillePath()]);
  placeForm(fns, args, 300, 200, [OPS.constructPath], [grillePath()]);
  placeForm(fns, args, 500, 100, [OPS.constructPath], [registerPath()]);
  // loose page linework outside any form must not join a span
  fns.push(OPS.constructPath); args.push([[OPS.moveTo, OPS.lineTo], [0, 0, 900, 0]]);
  const g = extractVectorGeometry({ fnArray: fns, argsArray: args }, IDENT, OPS);
  ok(g.forms.length === 3, "three placements → three form records", `got ${g.forms.length}`);
  ok(g.forms[0].id === g.forms[1].id, "two placements of the same block share an id",
    `${g.forms[0].id} vs ${g.forms[1].id}`);
  ok(g.forms[0].id !== g.forms[2].id, "a different block gets a different id");
  ok(g.forms[0].x0 === 100 && g.forms[0].y0 === 100 && g.forms[0].x1 === 120 && g.forms[0].y1 === 120,
    "form bbox lands in device px at the placement",
    JSON.stringify([g.forms[0].x0, g.forms[0].y0, g.forms[0].x1, g.forms[0].y1]));
  ok(g.forms[0].i1 - g.forms[0].i0 === 5, "form seg range covers exactly its own linework",
    `got ${g.forms[0].i1 - g.forms[0].i0}`);
  ok(g.segs.length >> 2 === 5 + 5 + 7 + 1, "segs are untouched by form tracking (additive)");

  console.log("formAt / sweepStamped (exact block counting)");
  const f = formAt(g.forms, [110, 110]);
  ok(f === g.forms[0], "click inside the first grille resolves its form");
  ok(formAt(g.forms, [700, 700]) === null, "a click on open canvas resolves no form");
  const r = sweepStamped(g.forms, g.segs, [110, 110]);
  ok(r && r.exact === true && r.form.count === 2, "grille counts exactly 2 stamped placements",
    JSON.stringify(r && r.form));
  ok(r.matches.length === 1 && r.matches[0].at[0] === 310 && r.matches[0].at[1] === 210,
    "the other placement is the one match, at its bbox center", JSON.stringify(r.matches));
  ok(r.matches[0].score === 1 && r.matches[0].exact === true, "identity matches score 1, flagged exact");
  ok(sweepStamped(g.forms, g.segs, [510, 110]) === null,
    "a block placed once returns null — the constellation path's job");
}

console.log("nested blocks (a manifold stamping the same grille twice)");
{
  const fns = [], args = [];
  // outer block M at (100,100) containing grille at local (0,0) and (40,0)
  fns.push(OPS.save); args.push(null);
  fns.push(OPS.transform); args.push([1, 0, 0, 1, 100, 100]);
  fns.push(OPS.paintFormXObjectBegin); args.push([[1, 0, 0, 1, 0, 0], [0, 0, 60, 20]]);
  placeForm(fns, args, 0, 0, [OPS.constructPath], [grillePath()]);
  placeForm(fns, args, 40, 0, [OPS.constructPath], [grillePath()]);
  fns.push(OPS.paintFormXObjectEnd); args.push([]);
  fns.push(OPS.restore); args.push(null);
  // the same grille standalone at (300,300)
  placeForm(fns, args, 300, 300, [OPS.constructPath], [grillePath()]);
  const g = extractVectorGeometry({ fnArray: fns, argsArray: args }, IDENT, OPS);
  ok(g.forms.length === 4, "two nested + one outer + one standalone = 4 records", `got ${g.forms.length}`);
  const grilles = g.forms.filter((f) => f.depth >= 1 || (f.i1 - f.i0) === 5);
  ok(grilles.length === 3 && grilles[0].id === grilles[1].id && grilles[1].id === grilles[2].id,
    "nested and standalone placements of one block share the id");
  const r = sweepStamped(g.forms, g.segs, [310, 310]);
  ok(r && r.form.count === 3, "clicking the standalone grille counts nested placements too",
    JSON.stringify(r && r.form));
  const inner = formAt(g.forms, [105, 105]);
  ok(inner && inner.i1 - inner.i0 === 5 && inner.depth === 1,
    "a click inside the manifold resolves the SMALLER nested grille, not the manifold");
}

console.log("clusterFromPoint (click → seed)");
{
  // the grille drawn flat at (50,50), a 500px wall touching its corner, and
  // open canvas elsewhere
  const segs = [
    50, 50, 70, 50, 70, 50, 70, 70, 70, 70, 50, 70, 50, 70, 50, 50, // square
    50, 50, 70, 70,                                                  // diagonal
    70, 70, 570, 70,                                                 // wall run touching the corner
  ];
  const cl = clusterFromPoint(segs, [60, 60]);
  ok(!!cl, "a click on the symbol seeds a cluster");
  ok(cl.segCount === 5, "the 500px wall touching the corner never joins the cluster", `got ${cl.segCount}`);
  ok(cl.rect[0][0] <= 50 && cl.rect[1][0] >= 70 && cl.rect[1][0] < 100,
    "seed rect hugs the symbol, not the wall", JSON.stringify(cl.rect));
  ok(clusterFromPoint(segs, [400, 400]) === null, "a click on open canvas returns null");
  // a grazed hatch tick — short AND sparse — must fall through to the
  // marquee, never seed a sweep (a 1-segment seed returned 2,143 "matches"
  // on a real finish plan)
  const tick = [800, 800, 806, 800, 803, 797, 803, 803];
  ok(clusterFromPoint(tick, [803, 800]) === null, "a hatch tick (short and sparse) returns null, not a seed");
  // a connected chain of short segments spanning 600px — room fabric, refuse
  const chain = [];
  for (let i = 0; i < 30; i++) chain.push(i * 20, 200, (i + 1) * 20, 200);
  throws(() => clusterFromPoint(chain, [300, 200]), /grows into the surrounding linework/i,
    "region-scale connected linework refuses rather than truncating");
}

console.log(`precision term (SWEEP_EXTRA_MAX = ${SWEEP_EXTRA_MAX}) — the mislabel guard`);
{
  const sq = (x, y) => [x, y, x + 20, y, x + 20, y, x + 20, y + 20, x + 20, y + 20, x, y + 20, x, y + 20, x, y];
  const segs = [
    ...sq(0, 0),          // the seed: a plain 20×20 square ("grille")
    ...sq(100, 0),        // plain
    ...sq(200, 0),        // plain
    ...sq(300, 0), 300, 0, 320, 20,   // "register": square + diagonal (extra ≈ 28.28/80 ≈ 0.354)
    ...sq(400, 0), ...sq(400, 0),     // coincident duplicate ink (fill+stroke drawn separately)
    ...sq(500, 0), 480, 10, 540, 10,  // a background run CROSSING the footprint
  ];
  const r = sweepSymbols(segs, [[-2, -2], [22, 22]]);
  ok(r.matches.length === 4, "plain, duplicate-ink and crossed placements all match", `got ${r.matches.length}: ${JSON.stringify(r.matches.map((m) => m.at))}`);
  ok(!r.matches.some((m) => m.at[0] > 290 && m.at[0] < 330),
    "the richer variant is NOT among the matches");
  const demoted = r.withheld.filter((w) => /extra linework the seed lacks/.test(w.reason));
  ok(demoted.length === 1, "exactly one placement demoted for extra ink", JSON.stringify(r.withheld));
  ok(demoted[0] && demoted[0].at[0] > 290 && demoted[0].at[0] < 330,
    "and it is the square-plus-diagonal", JSON.stringify(demoted[0]));
  ok(demoted[0] && demoted[0].extra > 0.30 && demoted[0].extra < 0.42,
    "reported extra fraction is the diagonal's share", JSON.stringify(demoted[0] && demoted[0].extra));
}

if (failed) { console.error(`\n${failed} FAILED`); process.exit(1); }
console.log("\nall symbolclick tests passed");
