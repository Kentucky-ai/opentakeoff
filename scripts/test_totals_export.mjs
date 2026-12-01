// Node tests for the report/export layer of lib/totals.js (grouped rows, CSV,
// report JSON) plus the xlsx "By label" tab. The layer is ADDITIVE — the frozen
// math above it (conditionTotals & co) is covered by test_xlsx.mjs; here we pin
// the serialization contracts: CSV golden lines, section gating (a label-less
// project's CSV/workbook is byte-free of by-label output), per-bucket sums
// reconciling to the ungrouped rows, label ordering, and the reportJson key set.
// Run: node scripts/test_totals_export.mjs — exits non-zero on any failure.
import {
  compareSheetKeys, sheetGroupedRows, labelGroupedRows, familyGroupedRows, verticalWallSf,
  csvEsc, totalsToCsv, reportJson, BY_SHEET_BASE_NOTE,
  conditionTotals, sheetTotals, grandTotals,
} from "../frontend/src/lib/totals.js";
import { parseSheetKey } from "../frontend/src/lib/sheets.js";
import { takeoffWorkbook } from "../frontend/src/lib/xlsx.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 0.01) => Math.abs(a - b) <= tol;

// ── fixture: two live conditions + a ghost; shapes across three pages, a
// deduct on a DIFFERENT sheet than its positive area, labels from a stored
// vocabulary + one ad-hoc + one unlabeled, and an orphan-only sheet ──────────
const CONDITIONS = [
  { id: "c1", finish_tag: "CT-1", color: "#c96442", multiplier: 1, buildup: [
    { key: "b0", role: "finish", item: "CT-1", unit: "sf", basis: "area_sf", waste_pct: 0.10 },
    { key: "b1", role: "adhesive", item: "Adhesive", unit: "pail", basis: "area_sf", coverage: 100, waste_pct: 0 },
  ] },
  { id: "c2", finish_tag: "LVT-1", color: "#2563eb", multiplier: 2, buildup: [] },
  { id: "c3", finish_tag: "GHOST", color: "#000", multiplier: 1, buildup: [] },
];
const SHAPES = [
  { id: "s1", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area", label: "Phase 1", computed: { area_sf: 1000, perimeter_lf: 130 } },
  { id: "s2", sheet_id: "plan.pdf#2", condition_id: "c1", measure_role: "deduct", label: "Phase 1", computed: { area_sf: 100 } },
  { id: "s3", sheet_id: "plan.pdf#2", condition_id: "c2", measure_role: "floor_area", label: "Phase 2", computed: { area_sf: 200, perimeter_lf: 60 } },
  { id: "s4", sheet_id: "plan.pdf#2", condition_id: "c2", measure_role: "count", computed: { count: 3 } },
  { id: "s5", sheet_id: "plan.pdf#10", condition_id: "c2", measure_role: "linear", label: "Zulu", computed: { perimeter_lf: 50, area_sf: 25 } },
  { id: "s6", sheet_id: "orphan.pdf", condition_id: "gone", measure_role: "floor_area", computed: { area_sf: 999 } },
];
// vocabulary deliberately NOT alphabetical — proves stored order wins over sorting
const VOCAB = ["Phase 2", "Phase 1"];
const ROWS = conditionTotals(CONDITIONS, SHAPES).filter((r) => r.shape_count > 0);

console.log("1. compareSheetKeys: file then NUMERIC page, in lockstep with parseSheetKey");
{
  const keys = ["plan.pdf#10", "plan.pdf", "a.pdf#3", "we#ird.pdf", "plan.pdf#2", "b.pdf"];
  const sorted = [...keys].sort(compareSheetKeys);
  ok(sorted.join("|") === "a.pdf#3|b.pdf|plan.pdf|plan.pdf#2|plan.pdf#10|we#ird.pdf",
    "canonical order (page 10 after 2, not lexical)", sorted.join("|"));
  const byParse = [...keys].sort((a, b) => {
    const pa = parseSheetKey(a), pb = parseSheetKey(b);
    return pa.file.localeCompare(pb.file) || pa.page - pb.page;
  });
  ok(sorted.join("|") === byParse.join("|"), "matches sheets.js parseSheetKey semantics");
  ok(parseSheetKey("we#ird.pdf").page === 1, "non-numeric # tail = page 1 (file may contain #)");
}

console.log("2. sheetGroupedRows: canonical order, per-slice math, negative slice unclamped");
{
  const groups = sheetGroupedRows(CONDITIONS, SHAPES);
  ok(groups.map((g) => g.sheet_id).join("|") === "plan.pdf|plan.pdf#2|plan.pdf#10",
    "file→page order; orphan-only sheet dropped", groups.map((g) => g.sheet_id).join("|"));
  const p2ct = groups[1].rows.find((r) => r.finish_tag === "CT-1");
  ok(approx(p2ct.floor_sf, -100), "deduct on its own sheet passes through as a NEGATIVE slice", `got ${p2ct.floor_sf}`);
  ok(approx(p2ct.total_sf_net, -110), "waste applies to the negative slice too (−100 × 1.10)");
  const p2lvt = groups[1].rows.find((r) => r.finish_tag === "LVT-1");
  ok(approx(p2lvt.floor_sf, 400) && p2lvt.ea === 6, "×2 multiplier applies per slice");
  ok(!groups.some((g) => g.rows.some((r) => r.shape_count === 0)), "empty condition rows filtered per group");
  // a shape with no sheet_id is skipped, same as sheetTotals
  const g2 = sheetGroupedRows(CONDITIONS, [...SHAPES, { id: "sx", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 7 } }]);
  ok(approx(g2.flatMap((g) => g.rows).filter((r) => r.finish_tag === "CT-1").reduce((n, r) => n + r.floor_sf, 0), 900),
    "shape without sheet_id skipped");
}

