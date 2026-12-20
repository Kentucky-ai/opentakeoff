// "You already have this set in <project>": shown before a new project is made from plans that another project already
// holds (lib/sameSet.js findSameSet; retest G3). Open it, or make a copy anyway; Esc or Cancel does neither.
import { useEffect, useRef } from "react";
import { tx } from "../i18n/index.js";

export default function SameSetOffer({ project, onOpen, onCopy, onClose }) {
  const ref = useRef(null);
  useEffect(() => { ref.current?.querySelector("button[data-open]")?.focus(); }, []);
  if (!project) return null;
  return (
    <div className="ot-overlay" role="presentation" style={{ zIndex: 70 }} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <section ref={ref} role="dialog" aria-modal="true" aria-labelledby="same-set-title" className="ot-dialog" data-testid="same-set-offer"
        style={{ width: "min(440px, 92vw)" }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
        <h2 id="same-set-title" style={{ margin: 0, fontSize: 16 }}>{tx("You already have this set in {{project}}", { project: project.name || tx("another project") })}</h2>
        <p className="ot-help" style={{ margin: "var(--sp-2) 0 var(--sp-3)" }}>{tx("The same plan files are in that project. Open it to keep working there, or make a copy as a new project.")}</p>
        <div style={{ display: "flex", gap: "var(--sp-2)", justifyContent: "flex-end", flexWrap: "wrap" }}>
          <button type="button" className="ot-btn ot-btn-ghost" onClick={onClose}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn" data-copy onClick={onCopy}>{tx("Make a copy")}</button>
          <button type="button" className="ot-btn ot-btn-primary" data-open onClick={onOpen}>{tx("Open it")}</button>
        </div>
      </section>
    </div>
  );
}
