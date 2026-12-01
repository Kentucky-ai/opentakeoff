// Node tests for the Excel export: the SpreadsheetML writer (lib/xlsx.js) and
// the role-aware totaling it feeds from (lib/totals.js). No browser. xlsx.js
// pulls parseSheetKey from lib/sheets.js, which imports pdfjs-dist at module
// scope — pdfjs's node build loads fine as long as nothing renders.
// Run: node scripts/test_xlsx.mjs   — exits non-zero on any failure.
import {
  UNIT_PER_BASE, buildupRowQty, conditionTotals, grandTotals,
  materialsSummary, sheetTotals,
} from "../frontend/src/lib/totals.js";
import {
  xmlEsc, colRef, safeSheetName, worksheetXml, buildXlsxParts, xlsxBytes, takeoffWorkbook,
} from "../frontend/src/lib/xlsx.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 0.01) => Math.abs(a - b) <= tol;

console.log("1. xmlEsc escapes markup and strips XML-illegal control chars");
ok(xmlEsc('a<b>&"c') === "a&lt;b&gt;&amp;&quot;c", "markup escaped");
ok(xmlEsc("a\x00b\x0Bc\x7Fd") === "abcd", "NUL/VT/DEL stripped");
ok(xmlEsc("a\tb\nc") === "a\tb\nc", "tab/newline survive");

console.log("2. colRef produces spreadsheet letters past Z");
ok(colRef(0) === "A" && colRef(25) === "Z", "A..Z");
ok(colRef(26) === "AA" && colRef(27) === "AB", "AA, AB");
ok(colRef(701) === "ZZ" && colRef(702) === "AAA", "ZZ → AAA");

console.log("3. safeSheetName enforces Excel's rules and dedupes");
{
  const used = new Set();
  ok(safeSheetName("Summary", used) === "Summary", "plain name passes");
  ok(safeSheetName("Summary", used) === "Summary (2)", "dupe gets ordinal");
  ok(safeSheetName("a[b]c:d*e?f/g\\h", used) === "a b c d e f g h", "illegal chars swept");
  ok(safeSheetName("History", used) === "History_", "reserved name suffixed");
  ok(safeSheetName("", used) === "Sheet", "empty falls back");
  ok(safeSheetName("x".repeat(40), used).length <= 31, "31-char cap");
}

console.log("4. worksheetXml: numbers as <v>, strings inline, blanks skipped, refs explicit");
{
  const xml = worksheetXml({ rows: [["Tag", 12.345], ["", "=SUM(A1)"], [null, NaN]] });
  ok(xml.includes('<c r="B1"><v>12.345</v></c>'), "number keeps full precision");
  ok(xml.includes('t="inlineStr"><is><t>Tag</t></is>'), "string is inline");
  ok(xml.includes('<c r="B2" t="inlineStr"><is><t>=SUM(A1)</t></is>'), "formula-shaped text stays inert");
  ok(!xml.includes('<c r="A2"'), "blank cells skipped, refs don't shift");
  ok(!xml.includes("NaN"), "NaN written as blank");
}

console.log("5. worksheetXml: freeze pane + autoFilter over data rows only");
{
  const xml = worksheetXml({ rows: [["H1", "H2"], ["a", 1], ["b", 2], ["TOTAL", 3]], freezeTop: true, autoFilter: { cols: 2, rows: 3 } });
  ok(xml.includes('state="frozen"'), "freeze pane present");
  ok(xml.includes('<autoFilter ref="A1:B3"/>'), "filter excludes the total row");
  ok(xml.indexOf("</sheetData>") < xml.indexOf("<autoFilter"), "autoFilter after sheetData (schema order)");
  ok(xml.includes("customWidth"), "column widths emitted");
}

console.log("6. buildXlsxParts: complete package, one part per sheet");
{
  const parts = buildXlsxParts([{ name: "One", rows: [["x"]] }, { name: "One", rows: [["y"]] }]);
  for (const p of ["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"]) {
    ok(parts.has(p), `part ${p}`);
  }
  ok(parts.get("xl/workbook.xml").includes('name="One (2)"'), "sheet names deduped in workbook.xml");
}

console.log("7. xlsxBytes round-trips through fflate unzip");
{
  const bytes = await xlsxBytes([{ name: "S", rows: [["a", 1]] }]);
  ok(bytes[0] === 0x50 && bytes[1] === 0x4b, "ZIP magic (PK)");
  // resolve fflate from the frontend's node_modules — this script lives outside it
  const { unzipSync, strFromU8 } = await import("../frontend/node_modules/fflate/esm/index.mjs");
  const files = unzipSync(bytes);
  ok(!!files["xl/worksheets/sheet1.xml"], "worksheet part unzips");
  ok(strFromU8(files["xl/worksheets/sheet1.xml"]).includes("<v>1</v>"), "cell value survives the zip");
}