console.log("3. per-bucket sums reconcile to the ungrouped condition rows (waste/×N per slice)");
{
  const groups = sheetGroupedRows(CONDITIONS, SHAPES);
  for (const key of ["floor_sf", "border_sf", "lf", "ea", "total_sf", "total_sf_net", "lf_net"]) {
    for (const base of ROWS) {
      const sum = groups.flatMap((g) => g.rows).filter((r) => r.id === base.id).reduce((n, r) => n + r[key], 0);
      ok(approx(sum, base[key]), `Σ by-sheet ${base.finish_tag}.${key} = ungrouped (${base[key]})`, `got ${sum}`);
    }
  }
}

console.log("4. labelGroupedRows: vocabulary order first, ad-hoc sorted, Unlabeled last; reconciles");
{
  const groups = labelGroupedRows(CONDITIONS, SHAPES, VOCAB);
  ok(groups.map((g) => g.label).join("|") === "Phase 2|Phase 1|Zulu|Unlabeled",
    "ordering (stored vocab order beats alphabetical)", groups.map((g) => g.label).join("|"));
  ok(groups[3].value === null && groups[3].label === "Unlabeled", "Unlabeled bucket carries value null");
  const p1ct = groups[1].rows.find((r) => r.finish_tag === "CT-1");
  ok(approx(p1ct.floor_sf, 900), "same-label deduct nets inside its bucket (1000 − 100)");
  for (const base of ROWS) {
    const sum = groups.flatMap((g) => g.rows).filter((r) => r.id === base.id).reduce((n, r) => n + r.total_sf_net, 0);
    ok(approx(sum, base.total_sf_net), `Σ by-label ${base.finish_tag}.total_sf_net = ungrouped`);
  }
  ok(labelGroupedRows(CONDITIONS, SHAPES.filter((s) => !s.label), VOCAB).map((g) => g.label).join("|") === "Unlabeled",
    "empty vocab buckets dropped when nothing carries them");
}

console.log("5. verticalWallSf: floor-area perimeters × height × multiplier; display-only guardrails");
{
  ok(approx(verticalWallSf(SHAPES, "c1", 8), 1040), "130 LF × 8 ft");
  ok(approx(verticalWallSf(SHAPES, "c1", 8, 2), 2080), "multiplier applies");
  ok(verticalWallSf(SHAPES, "c1", 0) === 0 && verticalWallSf(SHAPES, "c1", -3) === 0, "no height → 0");
  ok(approx(verticalWallSf(SHAPES, "c2", 10), 600), "only floor_area shapes count (deduct/linear/count excluded)");
}

