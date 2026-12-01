// Stale numeric edits that saved over a teammate's change (backend collab/edit_flags.py, lib/editFlags.js): a calm
// review card per flag — "Dana changed quantity on Corridor GWB 4,210 → 4,480 while you edited · Yours, 4,500, was
// saved" — with Keep mine / Use Dana's (where the page can put the value back) / Dismiss. At most three show;
// the rest wait behind "+n more" so the tray never grows without bound.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import { flagText, foldFlagOps, keepLabel, orderFlags, putBackEdit, putBackLabel } from "../lib/editFlags.js";
import "../styles/coordination.css";
import { tx } from "../i18n/index.js";

export function useEditFlags(projectId, syncOrRef, enabled) {
  const [flags, setFlags] = useState([]);
  const load = useCallback(() => api.editFlags(projectId).then((r) => setFlags(r.flags || [])).catch(() => {}), [projectId]);
  useEffect(() => {
    setFlags([]);
    if (!enabled || !projectId) return undefined;
    let off = false, unsub = null, retry = 0;
    const attach = () => {
      const sync = syncOrRef?.current !== undefined ? syncOrRef.current : syncOrRef;
      if (!sync?.subscribe) { if (!off) retry = setTimeout(attach, 800); return; }
      unsub = sync.subscribe("edit_flag", (ops) => { if (!off) setFlags((list) => foldFlagOps(list, ops)); });
    };
    attach(); load();
    return () => { off = true; clearTimeout(retry); unsub?.(); };
  }, [projectId, syncOrRef, enabled, load]);
  return { flags, setFlags, reload: load };
}

export default function EditFlagsTray({ projectId, flags, setFlags, me, onPutBack, placement = "inline" }) {
  const [all, setAll] = useState(false);
  const open = orderFlags(flags, me);
  if (!open.length) return null;
  const shown = all ? open : open.slice(0, 3);
  // a scope quantity goes back through its own route here; anything else is the page's to put back (onPutBack)
  const putBack = (edit) => (edit.target === "scope_measure" ? api.setScopeMeasure(projectId, edit.id, edit.fields) : onPutBack(edit));
  const resolve = (flag, resolution) => api.resolveEditFlag(projectId, flag.id, resolution)
    .then((done) => setFlags((list) => list.map((f) => (f.id === flag.id ? { ...f, ...done } : f))))
    .catch((error) => toast.warn(error?.message || tx("That didn't save.")));
  return (
    <section className="cx-flags" data-placement={placement} aria-label={tx("Edit conflicts to review")} data-edit-flags>
      <header><Icon name="warning" size={14} /><b>{open.length === 1 ? tx("An edit crossed a teammate's change") : tx("{{length}} edits crossed a teammate's change", { length: open.length })}</b>
        <span className="cx-muted">{tx("Both values are in the history. Pick which stands.")}</span></header>
      {shown.map((flag) => {
        const text = flagText(flag, me);
        const theirsWho = flag.theirs_by_id && flag.theirs_by_id === me ? "your" : `${String(flag.theirs_by || "").split(/\s+/)[0] || "their"}'s`;
        return (
          <article key={flag.id} className="cx-flag" data-mine={text.mine || undefined}>
            <p className="cx-flag-head">{text.headline}</p>
            <p className="cx-muted">{text.detail}</p>
            <div className="cx-flag-actions">
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => resolve(flag, "keep")}>{keepLabel(flag)}</button>
              {putBackEdit(flag) && (onPutBack || putBackEdit(flag).target === "scope_measure") && <button type="button" className="ot-btn ot-btn-sm" onClick={() => Promise.resolve(putBack(putBackEdit(flag)))
                .then(() => resolve(flag, "theirs")).catch((error) => toast.warn(error?.message || tx("That didn't save.")))}>{tx("Put back")}{" "}{theirsWho} {putBackLabel(flag)}</button>}
            </div>
          </article>
        );
      })}
      {open.length > 3 && <button type="button" className="cx-link" onClick={() => setAll((v) => !v)}>{all ? tx("Show fewer") : tx("+{{v1}} more", { v1: open.length - 3 })}</button>}
    </section>
  );
}
