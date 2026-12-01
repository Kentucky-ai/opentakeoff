// Node tests for the Import-from-schedule pipeline libs: scheduleParse.js
// (token clustering → header anchors → rows; rowToSeed condition seeds),
// scheduleEdit.js (tag normalize/dedup for the approval dialog),
// tags.js (the finish-tag identity rule the canvas and the commit share),
// scheduleScan.js (server-row coercion + raster clamp), and
// sheets.extractRegionText (the vector text-layer half of the marquee).
// Run: node scripts/test_scheduleparse.mjs — exits non-zero on any failure.
import { parseSchedule, rowToSeed } from "../frontend/src/lib/scheduleParse.js";
import { normalizeTag, evaluateTags, isCreatable } from "../frontend/src/lib/scheduleEdit.js";
import { normTag, sameTag, byTag } from "../frontend/src/lib/tags.js";
import { normalizeScanRows, scanRasterScale, SCAN_MAX_DIM } from "../frontend/src/lib/scheduleScan.js";
import { extractRegionText } from "../frontend/src/lib/sheets.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// token helper: h defaults to 8 (row tolerance = h*0.6 ≈ 4.8px)
const T = (str, x, y, h = 8) => ({ str, x, y, h });

// ── fixture: a typical finish schedule crop. Header anchors CODE/MATERIAL/
// MANUFACTURER/STYLE/COLOR/SIZE, a FLOORING and a BASE and a CEILINGS section,
// a blank STYLE cell (must not steal a neighbour), a wrapped description
// (two tokens, same band), and noise lines the parser must skip. ─────────────
const COLS = { code: 10, mat: 80, mfr: 220, style: 360, color: 460, size: 580 };
const HEADER = [
  T("CODE", COLS.code, 20), T("MATERIAL", COLS.mat, 20), T("MANUFACTURER", COLS.mfr, 20),
  T("STYLE", COLS.style, 20), T("COLOR", COLS.color, 20), T("SIZE", COLS.size, 20),
];
const FIXTURE = [
  T("FINISH SCHEDULE", 200, 4),           // title above the header — ignored
  ...HEADER,
  T("FLOORING", COLS.code, 40),           // section header
  // CPT-1: full row, description wraps into two tokens in the MATERIAL band
  T("CPT-1", COLS.code, 60), T("CARPET", COLS.mat, 60), T("TILE", COLS.mat + 46, 60),
  T("SHAW", COLS.mfr, 60), T("5T112", COLS.style, 60), T("1408 HIGH ROLLER", COLS.color, 60), T("24X24", COLS.size, 60),
  // LVT-1: STYLE cell blank — COLOR must not drift into STYLE
  T("LVT-1", COLS.code, 80), T("LVT PLANK", COLS.mat, 80), T("MANNINGTON", COLS.mfr, 80),
  T("WALNUT", COLS.color, 80), T("7X48", COLS.size, 80),
  T("BASE", COLS.code, 100),              // next section
  T("RB-1", COLS.code, 120), T("RUBBER BASE", COLS.mat, 120), T("TARKETT", COLS.mfr, 120), T("4 IN", COLS.size, 120),
  T("CEILINGS", COLS.code, 140),          // parsed but unchecked by default
  T("ACT-1", COLS.code, 160), T("ACOUSTIC TILE", COLS.mat, 160), T("ARMSTRONG", COLS.mfr, 160),
  T("SEE STRUCTURAL NOTES FOR SLAB", COLS.code, 180),   // not code-shaped — skipped
];

{
  const rows = parseSchedule(FIXTURE);
  ok(rows.length === 4, "fixture parses 4 rows", `got ${rows.length}`);
  const cpt = rows.find((r) => r.finish_tag === "CPT-1");
  ok(!!cpt, "CPT-1 present");
  ok(cpt?.section === "FLOORING" && cpt?.category === "floor", "CPT-1 categorized floor from FLOORING", JSON.stringify(cpt));
  ok(cpt?.description === "CARPET TILE", "wrapped MATERIAL tokens join in x order", cpt?.description);
  ok(cpt?.manufacturer === "SHAW" && cpt?.style === "5T112" && cpt?.spec_color === "1408 HIGH ROLLER" && cpt?.size === "24X24",
    "CPT-1 cells band to the right columns", JSON.stringify(cpt));
  ok(cpt?.suggested === true, "floor rows arrive checked");
  const lvt = rows.find((r) => r.finish_tag === "LVT-1");
  ok(lvt?.style === "" && lvt?.spec_color === "WALNUT", "blank STYLE cell stays empty (COLOR doesn't drift)", JSON.stringify(lvt));
  const rb = rows.find((r) => r.finish_tag === "RB-1");
  ok(rb?.category === "base" && rb?.suggested === true, "BASE section → base, checked");
  const act = rows.find((r) => r.finish_tag === "ACT-1");
  ok(act?.category === "ceiling" && act?.suggested === false, "CEILINGS section → ceiling, UNCHECKED");
  ok(!rows.some((r) => r.finish_tag.startsWith("SEE")), "non-code first cell is skipped");
}