console.log("6. csvEsc: formula-injection hygiene without mangling numbers");
{
  ok(csvEsc("=SUM(A1)") === "'=SUM(A1)", "leading = prefixed");
  ok(csvEsc("-note") === "'-note" && csvEsc("+x") === "'+x" && csvEsc("@cmd") === "'@cmd", "-, +, @ prefixed");
  ok(csvEsc(-12.5) === "-12.5", "NUMBER −12.5 untouched (typeof check before coercion)");
  ok(csvEsc('a"b,c') === '"a""b,c"', "quotes doubled, comma quoted");
  ok(csvEsc("=a,b") === "\"'=a,b\"", "formula-shaped + comma: prefixed THEN quoted whole");
  ok(csvEsc(null) === "" && csvEsc(undefined) === "", "nullish → empty");
}

console.log("7. CSV golden pin: Summary-tab columns, TOTAL row, section gating");
{
  const csv = totalsToCsv(ROWS, {
    projectName: "Maple Manor", units: "imperial",
    bySheet: sheetTotals(CONDITIONS, SHAPES), sheetLabel: (k) => `S:${k}`,
    byLabel: labelGroupedRows(CONDITIONS, SHAPES, VOCAB),
  });
  const lines = csv.split("\n");
  ok(lines[0] === "# Maple Manor — OpenTakeoff report", "title comment line");
  ok(lines[1] === "Condition,Shapes,Multiplier,Waste %,Area SF,Wall SF,Border SF,Total SF,LF,EA,Total SF (w/ waste),LF (w/ waste),SY (w/ waste)",
    "header = xlsx Summary tab columns", lines[1]);
  ok(lines[2] === "CT-1,2,1,10,900,0,0,900,0,0,990,0,110", "CT-1 row golden", lines[2]);
  ok(lines[3] === "LVT-1,3,2,0,400,0,50,450,100,6,450,100,50", "LVT-1 row golden", lines[3]);
  ok(lines[4] === "TOTAL,,,,,,,1350,100,6,1440,100,160", "TOTAL row golden", lines[4]);
  ok(csv.includes("Condition,Material,Role,Qty,Unit,Coverage,Waste %"), "materials section header");
  ok(csv.includes("CT-1,Adhesive,adhesive,9,pail,1 pail / 100 SF,0"), "material row: qty + coverage, NO price");
  ok(csv.includes("Material (combined),Qty,Unit"), "combined buy list");
  ok(csv.includes("Sheet,Sheet ID,Condition,Area SF,Wall SF,Border SF,LF,EA"), "by-sheet section header");
  ok(csv.includes("S:plan.pdf,plan.pdf,CT-1,"), "sheetLabel callback names the sheet, raw id rides along");
  ok(csv.includes("# " + BY_SHEET_BASE_NOTE), "base-quantities footnote under by-sheet");
  ok(csv.includes("Label,Condition,Area SF,Wall SF,Border SF,LF,EA"), "by-label section header");
  const li = lines.findIndex((l) => l.startsWith("Label,"));
  ok(lines.slice(li + 1, li + 5).map((l) => l.split(",")[0]).join("|") === "Phase 2|Phase 1|Zulu|Unlabeled",
    "by-label rows keep vocabulary→ad-hoc→Unlabeled order");
  ok(!csv.includes("$"), "no dollar signs anywhere in the CSV");
}

console.log("8. CSV sections appear only with data; label-less project = no by-label bytes");
{
  const bare = totalsToCsv(ROWS);   // no opts: no title, no by-sheet, no by-label
  ok(!bare.includes("Sheet,Sheet ID") && !bare.includes(BY_SHEET_BASE_NOTE), "no bySheet arg → no by-sheet section");
  ok(!bare.includes("Label,Condition"), "no byLabel arg → by-label section byte-absent");
  ok(!bare.startsWith("#"), "no project name → no title line");
  ok(bare.includes("Condition,Material"), "materials still emitted (CT-1 has a build-up row)");
  const noMat = totalsToCsv(ROWS.filter((r) => r.finish_tag === "LVT-1"));
  ok(!noMat.includes("Condition,Material"), "material-less rows → no materials section");
  const unl = totalsToCsv(ROWS, { byLabel: [] });
  ok(!unl.includes("Label,Condition"), "empty byLabel array → section still absent");
}

