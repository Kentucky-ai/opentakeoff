// Node tests for the stamp library model (lib/stamps.js): the sanitizer
// contract, click-point instantiation (including imported .svg vector paths),
// markup → stamp capture, and default seeding. No browser, no backend.
// Run: node scripts/test_stamps.mjs   — exits non-zero on any failure.
import {
  sanitizeStampLibrary, instantiateStamp, markupToStampElement,
  seedStampLibrary, DEFAULT_STAMPS, DEFAULT_STAMP_SETS,
} from "../frontend/src/lib/stamps.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail ? `— ${detail}` : ""}`); }
};
const approx = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol;
const pairEq = (p, q) => approx(p[0], q[0]) && approx(p[1], q[1]);

console.log("1. sanitizeStampLibrary — the load/save gate");
{
  const lib = sanitizeStampLibrary({
    schema: "spline.stamp_library.v1",
    stamps: [
      { id: "a", name: "Good", elements: [{ type: "text", at: [0, 0] }, "junk", 7, null] },
      { id: "a", name: "Dup id — dropped", elements: [] },      // first-wins dedup
      { id: "", name: "No id" },                                 // dropped
      { id: "b", name: "   " },                                  // blank name — dropped
      { name: "Missing id" },                                    // dropped
      "not an object",                                           // dropped
      { id: "c", name: "No elements array" },                    // kept, elements coerced []
    ],
    sets: [
      { id: "s1", name: "Set", stampIds: ["a", "", 4, "c", null] },
      { id: "s1", name: "Dup set" },                             // dropped
      { id: "s2", stampIds: "nope" },                            // kept; name "" + ids []
      { name: "no id" },                                         // dropped
    ],
  });
  ok(lib.stamps.length === 2, "malformed/duplicate stamps dropped", JSON.stringify(lib.stamps.map((s) => s.id)));
  ok(lib.stamps[0].id === "a" && lib.stamps[0].name === "Good", "first-wins dedup keeps the first record");
  ok(lib.stamps[0].elements.length === 1, "non-object elements filtered");
  ok(Array.isArray(lib.stamps[1].elements) && lib.stamps[1].elements.length === 0, "missing elements coerced to []");
  ok(lib.sets.length === 2, "malformed/duplicate sets dropped");
  ok(lib.sets[0].stampIds.join(",") === "a,c", "stampIds filtered to non-empty strings");
  ok(lib.sets[1].name === "" && lib.sets[1].stampIds.length === 0, "set name/ids defaulted");
  ok(lib.schema === "spline.stamp_library.v1", "unknown top-level fields pass through (round-trip contract)");
  const empty = sanitizeStampLibrary("garbage");
  ok(empty.stamps.length === 0 && empty.sets.length === 0, "non-object input → empty library");
}

console.log("2. instantiateStamp — offsets translate by the click point");
{
  const stamp = {
    id: "x", name: "X", elements: [
      { type: "arrow", from: [-0.05, 0], to: [0.05, 0], color: "#b03a26", line_style: "dashed", weight: 1.5 },
      { type: "bubble", at: [0, 0.1], text: "PO", prompt: true },        // no r → default
      { type: "callout", at: [0.02, 0.02], target: [0, 0], text: "see" },
      { type: "cloud", rect: [[-0.01, -0.01], [0.01, 0.01]], text: "rev" },
      { type: "text", at: [0.03, 0.03], text: "note" },
      { at: [0.04, 0.04], text: "typeless → text" },                     // default branch
      { type: "arrow", from: [0, 0] },                                   // malformed — dropped
      { type: "bubble", at: "nope" },                                    // malformed — dropped
      { type: "svg", path: "M0 0 L1 1", vb: [10, 10], at: [0, 0] },      // an imported .svg — a vector symbol
      { type: "svg", vb: [10, 10], at: [0, 0] },                         // no path — dropped (never read as text)
    ],
  };
  const out = instantiateStamp(stamp, [0.5, 0.5]);
  ok(out.length === 7, "good elements place, malformed drop, the svg places", `got ${out.length}`);
  const arrow = out[0];
  ok(pairEq(arrow.from, [0.45, 0.5]) && pairEq(arrow.to, [0.55, 0.5]), "arrow offsets translate");
  ok(arrow.color === "#b03a26" && arrow.line_style === "dashed" && arrow.weight === 1.5, "appearance carries");
  ok(arrow.text === "" && !arrow._prompt, "no-text arrow gets empty text, no prompt");
  const bubble = out[1];
  ok(pairEq(bubble.at, [0.5, 0.6]) && approx(bubble.r, 0.02), "bubble translates + default r 0.02");
  ok(bubble._prompt === true, "prompt flag surfaces for the caller");
  ok(out[2].type === "callout" && pairEq(out[2].target, [0.5, 0.5]), "callout target translates");
  ok(out[3].type === "cloud" && pairEq(out[3].rect[0], [0.49, 0.49]) && pairEq(out[3].rect[1], [0.51, 0.51]), "cloud rect translates");
  ok(out[4].type === "text" && pairEq(out[4].at, [0.53, 0.53]), "text translates");
  ok(out[5].type === "text" && out[5].text === "typeless → text", "typeless element defaults to text");
  const sv = out[6];
  ok(sv.type === "svg" && sv.path === "M0 0 L1 1" && pairEq(sv.at, [0.5, 0.5]) && sv.vb[0] === 10 && approx(sv.w, 0.08) && sv.fill === "none",
    "svg element → an svg markup at the click (default w 0.08, fill none), never a text note");
  ok(instantiateStamp({ elements: [] }, [0, 0]).length === 0, "empty stamp places nothing");
}

