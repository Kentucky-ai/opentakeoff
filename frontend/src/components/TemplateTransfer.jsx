import { useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";

export default function TemplateTransfer({ kind, template, canEdit, disabled, onImported }) {
  const [pending, setPending] = useState(null), [busy, setBusy] = useState(false), [error, setError] = useState("");
  async function review(file) {
    if (!file) return;
    setBusy(true); setError("");
    try { const result = await api.libraryImportTemplate(kind, file); setPending({ file, template: result.template }); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function commit() {
    setBusy(true); setError("");
    try { const row = await api.libraryImportTemplate(kind, pending.file, false); setPending(null); await onImported?.(row); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <>
    {template?.id && <button className="ot-btn ot-btn-sm" disabled={disabled || busy} onClick={() => api.libraryDownloadTemplate(kind, template.id).catch((e) => setError(e.message))}>{tx("Export template")}</button>}
    {canEdit && <label className="ot-btn ot-btn-sm">{tx("Import template")}<input aria-label={tx("Import {{kind}} template", { kind })} type="file" accept=".json,application/json" hidden disabled={disabled || busy} onChange={(e) => { review(e.target.files?.[0]); e.target.value = ""; }} /></label>}
    {error && <p role="alert" style={{ color: "var(--c-danger)" }}>{error}</p>}
    {pending && <div className="ot-overlay" style={{ zIndex: 80 }}><div className="ot-dialog" role="dialog" aria-modal="true" aria-label={tx("Import template")} style={{ padding: 24, width: 700, maxHeight: "85vh", overflowY: "auto" }}>
      <h2>{tx("Import “")}{pending.template.name}”</h2>
      <p>{tx("Creates a new company template. Review the settings below before saving. Existing templates and company defaults stay as they are.")}</p>
            {pending.template.description && <p>{pending.template.description}</p>}
      {pending.template.markups && <ul>{Object.entries(pending.template.markups).map(([field, value]) => <li key={field}>{field.replaceAll("_", " ")}: {value}%</li>)}<li>{tx("Round up to:")}{" "}{pending.template.rounding?.round_to || "off"}</li></ul>}
      {(pending.template.items || pending.template.components) && <table style={{ width: "100%", fontSize: 13 }}><thead><tr><th>{tx("Line")}</th><th>{tx("Quantity / basis")}</th><th>{tx("Unit")}</th><th>{tx("Rate / cost link")}</th></tr></thead><tbody>{(pending.template.items || pending.template.components).map((row, i) => <tr key={i}><td>{row.name || row.item || row.label}</td><td>{row.qty_formula || row.basis || row.qty}</td><td>{row.unit}</td><td>{row.cost_item_ref || row.unit_cost || tx("Not priced")}</td></tr>)}</tbody></table>}
      {pending.template.body != null && <pre style={{ whiteSpace: "pre-wrap", fontSize: 13 }}>{pending.template.body}</pre>}
      {error && <p role="alert">{error}</p>}
      <div style={{ display: "flex", gap: 8 }}><button className="ot-btn ot-btn-primary" disabled={busy} onClick={commit}>{busy ? tx("Importing…") : tx("Import as a new template")}</button><button className="ot-btn" disabled={busy} onClick={() => setPending(null)}>{tx("Cancel")}</button></div>
    </div></div>}
  </>;
}
