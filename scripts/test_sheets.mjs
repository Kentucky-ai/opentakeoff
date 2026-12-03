// Node tests for lib/sheets.js — the AI read-scale reply path (scaleFromLabel)
// and the marquee text extraction (extractRegionText). scaleFromLabel must be
// the SAME boundary-guarded matcher as the on-page text path: 1:500 never reads
// as its 1:50 prefix, "1-1/2"" never reads as "1/2"", two distinct scales in
// one reply is ambiguous → suggest nothing.
// Run: node scripts/test_sheets.mjs   — exits non-zero on any failure.
import { STANDARD_SCALES, scaleFromLabel, extractRegionText, extractSheetNumber, detectScale, prefixedSheetNumber } from "../frontend/src/lib/sheets.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-12) => Math.abs(a - b) <= tol;

console.log("1. scaleFromLabel: every standard label round-trips exactly");
for (const s of STANDARD_SCALES) {
  const det = scaleFromLabel(s.label);
  ok(det && det.label === s.label && approx(det.upp, s.upp) && det.multi === false,
    `${s.label} → itself`, JSON.stringify(det));
}

console.log("2. scaleFromLabel: labels embedded in a wordier reply still match");
ok(scaleFromLabel("the scale is 1:50 here")?.label === "1:50", "embedded 1:50");
ok(scaleFromLabel('SCALE: 1/8" = 1\'-0"')?.label === '1/8" = 1\'-0"', "embedded 1/8\" note");
ok(scaleFromLabel('The drawing states 1/4"=1\'-0".')?.label === '1/4" = 1\'-0"', "compact spacing");
ok(scaleFromLabel('1/8” = 1’-0”')?.label === '1/8" = 1\'-0"', "curly quotes canonicalized");
ok(scaleFromLabel('1/8" = 1\'')?.label === '1/8" = 1\'-0"', "short arch form (no -0\")");
ok(scaleFromLabel('1" = 20\'-0"')?.label === '1" = 20\'', "long engineering form (-0\" tail)");

console.log("3. scaleFromLabel: UNKNOWN / empty / junk → null");
ok(scaleFromLabel("UNKNOWN") === null, "UNKNOWN");
ok(scaleFromLabel(" unknown ") === null, "lowercase + padding");
ok(scaleFromLabel("") === null, "empty string");
ok(scaleFromLabel(null) === null, "null");
ok(scaleFromLabel("no scale stated on this sheet") === null, "prose without a scale");

console.log("4. scaleFromLabel: boundary guards (the whole point of reusing _findScales)");
ok(scaleFromLabel("1:500")?.label === "1:500", "1:500 matches 1:500…");
ok(scaleFromLabel("1:500")?.label !== "1:50", "…never its 1:50 prefix");
ok(scaleFromLabel("1:200")?.label === "1:200", "1:200 not 1:20");
ok(scaleFromLabel("1:250")?.label === "1:250", "1:250 not 1:25");
ok(scaleFromLabel('1-1/2" = 1\'-0"')?.label === '1-1/2" = 1\'-0"', "1-1/2\" not its 1/2\" tail");
ok(scaleFromLabel('11/8" = 1\'-0"') === null, "11/8\" is not 1/8\" (digit prefix guard)");
ok(scaleFromLabel('3/32" = 1\'-0"')?.label === '3/32" = 1\'-0"', "3/32\" exact");

console.log("5. scaleFromLabel: several distinct scales → ambiguous → null");
ok(scaleFromLabel('1/4" = 1\'-0" or 1/8" = 1\'-0"') === null, "two arch scales");
ok(scaleFromLabel("1:50 and 1:100") === null, "two metric scales");
ok(scaleFromLabel('1/8" = 1\'-0" (details at 1:20)') === null, "mixed arch + metric");
ok(scaleFromLabel('1/8" = 1\'-0" and also 1/8"=1\'')?.label === '1/8" = 1\'-0"',
  "the SAME scale written twice is one hit, not ambiguity");

