import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

// The rarely used scale methods behind one small button beside the sheet scale: regional scales
// (a detail drawn at its own scale on the same sheet) and horizontal & vertical scales (a scan
// stretched unevenly). A dot on the button means the open sheet uses one of them.
export default function ScaleExtras({ inUse = false, children }) {
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(null);
  const root = useRef(null), pop = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (!root.current?.contains(e.target) && !pop.current?.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown); document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return <span ref={root} style={{ position: "relative", display: "inline-flex" }}>
    <button type="button" className="cv-icon-btn" aria-expanded={open} aria-label={tx("Regional scales")}
      title={tx("Regional scales — a detail on this sheet drawn at its own scale{{v1}}", { v1: inUse ? " " + tx("(in use on this sheet)") : "" })}
      onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt({ top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) }); setOpen((v) => !v); }}
      style={{ position: "relative", width: 28, height: 28, border: "1px solid var(--ink-faint)", color: inUse ? "var(--cobalt)" : "var(--ink)" }}>
      <Icon name="regionScale" size={16} />
      {inUse && <span aria-hidden="true" style={{ position: "absolute", top: 3, right: 3, width: 6, height: 6, borderRadius: 3, background: "var(--cobalt)" }} />}
    </button>
    {/* portaled + fixed: the canvas top bar scrolls sideways and would clip an absolute popover */}
    {open && at && createPortal(<div ref={pop} role="dialog" aria-label={tx("Regional scales")} className="cv-scale-extras"
      style={{ position: "fixed", top: at.top, right: at.right, zIndex: 100, width: "min(440px, calc(100vw - 16px))", maxHeight: "70vh", overflow: "auto",
        background: "var(--paper-bright)", color: "var(--ink)", border: "1px solid var(--ink-faint)", borderRadius: "var(--cv-r-lg, 0)", boxShadow: "var(--shadow-pop)", padding: "6px 14px 10px" }}>
      {children}
    </div>, document.body)}
  </span>;
}
