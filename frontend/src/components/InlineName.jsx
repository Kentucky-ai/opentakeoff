import { useEffect, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

// A name you can fix in place (sweep-04: a project could not be renamed). A small Rename button turns the name into a
// field: Enter or leaving it saves, Escape cancels, an empty name changes nothing. `onSave(next)` returns a promise;
// its error is said under the field and the name stays open to correct.
export default function InlineName({ value, onSave, label = "Rename", children, className = "" }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const field = useRef(null);
  useEffect(() => { if (editing) { field.current?.focus(); field.current?.select(); } }, [editing]);
  const open = (e) => { e?.preventDefault?.(); e?.stopPropagation?.(); setDraft(value); setErr(""); setEditing(true); };
  async function commit() {
    const next = draft.trim();
    if (busy) return;
    if (!next || next === value) { setEditing(false); setErr(""); return; }
    setBusy(true);
    try { await onSave(next); setEditing(false); setErr(""); }
    catch (e) { setErr(e?.message || tx("Could not rename.")); }
    setBusy(false);
  }
  if (editing) {
    return (
      <span className={`inline-name ${className}`} onClick={(e) => e.stopPropagation()}>
        <input ref={field} className="ot-input ot-input-sm inline-name-input" value={draft} maxLength={200} aria-label={label} disabled={busy}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } else if (e.key === "Escape") { e.preventDefault(); setEditing(false); setErr(""); } }}
          onBlur={commit} />
        {err && <span role="alert" className="inline-name-err">{err}</span>}
      </span>
    );
  }
  return (
    <span className={`inline-name ${className}`}>
      {children}
      <button type="button" className="ot-icon-btn inline-name-btn" onClick={open} title={label} aria-label={`${label} ${value}`}><Icon name="edit" size={14} /></button>
    </span>
  );
}
