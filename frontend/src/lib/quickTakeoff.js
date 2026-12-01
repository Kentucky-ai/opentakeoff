import { csvEsc as csvCell } from "./csv.js";
// Quick takeoff mode — pick or type a tag, draw, read the quantities. Nothing else.
//
// Why: estimators need a version where takeoffs can be done quickly without clicking through
// every panel. Approved as
// Q5-A: a per-project mode ("Quick" vs "Full"), chosen when the project is created
// and switchable any time from the canvas.
//
// Quick is a VIEW, not a second data model. A tag typed in Quick is minted through
// the canvas's mintCondition — the shared core that links an existing scope item by
// tag identity — so every tag IS a condition from the first shape, and switching to
// Full loses nothing: the shapes are already on conditions, and the build-ups come
// later from the documents/playbooks (the parallel "conditions from documents" work,
// deliberately not implemented here). Quick hides build-ups, pricing, roll/tile
// panels, alternates, Decisions, supporting materials and the review steps.
//
// Pure (no React), so scripts/test_quicktakeoff.mjs pins the rules.
import { normTag } from "./tags.js";
import { shapeFloorDelta } from "./totals.js";

// Quick mode is retired (2026-10-15): every project is a full estimate, whatever its stored mode.
export const isQuick = () => false;

/** Project-page tabs a Quick project keeps: the quantities and the paperwork, no
 *  pricing (Estimate / Bid / Bid Intel / RFQ / POs / Materials). */
export const QUICK_PROJECT_TABS = new Set(["scope", "rfis", "docs", "audit"]);
export const quickTabFilter = (project) => (s) => !isQuick(project) || QUICK_PROJECT_TABS.has(s.key);

/**
 * What typing a tag does. The tag's IDENTITY is normTag (CPT-1 = cpt 1 = CPT1), its
 * display is what the estimator typed (CLAUDE.md: never compare finish_tag with ==).
 *   → { kind: "existing", id }  a condition already carries this tag: arm it
 *   → { kind: "new", tag }      mint it (mintCondition)
 *   → null                      nothing typed
 */
export function resolveQuickTag(input, conditions) {
  const tag = String(input || "").trim().replace(/\s+/g, " ");
  if (!tag) return null;
  const key = normTag(tag);
  const hit = (conditions || []).find((c) => c && c.finish_tag && normTag(c.finish_tag) === key);
  return hit ? { kind: "existing", id: hit.id } : { kind: "new", tag };
}

const r2 = (v) => Math.round((Number(v) || 0) * 100) / 100;

/** One shape's contribution — the same summing rules as lib/totals (a deduct is a
 *  negative floor area, a line's LF is its length, a count is its count). */
function add(q, s) {
  const cp = s.computed || {};
  switch (s.measure_role) {
    case "deduct":
    case "floor_area": q.sf += shapeFloorDelta(s); break;
    case "surface_area": q.sf += cp.area_sf || 0; break;
    case "linear": q.lf += cp.perimeter_lf || 0; break;
    case "count": q.ea += cp.count || 1; break;
    default: break;
  }
}

/**
 * The Quick list: one row per tag that has something drawn, in the rail's order,
 * with its quantity per sheet and in total. Base measured quantities × the
 * condition's multiplier — no waste (Quick orders nothing; Full owns waste).
 * rows: [{ id, tag, color, shapes, total: {sf, lf, ea}, sheets: [{ key, sf, lf, ea }] }]
 */
export function quickRows(conditions, shapes) {
  const byCond = new Map();
  for (const s of shapes || []) {
    if (!s || !s.condition_id) continue;
    let m = byCond.get(s.condition_id);
    if (!m) { m = { n: 0, sheets: new Map() }; byCond.set(s.condition_id, m); }
    m.n++;
    const k = s.sheet_id || "";
    let q = m.sheets.get(k);
    if (!q) { q = { key: k, sf: 0, lf: 0, ea: 0 }; m.sheets.set(k, q); }
    add(q, s);
  }
  const out = [];
  for (const c of conditions || []) {
    const m = byCond.get(c.id);
    if (!m) continue;
    const mult = Number(c.multiplier) > 0 ? Number(c.multiplier) : 1;
    const sheets = [...m.sheets.values()]
      .map((q) => ({ key: q.key, sf: r2(q.sf * mult), lf: r2(q.lf * mult), ea: r2(q.ea * mult) }))
      .sort((a, b) => a.key.localeCompare(b.key, undefined, { numeric: true }));
    const total = sheets.reduce((t, q) => ({ sf: r2(t.sf + q.sf), lf: r2(t.lf + q.lf), ea: r2(t.ea + q.ea) }), { sf: 0, lf: 0, ea: 0 });
    out.push({ id: c.id, tag: c.finish_tag || "—", color: c.color || "", shapes: m.n, total, sheets });
  }
  return out;
}

/** "1,240 SF · 180 LF" — only the units the tag actually has. */
export function qtyText(q) {
  const f = (v) => Math.round(v).toLocaleString("en-US");
  const parts = [];
  if (q.sf) parts.push(`${f(q.sf)} SF`);
  if (q.lf) parts.push(`${f(q.lf)} LF`);
  if (q.ea) parts.push(`${f(q.ea)} EA`);
  return parts.join(" · ") || "—";
}



/** Quick export, CSV: a per-sheet line for every tag, then its TOTAL line. SF / LF /
 *  EA columns, base quantities (no waste — that is Full's job). */
export function quickCsv(rows, { projectName = "", sheetLabel = (k) => k } = {}) {
  const lines = [];
  if (projectName) lines.push([`Quick takeoff — ${projectName}`].map(csvCell).join(","));
  lines.push(["Tag", "Sheet", "SF", "LF", "EA"].join(","));
  for (const r of rows || []) {
    for (const q of r.sheets) lines.push([r.tag, sheetLabel(q.key), q.sf || "", q.lf || "", q.ea || ""].map(csvCell).join(","));
    lines.push([r.tag, "TOTAL", r.total.sf || "", r.total.lf || "", r.total.ea || ""].map(csvCell).join(","));
  }
  return lines.join("\n") + "\n";
}

/** Quick export, xlsx: the same two views as sheets for lib/xlsx.downloadXlsx. */
export function quickWorkbook(rows, { sheetLabel = (k) => k } = {}) {
  const th = (v) => ({ v, s: "th" }), qty = (v) => (v ? { v, s: "qty" } : "");
  const totals = [["Tag", "SF", "LF", "EA", "Shapes"].map(th)];
  const bySheet = [["Tag", "Sheet", "SF", "LF", "EA"].map(th)];
  for (const r of rows || []) {
    totals.push([r.tag, qty(r.total.sf), qty(r.total.lf), qty(r.total.ea), { v: r.shapes, s: "int" }]);
    for (const q of r.sheets) bySheet.push([r.tag, sheetLabel(q.key), qty(q.sf), qty(q.lf), qty(q.ea)]);
  }
  return [
    { name: "Quantities", rows: totals, freezeTop: true, autoFilter: { cols: 5, rows: totals.length } },
    { name: "By sheet", rows: bySheet, freezeTop: true, autoFilter: { cols: 5, rows: bySheet.length } },
  ];
}
