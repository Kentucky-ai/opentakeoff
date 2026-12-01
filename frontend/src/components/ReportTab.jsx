// The Report tab of the Quantities panel: the open-source app's takeoff report (OpenTakeoff ReportPanel) inside
// Premium's panel — the condition table with a column picker (Labor view preset, optional and spec/labor columns),
// grouping by sheet or label with subtotals, saved report templates (columns + grouping), an imported report theme,
// print, and CSV / JSON / per-shape exports. Numbers are Premium's own totals (lib/totals.js); the column rules,
// templates and theme are the open-source modules (lib/osreport/*, verbatim).
import React, { useMemo, useRef, useState } from "react";
import { conditionTotals, sheetGroupedRows, labelGroupedRows, grandTotals, downloadText } from "../lib/totals.js";
import { TABLE_PROFILE, CSV_PROFILE, colGetter, specColProfile, laborColProfile, loadColPrefs, saveColPrefs, loadGroupBy, saveGroupBy, visibleCols, floorPerimeterLf, applyUnits, METRIC_CSV_LABELS } from "../lib/osreport/reportColumns.js";
import { loadTemplates, saveTemplate, deleteTemplate, renameTemplate, mergeTemplates, overwriteTemplates } from "../lib/osreport/reportTemplates.js";
import { signedInDrive } from "./CloudSyncDialog.jsx";
import { activeTheme, saveActiveThemeFile, clearActiveTheme } from "../lib/osreport/reportTheme.js";
import { csvEsc } from "../lib/csv.js";
import { reportCsv, shapesAuditRows, REPORT_DISCLAIMER } from "../lib/osreport/reportExport.js";
import { tx } from "../i18n/index.js";
export { reportCsv, shapesAuditRows };

const fmt = (v, d = 1) => (v === "" || v == null ? "" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: d }) : String(v));
const base = (s) => String(s || "takeoff").replace(/[^\w.-]+/g, "_").slice(0, 80) || "takeoff";

