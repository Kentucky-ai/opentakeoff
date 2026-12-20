// The project's name as a plain field in the project panel and the project's Settings (live test 2026-12: the name was
// not editable there — the rename pencil only showed on hover). Typed in the panel's own input, saved as you leave the
// box or press Enter (as Client / GC is); Escape puts the saved name back. An empty or unchanged name saves nothing.
// `onRename(next)` returns a promise (PATCH /projects/{id}); its error is said under the field and the text stays.
import { useEffect, useState } from "react";
import { tx } from "../../i18n/index.js";

/** The name to save for a typed draft, or null when nothing should be sent (empty, or the same as now). */
export function nameToSave(draft, current) {
  const next = String(draft ?? "").replace(/\s+/g, " ").trim().slice(0, 200);
  return next && next !== String(current ?? "").trim() ? next : null;
}

export default function ProjectNameField({ id, name, onRename, disabled = false, className = "pp-field", badge = null }) {
  const [draft, setDraft] = useState(name || "");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setDraft(name || ""); setErr(""); }, [name]);
  const save = async () => {
    const next = nameToSave(draft, name);
    if (!next) { setDraft(name || ""); setErr(""); return; }
    if (busy || !onRename) return;
    setBusy(true);
    try { await onRename(next); setErr(""); }
    catch (e) { setErr(e?.message || tx("Could not rename.")); }
    setBusy(false);
  };
  return (
    <div className={className}><label htmlFor={id}>{tx("Project name")}{badge}</label>
      <input id={id} className="ot-input ot-input-sm" value={draft} maxLength={200} autoComplete="off" disabled={disabled || !onRename || busy}
        aria-invalid={err ? "true" : undefined} aria-describedby={err ? `${id}-err` : undefined}
        onChange={(e) => setDraft(e.target.value)} onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
          else if (e.key === "Escape" && draft !== (name || "")) { e.preventDefault(); e.stopPropagation(); setDraft(name || ""); setErr(""); }
        }} />
      {err && <small id={`${id}-err`} role="alert" className="inline-name-err">{err}</small>}
    </div>
  );
}