console.log("6. extractRegionText: rect filtering on the text layer");
{
  // identity viewport transform → token position/size come straight off item.transform
  const vp = { transform: [1, 0, 0, 1, 0, 0], width: 1000, height: 800 };
  const items = [
    { str: "IN-1", transform: [8, 0, 0, 8, 150, 150] },   // inside
    { str: "IN-2", transform: [6, 0, 0, 6, 299, 199] },   // inside, near far corner
    { str: "EDGE", transform: [5, 0, 0, 5, 100, 100] },   // exactly on x0/y0 → inclusive
    { str: "OUT-X", transform: [8, 0, 0, 8, 50, 150] },   // left of the box
    { str: "OUT-Y", transform: [8, 0, 0, 8, 150, 250] },  // below the box
    { str: "   ", transform: [8, 0, 0, 8, 150, 150] },    // whitespace-only → skipped
    { str: "FLAT", transform: [0, 0, 0, 0, 160, 160], height: 5 }, // degenerate matrix → h falls back to item.height
  ];
  const rect = { x0: 100, y0: 100, x1: 300, y1: 200 };
  const toks = extractRegionText({ items }, vp, rect);
  ok(toks.map((t) => t.str).join(",") === "IN-1,IN-2,EDGE,FLAT", "keeps exactly the in-box tokens",
    toks.map((t) => t.str).join(","));
  ok(toks[0].x === 150 && toks[0].y === 150 && toks[0].h === 8, "token carries x, y, cap height");
  ok(toks.find((t) => t.str === "FLAT")?.h === 5, "h falls back to item.height when the matrix is degenerate");
  // corner order must not matter — a marquee can be dragged from any corner
  const flipped = extractRegionText({ items }, vp, { x0: 300, y0: 200, x1: 100, y1: 100 });
  ok(flipped.length === toks.length && flipped.every((t, i) => t.str === toks[i].str),
    "reversed drag corners normalize to the same box");
  ok(extractRegionText({ items: [] }, vp, rect).length === 0, "raster page (no text items) → []");
  ok(extractRegionText({}, vp, rect).length === 0, "missing items → []");
}

console.log("7. extractSheetNumber: fragmented title-block runs join on their baseline");
{
  // Identity viewport: item transform [fs,0,0,fs,x,y] lands at (x,y) with glyph
  // height fs. Page is 1000×800; the title-block gate is x ≥ 600, y ≥ 440.
  const vp = { width: 1000, height: 800, transform: [1, 0, 0, 1, 0, 0] };
  const item = (str, x, y, fs, width) => ({
    str, transform: [fs, 0, 0, fs, x, y], ...(width != null ? { width } : {}),
  });

  // an intact title-block number still wins over a smaller lookalike
  ok(extractSheetNumber({ items: [
    item("A-101", 920, 760, 30),
    item("GMP-3", 880, 500, 8), // sheet-issue row: smaller, higher up
    item('SCALE: 1/8" = 1\'-0"', 700, 700, 10),
  ] }, vp) === "A-101", "intact number wins");

  // the DocuSign-flattened set: "M-121A" arrives as three glyph runs while the
  // sheet-issue table's "GMP-3" is one item — the bug read GMP-3 on BOTH pages
  ok(extractSheetNumber({ items: [
    item("M", 920, 780, 28, 18),
    item("-", 940, 780, 28, 8),
    item("121A", 950, 780, 28, 70),
    item("GMP-3", 880, 500, 8, 30),
  ] }, vp) === "M-121A", "split glyph runs join and beat the lone lookalike");

  // two tokens on one row separated by a column gap — the join must not
  // manufacture a candidate from them (and neither matches alone)
  ok(extractSheetNumber({ items: [
    item("121A", 700, 780, 10, 30),
    item("M", 900, 780, 10, 8), // 170px gap ≫ 1.2 × glyph height
  ] }, vp) === null, "fragments far apart on a baseline do not join");

  ok(extractSheetNumber({ items: [item("SECOND FLOOR", 900, 760, 20)] }, vp) === null,
    "no sheet-number-shaped text → null");
  // a permit set p9: the ID sheet number is vector outlines; the legend's CPT-3
  // (0.55 % of page height) must not become the tab label
  ok(extractSheetNumber({ items: [item("CPT-3", 820, 470, 4.4), item("LVP-1", 830, 460, 4.4)] }, vp) === null,
    "a legend tag too small to be a sheet number is refused");
}

