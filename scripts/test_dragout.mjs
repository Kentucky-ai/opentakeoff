// dragOut.js (OT #360 port) — the pure half of "drag a marked sheet out of
// the app": filename sanitizing, the Chromium DownloadURL triple, and the
// content signature that decides when a cached sheet PDF is stale. The
// blob-URL cache itself touches URL.createObjectURL and is exercised live in
// the browser, not here. The backend filter it drags is tested in
// backend/tests/test_canvas_export.py.
// Run: node scripts/test_dragout.mjs   — exits non-zero on any failure.
import { dragPart, dragFilename, downloadUrlEntry, sheetContentSignature } from "../frontend/src/lib/dragOut.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// ── dragPart: every drop target gets a safe ASCII name ─────────────────────
ok(dragPart("Harlan Hotel — Level 1") === "Harlan-Hotel-Level-1", "dragPart: spaces collapse to dashes, unsafe chars drop");
ok(dragPart("A1.1 FINISH PLAN") === "A1.1-FINISH-PLAN", "dragPart: dots and case survive");
ok(!dragPart("plan: rev 2").includes(":"), "dragPart: colons never survive (they'd split the DownloadURL triple)");
ok(dragPart("///") === "sheet" && dragPart("", "takeoff") === "takeoff" && dragPart(null) === "sheet",
  "dragPart: fully-stripped input falls back, never empty");
ok(dragPart("...A1.1-") === "A1.1", "dragPart: leading/trailing dots and dashes trim (no hidden files)");

// ── dragFilename ────────────────────────────────────────────────────────────
ok(dragFilename("Harlan Hotel", "A1.1") === "Harlan-Hotel-A1.1-marked.pdf", "dragFilename: project + sheet + -marked.pdf");
ok(dragFilename("", "A1.1") === "takeoff-A1.1-marked.pdf", "dragFilename: unnamed project reads as takeoff");

// ── downloadUrlEntry ────────────────────────────────────────────────────────
ok(downloadUrlEntry("a-marked.pdf", "blob:http://localhost:5173/x")
  === "application/pdf:a-marked.pdf:blob:http://localhost:5173/x",
  "downloadUrlEntry: mime:filename:url — url may carry colons");

// ── sheetContentSignature: stale-cache detection ────────────────────────────
const K = "plan.pdf#1";
const shape = (id, sf) => ({ id, sheet_id: K, computed: { area_sf: sf, perimeter_lf: 0 } });

ok(sheetContentSignature(K, [shape("s1", 10)], [], [])
  === sheetContentSignature(K, [shape("s1", 10), { ...shape("s2", 99), sheet_id: "plan.pdf#2" }], [], []),
  "signature: ignores other sheets' content");
ok(sheetContentSignature(K, [shape("s1", 10)], [], [])
  !== sheetContentSignature(K, [shape("s1", 12)], [], []),
  "signature: an in-place geometry edit (same id, new quantity) changes it");
const base = sheetContentSignature(K, [], [], []);
ok(base !== sheetContentSignature(K, [], [{ id: "m1", sheet_id: K, type: "cloud" }], []),
  "signature: adding a markup changes it");
ok(base !== sheetContentSignature(K, [], [], [{ id: "a1", sheet_id: K }]),
  "signature: adding an approval changes it");

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("test_dragout: all green");