console.log("3. markupToStampElement — anchor-relative capture (inverse of placement)");
{
  const arrow = markupToStampElement({ type: "arrow", from: [0.4, 0.5], to: [0.6, 0.5], text: "lay", color: "#1f3fc7", weight: 2 });
  ok(!!arrow && pairEq(arrow.from, [-0.1, 0]) && pairEq(arrow.to, [0.1, 0]), "arrow re-anchors at its midpoint");
  ok(arrow.color === "#1f3fc7" && arrow.weight === 2 && arrow.text === "lay", "arrow appearance + text carry");
  const bubble = markupToStampElement({ type: "bubble", at: [0.3, 0.3], r: 0.05, text: "7" });
  ok(!!bubble && pairEq(bubble.at, [0, 0]) && approx(bubble.r, 0.05), "bubble captures at [0,0] with its r");
  const callout = markupToStampElement({ type: "callout", at: [0.5, 0.5], target: [0.45, 0.55], text: "t" });
  ok(!!callout && pairEq(callout.at, [0, 0]) && pairEq(callout.target, [-0.05, 0.05]), "callout offsets relative to `at`");
  const cloud = markupToStampElement({ type: "cloud", rect: [[0.2, 0.2], [0.4, 0.3]], text: "" });
  ok(!!cloud && pairEq(cloud.rect[0], [-0.1, -0.05]) && pairEq(cloud.rect[1], [0.1, 0.05]), "cloud rect centers on its midpoint");
  ok(markupToStampElement({ type: "highlight", pts: [[0, 0], [1, 1]] }) === null, "freehand highlighter stroke → null (no rect)");
  const svgEl = markupToStampElement({ type: "svg", path: "M0 0L1 1", vb: [1, 1], at: [0.3, 0.4], w: 0.12, fill: "#0d9488" });
  ok(!!svgEl && svgEl.type === "svg" && pairEq(svgEl.at, [0, 0]) && approx(svgEl.w, 0.12) && svgEl.fill === "#0d9488", "svg markup → svg element at [0,0]");
  ok(markupToStampElement({ type: "arrow", from: [0, 0] }) === null, "half an arrow → null");
  ok(markupToStampElement(null) === null, "non-object → null");
}

console.log("4. round-trip — capture then place lands the same geometry at the new anchor");
{
  const m = { type: "arrow", from: [0.40, 0.50], to: [0.60, 0.54], text: "dir", color: "#0d9488" };
  const el = markupToStampElement(m);
  const [placed] = instantiateStamp({ elements: [el] }, [0.2, 0.2]);
  ok(approx(placed.to[0] - placed.from[0], 0.2) && approx(placed.to[1] - placed.from[1], 0.04),
    "arrow span preserved through capture → placement");
  ok(pairEq([(placed.from[0] + placed.to[0]) / 2, (placed.from[1] + placed.to[1]) / 2], [0.2, 0.2]),
    "placed midpoint sits on the click point");
  ok(placed.color === "#0d9488" && placed.text === "dir", "ink + text survive the round-trip");
}

console.log("5. seedStampLibrary — flooring defaults only on a truly empty library");
{
  const seeded = seedStampLibrary({ stamps: [], sets: [] });
  ok(seeded.stamps.length === DEFAULT_STAMPS.length, "empty library gets the flooring defaults");
  ok(seeded.sets.length === DEFAULT_STAMP_SETS.length, "…and the default set");
  seeded.stamps[0].name = "MUTATED";
  seeded.stamps[0].elements.push({ type: "text", at: [0, 0] });
  ok(DEFAULT_STAMPS[0].name === "Plank / tile direction" && DEFAULT_STAMPS[0].elements.length === 1,
    "seed is a deep clone — module constants can't be mutated");
  const kept = seedStampLibrary({ stamps: [{ id: "mine", name: "Mine", elements: [] }], sets: [] });
  ok(kept.stamps.length === 1 && kept.stamps[0].id === "mine", "non-empty library left alone (no re-seed)");
  const ids = new Set(DEFAULT_STAMPS.map((s) => s.id));
  ok(ids.size === DEFAULT_STAMPS.length, "default stamp ids unique (idempotent re-seed)");
  ok(DEFAULT_STAMP_SETS.every((set) => set.stampIds.every((sid) => ids.has(sid))),
    "default sets reference only existing stamps");
}

if (failed) { console.error(`\n${failed} test(s) FAILED`); process.exit(1); }
console.log("\nAll stamp tests passed.");