console.log("7b. extractSheetNumber: a DRAWING NO after a long project code (Plan Indexer fix 13)");
{
  const vp = { width: 1000, height: 800, transform: [1, 0, 0, 1, 0, 0] };
  const item = (str, x, y, fs, width) => ({ str, transform: [fs, 0, 0, fs, x, y], ...(width != null ? { width } : {}) });
  const body = Array.from({ length: 12 }, (_, i) => item("NOTE", 100 + i * 20, 100, 6, 18));
  ok(extractSheetNumber({ items: [...body, item("DRAWING NO", 880, 770, 6, 40), item("FX12345-D-ATCT- A100", 880, 785, 6, 110)] }, vp) === "A100",
    "the number after the project code in the title block corner");
  ok(extractSheetNumber({ items: [...body, item("FX-2026-0417 S102.1", 880, 785, 6, 110)] }, vp) === "S102.1",
    "a decimal sheet number after a project code");
  ok(extractSheetNumber({ items: [...body, item("FX12345-D-ATCT-", 880, 785, 6, 90)] }, vp) === null, "the code alone is no number");
  ok(extractSheetNumber({ items: [...body, item("FX12345-D-ATCT- A100", 620, 470, 6, 110)] }, vp) === null,
    "a prefixed run outside the title block corner is no number");
  ok(extractSheetNumber({ items: [...body, item("SEE SHEET A100", 880, 785, 6, 110)] }, vp) === null,
    '"SEE SHEET A100" is a reference');
  ok(prefixedSheetNumber("FX12345-D-ATCT- A100") === "A100" && prefixedSheetNumber("SEE SHEET A100") === null
    && prefixedSheetNumber("ABC A100") === null && prefixedSheetNumber("FX12345 A100") === null, "prefixedSheetNumber words");
}

console.log("8. extractSheetNumber: building-prefixed, labelled and quarter-turned title blocks");
{
  const vp = { width: 1000, height: 800, transform: [1, 0, 0, 1, 0, 0] };
  const item = (str, x, y, fs, width) => ({ str, transform: [fs, 0, 0, fs, x, y], ...(width != null ? { width } : {}) });
  const body = Array.from({ length: 12 }, (_, i) => item("NOTE", 100 + i * 20, 100, 6, 18));
  // a building's number leads the discipline (Building 607, a mechanical sheet)
  ok(extractSheetNumber({ items: [...body, item("607-M-402", 880, 770, 14, 70), item("B4", 700, 600, 14, 14)] }, vp) === "607-M-402",
    "a building-prefixed number is read whole, not a view bubble beside it");
  // a sheet group between the discipline and the number (the City of Porterville's ADU set: A3-101, T24-301, S3-201)
  for (const no of ["A3-101", "T24-301", "S3-201", "A2.101"]) {
    ok(extractSheetNumber({ items: [...body, item(no, 880, 770, 14, 50), item("B4", 700, 600, 14, 14)] }, vp) === no,
      `${no}: a grouped sheet number is read whole`);
  }
  // a labelled number is the sheet's number whatever its shape
  ok(extractSheetNumber({ items: [...body, item("DWG NO.", 820, 775, 6, 30), item("SD230923-11", 856, 775, 6, 50)] }, vp) === "SD230923-11",
    "the value after a DWG NO. label is the number");
  // a title block printed up the right edge (text running up the page, y down: direction (0, -1))
  const up = (str, x, y, fs, width) => ({ str, transform: [0, -fs, fs, 0, x, y], width });
  ok(extractSheetNumber({ items: [...body, up("M-601", 985, 60, 16, 50)] }, vp) === "M-601",
    "a title block turned a quarter is read in its own frame");
  // SET32-01: a sheet started from another sheet's CAD file keeps that file's name in its title block
  ok(extractSheetNumber({ items: [...body, item("K-301.DWG", 950, 640, 4, 30), item("K-401", 904, 745, 18, 50)] }, vp) === "K-401",
    "the large printed number beats a copied CAD file name");
  ok(extractSheetNumber({ items: [...body, item("SD235239-03.DWG", 880, 770, 6, 60)] }, vp) === "SD235239-03",
    "a CAD file name still names a sheet that prints no other number");
}