// ── the takeoff model: conditions with buildup (finish waste FRACTION,
// supporting rows with coverage/seam/waste) ───────────────────────────────────
const CONDITIONS = [
  { id: "c1", finish_tag: "CT-1", color: "#c96442", multiplier: 1, buildup: [
    { key: "b0", role: "finish", item: "CT-1", unit: "sf", basis: "area_sf", waste_pct: 0.10 },
    { key: "b1", role: "adhesive", item: "Adhesive", unit: "pail", basis: "area_sf", coverage: 100, waste_pct: 0 },
    { key: "b2", role: "labor", item: "Carpet labor", unit: "sy", basis: "area_sf", waste_pct: 0 },
  ] },
  { id: "c2", finish_tag: "LVT-1", color: "#2563eb", multiplier: 2, buildup: [] },
  { id: "c3", finish_tag: "GHOST", color: "#000", multiplier: 1, buildup: [] },  // no shapes
];
const SHAPES = [
  { id: "s1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 1000, perimeter_lf: 130 } },
  { id: "s2", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct", computed: { area_sf: 100 } },
  { id: "s3", sheet_id: "plan.pdf#2", condition_id: "c1", measure_role: "linear", computed: { perimeter_lf: 50, area_sf: 25 } },
  { id: "s4", sheet_id: "plan.pdf#2", condition_id: "c2", measure_role: "floor_area", computed: { area_sf: 200, perimeter_lf: 60 } },
  { id: "s5", sheet_id: "plan.pdf#2", condition_id: "c2", measure_role: "count", computed: { count: 3 } },
  { id: "s6", sheet_id: "plan.pdf", condition_id: "gone", measure_role: "floor_area", computed: { area_sf: 999 } },  // orphan
  { id: "s7", sheet_id: "plan.pdf", condition_id: "c2", measure_role: "surface_area", height_ft: 4, computed: { area_sf: 80, perimeter_lf: 20 } },
];

console.log("8. conditionTotals: role math, multiplier, finish-row waste on nets only");
{
  const rows = conditionTotals(CONDITIONS, SHAPES);
  const ct = rows.find((r) => r.finish_tag === "CT-1");
  ok(approx(ct.floor_sf, 900), "floor = 1000 − 100 deduct");
  ok(approx(ct.lf, 50) && approx(ct.border_sf, 25), "linear adds LF + border SF");
  ok(approx(ct.total_sf, 925), "total = floor + wall + border");
  ok(approx(ct.total_sf_net, 1017.5), "net = total × 1.10 (finish waste fraction)");
  ok(approx(ct.waste_pct, 10), "waste displays as percent");
  ok(approx(ct.sy_net, 1017.5 / 9, 0.01), "SY off the net");
  const lvt = rows.find((r) => r.finish_tag === "LVT-1");
  ok(approx(lvt.floor_sf, 400) && lvt.ea === 6 && approx(lvt.wall_sf, 160), "×2 multiplier hits every quantity");
  ok(approx(lvt.total_sf_net, lvt.total_sf), "no finish row → no waste");
  const ghost = rows.find((r) => r.finish_tag === "GHOST");
  ok(ghost.shape_count === 0 && ghost.total_sf === 0, "shapeless condition totals zero");
}

console.log("8b. conditionTotals/sheetTotals: #140 — a RECONCILED deduct doesn't double-subtract");
{
  // s2's cut is already netted into s1's own computed.area_sf (960, not
  // 1000) by the real polygon boolean subtract at commit time (lib/cutout.js)
  // — s2 carries cuts_shape_id and must contribute ZERO here, or the same
  // 40 SF hole gets subtracted twice.
  const conds = [{ id: "c1", finish_tag: "CT-1", color: "#c96442", multiplier: 1, buildup: [] }];
  const cutShapes = [
    { id: "s1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 960, perimeter_lf: 128 } },
    { id: "s2", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct", cuts_shape_id: "s1", computed: { area_sf: 40, perimeter_lf: 8 } },
  ];
  const ct = conditionTotals(conds, cutShapes).find((r) => r.finish_tag === "CT-1");
  ok(approx(ct.floor_sf, 960), "reconciled deduct's own area_sf does NOT subtract again (960, not 920)", `got ${ct.floor_sf}`);
  const st = sheetTotals(conds, cutShapes).find((r) => r.sheet_id === "plan.pdf");
  ok(approx(st.floor_sf, 960), "sheetTotals agrees (960, not 920)", `got ${st.floor_sf}`);
  // an UNRECONCILED deduct (no cuts_shape_id — the legacy independent-shape
  // path, still the fallback for ambiguous cases) keeps subtracting exactly
  // as before — this is the no-regression case.
  const legacy = [
    { id: "s1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 1000 } },
    { id: "s2", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct", computed: { area_sf: 40 } },
  ];
  const legacyCt = conditionTotals(conds, legacy).find((r) => r.finish_tag === "CT-1");
  ok(approx(legacyCt.floor_sf, 960), "unreconciled deduct still subtracts (legacy path unchanged)");
}

console.log("9. materials: coverage ceil, SY unit conversion, own waste inside");
{
  const rows = conditionTotals(CONDITIONS, SHAPES);
  const ct = rows.find((r) => r.finish_tag === "CT-1");
  // an area_sf row reads the condition's TOTAL SF — 900 floor + 25 border = 925 —
  // which is exactly what commit_annotations writes into measure.area_sf and what
  // the estimate then prices off. This used to read the floor alone here, and the
  // divergence is what let a wall-tile row show nothing on the canvas while the
  // bid carried the full wall SF for the same row (see test_conditionbasis.mjs).
  const adhesive = ct.materials.find((m) => m.name === "Adhesive");
  ok(adhesive.qty === 10, "925 SF (900 floor + 25 border) / 100 coverage → 10 pails (ceil)", `got ${adhesive.qty}`);
  const labor = ct.materials.find((m) => m.name === "Carpet labor");
  ok(approx(labor.qty, 925 / 9), "area_sf|sy converts by 9 (925/9)", `got ${labor.qty}`);
  ok(UNIT_PER_BASE["area_sf|sy"] === 9, "conversion table exported");
  const { qty } = buildupRowQty({ basis: "area_sf", unit: "sf", coverage: 100, waste_pct: 0.05, seam_factor: 0.1 }, { sf: 1000 });
  ok(qty === Math.ceil((1000 * 1.1 * 1.05) / 100), "seam → waste → coverage order");
  const combined = materialsSummary(rows);
  ok(combined.some((m) => m.name === "Adhesive" && m.qty === 10), "combined buy list sums per-condition whole numbers");
}

console.log("10. sheetTotals: base per sheet×condition — no multiplier, no waste; orphans skipped");
{
  const st = sheetTotals(CONDITIONS, SHAPES);
  const p1ct = st.find((r) => r.sheet_id === "plan.pdf" && r.finish_tag === "CT-1");
  ok(approx(p1ct.floor_sf, 900), "p1 CT-1 floor net of deduct");
  const p2lvt = st.find((r) => r.sheet_id === "plan.pdf#2" && r.finish_tag === "LVT-1");
  ok(approx(p2lvt.floor_sf, 200) && p2lvt.ea === 3, "p2 LVT-1 base (multiplier NOT applied)");
  ok(!st.some((r) => r.finish_tag === undefined), "orphan shapes (deleted condition) skipped");
}

console.log("11. takeoffWorkbook: four tabs, screen numbers, audit trail");
{
  const wb = takeoffWorkbook({ projectName: "Maple Manor", units: "imperial", conditions: CONDITIONS, shapes: SHAPES });
  ok(wb.map((s) => s.name).join(",") === "Summary,By sheet,Labor,Order,Materials,Shapes", "tab order");
  const sum = wb[0].rows;
  const ctRow = sum.find((r) => r[0] === "CT-1");
  ok(approx(ctRow[7].v, 925) && approx(ctRow[10].v, 1017.5), "Summary total + net match totals.js");
  const totalRow = sum.find((r) => r[0]?.v === "TOTAL");
  ok(approx(totalRow[7].v, 925 + 560), "grand total row (CT-1 925 + LVT-1 560)");
  ok(sum.some((r) => typeof r[0] === "string" && r[0].includes("generated with OpenTakeoff")), "OpenTakeoff footer");
  const shapesRows = wb.find((s) => s.name === "Shapes").rows;
  ok(shapesRows.some((r) => typeof r[4] === "object" && approx(r[4].v, -100)), "deduct carries its sign in the audit");
  ok(shapesRows.some((r) => typeof r[7] === "object" && approx(r[7].v, 4)), "wall height column");
  ok(!shapesRows.some((r) => r[2] === undefined), "orphan shape skipped in audit");
}

console.log("12. takeoffWorkbook: metric converts and drops the SY column");
{
  const wb = takeoffWorkbook({ projectName: "", units: "metric", conditions: CONDITIONS, shapes: SHAPES });
  const header = wb[0].rows[0].map((c) => c.v);
  ok(!header.some((h) => /SY/.test(h)), "no SY column in metric");
  ok(header.some((h) => /m²/.test(h)), "m² headers");
  const ctRow = wb[0].rows.find((r) => r[0] === "CT-1");
  ok(approx(ctRow[7].v, 925 * 0.09290304, 0.001), "areas converted to m²");
}

console.log("13. empty/material-less takeoffs still build");
{
  const wb = takeoffWorkbook({ projectName: "", units: "imperial", conditions: [CONDITIONS[1]], shapes: SHAPES.filter((s) => s.condition_id === "c2") });
  ok(!wb.some((s) => s.name === "Materials"), "no materials → no Materials tab");
  const wb2 = takeoffWorkbook({ projectName: "", units: "imperial", conditions: [], shapes: [] });
  ok(wb2.length >= 2, "empty takeoff still produces a workbook");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
