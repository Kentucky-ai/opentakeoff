// Node tests for Import from schedule through the open-source schedule reader (POST canvas/schedule-import):
// lib/osScheduleImport.js (the reply → the dialog's rows and plan set) and lib/codeUse.ts (OpenTakeoff #527: is each
// imported code printed on the plans?), and the reader itself on a glued header (OpenTakeoff #529).
// Run: node scripts/test_os_schedule_import.mjs   — exits non-zero on any failure.
import { register } from "node:module";
import { pathToFileURL } from "node:url";
register(pathToFileURL(new URL("../mcp/scripts/os_read_hooks.mjs", import.meta.url).pathname).href, import.meta.url);
const { codeUseSet, dialogRow, importStep } = await import("../frontend/src/lib/osScheduleImport.js");
const { codeUse, codeUseLine } = await import("../frontend/src/lib/codeUse.ts");
const { buildSheetIndex } = await import("../frontend/src/lib/os/planIndex.ts");
const { readScheduleSpans } = await import("../frontend/src/lib/os/scheduleRead.ts");

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const item = (str, x, y) => ({ str, x, y, h: 10, w: str.length * 6 });
// a vector sheet: its words, and enough lines of notes that it is not a scan (planIndex isScan: a few stray runs)
const filler = Array.from({ length: 40 }, (_, i) => item(`NOTE ${i + 1} SEE SPECIFICATIONS`, 10, 200 + i * 14));
const sheet = (key, words, pictures = []) => ({ ...buildSheetIndex(key, [...words.map((w, i) => item(w, 10 + i * 60, 100)), ...filler], "text"), pictures });

console.log("the reply → the dialog");
{
  const row = { finish_tag: "WP-1", section: "", category: "wall_protection", category_source: "text", description: "CORNER GUARD", manufacturer: "", style: "", spec_color: "", size: "", remarks: "", suggested: true };
  const d = dialogRow(row);
  ok(d.category === "other" && d.os_category === "wall_protection" && d.finish_tag === "WP-1", "a category the dialog has no group for goes under Other, kept as read", JSON.stringify(d));
  ok(dialogRow({ ...row, category: "floor" }).category === "floor", "a known category is kept");
  const reply = { route: { kind: "rows", rows: [row], skipped: ["CONC"] }, plan_set: { keys: ["A.pdf", "A.pdf#2"], indexes: [sheet("A.pdf", ["WP-1"]), sheet("A.pdf#2", ["WP-1"])], sourceKey: "A.pdf", boxTerms: { "WP-1": 1 } } };
  const step = importStep(reply);
  ok(step.kind === "rows" && step.rows.length === 1 && step.skipped[0] === "CONC", "rows open the dialog with the skipped codes");
  ok(step.planSet.indexes instanceof Map && step.planSet.indexes.get("A.pdf#2") && step.planSet.sourceKey === "A.pdf", "the plan set is keyed by sheet");
  ok(importStep({ route: { kind: "message", text: "Looks like a door schedule" } }).message === "Looks like a door schedule", "a refused table is said if the app's own readers find nothing either");
  ok(importStep({ route: { kind: "ocr" } }).kind === "fallback" && importStep(null).kind === "fallback", "a scan or a failed call goes on to the app's own readers");
  ok(codeUseSet(null) === null, "no plan set: no line");
}

console.log("on the plans? (OpenTakeoff #527)");
{
  const set = codeUseSet({ keys: ["S.pdf", "P1.pdf", "P2.pdf"], sourceKey: "S.pdf", boxTerms: { "CPT-1": 1, "LVT-2": 1 },
    indexes: [sheet("S.pdf", ["CPT-1", "LVT-2"]), sheet("P1.pdf", ["CPT-1", "CPT-12", "ROOM"]), sheet("P2.pdf", ["CPT-1A", "OFFICE"])] });
  const cpt = codeUse("CPT-1", set);
  ok(cpt.state === "found" && cpt.found.length === 1 && cpt.found[0].key === "P1.pdf", "a code printed on a plan is found there, never on the schedule's own box", JSON.stringify(cpt));
  ok(codeUseLine(cpt).text === "on 1 sheet", "found: on N sheets", codeUseLine(cpt).text);
  const lvt = codeUse("LVT-2", set);
  ok(lvt.state === "not-found" && codeUseLine(lvt).text === "not found in checked text", "a code no other sheet prints: not found in checked text", JSON.stringify(lvt));
  ok(codeUse("CPT-1", set).similar.includes("CPT-12") || codeUse("CPT-1", set).found.length === 1, "CPT-12 is never counted as CPT-1");
  const unmeasured = codeUseSet({ keys: ["S.pdf", "P1.pdf"], sourceKey: "S.pdf", indexes: [sheet("S.pdf", ["G-9"]), { ...buildSheetIndex("P1.pdf", [item("ROOM", 10, 10), ...filler], "text") }] });
  const g = codeUse("G-9", unmeasured);
  ok(g.state === "unchecked" && codeUseLine(g).text === "1 sheet not checked", "a sheet whose pictures were never measured is not checked", JSON.stringify(g));
  ok(codeUse("C", set).uncheckable && codeUseLine(codeUse("C", set)).text === "can't check", "a one-letter code can't be checked");
}

console.log("the open-source reader on a glued header (OpenTakeoff #529)");
{
  // MATERIAL CODE read as one run over two columns; the cells under it sit in two groups
  const sp = (str, x, y, w) => ({ str, x, y, w: w ?? str.length * 6, h: 8 });
  const spans = [
    sp("FINISH SCHEDULE", 0, 0),
    sp("MATERIAL CODE", 0, 20, 150), sp("MANUFACTURER", 170, 20), sp("COLOR", 300, 20),
    sp("CARPET", 0, 40), sp("CPT-1", 100, 40), sp("ACME", 170, 40), sp("GREY", 300, 40),
    sp("RESILIENT", 0, 60), sp("LVT-1", 100, 60), sp("ACME", 170, 60), sp("OAK", 300, 60),
  ];
  const read = readScheduleSpans(spans);
  const tags = (read.rows || []).map((r) => r.finish_tag);
  ok(tags.includes("CPT-1") && tags.includes("LVT-1"), "codes under a glued MATERIAL CODE header are read", JSON.stringify(tags));
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
