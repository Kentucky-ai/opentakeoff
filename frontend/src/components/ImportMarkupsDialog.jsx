// Import from Bluebeam / PlanSwift / OST — a Bluebeam Revu Markups List, or a PlanSwift / On-Screen Takeoff report with
// Name, Qty and Unit columns (CSV or Excel), onto one project (backend bluebeam_import.py).
//
// Two steps, so nothing lands unseen: the file is read and previewed first (each condition with its quantity and
// per-page-label split, the names the project already has, and every row left out with its reason), then imported on the
// estimator's word. The quantity arrives as a "measured outside the app" line on each new condition (no shapes); a name
// the project already has is never touched unless the estimator chooses to add it beside, as "<name> (Bluebeam)".
// Afterwards a toast offers Undo, which removes exactly what that import added.
import { useRef, useState } from "react";
import { api } from "../api.js";
import { toast } from "../lib/toast.js";
import { plural } from "../lib/vocabulary.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const ACCEPT = ".csv,.tsv,.txt,.xlsx,.xls,.ods";
const NATIVE = /\.(ost|pdfx|bax|bpx|xfdf|ptx|job|otd|pdf)$/i;
const num = (n) => (Number(n) || 0).toLocaleString(appLocale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export default function ImportMarkupsDialog({ projectId, onClose, onImported }) {
  const input = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [onConflict, setOnConflict] = useState("skip");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function pick(f) {
    setPreview(null); setError(""); setFile(null);
    if (!f) return;
    if (NATIVE.test(f.name)) {
      const product = /\.(ost)$/i.test(f.name) ? "On-Screen Takeoff" : /\.(ptx|job)$/i.test(f.name) ? "PlanSwift" : "Bluebeam Revu";
      setError(tx("{{product}} project and PDF files are not opened here. Export a CSV or Excel file from {{product2}} (a Markups List summary, or a takeoff report) and choose that.", { product, product2: product }));
      return;
    }
    setFile(f); setBusy(true);
    try { setPreview(await api.importMarkups(projectId, f)); }
    catch (e) { setError(e.message || tx("That file could not be read.")); }
    finally { setBusy(false); }
  }

  async function run() {
    setBusy(true); setError("");
    try {
      const out = await api.importMarkups(projectId, file, { commit: true, onConflict });
      const done = out.committed || {};
      const importId = done.import_id;
      toast(importId ? tx("Imported {{plural}} from {{name}}", { plural: plural((done.added || []).length, "condition"), name: file.name }) : tx("Nothing new to import"), {
        tone: importId ? "positive" : "info", ms: 12000,
        action: importId ? { label: tx("Undo"), onClick: async () => {
          try { await api.undoMarkupsImport(projectId, importId); toast(tx("Import undone"), { tone: "info" }); onImported?.(); }
          catch (e) { toast(e.message || tx("Could not undo that import"), { tone: "danger" }); }
        } } : null });
      onImported?.();
      onClose();
    } catch (e) { setError(e.message || tx("The import failed.")); setBusy(false); }
  }

  const conds = preview?.conditions || [];
  const clashes = conds.filter((c) => c.exists);
  const leftOut = preview?.left_out || [];
  const willAdd = conds.filter((c) => !c.exists || onConflict === "add").length;
  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}
      style={{ position: "fixed", inset: 0, zIndex: 60, background: "var(--scrim)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}>
      <div role="dialog" aria-modal="true" aria-label={tx("Import from Bluebeam, PlanSwift or OST")} data-testid="markups-import"
        style={{ width: 760, maxWidth: "100%", maxHeight: "90vh", overflow: "auto", padding: "14px 18px", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-pop)" }}>
        <h2 style={{ fontFamily: "var(--f-display)", fontSize: 16, margin: "0 0 8px" }}>{tx("Import from Bluebeam / PlanSwift / OST")}</h2>
        <p className="pw-small"><Tx k={"Choose a Bluebeam Revu <0>Markups List</0> (Markups > Summary) or a PlanSwift / On-Screen Takeoff <1>report</1> with Name, Qty and Unit columns, saved as CSV or Excel. Quantities arrive as <2>measured outside the app</2> lines; nothing is drawn on the canvas."} c={[<b />, <b />, <i />]} /></p>
        <div className="ot-row">
          <input ref={input} type="file" accept={ACCEPT} aria-label={tx("Markups List or takeoff report file")} onChange={(e) => pick(e.target.files?.[0])}
          />
        </div>
        <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files?.[0]); }}
          className="pw-small" style={{ border: "1px dashed currentColor", borderRadius: 8, padding: 10, margin: "8px 0", opacity: .8 }}>{tx("or drop the file here")}</div>
        {busy && <p role="status">{tx("Reading…")}</p>}
        {error && <p role="alert" className="pw-error" data-testid="markups-import-error">{error}</p>}
        {preview && (
          <div data-testid="markups-import-preview">
            <table className="ot-table" style={{ width: "100%" }}>
              <thead><tr><th>{tx("Condition")}</th><th>{tx("Quantity")}</th><th>{tx("Markups")}</th><th>{tx("By page label")}</th><th /></tr></thead>
              <tbody>{conds.map((c) => (
                <tr key={`${c.subject}|${c.measure_kind}`} data-row={c.subject}>
                  <td>{c.subject}</td>
                  <td className="pw-mono">{num(c.quantity)} {c.unit.toUpperCase()}</td>
                  <td>{c.rows}</td>
                  <td className="pw-small">{(c.by_page || []).map((p) => `${p.page}: ${num(p.quantity)}`).join(" · ")}</td>
                  <td>{c.exists ? <span className="pw-note">{tx("already exists")}</span> : <span className="pw-note">{tx("new")}</span>}</td>
                </tr>))}
              </tbody>
            </table>
            {clashes.length > 0 && (
              <fieldset className="pw-small" style={{ margin: "10px 0" }}>
                <legend>{plural(clashes.length, "name")} {" "}<Tx k={"already on this project (<0/>). Nothing existing is changed."} c={[clashes.map((c) => c.subject).join(", ")]} /></legend>
                <label><input type="radio" name="markups-conflict" checked={onConflict === "skip"} onChange={() => setOnConflict("skip")} />{" "}{tx("Leave them out")}</label>{" "}
                <label><input type="radio" name="markups-conflict" checked={onConflict === "add"} onChange={() => setOnConflict("add")} />{" "}{tx("Add them beside the existing, as “… (Bluebeam)”")}</label>
              </fieldset>)}
            {leftOut.length > 0 && (
              <details open data-testid="markups-left-out" style={{ margin: "10px 0" }}>
                <summary>{plural(leftOut.length, "row")}{" "}{tx("left out")}</summary>
                <ul className="pw-small">{leftOut.map((r) => <li key={r.row}>{tx("Row")}{" "}{r.row}{r.subject ? ` (${r.subject})` : ""}: {r.why}</li>)}</ul>
              </details>)}
            {(preview.warnings || []).map((w) => <p key={w} className="pw-small">{w}</p>)}
            {conds.length === 0 && <p className="pw-note">{tx("No quantities were found in this file.")}</p>}
          </div>)}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 12 }}>
          <button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn ot-btn-primary" disabled={busy || !preview || willAdd === 0} onClick={run}>
            {willAdd ? tx("Import {{plural}}", { plural: plural(willAdd, "condition") }) : tx("Import")}</button>
        </div>
      </div>
    </div>
  );
}
