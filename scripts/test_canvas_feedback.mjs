// Node tests for lib/canvasFeedback.js — the canvas's toast severity, platform glyphs and truthful provenance
// (UI rewrite 2026-10-30, audit #14, #18). Run: node scripts/test_canvas_feedback.mjs — exits non-zero on failure.
import { feedbackTone, platformShortcut, keyGlyphs, canvasToastSpec, buildupProvenance, citedRows, isProgress } from "../frontend/src/lib/canvasFeedback.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };

console.log("1. severity: errors are never green");
for (const t of ["Commit failed: 500", "Couldn't read that region.", "CSV export failed: boom", "The wall reader timed out. Close a gap.", "Not saved — the submitted estimate is unchanged."])
  ok(feedbackTone(t) === "danger", `danger: ${t}`, feedbackTone(t));
for (const t of ["Set the scale for A101 first.", "Pick or add a condition first.", "Conflicting room mappings withheld for review.", "Nothing under the eraser — it cuts drawn areas.", "CPTT-1 is unknown — measured in SF or LF only. Use Area or Linear.", "Sheet still loading — try again in a moment."])
  ok(feedbackTone(t) === "warn", `warn: ${t}`, feedbackTone(t));
for (const t of ["Kept 3 suggestions on A101.", "Undid delete CPT-1 area.", "Deleted 1 shape.", "Image placed.", "Calibration changed — updated 4 takeoffs."])
  ok(feedbackTone(t) === "positive", `positive: ${t}`, feedbackTone(t));
ok(feedbackTone("Reading the scan…") === "info", "progress is info");
ok(isProgress("Reading the scan…") && !isProgress("Done."), "progress detection");

console.log("2. platform glyphs");
ok(platformShortcut("⌘Z undoes it", false) === "Ctrl+Z undoes it", "⌘Z → Ctrl+Z", platformShortcut("⌘Z undoes it", false));
ok(platformShortcut("⇧⌘Z redoes", false) === "Ctrl+Y redoes", "⇧⌘Z → Ctrl+Y", platformShortcut("⇧⌘Z redoes", false));
ok(platformShortcut("⇧⌘V places copies", false) === "Ctrl+Shift+V places copies", "⇧⌘V → Ctrl+Shift+V");
ok(platformShortcut("⌘Z undoes it", true) === "⌘Z undoes it", "a Mac keeps ⌘");
ok(keyGlyphs(false).redo === "Ctrl+Y" && keyGlyphs(true).redo === "⇧⌘Z", "advertised redo binding per platform");

console.log("3. toast spec: warnings stick, results fade, one key replaces the last");
const w = canvasToastSpec("Set the scale for A101 first.", {}, false);
ok(w.tone === "warn" && w.sticky === true && w.key === "canvas", "warning is sticky under the canvas key");
const p = canvasToastSpec("Kept 3 suggestions.", {}, false);
ok(p.tone === "positive" && p.sticky === false, "result fades");
const r = canvasToastSpec("Reading the scan…", {}, false);
ok(r.sticky === false && r.ms === 15000, "progress line is not sticky");
const x = canvasToastSpec("Deleted 1 shape", { tone: "info", key: "del", action: { label: "Undo" } }, false);
ok(x.tone === "info" && x.key === "del" && x.action.label === "Undo", "explicit options win");

console.log("4. provenance is truthful");
const recipe = [{ src: "recipe", item: "Adhesive" }, { src: "recipe", item: "Labor" }];
const cited = [{ src: "document", item: "Carpet", source: { kind: "schedule", ref: "A631 · CPT-1 · FLOOR" } }, ...recipe];
const hand = buildupProvenance({ tag: "CPT-1", createdByYou: true, components: recipe, decisions: [{ id: 1 }], flooringType: "carpet_tile" });
ok(/created by you/.test(hand), "hand-made condition says created by you", hand);
ok(!/from the documents/.test(hand.replace("the documents did not name them", "")), "no document claim without a citation", hand);
ok(!/question/.test(hand), "no document questions without a cited source", hand);
const doc = buildupProvenance({ tag: "CPT-1", createdByYou: false, components: cited, decisions: [{ id: 1 }, { id: 2 }] });
ok(/cited from the documents \(A631 · CPT-1 · FLOOR\)/.test(doc), "a cited row names its source", doc);
ok(/2 questions/.test(doc), "questions follow a cited source", doc);
ok(citedRows([{ src: "document", source: { kind: "none" } }]).length === 0, "a 'none' citation is not a citation");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
