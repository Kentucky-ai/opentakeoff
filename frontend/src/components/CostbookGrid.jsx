import { useEffect, useMemo, useRef, useState } from "react";
import { DataGrid } from "react-data-grid";
import "react-data-grid/lib/styles.css";
import { api } from "../api.js";
import { asCell, GRID_CELL_LIMIT, GRID_READ_ONLY, gridChanges, pasteGridCells } from "../lib/costbookGridDraft.js";
import "./CostbookGrid.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

function TextEditor({ row, column, onRowChange }) {
  return <input autoFocus className="costbook-grid-input" aria-label={`${column.name} for ${row.name || tx("new row")}`}
    value={asCell(row[column.key])} onChange={event => onRowChange({ ...row, [column.key]: event.target.value })} />;
}

export default function CostbookGrid({ book, kind, label, sourcePreview, onSaved, onReload, onClose }) {
  const [snapshot, setSnapshot] = useState(book);
  const [compact, setCompact] = useState(() => window.matchMedia('(max-width: 600px)').matches);
  const baseRows = useMemo(() => (sourcePreview ? sourcePreview.diff.map(row => row.after) : snapshot[kind])
    .map(row => ({ ...row, ...Object.fromEntries(Object.entries(row).filter(([key]) => key !== "id").map(([key, value]) => [key, asCell(value)])) })), [snapshot, kind, sourcePreview]);
  const fields = useMemo(() => {
    const preferred = ["name", "code", "unit", "unit_cost", "base_wage", "burden_pct", "fringe", "overtime_multiplier", "labor_label", "crew_id", "units_per_hour", "rate", "period", "hours_per_period", "cost_code", "category", "vendor", "taxable", "suggested_waste", "coverage"];
    const editable = snapshot.fields[kind];
    return [...preferred.filter(field => editable.includes(field)), ...editable.filter(field => !preferred.includes(field)), ...(kind === "labor_classes" ? ["loaded_rate"] : kind === "crews" ? ["hourly_rate"] : [])];
  }, [snapshot, kind]);
  const [patches, setPatches] = useState(new Map()), [added, setAdded] = useState([]), [history, setHistory] = useState([]);
  const [filter, setFilter] = useState(""), [sortColumns, setSortColumns] = useState([]), [allowAdd, setAllowAdd] = useState(false);
  const [errors, setErrors] = useState([]), [message, setMessage] = useState(""), [review, setReview] = useState(null), [busy, setBusy] = useState(false);
  const [pasteText, setPasteText] = useState(null);
  const pending = useRef(false), grid = useRef(null), dialog = useRef(null), source = useRef(sourcePreview);
  const pendingFocus = useRef(null);
  const active = useRef({ id: baseRows[0]?.id, key: "name" });
  const changes = useMemo(() => gridChanges(baseRows, added, patches, fields), [baseRows, added, patches, fields]);
  const changedCells = changes.reduce((sum, row) => sum + Object.keys(row.fields).length, 0);
  const rows = useMemo(() => {
    let values = [...baseRows, ...added].map(row => patches.has(row.id) ? { ...row, ...patches.get(row.id) } : row);
    const query = filter.toLowerCase();
    if (query) values = values.filter(row => fields.some(field => asCell(row[field]).toLowerCase().includes(query)));
    if (sortColumns.length) {
      const { columnKey, direction } = sortColumns[0];
      values.sort((a, b) => asCell(a[columnKey]).localeCompare(asCell(b[columnKey]), undefined, { numeric: columnKey !== "code" }) * (direction === "DESC" ? -1 : 1));
    }
    return values;
  }, [baseRows, added, patches, fields, filter, sortColumns]);
  const columns = useMemo(() => fields.map(field => ({ key: field, name: `${label(field)}${GRID_READ_ONLY.has(field) ? " (read only)" : ""}`, width: field === "name" ? compact ? 160 : 240 : compact ? 125 : 155,
    frozen: field === "name" || field === "code" && !compact, resizable: true, sortable: true,
    editable: !busy && !review && !GRID_READ_ONLY.has(field), renderEditCell: GRID_READ_ONLY.has(field) ? undefined : TextEditor,
    cellClass: row => errors.some(error => error.id === row.id && error.field === field) ? "costbook-grid-invalid" : undefined,
    renderCell: ({ row }) => <span aria-invalid={errors.some(error => error.id === row.id && error.field === field) || undefined} title={asCell(row[field])}>{asCell(row[field]) || "—"}</span>,
  })), [fields, label, busy, review, errors, compact]);

  useEffect(() => {
    const previous = document.activeElement;
    dialog.current?.focus();
    return () => { if (previous?.isConnected) previous.focus(); };
  }, []);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 600px)');
    const update = () => setCompact(media.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  useEffect(() => {
    if (!pendingFocus.current) return;
    const id = pendingFocus.current;
    const rowIdx = rows.findIndex(row => row.id === id);
    if (rowIdx < 0) return;
    pendingFocus.current = null;
    requestAnimationFrame(() => {
      active.current = { id, key: "name" };
      grid.current?.scrollToCell({ rowIdx, idx: 0 });
      grid.current?.setActivePosition({ rowIdx, idx: 0 }, { shouldFocus: true });
    });
  }, [rows]);
  function change(updates, newRows = []) {
    if (pending.current || review) return;
    const next = new Map(patches);
    for (const update of updates) next.set(update.id, { ...(next.get(update.id) || {}), ...update.fields });
    const nextAdded = [...added, ...newRows];
    const count = gridChanges(baseRows, nextAdded, next, fields).reduce((sum, row) => sum + Object.keys(row.fields).length, 0);
    if (count > GRID_CELL_LIMIT) { setMessage(tx("Review at most 500 changed cells per batch. The last edit was not added.")); return; }
    setHistory(previous => [...previous.slice(-49), { patches, added }]);
    setPatches(next); setAdded(nextAdded); setErrors([]); setMessage("");
  }
  function paste(text) {
    try {
      const result = pasteGridCells({ text, rows, columns: fields, rowId: active.current.id, columnKey: active.current.key,
        allowAdd: allowAdd && !sourcePreview && !filter && !sortColumns.length, newId: () => crypto.randomUUID().replaceAll("-", "") });
      change(result.updates, result.added); setPasteText(null);
    } catch (error) { setMessage(error.message); }
  }
  function undo() {
    const previous = history.at(-1);
    if (!previous) return;
    setPatches(previous.patches); setAdded(previous.added); setHistory(history.slice(0, -1)); setErrors([]); setReview(null);
  }
  function addRow() {
    const row = { id: crypto.randomUUID().replaceAll("-", ""), name: "" };
    pendingFocus.current = row.id;
    setFilter(""); setSortColumns([]); change([], [row]);
  }
  function goTo(error) {
    setFilter(""); setSortColumns([]); setReview(null);
    requestAnimationFrame(() => {
      const rowIdx = [...baseRows, ...added].findIndex(row => row.id === error.id);
      const idx = fields.indexOf(error.field);
      if (rowIdx >= 0) { grid.current?.scrollToCell({ rowIdx, idx: Math.max(0, idx) }); grid.current?.setActivePosition({ rowIdx, idx: Math.max(0, idx) }, { shouldFocus: true }); }
    });
  }
  async function preview() {
    if (pending.current) return;
    pending.current = true; setBusy(true); setMessage(""); setErrors([]);
    try {
      const result = await api.costbookGridPreview({ kind, revision: sourcePreview?.revision || snapshot.revision, changes,
        ...(source.current ? { source_preview_id: source.current.preview_id } : {}) });
      setErrors(result.errors || []);
      if (result.preview) {
        source.current = sourcePreview ? result.preview : null;
        setReview(result.preview);
        if (!result.valid) setMessage(tx("Resolve every error before applying. Your library is unchanged."));
      }
    } catch (error) { setMessage(error.message); }
    finally { pending.current = false; setBusy(false); }
  }
  async function apply() {
    if (pending.current || !review || review.row_errors.length) return;
    pending.current = true; setBusy(true); setMessage("");
    try {
      const result = await api.costbookGridCommit(review.preview_id);
      onSaved(result.book, result.receipt);
    } catch (error) { setMessage(tx("{{message}} The result is not confirmed. Keep this review open and retry, or reload to reconcile the current library.", { message: error.message })); }
    finally { pending.current = false; setBusy(false); }
  }
  async function reload() {
    if ((changedCells || added.length) && !window.confirm(tx("Discard this local draft and load the current library?"))) return;
    try { const fresh = await api.costbook(); setSnapshot(fresh); onReload?.(fresh); setPatches(new Map()); setAdded([]); setHistory([]); setReview(null); setErrors([]); setMessage(""); }
    catch (error) { setMessage(error.message); }
  }
  function keydown(event) {
    if (event.defaultPrevented) return;
    if (event.key === "Escape" && event.target === dialog.current && !busy) onClose();
    if (event.key !== "Tab") return;
    const controls = [...dialog.current.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]')].filter(node => node.getClientRects().length);
    if (event.shiftKey && (document.activeElement === controls[0] || document.activeElement === dialog.current)) { event.preventDefault(); controls.at(-1)?.focus(); }
    else if (!event.shiftKey && document.activeElement === controls.at(-1)) { event.preventDefault(); controls[0]?.focus(); }
  }
  const sourceErrors = (sourcePreview?.row_errors || []).filter(error => error.row != null);
  return <div className="ot-overlay"><section ref={dialog} role="dialog" aria-modal="true" aria-label={tx("Edit costbook table")} tabIndex={-1} onKeyDown={keydown} className="ot-dialog costbook-grid-dialog">
    <header><div><h2>{review ? tx("Review library changes") : tx("Edit library table")}</h2><p>{tx("Changes stay in your draft until you review and apply them.")}</p></div><button className="ot-btn" disabled={busy} onClick={onClose}>{sourcePreview ? tx("Back to import") : tx("Close")}</button></header>
    {message && <p className="costbook-grid-message" role="alert">{message}</p>}
    {!!errors.length && <div className="costbook-grid-errors" role="alert"><b>{errors.length}{" "}{tx("cells need attention")}</b><ul>{errors.map((error, index) => <li key={index}><button onClick={() => goTo(error)}>{baseRows.find(row => row.id === error.id)?.name || tx("New row")} · {label(error.field)}: {error.message}</button></li>)}</ul></div>}
    {!!sourceErrors.length && <details className="costbook-grid-errors"><summary>{sourceErrors.length}{" "}{tx("source errors must be fixed before applying")}</summary>{sourceErrors.map((error, index) => <p key={index}>{tx("Row")}{" "}{error.row || "validation"}: {error.message}</p>)}</details>}
    {review ? <div className="costbook-grid-review"><p>{review.added} {" "}<Tx k={"new · <0/> updated · <1/> unchanged. Check every field and the resulting rates before applying."} c={[review.changed, review.unchanged]} /></p>
      {!!review.row_errors.length && <div role="alert">{review.row_errors.map((error, index) => <p key={index}>{tx("Row")}{" "}{error.row || "validation"}: {error.message}</p>)}</div>}
      <table><thead><tr><th>{tx("Entry")}</th><th>{tx("Field")}</th><th>{tx("Before")}</th><th>{tx("After")}</th></tr></thead><tbody>{review.diff.flatMap(row => [...fields.filter(field => !GRID_READ_ONLY.has(field) && asCell(row.before?.[field]) !== asCell(row.after[field])).map(field => <tr key={`${row.after.id}-${field}`}><td>{row.after.name}</td><th scope="row">{label(field)}</th><td>{asCell(row.before?.[field]) || "—"}</td><td>{asCell(row.after[field]) || "—"}</td></tr>), ...(row.after_rate ? [<tr key={`${row.after.id}-rate`}><td>{row.after.name}</td><th scope="row">{row.after_rate.label}</th><td>{asCell(row.before_rate?.value) || "—"}</td><td>{asCell(row.after_rate.value)}</td></tr>] : [])])}</tbody></table>
      <button className="ot-btn" disabled={busy} onClick={() => setReview(null)}>{tx("Back to draft")}</button>
    </div> : <>
      <div className="costbook-grid-tools"><label>{tx("Find rows")}<input className="ot-input" value={filter} onChange={event => setFilter(event.target.value)} /></label>
        <button className="ot-btn" disabled={busy || !history.length} onClick={undo}>{tx("Undo draft edit")}</button>
        {!sourcePreview && <><button className="ot-btn" disabled={busy} onClick={addRow}>{tx("Add row")}</button><label><input type="checkbox" checked={allowAdd} onChange={event => setAllowAdd(event.target.checked)} />{" "}{tx("Allow paste to add rows")}</label></>}
        <button className="ot-btn" disabled={busy} onClick={() => setPasteText("")}>{tx("Paste cells")}</button>
        {!sourcePreview && <button className="ot-btn" disabled={busy} onClick={reload}>{tx("Reload library")}</button>}
      </div>
      {pasteText !== null && <div className="costbook-grid-paste"><label>{tx("Paste tab-separated cells at the selected cell")}<textarea aria-label={tx("Paste table cells")} value={pasteText} onChange={event => setPasteText(event.target.value)} /></label><button className="ot-btn" onClick={() => paste(pasteText)}>{tx("Add paste to draft")}</button><button className="ot-btn" onClick={() => setPasteText(null)}>{tx("Cancel paste")}</button></div>}
      <div onPasteCapture={event => { if (event.target.tagName === "TEXTAREA") return; const text = event.clipboardData.getData("text/plain"); if (event.target.tagName === "INPUT" && !/[\t\n\r]/.test(text)) return; event.preventDefault(); event.stopPropagation(); paste(text); }}>
        <DataGrid ref={grid} aria-label={tx("Costbook draft cells")} className="costbook-data-grid" columns={columns} rows={rows} rowKeyGetter={row => row.id}
          sortColumns={sortColumns} onSortColumnsChange={next => setSortColumns(next.slice(-1))} rowHeight={36} headerRowHeight={38}
          onActivePositionChange={({ row, column }) => { if (row && column) active.current = { id: row.id, key: column.key }; }}
          onCellCopy={({ row, column }, event) => { event.preventDefault(); const value = asCell(row[column.key]); event.clipboardData.setData("text/plain", /^[=+\-@\t\r\n]/.test(value) ? `'${value}` : value); }}
          onRowsChange={(next, data) => change(data.indexes.map(index => ({ id: next[index].id, fields: { [data.column.key]: next[index][data.column.key] } })))} />
      </div>
      <p className="ot-help">{rows.length} {" "}<Tx k={"shown · <0/> total. Select a cell, press Enter to edit, Tab to move, Escape to cancel an edit. Paste uses the visible row order. Names and codes stay visible when scrolling."} c={[baseRows.length + added.length]} /></p>
    </>}
    <footer><span aria-live="polite">{changedCells} {" "}<Tx k={"/ 500 draft cells in <0/> rows"} c={[changes.length]} /></span><div>{review ? <button className="ot-btn ot-btn-primary" disabled={busy || !!review.row_errors.length || !!sourceErrors.length} onClick={apply}>{busy ? tx("Applying…") : tx("Apply reviewed changes")}</button>
      : <button className="ot-btn ot-btn-primary" disabled={busy || !changedCells || changedCells > GRID_CELL_LIMIT || !!sourceErrors.length} onClick={preview}>{busy ? tx("Checking…") : tx("Review changes")}</button>}</div></footer>
  </section></div>;
}
