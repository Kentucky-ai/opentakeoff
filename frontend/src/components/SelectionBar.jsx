// A selection's actions, on right-click (owner, 2026-10-30): clicking a shape only selects it — the bar that floated over
// every selection is gone. The same actions sit in the top bar's ⋯ → Edit with their shortcuts; this menu opens at the
// pointer, in the canvas glass, and closes on a pick, Esc or a click elsewhere.
import { useEffect, useRef } from "react";
import { Icon } from "../brand/icons.jsx";
import { platformShortcut } from "../lib/canvasFeedback.js";
import { tx } from "../i18n/index.js";

export default function SelectionMenu({ at, count, what, readOnly = false, onClose, onCopy = null, onCut = null, onPaste = null, onPlaceClip = null, onPlaceCopies, onRepeat, onFlip, onRotate = null, onTidy, onDuplicate, onDelete, onFlag = null }) {
  const ref = useRef(null);
  useEffect(() => {
    const down = (e) => { if (!ref.current?.contains(e.target)) onClose(); };
    const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("pointerdown", down, true);
    window.addEventListener("keydown", key, true);
    ref.current?.querySelector("button")?.focus({ preventScroll: true });
    return () => { document.removeEventListener("pointerdown", down, true); window.removeEventListener("keydown", key, true); };
  }, [onClose]);
  if (!at || (!count && !onPaste)) return null;
  const item = (icon, label, key, fn, danger) => (
    <button type="button" role="menuitem" className="cv-menu-item" data-danger={danger || undefined} onClick={() => { onClose(); fn(); }}>
      <span className="cv-menu-lead" aria-hidden="true"><Icon name={icon} size={16} /></span>
      <span className="cv-menu-label">{label}</span>
      {key && <span className="ot-kbd" aria-hidden="true">{platformShortcut(key)}</span>}
    </button>
  );
  return (
    <div ref={ref} role="menu" aria-label={tx("Selection: {{what}}", { what })} className="cv-selmenu" data-tool-menu data-rail-flyout
      style={{ left: at.left, top: at.top }} onPointerDown={(e) => e.stopPropagation()}>
      <div className="cv-menu-section">{what}</div>
      {/* a reviewer flags a measurement for a teammate (quantity QA) — open to every seat that can comment, read-only or not */}
      {count === 1 && onFlag && <>
        {item("flag", tx("Flag for review…"), "", onFlag)}
        {!readOnly && <div className="cv-menu-divider" role="separator" />}
      </>}
      {!readOnly && !count && <>
        {item("paste", "Paste", "⌘V", onPaste)}
        {onPlaceClip && item("paste", tx("Place copies…"), "⇧⌘V", onPlaceClip)}
      </>}
      {!readOnly && count > 0 && <>
        {onCopy && item("copy", tx("Copy"), "⌘C", onCopy)}
        {onCut && item("scissors", tx("Cut"), "⌘X", onCut)}
        {item("duplicate", "Duplicate", "⌘D", onDuplicate)}
        {item("paste", tx("Place copies…"), "", onPlaceCopies)}
        {count === 1 && onRepeat && item("area", tx("Another like this"), "T", onRepeat)}
        <div className="cv-menu-divider" role="separator" />
        {onRotate && item("redo", tx("Rotate 90°"), "", () => onRotate(1))}
        {item("flipH", tx("Flip horizontal"), "⇧H", () => onFlip("h"))}
        {item("flipV", tx("Flip vertical"), "⇧V", () => onFlip("v"))}
        {item("snap", tx("Tidy outline"), "", onTidy)}
        <div className="cv-menu-divider" role="separator" />
        {item("trash", "Delete", "⌫", onDelete, true)}
      </>}
    </div>
  );
}