export default function ReportTab({ conditions = [], shapes = [], shapeLabels = [], units = "imperial", projectName = "", sheetLabel = (k) => k }) {
  const [colPrefs, setColPrefs] = useState(() => loadColPrefs());
  const [groupBy, setGroupByRaw] = useState(() => { const g = loadGroupBy(); return ["sheet", "label"].includes(g) ? g : ""; });
  const [templates, setTemplates] = useState(() => loadTemplates());
  const [tplName, setTplName] = useState("");
  const [pop, setPop] = useState(null);          // "cols" | "templates" | "theme" | null
  const [theme, setTheme] = useState(() => activeTheme());
  const [msg, setMsg] = useState("");
  const themeFile = useRef(null);
  const printRef = useRef(null);

  const rows = useMemo(() => conditionTotals(conditions, shapes).filter((r) => r.shape_count > 0), [conditions, shapes]);
  const ctx = useMemo(() => ({ perimByCond: floorPerimeterLf(shapes) }), [shapes]);
  const extra = useMemo(() => [...specColProfile(conditions), ...laborColProfile(conditions)], [conditions]);
  const tableCols = applyUnits(visibleCols([...TABLE_PROFILE, ...extra], colPrefs), units);
  const csvCols = applyUnits(visibleCols([...CSV_PROFILE, ...extra], colPrefs), units, METRIC_CSV_LABELS);
  const groups = useMemo(() => (groupBy === "sheet" ? sheetGroupedRows(conditions, shapes).map((g) => ({ label: sheetLabel(g.sheet_id), rows: g.rows }))
    : groupBy === "label" ? labelGroupedRows(conditions, shapes, shapeLabels) : null), [groupBy, conditions, shapes, shapeLabels, sheetLabel]);
  const g = grandTotals(rows);

  const setGroupBy = (v) => { setGroupByRaw(v); saveGroupBy(v); };
  const applyPrefs = (p) => { setColPrefs(p); saveColPrefs(p); };
  const toggleCol = (c) => {
    const next = { ...colPrefs };
    const want = !(colPrefs[c.key] ?? c.defaultVisible);
    if (want === c.defaultVisible) delete next[c.key]; else next[c.key] = want;
    applyPrefs(next);
  };
  // the open-source Labor view: no-waste actuals — hides Waste, SF/SY w/Waste; shows Total SF
  const laborView = () => applyPrefs({ waste_pct: false, total_sf_net: false, sy_net: false, total_sf: true });
  const applyTemplate = (t) => { applyPrefs(t.cols || {}); setGroupBy(["sheet", "label"].includes(t.groupBy) ? t.groupBy : ""); setMsg(`Applied “${t.name}”.`); };
  const saveTpl = () => { const n = tplName.trim(); if (!n) return; setTemplates(saveTemplate(n, colPrefs, groupBy)); setTplName(""); setMsg(`Saved “${n}”.`); };
  // report templates across devices (the open-source Drive template copy): one JSON in the signed-in drive's root
  const TPL_FILE = "opentakeoff-report-templates.json";
  const pushTemplates = async () => {
    const d = signedInDrive(); if (!d) return;
    try { const hit = await d.drive.findChild(d.root, TPL_FILE); await d.drive.putJson({ folderId: d.root, name: TPL_FILE, data: { schema: "opentakeoff.report_templates.v1", templates }, existingId: hit?.id || null }); setMsg(`Pushed ${templates.length} template${templates.length === 1 ? "" : "s"}.`); }
    catch (e) { setMsg(`Couldn't push: ${e?.message || e}`); }
  };
  const pullTemplates = async () => {
    const d = signedInDrive(); if (!d) return;
    try {
      const hit = await d.drive.findChild(d.root, TPL_FILE);
      if (!hit) { setMsg("No templates on the drive yet — Push first."); return; }
      const remote = await d.drive.getJson(hit.id);
      const merged = overwriteTemplates(mergeTemplates(templates, remote?.templates || []));
      setMsg(`Loaded ${merged.length - templates.length} new template${merged.length - templates.length === 1 ? "" : "s"}.`); setTemplates(merged);
    } catch (e) { setMsg(`Couldn't load: ${e?.message || e}`); }
  };
  const importTheme = (e) => {
    const f = e.target.files?.[0]; e.target.value = "";
    if (!f) return;
    const rd = new FileReader();
    rd.onload = () => {
      try { JSON.parse(String(rd.result || "")); saveActiveThemeFile(String(rd.result)); const t = activeTheme(); setTheme(t); setMsg(t.name ? `Theme “${t.name}” applied.` : "Theme applied."); }
      catch { setMsg("That file isn't a report theme (JSON)."); }
    };
    rd.readAsText(f);
  };
  const exportCsv = () => downloadText(`${base(projectName)}_report.csv`, reportCsv(rows, csvCols, ctx, { projectName }), "text/csv");
  const exportJson = () => downloadText(`${base(projectName)}_report.json`, JSON.stringify({ schema: "opentakeoff.report.v1", project: projectName, units,
    conditions: rows.map(({ materials, ...r }) => ({ ...r, materials })), totals: g, disclaimer: REPORT_DISCLAIMER }, null, 2), "application/json");
  const exportShapes = (kind) => {
    const list = shapesAuditRows(shapes, conditions, sheetLabel);
    if (kind === "json") return downloadText(`${base(projectName)}_shapes.json`, JSON.stringify({ schema: "opentakeoff.shapes.v1", shapes: list }, null, 2), "application/json");
    const keys = ["shape_id", "sheet", "condition", "role", "label", "area_sf", "length_lf", "count"];
    downloadText(`${base(projectName)}_shapes.csv`, [keys.join(","), ...list.map((r) => keys.map((k) => csvEsc(r[k])).join(","))].join("\n") + "\n", "text/csv");
  };
  const print = () => {
    const w = window.open("", "_blank", "width=1000,height=800");
    if (!w) { setMsg("The browser blocked the print window — allow pop-ups for this app."); return; }
    w.document.write(`<!doctype html><html><head><title>${(projectName || "Takeoff report").replace(/</g, "&lt;")}</title><style>
      body{font:12px system-ui,sans-serif;color:#111;margin:24px}table{border-collapse:collapse;width:100%}th,td{border-bottom:1px solid #ccc;padding:4px 6px;text-align:right}
      th:first-child,td:first-child{text-align:left}tfoot td{font-weight:700;border-top:2px solid #111}h1{font-size:18px;margin:0 0 4px}.strip{margin-top:16px;color:#555;font-size:10px}</style></head>
      <body><h1>${(projectName || "Takeoff report").replace(/</g, "&lt;")}</h1>${printRef.current?.innerHTML || ""}<div class="strip">${REPORT_DISCLAIMER}</div></body></html>`);
    w.document.close(); w.focus(); w.print();
  };

  const table = (list, foot = true) => (
    <table className="rpt-table">
      <thead><tr>{tableCols.map((c) => <th key={c.key} data-col={c.key} className={c.accent ? "is-accent" : undefined}>{c.header}</th>)}</tr></thead>
      <tbody>{list.map((r) => <tr key={r.id}>{tableCols.map((c) => <td key={c.key}>{c.key === "finish" ? <><i className="rpt-swatch" style={{ background: r.color }} />{r.finish_tag}</> : fmt(colGetter(c)(r, ctx))}</td>)}</tr>)}</tbody>
      {foot && <tfoot><tr>{tableCols.map((c, i) => <td key={c.key}>{i === 0 ? "Total" : c.foot ? fmt(c.foot(grandTotals(list))) : ""}</td>)}</tr></tfoot>}
    </table>
  );
  const optional = applyUnits(TABLE_PROFILE, units).filter((c) => !c.locked);
  const checkbox = (c) => <label key={c.key} className="rpt-col"><input type="checkbox" checked={!!(colPrefs[c.key] ?? c.defaultVisible)} onChange={() => toggleCol(c)} /> {c.header}</label>;

  return (
    <div className="rpt" style={theme?.vars || undefined} data-report-tab>
      <div className="rpt-bar">
        <label>{tx("Group")} <select aria-label={tx("Group the report")} value={groupBy} onChange={(e) => setGroupBy(e.target.value)}>
          <option value="">{tx("None")}</option><option value="sheet">{tx("Sheet")}</option>{shapeLabels.length > 0 && <option value="label">{tx("Label")}</option>}
        </select></label>
        <button type="button" aria-expanded={pop === "cols"} onClick={() => setPop(pop === "cols" ? null : "cols")} title={tx("Choose which columns the table and CSV show")}>{tx("Columns")}</button>
        <button type="button" aria-expanded={pop === "templates"} onClick={() => setPop(pop === "templates" ? null : "templates")} title={tx("Save and recall report layouts (columns + grouping)")}>{tx("Templates")}{templates.length ? ` (${templates.length})` : ""}</button>
        <button type="button" aria-expanded={pop === "theme"} onClick={() => setPop(pop === "theme" ? null : "theme")} title={tx("Report theme — colours and type for the report and its print")}>{tx("Theme")}</button>
      </div>
      {pop === "cols" && <div className="rpt-pop" role="group" aria-label={tx("Report columns")}>
        <div className="rpt-pop-head"><button type="button" onClick={laborView} title={tx("No-waste actuals per condition — hides SF/SY w/Waste, shows Total SF")}>{tx("Labor view")}</button>
          <button type="button" onClick={() => applyPrefs({})} title={tx("Back to the default column set")}>{tx("Reset")}</button></div>
        {optional.filter((c) => c.defaultVisible).map(checkbox)}
        <div className="rpt-pop-sec">{tx("Optional")}</div>{optional.filter((c) => !c.defaultVisible).map(checkbox)}
        {extra.length > 0 && <><div className="rpt-pop-sec">{tx("Product spec · labor")}</div>{extra.map(checkbox)}</>}
        <p className="rpt-hint">{tx("Also applies to the CSV export.")}</p>
      </div>}
      {pop === "templates" && <div className="rpt-pop" role="group" aria-label={tx("Report templates")}>
        {!templates.length && <p className="rpt-hint">{tx("No saved templates yet — name the current columns + grouping to keep them (this device).")}</p>}
        {templates.map((t) => <div key={t.id} className="rpt-tpl">
          <button type="button" onClick={() => applyTemplate(t)} title={tx("Apply this layout")}>{t.name}</button>
          <button type="button" aria-label={`Rename ${t.name}`} onClick={() => { const n = window.prompt("Rename template", t.name); if (n && n.trim()) setTemplates(renameTemplate(t.id, n.trim())); }}>✎</button>
          <button type="button" aria-label={`Delete ${t.name}`} onClick={() => setTemplates(deleteTemplate(t.id))}>✕</button>
        </div>)}
        {signedInDrive() && <div className="rpt-tpl-new" data-templates-drive>
          <button type="button" onClick={pushTemplates} title={tx("Write your saved templates to report-templates.json on the drive you signed in to (Sync with Drive / OneDrive)")}>{tx("Push to drive")}</button>
          <button type="button" onClick={pullTemplates} title={tx("Add the drive's templates this device doesn't have — a same-name template here is never overwritten")}>{tx("Load from drive")}</button>
        </div>}
        <div className="rpt-tpl-new"><input aria-label={tx("Template name")} placeholder={tx("Name this layout")} value={tplName} onChange={(e) => setTplName(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") saveTpl(); }} />
          <button type="button" disabled={!tplName.trim()} onClick={saveTpl}>{tx("Save")}</button></div>
      </div>}
      {pop === "theme" && <div className="rpt-pop" role="group" aria-label={tx("Report theme")}>
        <p className="rpt-hint">{theme?.name ? tx("Theme: {{name}}", { name: theme.name }) : tx("Default theme.")} {tx("A theme file (.json: colours and type) styles this report and its print.")}</p>
        {(theme?.warnings || []).map((w, i) => <p key={i} className="rpt-hint">{w}</p>)}
        <button type="button" onClick={() => themeFile.current?.click()}>{tx("Import theme…")}</button>
        {theme?.name && <button type="button" onClick={() => { clearActiveTheme(); setTheme(activeTheme()); setMsg("Theme cleared."); }}>{tx("Clear theme")}</button>}
        <input ref={themeFile} type="file" accept=".json,application/json" hidden onChange={importTheme} data-theme-file />
      </div>}
      {msg && <p className="rpt-msg" role="status">{msg}</p>}
      <div ref={printRef} className="rpt-body">
        {!rows.length ? <p className="rpt-hint">{tx("Nothing measured yet — the report fills in as you take off.")}</p>
          : groups ? groups.map((gr, i) => <section key={i} className="rpt-group"><h4>{gr.label}</h4>{table(gr.rows)}</section>)
          : table(rows)}
        {groups && rows.length > 0 && <section className="rpt-group"><h4>{tx("All conditions")}</h4>{table(rows)}</section>}
      </div>
      <div className="rpt-actions">
        <button type="button" onClick={print} disabled={!rows.length} title={tx("Print the report (browser print / save as PDF)")}>{tx("Print")}</button>
        <button type="button" onClick={exportCsv} disabled={!rows.length} title={tx("The report's columns as CSV")}>CSV</button>
        <button type="button" onClick={exportJson} disabled={!rows.length} title={tx("The report as JSON (opentakeoff.report.v1 fields)")}>JSON</button>
        <button type="button" onClick={() => exportShapes("csv")} disabled={!shapes.length} title={tx("Every measured shape with its quantities — the audit list")}>{tx("Shapes CSV")}</button>
        <button type="button" onClick={() => exportShapes("json")} disabled={!shapes.length} title={tx("Every measured shape as JSON")}>{tx("Shapes JSON")}</button>
      </div>
      <p className="rpt-hint">{REPORT_DISCLAIMER}</p>
    </div>
  );
}
