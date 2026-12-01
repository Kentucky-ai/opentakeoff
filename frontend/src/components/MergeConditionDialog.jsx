// Merge a condition into another — every takeoff moves, the source goes, one undo brings it all back.
// The plan (what moves, which rows come along) is lib/conditionMerge.js; this only asks which condition.
import { useEffect, useMemo, useState } from "react";
import { describeMerge, mergeTargets, planConditionMerge } from "../lib/conditionMerge.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function MergeConditionDialog({ cond, conditions, shapes, onMerge, onClose }) {
  const targets = useMemo(() => mergeTargets(conditions, cond.id), [conditions, cond.id]);
  const [targetId, setTargetId] = useState("");
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);
  const plan = useMemo(() => (targetId ? planConditionMerge({ conditions, shapes }, [cond.id], targetId) : null), [conditions, shapes, cond.id, targetId]);
  const ok = !!plan?.ok;
  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }} className="ot-overlay" style={{ zIndex: 60 }}>
      <div role="dialog" aria-label={tx("Merge this condition into another")} className="ot-dialog" style={{ width: 440, maxHeight: "80vh", display: "flex", flexDirection: "column" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "14px 14px 12px 18px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-body)", fontSize: 15, fontWeight: 600 }}><Tx k={"Merge <0/> into…"} c={[cond.finish_tag]} /></strong>
          <button type="button" onClick={onClose} aria-label={tx("Close")} className="ot-icon-btn" style={{ width: 28, height: 28, fontSize: 18, lineHeight: 1 }}>×</button>
        </div>
        <div style={{ padding: "14px 18px 4px", display: "flex", flexDirection: "column", gap: 6 }}>
          <span className="cv-dlg-label">{tx("Keep this condition")}</span>
          {targets.length === 0
            ? <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>{tx("No other condition measures the same way as")}{" "}{cond.finish_tag}.</div>
            : (
              <select aria-label={tx("Condition to merge into")} className="ot-input" value={targetId} onChange={(e) => setTargetId(e.target.value)} style={{ minHeight: 36, padding: "6px 10px", fontSize: 13 }}>
                <option value="">{tx("Choose a condition…")}</option>
                {targets.map((t) => <option key={t.id} value={t.id}>{t.finish_tag}</option>)}
              </select>
            )}
          <div style={{ fontSize: 12, color: "var(--ink-muted)", minHeight: 36, lineHeight: 1.5 }} data-testid="merge-preview">
            {plan ? describeMerge(plan) : tx("Every takeoff of this condition moves to the one you pick, and this condition is removed. Undo puts it all back.")}
          </div>
        </div>
        <div className="ot-dialog-foot" style={{ marginTop: 10 }}>
          <button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn ot-btn-primary" disabled={!ok} onClick={() => ok && onMerge([cond.id], targetId)}>{tx("Merge")}</button>
        </div>
      </div>
    </div>
  );
}