{
  // no header → no rows (never invent structure)
  const noHeader = FIXTURE.filter((t) => !["CODE", "MATERIAL", "MANUFACTURER", "STYLE", "COLOR", "SIZE"].includes(t.str));
  ok(parseSchedule(noHeader).length === 0, "no header row → []");
  // header but no section → data rows don't attach
  const noSection = FIXTURE.filter((t) => !["FLOORING", "BASE", "CEILINGS"].includes(t.str));
  ok(parseSchedule(noSection).length === 0, "no section header → []");
  ok(parseSchedule([]).length === 0, "empty tokens → []");
}

{
  // rowToSeed: app-shaped condition seed — NO waste/materials fabrication
  const row = parseSchedule(FIXTURE).find((r) => r.finish_tag === "CPT-1");
  const pal = ["#111111", "#222222"];
  const seed = rowToSeed(row, 0, pal);
  ok(seed.finish_tag === "CPT-1" && seed.color === "#111111", "seed carries tag + palette color");
  ok(seed.hatch === "solid", "floor seeds the solid hatch");
  ok(seed.flooring_type === "carpet_tile" && seed.substrate === "", "seed classifies the stated carpet tile without inventing a substrate");
  ok(!("waste_pct" in seed) && !("materials" in seed), "NO waste or materials fabricated (waste = build-up rows)");
  ok(seed.spec.manufacturer === "SHAW" && seed.spec.style === "5T112" && seed.spec.color === "1408 HIGH ROLLER"
    && seed.spec.size === "24X24" && seed.spec.description === "CARPET TILE", "spec object carries the full product read", JSON.stringify(seed.spec));
  const base = rowToSeed(parseSchedule(FIXTURE).find((r) => r.finish_tag === "RB-1"), 3, pal);
  ok(base.hatch === "horiz" && base.color === "#222222", "base → horiz hatch; palette rotates by index");
  ok(base.flooring_type === "base", "explicit base category retains a linear finish type");
  ok(rowToSeed({ category: "floor", description: "Luxury vinyl plank", finish_tag: "F-3" }, 0).flooring_type === "lvt", "description classifies an opaque finish code");
  ok(rowToSeed({ category: "floor", description: "Special finish", finish_tag: "F-3" }, 0).flooring_type === "unknown", "unspecified finish remains unknown");
  ok(rowToSeed({ category: "ceiling", description: "Acoustic tile", finish_tag: "ACT-1" }, 0).flooring_type === "unknown", "ceiling tile is not classified as floor tile");
  ok(rowToSeed({ category: "transition", description: "Metal trim", finish_tag: "T-1" }, 0).flooring_type === "transition", "transition category is retained");
}

// ── scheduleEdit: tag identity math for the approval dialog ──────────────────
{
  ok(normalizeTag("  cpt - 1 ") === "CPT - 1" && normalizeTag("cpt-1\n") === "CPT-1", "normalizeTag trims/uppercases/collapses whitespace");
  ok(normalizeTag("") === "" && normalizeTag(null) === "", "normalizeTag survives empty/null");
  // `existing` is a set of IDENTITY keys (normTag) — separators dropped — so the
  // dialog flags a re-typed `LVT1` against the existing `LVT-1` condition.
  const states = evaluateTags(
    [{ key: "a", tag: "cpt-1" }, { key: "b", tag: "CPT-1" }, { key: "c", tag: "" },
     { key: "d", tag: "RB-1" }, { key: "e", tag: "LVT-1" }, { key: "f", tag: "lvt1" }],
    new Set([normTag("LVT-1")]),
  );
  ok(states.get("a").status === "ok" && states.get("a").tag === "CPT-1", "first tag ok + normalized");
  ok(states.get("b").status === "duplicate", "later case-variant collision flags the LATER row");
  ok(states.get("c").status === "empty", "blank tag → empty");
  ok(states.get("d").status === "ok", "unique tag ok");
  ok(states.get("e").status === "in-use", "existing condition tag → in-use");
  ok(states.get("f").status === "in-use", "separator-drifted tag → in-use (LVT1 is LVT-1)");
  ok(isCreatable(states.get("a")) && !isCreatable(states.get("b")) && !isCreatable(undefined), "isCreatable = ok only (undefined safe)");
}

