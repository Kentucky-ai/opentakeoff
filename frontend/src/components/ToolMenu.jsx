// ToolMenu — brand dropdown for the takeoff toolbar (and tab overflow).
// Armed-state switcher: the trigger face can show the currently armed
// tool while the panel switches it. Square corners, paper/ink/cobalt tokens.
//
// Beyond plain action items it also serves richer toolbar chips:
// `faceStyle`/`menuStyle` restyle the trigger and panel (scale chip), items may
// be `{ section }`, `"divider"`, `{ note }` (muted footnote), `{ custom }`
// (arbitrary row, e.g. a slider — interacting inside it never closes the
// menu), and `{ checked, stayOpen }` checkable items that flip in place. An
// item may carry `onHover(bool)` to preview its effect while pointed at (e.g.
// the scale menu's plan-says item showing the calibrated guide bar on the
// sheet behind the open menu).
//
// Keyboard (UI rewrite 2026-10-30, audit #56): the standard menu pattern. Opening moves focus to the first item;
// ↓/↑ move, Home/End jump, Enter/Space choose, Escape closes and returns focus to the trigger, Tab closes. The
// trigger is a real menu button (aria-haspopup, aria-expanded) with an accessible name even when its face is a glyph
// (`label`, else the title's words before "—"). Checkable rows are menuitemcheckbox with aria-checked.
import React, { useEffect, useLayoutEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../brand/icons.jsx";
import { platformShortcut } from "../lib/canvasFeedback.js";
import { tx } from "../i18n/index.js";
import "./ToolMenu.css";

const MENU_W = 232;
const ITEM_SEL = '[role^="menuitem"]:not([disabled])';

// "More — setup, view prefs…" → "More". A face that is plain text names itself.
const nameFrom = (label, face, title) => label || (typeof face === "string" ? face : String(title || "").split(/\s+[—–-]\s+/)[0]) || "Menu";

export default function ToolMenu({ face, label = "", active = false, accent = "cobalt", title = "", items, onOpenChange, faceStyle, menuStyle, disabled = false, flyout: flyoutProp = null, faceClassName = "" }) {
  const [open, setOpen] = useState(false);
  const [flyAt, setFlyAt] = useState(null);   // {left, top} for flyout="right" — fixed, so ancestor overflow can't clip it (the rail)
  const rootRef = useRef(null), menuRef = useRef(null), triggerRef = useRef(null);
  const menuId = useId();
  const close = (refocus = true) => { setOpen(false); if (refocus) triggerRef.current?.focus({ preventScroll: true }); };

  useEffect(() => {
    if (!open) return;
    const onDown = (e) => { if (rootRef.current && !rootRef.current.contains(e.target) && !menuRef.current?.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("pointerdown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);

  // Notify strictly in open/close PAIRS: fire true only when opening, and repay
  // it in the cleanup — which also runs if the menu unmounts while open (e.g.
  // a re-render drops the menu mid-click). Calling onOpenChange(open)
  // unconditionally would fire a stray `false` on every closed-menu mount and
  // never fire the closing `false` on unmount, leaking menuDepthRef either way.
  useEffect(() => {
    if (!open) return;
    onOpenChange?.(true);
    return () => onOpenChange?.(false);
  }, [open, onOpenChange]);

  const accentColor = accent === "danger" ? "var(--c-danger)" : "var(--cobalt)";
  const menuW = (menuStyle && parseInt(menuStyle.minWidth, 10)) || MENU_W;
  useLayoutEffect(() => {
    if (!open) return;
    const position = () => {
      const root = rootRef.current, menu = menuRef.current;
      if (!root || !menu) return;
      if (disabled || root.closest('[inert]')) { setOpen(false); return; }
      const trigger = root.getBoundingClientRect(), bounds = menu.getBoundingClientRect();
      const pad = 8, width = window.innerWidth, height = window.innerHeight;
      // a menu in the canvas's vertical tool rail flies out of the rail itself: flush to its edge, level with the
      // tile, never over the tiles below it
      const rail = root.closest(".cv-float-tools .annotation-tool-row");
      const flyout = flyoutProp || (rail ? "right" : null);
      let left = rail ? rail.getBoundingClientRect().right + 6 : flyout === "right" ? trigger.right + 6 : trigger.left;
      if (left + bounds.width > width - pad) left = flyout === "right" ? trigger.left - bounds.width - 6 : trigger.right - bounds.width;
      let top = rail ? trigger.top - 6 : flyout === "right" ? trigger.top : trigger.bottom + 4;
      if (flyout !== "right" && top + bounds.height > height - pad && trigger.top - bounds.height - 4 >= pad) top = trigger.top - bounds.height - 4;
      // a rail flyout stays inside the drawing, above its bottom row of controls (label, dock, view bar): it starts
      // level with the rail's top and scrolls rather than hang over them
      let maxH = null;
      if (rail) {
        const area = root.closest(".cv-float-tools")?.parentElement?.getBoundingClientRect();
        const rr = rail.getBoundingClientRect();
        const ceil = area ? area.top + 8 : pad;
        const need = menu.scrollHeight;
        if (rr.width > rr.height) {
          // the bar runs along the bottom: the menu opens upward from it, its left edge at the tile
          maxH = Math.max(160, rr.top - 8 - ceil);
          top = Math.max(ceil, rr.top - 8 - Math.min(need, maxH));
          left = Math.max(pad, Math.min(trigger.left - 6, width - bounds.width - pad));
        } else {
          const floor = area ? area.bottom - 70 : height - pad;
          top = Math.max(ceil, Math.min(rr.top, floor - need));
          maxH = Math.max(160, floor - top);
        }
      }
      const next = { left: Math.max(pad, Math.min(left, width - bounds.width - pad)), top: rail ? top : Math.max(pad, Math.min(top, height - bounds.height - pad)), maxH };
      setFlyAt(old => old?.left === next.left && old?.top === next.top && old?.maxH === next.maxH ? old : next);
    };
    position();
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => { window.removeEventListener("resize", position); window.removeEventListener("scroll", position, true); };
  }, [open, disabled, flyoutProp, items]);
  // focus moves into the menu once it is placed (first enabled item, else the first focusable custom control)
  useEffect(() => {
    if (!open || !flyAt) return;
    const menu = menuRef.current;
    if (!menu || menu.contains(document.activeElement)) return;
    const first = menu.querySelector(ITEM_SEL) || menu.querySelector("input, select, button, textarea");
    first?.focus({ preventScroll: true });
  }, [open, flyAt]);
  // dark-glass flyout when the face sits in the canvas's floating tool rail (styles/canvas.css [data-rail-flyout])
  const [inRail, setInRail] = useState(false);
  useLayoutEffect(() => { if (open) setInRail(!!rootRef.current?.closest(".cv-float-tools")); }, [open]);
  const toggle = () => { if (!disabled) { setFlyAt(null); setOpen(v => !v); } };
  const onTriggerKey = (e) => {
    if (disabled) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setFlyAt(null); setOpen(true); }
  };
  const onMenuKey = (e) => {
    const menu = menuRef.current;
    if (!menu) return;
    if (e.key === "Tab") { setOpen(false); return; }
    // Escape is handled here too: the canvas's window-capture hotkeys can swallow it before the document listener
    if (e.key === "Escape") { e.stopPropagation(); close(); return; }
    // arrows inside a custom control (slider, select, text field) belong to that control
    if (e.target.closest?.("input, select, textarea")) return;
    const list = [...menu.querySelectorAll(ITEM_SEL)];
    if (!list.length) return;
    const i = list.indexOf(document.activeElement);
    const go = (n) => { e.preventDefault(); list[(n + list.length) % list.length].focus({ preventScroll: true }); };
    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i < 0 ? list.length - 1 : i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(list.length - 1);
  };
  const hasIcons = items.some((it) => it && it.icon);
  const name = nameFrom(label, face, title);

  return (
    <span ref={rootRef} style={{ position: "relative", display: "inline-flex" }}>
      <button ref={triggerRef} type="button" className={`cv-menu-face${faceClassName ? ` ${faceClassName}` : ""}`} onClick={toggle} onKeyDown={onTriggerKey}
        title={title} disabled={disabled} aria-label={name} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined} data-active={active || undefined}
        style={{
          display: "inline-flex", alignItems: "center", gap: 7, padding: "6px 10px", cursor: disabled ? "default" : "pointer",
          border: `1px solid ${active ? accentColor : "var(--ink-faint)"}`,
          background: active ? accentColor : (open ? "var(--paper-shadow)" : "transparent"),
          color: active ? "var(--paper-bright)" : "var(--ink)",
          opacity: disabled ? 0.38 : 1,
          fontFamily: "var(--f-body)", fontSize: "var(--fs-m)", fontWeight: 600, lineHeight: 1,
          ...faceStyle,
        }}>
        {face}
        <span aria-hidden="true" style={{ display: "inline-flex", opacity: 0.7 }}><Icon name="chevronDown" size={11} /></span>
      </button>
      {open && createPortal(
        <div ref={menuRef} id={menuId} data-tool-menu data-rail-flyout={inRail || undefined} role="menu" aria-label={name} onKeyDown={onMenuKey} style={{
          zIndex: 100, background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", color: "var(--ink)",
          borderRadius: 10, boxShadow: "var(--shadow-2)", padding: "4px 0",
          ...menuStyle,
          position: "fixed", left: flyAt?.left ?? 8, top: flyAt?.top ?? 8,
          minWidth: `min(${menuW}px, calc(100vw - 16px))`, maxWidth: "calc(100vw - 16px)", maxHeight: flyAt?.maxH ? `${flyAt.maxH}px` : "calc(100dvh - 16px)",
          overflowY: "auto", overflowX: "hidden", overscrollBehavior: "contain", visibility: flyAt ? "visible" : "hidden",
        }}>
          {items.map((it, i) => {
            if (it === "divider") return <div key={i} role="separator" className="cv-menu-divider" />;
            if (it.section) return <div key={i} role="presentation" className="cv-menu-section">{tx(it.section)}</div>;
            if (it.note) return <div key={i} role="note" className="cv-menu-note">{it.note}</div>;
            if (it.custom) return <div key={it.id || i} role="group" aria-label={it.label || undefined}>{it.custom}</div>;
            const dis = !!it.disabled;
            const checkable = "checked" in it;
            const fg = it.danger ? "var(--c-danger)" : "var(--ink)";
            // one layout for every row (styles/canvas.css .cv-menu-item): a lead column for the icon,
            // kept even on icon-less rows when the menu has icons so the labels line up; count,
            // shortcut and the check mark trail. Hover and keyboard focus share one state.
            return (
              <button key={it.id || i} type="button" className="cv-menu-item" data-active={it.active || undefined} disabled={dis} title={it.title || ""}
                role={checkable ? "menuitemcheckbox" : "menuitem"} aria-checked={checkable ? !!it.checked : undefined} tabIndex={-1}
                aria-label={typeof it.label === "string" ? `${it.label}${it.shortcut ? ` (${platformShortcut(it.shortcut)})` : ""}` : undefined}
                onClick={() => { if (!dis) { if (!it.stayOpen) close(false); it.onSelect?.(); } }}
                style={{ color: fg }}
                onMouseEnter={() => { if (!dis) it.onHover?.(true); }}
                onMouseLeave={() => { if (!dis) it.onHover?.(false); }}>
                {(it.icon || hasIcons) && <span className="cv-menu-lead" aria-hidden="true" style={{ color: it.tint || fg }}>{typeof it.icon === "string" ? <Icon name={it.icon} size={16} /> : it.icon}</span>}
                <span className="cv-menu-label">{it.label}</span>
                {it.count > 0 && <span className="cv-menu-count">{it.count}</span>}
                {it.shortcut && <span className="ot-kbd" aria-hidden="true" style={{ height: 18, minWidth: 18, fontSize: "var(--fs-xs)" }}>{platformShortcut(it.shortcut)}</span>}
                {checkable && <span className="cv-menu-check" aria-hidden="true" style={{ visibility: it.checked ? "visible" : "hidden" }}><Icon name="check" size={14} /></span>}
              </button>
            );
          })}
        </div>, document.body
      )}
    </span>
  );
}
