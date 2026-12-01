import { useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

// The toolbar scrolls on small screens. Menus live outside that clipping box.
export default function ToolbarMenu({ label, children, width = 420 }) {
  const [open, setOpen] = useState(false);
  const trigger = useRef(null), panel = useRef(null);
  const id = useId();
  useLayoutEffect(() => {
    if (!open) return;
    const position = () => {
      const rect = trigger.current.getBoundingClientRect();
      const menu = panel.current;
      const w = Math.min(width, window.innerWidth - 16);
      Object.assign(menu.style, { width: `${w}px`, left: `${Math.max(8, Math.min(rect.left, window.innerWidth - w - 8))}px`,
        top: `${Math.min(rect.bottom + 4, window.innerHeight - 48)}px`,
        maxHeight: `${Math.max(32, window.innerHeight - rect.bottom - 12)}px` });
    };
    const dismiss = event => {
      if (!trigger.current.contains(event.target) && !panel.current.contains(event.target)) setOpen(false);
    };
    const escape = event => { if (event.key === "Escape") { setOpen(false); trigger.current.querySelector("summary").focus(); } };
    position();
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", escape);
    };
  }, [open, width]);
  return <details ref={trigger} className="spline-draft-menu" open={open} style={{ position: "relative", flexShrink: 0 }}>
    <summary aria-expanded={open} aria-controls={id} onClick={event => { event.preventDefault(); setOpen(value => !value); }}
      style={{ cursor: "pointer", fontSize: 12, whiteSpace: "nowrap" }}>{label}</summary>
    {open && createPortal(<section id={id} ref={panel} aria-label={`${label} menu`} className="spline-toolbar-menu"
      style={{ position: "fixed", zIndex: 1000, boxSizing: "border-box", overflow: "auto", padding: 12,
        fontSize: 12, background: "var(--paper-bright)", color: "var(--ink)",
        border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-pop)" }}>{children}</section>, document.body)}
  </details>;
}