{
  // detectScale (live 2026-10-19, Bank A-121): the canvas offered 'Use 3" = 1'-0"' (a detail's scale) for a
  // 1/4" = 1'-0" finish plan. The scale printed with the PLAN view title wins; the callout's own "A-121" in front of
  // the note never fuses with it; two plans at two scales suggest nothing.
  const H = 1000, W = 1500, vp = { width: W, height: H, transform: [1, 0, 0, -1, 0, H] };
  const it = (str, x, yDown, h = 10) => ({ str, transform: [h, 0, 0, h, x, H - yDown], width: str.length * 6, height: h });
  const chase = { items: [
    it("TYP. WALL BASE", 100, 300, 20), it("A-121", 100, 318), it('3" = 1\'-0"', 140, 318),
    it("FLOOR TRANSITION DETAILS", 450, 300, 20), it("A-121", 450, 318), it('6" = 1\'-0"', 490, 318),
    it("FINISH FLOOR PLAN", 600, 930, 20), it("A-121", 600, 948), it('1/4" = 1\'-0"', 640, 948) ] };
  ok(detectScale(chase, vp)?.label === '1/4" = 1\'-0"', "the plan's scale, not a detail's", JSON.stringify(detectScale(chase, vp)));
  const twoPlans = { items: [it("LIFE SAFETY PLAN", 100, 500, 20), it('1/4" = 1\'-0"', 100, 518),
                             it("OCCUPANCY PLAN", 800, 500, 20), it('1/8" = 1\'-0"', 800, 518)] };
  ok(detectScale(twoPlans, vp) === null, "two plans at two scales: no suggestion");
  const details = { items: [it("WALL SECTION", 100, 300, 20), it('3" = 1\'-0"', 100, 318),
                            it("COUNTER DETAIL", 600, 300, 20), it('3/4" = 1\'-0"', 600, 318)] };
  ok(detectScale(details, vp) === null, "details only, two scales: no suggestion (no guess)");
  const one = { items: [it("SCALE: 1/8\" = 1'-0\"", 1200, 900)] };
  ok(detectScale(one, vp)?.label === '1/8" = 1\'-0"', "a sheet with one scale note still reads it");
  // live 2026-10-19, Restaurant A110: a detail's title level with the plan's title, further left, read first
  const skyline = { items: [it("PLAN DETAIL @ CORNER BUMP OUT", 190, 2060 / 2.2, 19), it('SCALE: 1 1/2" = 1\'-0"', 194, 2084 / 2.2),
                            it("FLOOR PLAN (EAST)", 762, 2060 / 2.2, 19), it('SCALE: 1/4" = 1\'-0"', 763, 2084 / 2.2)] };
  ok(detectScale(skyline, vp)?.label === '1/4" = 1\'-0"', "the title over the note, not a level one beside it",
     JSON.stringify(detectScale(skyline, vp)));
  // a mixed number is one scale: "1 1/2"" is 1-1/2", never 1/2"
  const mixed = { items: [it('SCALE: 1 1/2" = 1\'-0"', 1200, 900)] };
  ok(detectScale(mixed, vp)?.label === '1-1/2" = 1\'-0"', "1 1/2\" reads as 1-1/2\"", JSON.stringify(detectScale(mixed, vp)));
  // the Plan Indexer's fix 9: a whole number joins a fraction only when the text heights are within 25% and the
  // baseline matches. Split over two items of one note it still joins; a bubble's larger "1" or a raised "1" does not.
  const split = { items: [it("SCALE: 1", 1200, 900), it('1/2" = 1\'-0"', 1250, 900)] };
  ok(detectScale(split, vp)?.label === '1-1/2" = 1\'-0"', "1 + 1/2\" of one note (same height, same baseline) joins",
     JSON.stringify(detectScale(split, vp)));
  const bubble = { items: [it("1", 1200, 900, 20), it('1/2" = 1\'-0"', 1215, 900, 10)] };
  ok(detectScale(bubble, vp)?.label === '1/2" = 1\'-0"', "a larger detail number beside a 1/2\" note stays apart",
     JSON.stringify(detectScale(bubble, vp)));
  const raised = { items: [it("SCALE: 1", 1200, 896), it('1/2" = 1\'-0"', 1250, 900)] };
  ok(detectScale(raised, vp)?.label === '1/2" = 1\'-0"', "a number off the note's baseline stays apart",
     JSON.stringify(detectScale(raised, vp)));
  const close = { items: [it("SCALE: 1", 1200, 900, 10), it('1/2" = 1\'-0"', 1250, 900, 12)] };
  ok(detectScale(close, vp)?.label === '1-1/2" = 1\'-0"', "heights within 25% join", JSON.stringify(detectScale(close, vp)));
}