console.log("9. CSV metric: converts through units.js at serialization, drops SY");
{
  const csv = totalsToCsv(ROWS, { units: "metric" });
  const lines = csv.split("\n");
  ok(lines[0] === "Condition,Shapes,Multiplier,Waste %,Area m²,Wall m²,Border m²,Total m²,m,EA,Total m² (w/ waste),m (w/ waste)",
    "metric header, no SY column", lines[0]);
  const ct = lines[1].split(",");
  ok(approx(Number(ct[4]), 83.61), "900 SF → 83.61 m²", ct[4]);
  ok(approx(Number(ct[10]), 91.97), "990 SF net → 91.97 m²", ct[10]);
  const lvt = lines[2].split(",");
  ok(approx(Number(lvt[8]), 30.48), "100 LF → 30.48 m", lvt[8]);
  const tot = lines[3].split(",");
  ok(approx(Number(tot[7]), 125.42), "TOTAL row converts too", tot[7]);
}

console.log("10. reportJson: key-set pin (schema spline.takeoff_report.v1)");
{
  const rep = reportJson({
    projectName: "Maple Manor", rows: ROWS,
    bySheet: sheetTotals(CONDITIONS, SHAPES),
    scaleInfo: [{ sheet_id: "plan.pdf", units_per_px: 0.05 }],
    sheetLevels: { "plan.pdf#2": "L2" },
    markups: [{ type: "cloud", sheet_id: "plan.pdf", text: "check tile", id: "m1", rfi_id: "r9" }],
    sheetLabel: (k) => `S:${k}`, shapeLabels: VOCAB,
    byLabel: labelGroupedRows(CONDITIONS, SHAPES, VOCAB), displayUnits: "imperial",
  });
  ok(Object.keys(rep).join(",") ===
    "schema,project_name,generated_with,sheets,conditions,by_sheet,totals,materials,markups,shape_labels,by_label,units,display_units,roll_goods,approvals",
    "top-level key set + order pinned", Object.keys(rep).join(","));
  ok(rep.schema === "spline.takeoff_report.v1" && rep.generated_with === "OpenTakeoff", "schema + brand strings");
  ok(rep.units === "imperial (SF/LF — raw internal values)", "units note pinned");
  ok(rep.sheets.map((s) => s.sheet_id).join("|") === "plan.pdf|plan.pdf#2", "sheets = union of scales + levels, canonical order");
  ok(rep.sheets[0].units_per_px === 0.05 && rep.sheets[0].level === null, "scale-only sheet: upp set, level null");
  ok(rep.sheets[1].units_per_px === null && rep.sheets[1].level === "L2", "level-only sheet: upp null");
  ok(rep.sheets[1].sheet === "S:plan.pdf#2", "display name via sheetLabel");
  ok(rep.markups.length === 1 && Object.keys(rep.markups[0]).join(",") === "type,sheet_id,sheet,text,id", "markup register: type/where/text only (no rfi_id)");
  ok(rep.by_label.map((g) => g.label).join("|") === "Phase 2|Phase 1|Zulu|", "by_label keeps order; Unlabeled = null label");
  ok(Object.keys(rep.by_label[0].rows[0]).join(",") === "id,finish_tag,floor_sf,wall_sf,border_sf,lf,ea,total_sf,total_sf_net", "by_label row key set pinned");
  ok(approx(rep.totals.total_sf_net, 1440) && rep.by_sheet.some((r) => r.sheet === "S:plan.pdf"), "totals + by_sheet display names");
  ok(!/price|cost|\$|dollar/i.test(JSON.stringify(rep)), "NO dollar/price fields anywhere in the envelope");
  const empty = reportJson({});
  ok(Object.keys(empty).length === 15 && Array.isArray(empty.by_label) && empty.by_label.length === 0 && Array.isArray(empty.roll_goods) && empty.roll_goods.length === 0
    && empty.approvals.tally.estimator === 0 && empty.approvals.register.length === 0,
    "every key always emitted — empty arrays, never absent (roll_goods #136 port; approvals zero-filled)");
  ok(empty.display_units === "imperial" && reportJson({ displayUnits: "metric" }).display_units === "metric", "display_units recorded");
}

