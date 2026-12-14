// Node tests for the compare's words (revisions 2.1 / 2.2 / 2.3): what changed, said from the server's phrase objects
// (backend/revision_explain.py region_words) in the reader's language — a moved wall with its distance and direction,
// a dimension before → after, a schedule cell and an added row, a region inside a cloud or outside every cloud — and the
// compare view's alignment line, headline (changed length, clouds as hints, scans in pixels) and the zoomed sheet's
// visible part (the sharp cross-fade tile, B55). Raster ledger entries say "changed pixels", never lines (B54).
// Run: node scripts/test_revision_compare_words.mjs — exits non-zero on any failure.
import { entrySummary, phraseText, regionWords } from "../frontend/src/lib/revisionLedger.js";
import { alignmentLine, compareHeadline, sheetWithFile, visibleBox } from "../frontend/src/lib/revisionCompareView.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };

// H01 (Addendum 1, A2.1): the wall between 104 and 105 moved 6 ft east, its dimensions retyped, inside cloud Δ1
const wall = { words: [
  { kind: "moved", what: "wall", distance: "6'-0\"", direction: "east", dx: 108, dy: 0 },
  { kind: "dimension", before: "20'-0\"", after: "26'-0\"" },
  { kind: "dimension", before: "20'-0\"", after: "14'-0\"" },
  { kind: "text", type: "moved", text: "104", distance: "3'-0\"", direction: "east" },
  { kind: "text", type: "moved", text: "105", distance: "3'-0\"", direction: "east" },
  { kind: "in_cloud", rev: "1" }] };
const w = regionWords(wall);
ok(w.startsWith("wall moved 6'-0\" east; dimension 20'-0\" → 26'-0\""), "a moved wall and its dimension, in words", w);
ok(w.endsWith("· inside cloud Δ1") && w.includes("(+1 more)"), "at most four phrases, then where it sits", w);

// Rev 2 A5.1: the schedule, row by row
ok(phraseText({ kind: "schedule_cell", key: "104", column: "FLOOR", before: "VCT-1", after: "LVT-1" }) === "104 FLOOR VCT-1 → LVT-1", "a schedule cell");
ok(phraseText({ kind: "schedule_row", key: "111", type: "added" }) === "row 111 added", "an added schedule row");
ok(phraseText({ kind: "schedule_column", column: "REV 2", type: "added" }) === "column REV 2 added", "an added column");

// the 60-sheet re-issue: one box moved
ok(phraseText({ kind: "moved", what: "box", size: "8'-0\" × 6'-0\"", distance: "10'-0\"", direction: "south" }) === "8'-0\" × 6'-0\" box moved 10'-0\" south",
  "a moved box with its size");
ok(regionWords({ words: [{ kind: "added", length: "24'-0\"" }, { kind: "outside_cloud" }] }) === "24'-0\" of linework added · outside any cloud",
  "a change outside every cloud says so");
ok(phraseText({ kind: "flipped", axis: "left-right", door: true }) === "door swing reversed", "a reversed door swing");
ok(phraseText({ kind: "resized", before: "4'-0\" × 4'-0\"", after: "5'-0\" × 5'-0\"" }) === "object resized 4'-0\" × 4'-0\" → 5'-0\" × 5'-0\"", "a resized footing");
ok(phraseText({ kind: "text", type: "added", after: "112B" }) === "tag “112B” added", "a short new tag");
ok(phraseText({ kind: "text", type: "added", after: "SEE STRUCTURAL" }) === "text added: “SEE STRUCTURAL”", "a longer new text");
ok(phraseText({ kind: "dimension", before: null, after: "15'-0\"" }) === "dimension 15'-0\" added", "an added dimension");
ok(phraseText({ kind: "nobody-knows" }) === "", "an unknown phrase is skipped, not printed raw");

// the ledger names an entry as the region list does; a scan's entry counts pixels, never lines (B54)
ok(entrySummary({ kind: "linework", segment_count: 9, words: wall.words }) === w, "a ledger entry with words");
ok(entrySummary({ kind: "linework", segment_count: 84937, method: "raster", text_changes: [] }) === `${(84937).toLocaleString()} changed pixels`, "raster entry: changed pixels", entrySummary({ kind: "linework", segment_count: 84937, method: "raster" }));
ok(entrySummary({ kind: "linework", segment_count: 4 }) === "4 changed lines", "an older payload without words still reads");

// alignment and headline
ok(alignmentLine({ method: "auto_ink", dx: 4.8, dy: -49.2, scale: 0.98537, rotation: 0.85 }) === "By matching the scans' ink · offset 5, -49 px · scale 0.9854 · 0.85°",
  "a scan's estimated rotation and scale are said", alignmentLine({ method: "auto_ink", dx: 4.8, dy: -49.2, scale: 0.98537, rotation: 0.85 }));
ok(alignmentLine({ method: "auto_frame", dx: 0, dy: 0, scale: 1, rotation: 0 }) === "By the drawing frame · offset 0, 0 px", "frame alignment");
const head = compareHeadline({ method: "vector", stats: { removed_len_px: 920, added_len_px: 920, removed_length: "51'-1\"", added_length: "51'-1\"", regions_outside_cloud: 1 },
  hints: [{ kind: "cloud" }] });
ok(head === "Linework changed: 51'-1\" removed, 51'-1\" added. 1 revision cloud (a hint, not counted). 1 change outside any cloud.", "headline by length, clouds apart", head);
ok(compareHeadline({ method: "vector", stats: { removed_len_px: 0, added_len_px: 327, removed_length: "0.00 in on the sheet", added_length: "18.19 in on the sheet" } })
  .startsWith("Linework changed: 18.19 in on the sheet added, nothing removed."), "one side empty says so (H07 verify)");
ok(compareHeadline({ method: "raster", dpi: 55.6, stats: { changed_pixels: 2374 } }).includes("changed pixels"), "a scan's headline counts pixels");
ok(compareHeadline({ method: "vector", stats: { removed_count: 1, added_count: 3, unchanged_count: 9 } }) === "1 line removed, 3 added, 9 unchanged.", "an older payload reads in lines");

// the visible part of a zoomed sheet (B55)
const vb = visibleBox({ s: 4, x: -400, y: -200 }, 800, 600, 1000, 700, 0);
ok(Math.abs(vb[0] - 0.1) < 1e-9 && Math.abs(vb[2] - 0.3) < 1e-9 && Math.abs(vb[1] - 200 / 2800) < 1e-9, "the visible box at 4x", JSON.stringify(vb));
ok(visibleBox({ s: 1, x: 5000, y: 0 }, 800, 600, 1000, 700) === null, "off the sheet: no tile");

// the Compare header says a sheet's file and page once, with its number (verify-a, H01/H03 replay; H03-B09)
const lab = { "addendum_01.pdf#2": "A2.1 addendum_01 p.2", "clinic_bid_set.pdf#3": "A2.1 clinic_bid_set p.3", "scan.pdf": "scan.pdf" };
const labelOf = (k) => lab[k] || k;
ok(sheetWithFile(labelOf, "addendum_01.pdf#2") === "A2.1 addendum_01 p.2", "label already has file and page", sheetWithFile(labelOf, "addendum_01.pdf#2"));
ok(sheetWithFile(labelOf, "scan.pdf") === "scan p.1", "an unnumbered sheet reads file and page");
ok(sheetWithFile((k) => "A2.1", "clinic_bid_set.pdf#3") === "A2.1 · clinic_bid_set p.3", "a bare number gets its file and page");
ok(sheetWithFile(undefined, "x.pdf#4") === "x p.4", "no label function");

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("revision compare words: all passed");
