// A sheet's title in the Documents sheet list: the title read, or for a sheet whose title was not read (the Plan Indexer's
// title_note) an inline "Add a title" field. The title is saved in the project's own sheet names (PUT canvas/sheet-name,
// the record Rename and the canvas's "Name it" share), stays beside the sheet number, and can be edited or cleared.
import { useState } from "react";
import { api } from "../api.js";
import { sheetTitleCell } from "../lib/sheetNames.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

export default function SheetTitle({ projectId, sheet, canEdit = false, given = null, onSaved = null }) {
  const cell = sheetTitleCell(sheet, given);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    const next = draft.trim();
    if (next === cell.title) { setEditing(false); return; }
    setBusy(true);
    try {
      const r = await api.renameSheet(projectId, sheet.sheet_id, next);
      onSaved?.(sheet.sheet_id, r?.name ?? next);
      setEditing(false); setErr("");
    } catch (e) { setErr(e?.message || tx("Could not save the title.")); } finally { setBusy(false); }
  }
  if (editing) {
    return (
      <span className="sheet-title-edit">
        <input className="ot-input ot-input-sm" autoFocus value={draft} maxLength={200} disabled={busy}
          aria-label={tx("Title of sheet {{v1}}", { v1: cell.number || `page ${sheet.page}` })} placeholder={tx("Add a title")}
          onChange={(e) => setDraft(e.target.value)} onBlur={save}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } else if (e.key === "Escape") { e.preventDefault(); setEditing(false); setErr(""); } }} />
        {err && <span role="alert" className="inline-name-err">{err}</span>}
      </span>);
  }
  const open = () => { setDraft(cell.title); setErr(""); setEditing(true); };
  if (cell.title) {
    return (
      <span className="sheet-title" data-title-added={cell.added ? "" : undefined}>
        {cell.title}
        {cell.added && canEdit && <button type="button" className="ot-icon-btn" title={tx("Edit this title")} aria-label={tx("Edit the title of {{number}}", { number: cell.number })} onClick={open}><Icon name="edit" size={12} /></button>}
      </span>);
  }
  if (cell.addTitle && canEdit) {
    return <button type="button" className="ot-link sheet-title-add" title={cell.note || undefined} onClick={open}>{tx("Add a title")}</button>;
  }
  return <span className="is-faint" title={cell.note || undefined}>{cell.addTitle ? tx("Title not read") : tx("Untitled")}</span>;
}
