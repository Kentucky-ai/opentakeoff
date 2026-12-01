// The Report tab's exports (components/ReportTab.jsx): the open-source report CSV (its column profile and TOTAL row) and
// the per-shape audit rows. Pure, so the Node suites can import it.
import { grandTotals } from "../totals.js";
import { colGetter } from "./reportColumns.js";
import { csvEsc } from "../csv.js";

export const REPORT_DISCLAIMER = "Quantities derived from drawings at stated scales; verify in field.";

/** The report's CSV: the visible CSV columns (the open-source CSV profile, the same column picks), a TOTAL row. Pure. */
export function reportCsv(rows, cols, ctx, { projectName = "" } = {}) {
  const lines = [];
  if (projectName) lines.push(csvEsc(`Project: ${projectName}`));
  lines.push(cols.map((c) => csvEsc(c.header)).join(","));
  for (const r of rows) lines.push(cols.map((c) => csvEsc(colGetter(c)(r, ctx) ?? "")).join(","));
  const g = grandTotals(rows);
  lines.push(cols.map((c, i) => (i === 0 ? "TOTAL" : c.conv && g[c.key] !== undefined ? c.conv(g[c.key]) : g[c.key] ?? "")).map(csvEsc).join(","));
  lines.push(csvEsc(REPORT_DISCLAIMER));
  return lines.join("\n") + "\n";
}

/** Every committed shape with its quantities: the per-shape audit export. Pure. */
export function shapesAuditRows(shapes, conditions, sheetLabel = (k) => k) {
  const byId = new Map(conditions.map((c) => [c.id, c]));
  return shapes.filter((s) => s && s.origin?.reviewed !== false).map((s) => {
    const cp = s.computed || {};
    return { shape_id: s.id, sheet: sheetLabel(s.sheet_id), condition: byId.get(s.condition_id)?.finish_tag || "", role: s.measure_role || "floor_area",
      label: s.label || "", area_sf: cp.area_sf ?? "", length_lf: cp.perimeter_lf ?? cp.length_lf ?? "", count: s.measure_role === "count" ? cp.count || 1 : "" };
  });
}