console.log("11. xlsx By-label tab: emitted only when a shape carries a label");
{
  const wb = takeoffWorkbook({ projectName: "", units: "imperial", conditions: CONDITIONS, shapes: SHAPES, shapeLabels: VOCAB });
  ok(wb.map((s) => s.name).join(",") === "Summary,By sheet,By label,Labor,Order,Materials,Shapes", "tab order with labels", wb.map((s) => s.name).join(","));
  const bl = wb[2].rows;
  ok(bl[0].map((c) => c.v).join(",") === "Label,Condition,Area SF,Wall SF,Border SF,LF,EA", "By-label header = CSV section columns");
  ok(bl.slice(1, 5).map((r) => r[0]).join("|") === "Phase 2|Phase 1|Zulu|Unlabeled", "rows keep label order");
  const p1 = bl.find((r) => r[0] === "Phase 1");
  ok(approx(p1[2].v, 900), "Phase 1 CT-1 floor nets its deduct");
  const unlabeled = takeoffWorkbook({ projectName: "", units: "imperial", conditions: CONDITIONS, shapes: SHAPES.map(({ label, ...s }) => s), shapeLabels: VOCAB });
  ok(unlabeled.map((s) => s.name).join(",") === "Summary,By sheet,Labor,Order,Materials,Shapes",
    "vocabulary alone (no labeled shape) → NO By-label tab; workbook byte-unchanged");
}


console.log("12. roll-goods columns (port of OT #136): append-only, byte-safe without");
{
  const rows = conditionTotals(CONDITIONS, SHAPES).filter((r) => r.shape_count > 0);
  const base = totalsToCsv(rows, { projectName: "P" });
  ok(totalsToCsv(rows, { projectName: "P", rollRows: [] }) === base && totalsToCsv(rows, { projectName: "P", rollRows: null }) === base,
    "no figured rolls → CSV byte-identical (empty and null alike)");
  const rollRows = [{ condition_id: rows[0].id, finish_tag: rows[0].finish_tag, flooring_type: "carpet", roll_width_ft: 12, roll_length_ft: 0, direction: "auto", order_lf: 29, rolls: 1, order_qty: 38.67, order_unit: "sy", oversize: false }];
  const csv = totalsToCsv(rows, { projectName: "P", rollRows });
  const lines = csv.split("\n");
  const hi = lines.findIndex((l) => l.startsWith("Condition,"));
  ok(hi >= 0 && lines[hi].includes("Roll Order LF") && lines[hi].includes("Rolls"), "roll columns appended to the CSV header");
  ok(lines[hi + 1].endsWith(",29,1"), "the figured condition carries its order", lines[hi + 1]);
  ok(/,,$|,,\r?$/.test(lines.find((l) => l.startsWith("TOTAL")) + ","), "TOTAL leaves roll cells blank (widths do not sum)");
  const wb = takeoffWorkbook({ projectName: "P", units: "imperial", conditions: CONDITIONS, shapes: SHAPES, shapeLabels: [], rollRows });
  const sum = wb.find((s) => s.name === "Summary");
  ok(sum.rows[0].some((c) => c && c.v === "Roll Order LF"), "xlsx Summary header carries the roll columns");
  const wbBase = JSON.stringify(takeoffWorkbook({ projectName: "P", units: "imperial", conditions: CONDITIONS, shapes: SHAPES, shapeLabels: [] }));
  ok(wbBase === JSON.stringify(takeoffWorkbook({ projectName: "P", units: "imperial", conditions: CONDITIONS, shapes: SHAPES, shapeLabels: [], rollRows: [] })),
    "roll-less workbook byte-identical with and without the param");
}