if (failed) { console.error(`\n${failed} FAILED`); process.exit(1); }
console.log("\nall sheets tests passed");

// a scale set by hand on the canvas, named for the Documents list (owner decision 2026-11-21)
{
  const { handScaleLabel, STANDARD_SCALES: S } = await import("../frontend/src/lib/sheets.js");
  const quarter = S.find((s) => s.label === '1/4" = 1\'-0"').upp;
  if (handScaleLabel(quarter) !== '1/4" = 1\'-0"') throw new Error("a picked standard scale names itself");
  if (handScaleLabel(quarter * 1.003) !== '1/4" = 1\'-0"') throw new Error("a calibration within 0.5 % of a standard reads as it");
  if (handScaleLabel(quarter * 1.07) !== "Calibrated") throw new Error("anything else is calibrated");
  if (handScaleLabel(0) !== "") throw new Error("no scale, no words");
  console.log("hand scale label ok");
}

// Pass 2 landscaping: site and civil sheets at 1" = 100', 1" = 25' or "1 INCH = 20 FEET" read as no scale
{
  const { scaleFromLabel: sfl, STANDARD_SCALES: S } = await import("../frontend/src/lib/sheets.js");
  const cases = [['SCALE: 1"=100\'', '1" = 100\''], ['1" = 200\'-0"', '1" = 200\''], ['1"=25\'', '1" = 25\''],
    ['1"=15\'', '1" = 15\''], ['1 INCH = 20 FEET', '1" = 20\''], ['GRAPHIC SCALE 1 in = 50 ft', '1" = 50\''], ['1"=500\'', '1" = 500\'']];
  for (const [text, label] of cases) {
    const det = sfl(text);
    if (!det || det.label !== label || det.multi) throw new Error(`${text} should read ${label}, got ${JSON.stringify(det)}`);
  }
  const hundred = S.find((s) => s.label === '1" = 100\'').upp;
  if (Math.abs(hundred * 2 * 72 - 100) > 1e-9) throw new Error("1\" = 100' is 100 ft per paper inch");
  console.log("site engineering scales ok");
}