// ── tags: the one identity rule the canvas + the commit both dedup on ────────
{
  ok(["wt-1", "WT 1", "wt.1", "WT_1", "WT1", " WT-1 "].every((t) => normTag(t) === "WT1"),
    "normTag folds case + every separator to one key");
  ok(normTag("") === "" && normTag(null) === "" && normTag(undefined) === "", "normTag survives empty/null/undefined");
  ok(sameTag("LVT-1", "lvt1") && !sameTag("LVT-1", "LVT-2"), "sameTag matches drift, not different finishes");
  ok(!sameTag("", "") && !sameTag(null, ""), "blank never matches blank — untagged is not a finish");
  const idx = byTag([{ finish_tag: "LVT-1" }, { finish_tag: "lvt-1" }, { finish_tag: "" }]);
  ok(idx.size === 1 && idx.get("LVT1").finish_tag === "LVT-1", "byTag is first-wins and skips blanks");
}

// ── scheduleScan: raster clamp + server-row coercion ─────────────────────────
{
  ok(scanRasterScale(2000, 1000) === 1, "small region never upscales");
  ok(scanRasterScale(8192, 2048) === 0.5, "oversized region scales to the cap");
  ok(scanRasterScale(8192, 8192) === SCAN_MAX_DIM / 8192, "both sides over → longest side binds");
  ok(Math.round(8192 * scanRasterScale(8192, 100)) === SCAN_MAX_DIM, "clamped side lands exactly on the cap");
  ok(scanRasterScale(0, 0) === 1, "degenerate region → 1 (no divide-by-zero)");
}
{
  const rows = normalizeScanRows({ rows: [
    { finish_tag: "cpt-1", category: "floor", description: " CARPET ", manufacturer: "SHAW" },
    { finish_tag: "CPT-1", category: "floor" },                       // dup — first wins
    { finish_tag: "", category: "floor" },                            // untagged — dropped
    { finish_tag: "ACT-1", category: "CEILING" },                     // case-insensitive category
    { finish_tag: "X-1", category: "granite" },                       // unknown category → other
    { finish_tag: "Y-1", category: "ceiling", suggested: true },      // explicit boolean respected
    "garbage", null, 42,                                              // malformed — dropped
  ] });
  ok(rows.length === 4, "scan rows: dedup + drop untagged/malformed", `got ${rows.length}`);
  ok(rows[0].finish_tag === "CPT-1" && rows[0].description === "CARPET", "fields trimmed, tag uppercased");
  ok(rows[1].category === "ceiling" && rows[1].suggested === false, "ceiling defaults unchecked");
  ok(rows[2].category === "other" && rows[2].suggested === false, "unknown category coerces to other (unchecked)");
  ok(rows[3].suggested === true, "server's explicit suggested boolean is trusted");
  ok(normalizeScanRows([{ finish_tag: "A-1" }]).length === 1, "bare array payload accepted");
  ok(normalizeScanRows("nope").length === 0 && normalizeScanRows(null).length === 0 && normalizeScanRows({}).length === 0,
    "unknown payload shapes → []");
}

// ── sheets.extractRegionText: marquee crop of the page text layer ────────────
{
  const viewport = { width: 800, height: 600, transform: [1, 0, 0, 1, 0, 0] };
  const items = [
    { str: "CODE", transform: [8, 0, 0, 8, 100, 100] },
    { str: "MATERIAL", transform: [8, 0, 0, 8, 200, 100] },
    { str: "outside", transform: [8, 0, 0, 8, 700, 500] },
    { str: "   ", transform: [8, 0, 0, 8, 150, 150] },      // whitespace — dropped
    { str: "edge", transform: [8, 0, 0, 8, 300, 250] },
  ];
  const toks = extractRegionText({ items }, viewport, { x0: 90, y0: 90, x1: 320, y1: 260 });
  ok(toks.length === 3, "rect filters to inside tokens, drops whitespace", `got ${toks.length}`);
  ok(toks[0].str === "CODE" && toks[0].x === 100 && toks[0].y === 100 && toks[0].h === 8, "token carries {str,x,y,h}");
  // corner order must not matter (the marquee can be dragged any direction)
  const flipped = extractRegionText({ items }, viewport, { x0: 320, y0: 260, x1: 90, y1: 90 });
  ok(flipped.length === 3, "flipped-corner rect reads the same region");
  ok(extractRegionText({ items: [] }, viewport, { x0: 0, y0: 0, x1: 800, y1: 600 }).length === 0, "raster page (no items) → []");
  // extractRegionText output feeds parseSchedule directly (the vector path contract)
  const vp2 = { width: 800, height: 600, transform: [1, 0, 0, 1, 0, 0] };
  const pageItems = FIXTURE.map((t) => ({ str: t.str, transform: [t.h, 0, 0, t.h, t.x, t.y] }));
  const cropped = extractRegionText({ items: pageItems }, vp2, { x0: 0, y0: 0, x1: 800, y1: 600 });
  ok(parseSchedule(cropped).length === 4, "extractRegionText → parseSchedule end-to-end parses the fixture");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