// ── family-grouped rows: a finish measured as several variants ───────────────
// (sheet vinyl on two decks — one family, different sealers, per-floor lines
// plus the number for the scope as a whole)
{
  const FAM_CONDS = [
    { id: "f1", finish_tag: "SV-1 — 1st Floor", family_id: "fam-1", variant_label: "1st Floor",
      buildup: [{ key: "b1", role: "finish", item: "sheet vinyl", waste_pct: 0.1 }] },
    { id: "f2", finish_tag: "SV-1 — 2nd Floor", family_id: "fam-1", variant_of: "f1", variant_label: "2nd Floor",
      buildup: [{ key: "b2", role: "finish", item: "sheet vinyl", waste_pct: 0.1, origin_key: "b1", inherited: true }] },
    { id: "f3", finish_tag: "VCT-1", buildup: [] },
    { id: "f4", finish_tag: "CPT-9", buildup: [] },   // no shapes — must drop out
  ];
  const FAM_SHAPES = [
    { id: "x1", condition_id: "f1", sheet_id: "A.pdf#1", measure_role: "floor_area", computed: { area_sf: 4120, perimeter_lf: 420 } },
    { id: "x2", condition_id: "f2", sheet_id: "A.pdf#2", measure_role: "floor_area", computed: { area_sf: 3880, perimeter_lf: 390 } },
    { id: "x3", condition_id: "f3", sheet_id: "A.pdf#1", measure_role: "floor_area", computed: { area_sf: 500, perimeter_lf: 90 } },
  ];
  const gs = familyGroupedRows(FAM_CONDS, FAM_SHAPES);
  ok(gs.length === 2, "one group per family, unmeasured conditions dropped", `got ${gs.length}`);
  ok(gs[0].family_id === "fam-1" && gs[0].name === "SV-1", "family named by its base tag", gs[0].name);
  ok(gs[0].rows.map((r) => r.finish_tag).join("|") === "SV-1 — 1st Floor|SV-1 — 2nd Floor",
    "variants keep conditions order");
  ok(gs[0].subtotal.variants === 2 && gs[0].subtotal.shape_count === 2, "subtotal counts the variants");
  ok(approx(gs[0].subtotal.floor_sf, 8000), "subtotal sums the family's floor area", `${gs[0].subtotal.floor_sf}`);
  ok(approx(gs[0].subtotal.total_sf_net, 8800), "and the waste-adjusted order quantity", `${gs[0].subtotal.total_sf_net}`);
  ok(gs[0].subtotal.finish_tag === "SV-1 total", "subtotal is labelled", gs[0].subtotal.finish_tag);
  // a condition with no family is a group of one, and per-group sums reconcile to ungrouped
  ok(gs[1].family_id === null && gs[1].rows.length === 1 && gs[1].rows[0].finish_tag === "VCT-1",
    "a lone condition is its own group");
  const ungrouped = conditionTotals(FAM_CONDS, FAM_SHAPES).filter((r) => r.shape_count > 0);
  const flat = gs.flatMap((g) => g.rows);
  ok(flat.length === ungrouped.length
     && flat.every((r, i) => r.id === ungrouped[i].id && approx(r.total_sf, ungrouped[i].total_sf)),
    "grouped rows are exactly the ungrouped rows, in order");
  // the workbook prints the subtotal line only for a real family
  const wb = takeoffWorkbook({ projectName: "P", units: "imperial", conditions: FAM_CONDS, shapes: FAM_SHAPES });
  const sum = wb.sheets ? wb.sheets[0] : wb[0];
  const flatCells = JSON.stringify(sum);
  ok(flatCells.includes("SV-1 total"), "workbook carries the family subtotal row");
  ok(!flatCells.includes("VCT-1 total"), "and no subtotal for a family of one");
  // a project with no families is byte-identical to before the feature
  const plain = [{ id: "p1", finish_tag: "VCT-1", buildup: [] }];
  const plainShapes = [{ id: "y1", condition_id: "p1", sheet_id: "A.pdf#1", measure_role: "floor_area", computed: { area_sf: 100, perimeter_lf: 40 } }];
  const wbPlain = JSON.stringify(takeoffWorkbook({ projectName: "P", units: "imperial", conditions: plain, shapes: plainShapes }));
  ok(!wbPlain.includes("total\""), "a family-less workbook gains no subtotal rows");
}

