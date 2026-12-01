// Node tests for lib/shapeLabels.js — the data-model half of phase/area shape
// labels. The invariants under test:
//   - a well-formed shape_labels vocabulary (a FLAT string list) survives the
//     save → JSON → hydrate round-trip unchanged (sanitizeShapeLabels is
//     hydrate's gate);
//   - hydrate defensiveness: non-array → [], non-string/empty/whitespace
//     values dropped, dupes deduped (first wins), visible strings kept untrimmed;
//   - shapeLabelValue is the ONE assigned-value rule — visible string or "";
//   - sanitizeShapeLabelsOnShapes hydrates per-shape defensively but preserves
//     object identity everywhere it can (the shapes array is large; a new
//     reference forces a React re-render);
//   - assignShapeLabel sets/clears exactly one shape; renameShapeLabel rewrites
//     exact matches only — every other shape keeps identity;
//   - buildPayload's omit-when-empty spread keeps label-less payloads
//     byte-identical to before the feature.
// Run: node scripts/test_shapelabels.mjs — exits non-zero on any failure.
import {
  sanitizeShapeLabels, shapeLabelValue, sanitizeShapeLabelsOnShapes,
  assignShapeLabel, renameShapeLabel,
} from "../frontend/src/lib/shapeLabels.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const vocab = () => ["Phase 1", "Phase 2", "Level 1 — Slab"];   // em-dash content is legal
const shapes = () => [
  { id: "s1", measure_role: "floor_area", label: "Phase 1" },
  { id: "s2", measure_role: "floor_area", label: "Phase 2" },
  { id: "s3", measure_role: "linear" },                          // no label at all
];

console.log("1. sanitizeShapeLabels: hydrate gate for the vocabulary");
{
  const saved = vocab();
  ok(eq(sanitizeShapeLabels(JSON.parse(JSON.stringify(saved))), saved), "round-trip: saved vocabulary hydrates unchanged");
  for (const raw of [undefined, null, 42, "Phase 1", {}, { 0: "Phase 1" }]) {
    ok(eq(sanitizeShapeLabels(raw), []), `non-array (${String(raw)}) → []`);
  }
  ok(eq(sanitizeShapeLabels(["Phase 1", 3, null, { v: "x" }, "", "  ", "Phase 1", " Phase 2 "]), ["Phase 1", " Phase 2 "]),
    "drops non-strings/empties/whitespace-only + dupes; keeps visible strings untrimmed");
  ok(eq(sanitizeShapeLabels(["a", "b", "a", "b", "c"]), ["a", "b", "c"]), "dedupe keeps the first occurrence");
}

console.log("2. shapeLabelValue: the one assigned-value rule");
{
  ok(shapeLabelValue({ label: "Phase 1" }) === "Phase 1", "visible string returned");
  ok(shapeLabelValue({ label: " Phase 2 " }) === " Phase 2 ", "visible content returned untrimmed");
  ok(shapeLabelValue({ label: "" }) === "", "empty → unassigned");
  ok(shapeLabelValue({ label: "   " }) === "", "whitespace-only → unassigned");
  ok(shapeLabelValue({ label: 42 }) === "", "non-string → unassigned");
  ok(shapeLabelValue({ label: null }) === "", "null → unassigned");
  ok(shapeLabelValue({}) === "", "absent key → unassigned");
  ok(shapeLabelValue(undefined) === "", "no shape at all → unassigned");
}

console.log("3. sanitizeShapeLabelsOnShapes: defensive AND identity-preserving");
{
  ok(eq(sanitizeShapeLabelsOnShapes("nope"), []), "non-array → []");
  ok(eq(sanitizeShapeLabelsOnShapes(undefined), []), "undefined → []");
  const noLabel = { id: "s1", verts_norm: [[0.1, 0.1]] };
  ok(sanitizeShapeLabelsOnShapes([noLabel])[0] === noLabel, "shape with NO label passes through by identity");
  const goodLabel = { id: "s2", label: " Phase 2 " };
  ok(sanitizeShapeLabelsOnShapes([goodLabel])[0] === goodLabel, "shape with a visible label passes through by identity");
  for (const bad of [42, "", "   ", null]) {
    const s = { id: "s3", measure_role: "floor_area", verts_norm: [[0, 0]], label: bad };
    const [out] = sanitizeShapeLabelsOnShapes([s]);
    ok(out !== s && !("label" in out), `invalid label (${JSON.stringify(bad)}) → new object with the key REMOVED`);
    ok(out.id === "s3" && out.measure_role === "floor_area" && eq(out.verts_norm, [[0, 0]]), "…and every other field intact");
  }
}

console.log("4. assignShapeLabel: single-shape set / clear (Select-tool re-label)");
{
  const input = shapes();
  const out = assignShapeLabel(input, "s2", "East Wing");
  ok(out[1].label === "East Wing" && out[1] !== input[1], "matching shape gets the label on a NEW object");
  ok(out[0] === input[0] && out[2] === input[2], "every other shape keeps identity");
  for (const clear of ["", "   ", null, undefined]) {
    const cleared = assignShapeLabel(shapes(), "s1", clear);
    ok(!("label" in cleared[0]) && cleared[0].id === "s1", `clear via ${JSON.stringify(clear)} REMOVES the key (not a "" group header)`);
  }
  const in2 = shapes();
  ok(assignShapeLabel(in2, "s3", "")[2] === in2[2], "clearing an already-unlabeled shape keeps identity");
  const in3 = shapes();
  const miss = assignShapeLabel(in3, "nope", "East Wing");
  ok(miss.every((s, i) => s === in3[i]), "non-matching id leaves every shape untouched by identity");
}

console.log("5. renameShapeLabel: assignments follow a vocabulary rename");
{
  const input = shapes();
  const out = renameShapeLabel(input, "Phase 1", "Phase 1A");
  ok(out[0].label === "Phase 1A" && out[0] !== input[0], "exact match rewritten to a new object");
  ok(out[1] === input[1] && out[1].label === "Phase 2", "different label untouched, by identity");
  ok(out[2] === input[2], "labelless shape untouched, by identity");
  ok(out[0].measure_role === "floor_area", "rest of the rewritten shape intact");
}

console.log("6. omit-when-empty: label-less payloads stay byte-identical (buildPayload spread)");
{
  // buildPayload's exact spread: `...(shapeLabels.length ? { shape_labels: shapeLabels } : {})`
  const payload = (shapeLabels) => ({ units: "imperial", conditions: [], ...(shapeLabels.length ? { shape_labels: shapeLabels } : {}), shapes: [] });
  ok(JSON.stringify(payload([])) === JSON.stringify({ units: "imperial", conditions: [], shapes: [] }),
    "empty vocabulary → the key never appears");
  ok("shape_labels" in payload(vocab()), "non-empty vocabulary → the key rides the payload");
  ok(eq(sanitizeShapeLabels(payload([]).shape_labels), []), "hydrate closes the loop: absent key → []");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
