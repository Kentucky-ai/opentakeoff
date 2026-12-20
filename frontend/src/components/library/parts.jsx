// Small shared pieces of the Library sections: a modal sheet, a facet menu (multi-select popover), a section header
// ruled like a drawing's section title, and the empty state on the drafting grid.
import { useEffect, useId, useRef, useState } from "react";
import DraftingGrid from "../set/DraftingGrid.jsx";
import { tx } from "../../i18n/index.js";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** A modal sheet: 10 px radius, ruled head and foot, focus moves in and is kept inside, Esc closes. */
export function Sheet({ title, eyebrow, onClose, footer, children, width = 760, busy = false, label }) {
  const ref = useRef(null);
  const uid = useId();
  useEffect(() => {
    const opener = document.activeElement;
    (ref.current?.querySelector("[data-autofocus]") || ref.current)?.focus({ preventScroll: true });
    return () => { if (opener?.isConnected && typeof opener.focus === "function") opener.focus({ preventScroll: true }); };
  }, []);
  const keys = (e) => {
    if (e.key === "Escape" && !busy) { e.stopPropagation(); e.preventDefault(); onClose?.(); return; }
    if (e.key !== "Tab") return;
    const list = [...ref.current.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null);
    if (!list.length) return;
    const first = list[0], last = list.at(-1);
    if (e.shiftKey && (document.activeElement === first || document.activeElement === ref.current)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  return (
    <div className="lib-sheet-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose?.(); }}>
      <div ref={ref} className="lib-sheet" role="dialog" aria-modal="true" aria-labelledby={label ? undefined : `${uid}-t`} aria-label={label}
        tabIndex={-1} style={{ "--lib-sheet-w": `${width}px` }} onKeyDown={keys}>
        <header className="lib-sheet-head">
          <div>{eyebrow && <div className="set-label">{eyebrow}</div>}<h2 id={`${uid}-t`}>{title}</h2></div>
          <button type="button" className="set-insp-close" aria-label={tx("Close")} onClick={onClose} disabled={busy}>×</button>
        </header>
        <div className="lib-sheet-body">{children}</div>
        {footer && <footer className="lib-sheet-foot">{footer}</footer>}
      </div>
    </div>
  );
}

/** A facet as a button that opens a checkbox list. values: [[value, count]]; picked: Set. Keyboard: the button opens it,
 *  focus moves in, ↑/↓ move, Space toggles, Esc closes and returns focus. */
export function FacetMenu({ label, values, picked, onChange, format = (v) => v || tx("None") }) {
  const [open, setOpen] = useState(false);
  const btn = useRef(null), pop = useRef(null);
  const uid = useId();
  useEffect(() => {
    if (!open) return undefined;
    pop.current?.querySelector("input")?.focus();
    const away = (e) => { if (!pop.current?.contains(e.target) && !btn.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const keys = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(false); btn.current?.focus(); return; }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const list = [...pop.current.querySelectorAll("input")];
    const at = list.indexOf(document.activeElement);
    const next = (at + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length;
    e.preventDefault(); list[next]?.focus();
  };
  const n = picked?.size || 0;
  if (!values?.length) return null;
  return (
    <span className="lib-facet">
      <button ref={btn} type="button" className="lib-facet-btn" aria-expanded={open} aria-controls={`${uid}-pop`} data-on={n ? "" : undefined}
        onClick={() => setOpen(!open)}>
        {label}{n ? <span className="lib-facet-n">{n}</span> : null}
        <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><path d="M2 3.5l3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.3" /></svg>
      </button>
      {open && (
        <div ref={pop} id={`${uid}-pop`} className="lib-facet-pop" role="group" aria-label={label} onKeyDown={keys}>
          {values.map(([value, count]) => (
            <label key={value || "∅"} className="lib-facet-opt">
              <input type="checkbox" checked={picked?.has(value) || false}
                onChange={(e) => { const next = new Set(picked || []); if (e.target.checked) next.add(value); else next.delete(value); onChange(next); }} />
              <span className="lib-facet-v">{format(value)}</span><span className="lib-facet-c">{count}</span>
            </label>
          ))}
          {n > 0 && <button type="button" className="lib-facet-clear" onClick={() => { onChange(new Set()); setOpen(false); btn.current?.focus(); }}>{tx("Clear")}{" "}{label.toLowerCase()}</button>}
        </div>
      )}
    </span>
  );
}

/** The section's head: a numbered, ruled title, one line of what it is, and the section's actions on the right. */
export function SectionHead({ number, title, lead, children }) {
  return (
    <header className="lib-sec-head">
      <div className="lib-sec-titles">
        <h1 className="lib-sec-title">{number && <span className="lib-sec-no">{number}</span>}{title}</h1>
        {lead && <p className="lib-sec-lead">{lead}</p>}
      </div>
      {children && <div className="lib-sec-actions">{children}</div>}
    </header>
  );
}

/** An empty section on the drafting grid: what goes here, and the one thing to do next. */
export function EmptySheet({ title, children, actions }) {
  return (
    <DraftingGrid framed className="lib-empty-sheet">
      {/* a fine plan-style line drawing: two rooms, a door swing and a dimension line */}
      <svg className="lib-empty-art" viewBox="0 0 120 72" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="1.5">
        <path d="M8 10h104v46H8z" /><path d="M64 10v18M64 40v16" /><path d="M64 28a12 12 0 0 1 12 12" strokeDasharray="2 3" /><path d="M64 40h12" />
        <path d="M8 64h104M8 61v6M112 61v6" /><path d="M30 10v-4M30 6h10" />
      </svg>
      <h2>{title}</h2>
      <p>{children}</p>
      {actions && <div className="lib-empty-actions">{actions}</div>}
    </DraftingGrid>
  );
}

/** A row of skeleton bars shaped like a set-table, so nothing jumps when the data arrives. */
export function TableSkeleton({ rows = 8, label = "Loading" }) {
  return (
    <div className="lib-skel" role="status" aria-label={label}>
      <div className="lib-skel-head" />
      {Array.from({ length: rows }, (_, i) => <div key={i} className="lib-skel-row" style={{ opacity: 1 - i * 0.08 }} />)}
    </div>
  );
}