console.log("labor rows are not materials: CSV, workbook and buy list (flooring trade check 2026-11-21)");
{
  const conds = [{ id: "f1", finish_tag: "CPT-1", multiplier: 1, buildup: [
    { key: "a", role: "finish", item: "Carpet tile", unit: "sy", basis: "area_sf", waste_pct: 0.05 },
    { key: "b", role: "labor", item: "Install carpet tile", unit: "sf", basis: "area_sf", waste_pct: 0 },
    { key: "c", role: "adhesive", item: "Tile adhesive", unit: "pail", basis: "area_sf", coverage: 400, waste_pct: 0 },
  ] }];
  const shp = [{ id: "x", sheet_id: "plan.pdf", condition_id: "f1", measure_role: "floor_area", computed: { area_sf: 682.58 } }];
  const rows = conditionTotals(conds, shp);
  const csv = totalsToCsv(rows);
  const buy = csv.split("Material (combined),Qty,Unit")[1] || "";
  ok(buy.includes("Tile adhesive") && !buy.includes("Install carpet tile"), "the CSV buy list has the adhesive, not the labor", buy);
  ok(!/^CPT-1,Install carpet tile,labor/m.test(csv), "the CSV materials list has no labor row");
  const wb = takeoffWorkbook({ projectName: "", units: "imperial", conditions: conds, shapes: shp });
  const mat = JSON.stringify(wb.find((t) => t.name === "Materials").rows);
  ok(mat.includes("Tile adhesive") && !mat.includes("Install carpet tile"), "the Materials tab has no labor row");
  const labor = JSON.stringify(wb.find((t) => t.name === "Labor").rows);
  ok(labor.includes("Install carpet tile"), "the labor stays on the Labor tab");
}

console.log("14. a metric workbook is metric on every tab (QA: Order said sf, Shapes said Height ft)");
{
  const conds = [{ id: "w1", finish_tag: "WT-1", multiplier: 1, height_ft: 4, buildup: [
    { key: "a", role: "finish", item: "Wall tile", unit: "sf", basis: "area_sf", waste_pct: 0.1 },
    { key: "b", role: "labor", item: "Set wall tile", unit: "sf", basis: "area_sf", waste_pct: 0 },
    { key: "c", role: "adhesive", item: "Thinset", unit: "bag", basis: "area_sf", coverage: 100, waste_pct: 0 },
  ] }];
  const shp = [{ id: "y", sheet_id: "plan.pdf", condition_id: "w1", measure_role: "surface_area", height_ft: 4, computed: { area_sf: 100, perimeter_lf: 25 } }];
  const imp = takeoffWorkbook({ projectName: "", units: "imperial", conditions: conds, shapes: shp });
  const met = takeoffWorkbook({ projectName: "", units: "metric", conditions: conds, shapes: shp });
  const tab = (wb, name) => wb.find((t) => t.name === name).rows;
  const cell = (c) => (c && typeof c === "object" ? c.v : c);
  const shI = tab(imp, "Shapes"), shM = tab(met, "Shapes");
  ok(cell(shI[0][7]) === "Height ft" && cell(shM[0][7]) === "Height m", "the Shapes height heading follows the units");
  ok(approx(cell(shM[1][7]), 4 * 0.3048, 1e-6) && cell(shI[1][7]) === 4, "the height converts (4 ft = 1.2192 m)");
  const orderM = tab(met, "Order"), orderI = tab(imp, "Order");
  const tileM = orderM.find((r) => r[1] === "Wall tile"), tileI = orderI.find((r) => r[1] === "Wall tile");
  ok(tileI[7] === "sf" && tileM[7] === "m²", "the Order tab's unit is m² in metric", JSON.stringify(tileM));
  ok(approx(cell(tileM[6]), cell(tileI[6]) * 0.09290304, 1e-6), "the Order quantity converts sf -> m²");
  ok(approx(cell(tileM[4]), cell(tileI[4]) * 0.09290304, 1e-6), "the basis (w/ waste) converts");
  const thinM = orderM.find((r) => r[1] === "Thinset"), thinI = orderI.find((r) => r[1] === "Thinset");
  ok(thinI[5] === "1 bag / 100 SF" && thinM[5] === "1 bag / 9.29 m²", "coverage reads per m² in metric", `${thinI[5]} | ${thinM[5]}`);
  ok(approx(cell(thinM[6]), cell(thinI[6])), "a bag count does not convert");
  const all = JSON.stringify(met);
  ok(!/"(sf|SF|LF|lf)"/.test(all) && !all.includes("Height ft"), "no imperial unit left on a metric workbook");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
