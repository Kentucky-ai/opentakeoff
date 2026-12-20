// Docked ↔ floating for a side panel (lib/floatPanel.js). Hold the header and drag: off the side it floats; while
// floating, the same drag moves it, and releasing it at the right edge docks it again (a ghost of the docked panel
// shows where it will land). Any edge or corner resizes a floating window; double-clicking its title bar collapses it
// to the bar and back. Only one panel docks at a time (lib/rightDock.js): docking this one floats the other; opening it
// while the other is docked opens it floating. Saved per person on this browser; a Float / Dock button does the same
// from the keyboard.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { closeOther } from "../lib/rightDock.js";
import { clampFloat, defaultFloat, inDockZone, resizeRect, screenBottom, screenTop, shouldUndock, TITLE_H, undockRect } from "../lib/floatPanel.js";

const INTERACTIVE = "button, a, input, select, textarea, [role=separator], [role=menu], [contenteditable], .ot-win-edge";
const Z = { assistant: 902, schedules: 901 };   // fixed: no bring-to-front stacking (owner, October 26)

export function savedFloating(key, fallback = false) {
  const saved = load(key);
  return saved ? !!saved.floating : fallback;
}

function load(key) {
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; }
}
const store = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode: session only */ } };

// defaultFloating / defaultRect: where a panel starts before the person has placed it (the canvas opens Schedules and
// the Assistant floating over the drawing, positioned from the drawing area at the moment they open).
export function useFloatPanel(key, { enabled = true, name = "", open = true, defaultFloating = false, defaultRect = null } = {}) {
  const fresh = () => ({ floating: !!defaultFloating, rect: null, minimized: false });
  const [state, setState] = useState(() => load(key) || fresh());
  const [dragging, setDragging] = useState(false);
  const [nearDock, setNearDock] = useState(false);
  const drag = useRef(null);
  const panelRef = useRef(null);
  const stateRef = useRef(state);
  stateRef.current = state;
  const save = useCallback((next) => { setState(next); store(key, next); }, [key]);
  useEffect(() => { setState(load(key) || fresh()); }, [key]);   // eslint-disable-line react-hooks/exhaustive-deps
  // one right panel at a time (lib/rightDock.js): opening this one closes the other, docked or floating. It never
  // pops this one out to float on its own; only the person's drag does that.
  const wasOpen = useRef(false);
  useLayoutEffect(() => {
    if (name && open && !wasOpen.current) closeOther(name);
    wasOpen.current = open;
  }, [name, open]);
  // a window resize keeps a floating panel reachable
  useEffect(() => {
    if (!state.floating) return undefined;
    const fit = () => setState((s) => (s.floating && s.rect ? { ...s, rect: clampFloat(s.rect, window.innerWidth, window.innerHeight, screenTop(), screenBottom()) } : s));
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [state.floating]);
  const floating = enabled && state.floating;
  const minimized = floating && !!state.minimized;
  // a saved place is clamped as it is restored: under the toolbar, on screen
  const rect = floating ? clampFloat(state.rect || defaultRect?.() || defaultFloat(window.innerWidth, window.innerHeight), window.innerWidth, window.innerHeight, screenTop(), screenBottom()) : null;

  const dock = (next) => save(next);

  const follow = (move, done) => {
    const up = (ev) => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); window.removeEventListener("pointercancel", up);
      document.body.classList.remove("ot-float-dragging");
      done(ev);
    };
    document.body.classList.add("ot-float-dragging");
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up); window.addEventListener("pointercancel", up);
  };

  const onHeaderPointerDown = (e) => {
    if (!enabled || e.button !== 0 || e.target.closest(INTERACTIVE)) return;
    const box = panelRef.current?.getBoundingClientRect();
    if (!box) return;
    e.preventDefault();
    drag.current = { start: { x: e.clientX, y: e.clientY }, grab: { x: e.clientX, y: e.clientY },
      panel: { x: box.left, y: box.top, w: box.width, h: box.height }, floating, origin: rect, moved: false };
    follow((ev) => {
      const d = drag.current;
      if (!d) return;
      const p = { x: ev.clientX, y: ev.clientY };
      if (!d.floating) {
        if (!shouldUndock(d.start, p)) return;
        d.floating = true;
        d.origin = clampFloat(undockRect(d.panel, d.grab, p, window.innerWidth, window.innerHeight), window.innerWidth, window.innerHeight, screenTop(), screenBottom());
        d.start = p;
        setDragging(true);
        save({ floating: true, rect: d.origin, minimized: false });
        return;
      }
      d.moved = true;
      setDragging(true);
      setNearDock(inDockZone(p.x, window.innerWidth));
      const next = clampFloat({ ...d.origin, x: d.origin.x + p.x - d.start.x, y: d.origin.y + p.y - d.start.y }, window.innerWidth, window.innerHeight, screenTop(), screenBottom());
      setState((s) => ({ ...s, floating: true, rect: next }));
    }, (ev) => {
      const d = drag.current;
      drag.current = null;
      setDragging(false); setNearDock(false);
      if (!d || !d.floating) return;
      if (d.moved && inDockZone(ev.clientX, window.innerWidth)) { dock({ ...stateRef.current, floating: false, minimized: false }); return; }
      store(key, stateRef.current);
    });
  };

  // any edge or corner of a floating window resizes it
  const onEdgePointerDown = (edge) => (e) => {
    if (!floating || minimized || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    const start = { x: e.clientX, y: e.clientY, r: rect };
    follow((ev) => setState((s) => ({ ...s, rect: resizeRect(start.r, edge, ev.clientX - start.x, ev.clientY - start.y, window.innerWidth, window.innerHeight, screenTop()) })),
      () => store(key, stateRef.current));
  };

  const toggle = () => (floating ? dock({ ...state, floating: false, minimized: false }) : save
({ floating: true, rect: state.rect || defaultRect?.() || defaultFloat(window.innerWidth, window.innerHeight), minimized: false }));
  const toggleMinimized = () => { if (floating) save({ ...state, minimized: !state.minimized }); };
  const onHeaderDoubleClick = (e) => { if (floating && !e.target.closest(INTERACTIVE)) toggleMinimized(); };
  const style = floating ? { position: "fixed", left: rect.x, top: rect.y, width: rect.w, height: minimized ? TITLE_H : rect.h, zIndex: Z[name] || 900 } : null;
  const windowProps = floating ? { "data-floating": true, "data-minimized": minimized || undefined, "data-dragging": dragging || undefined } : {};
  return { floating, minimized, rect, style, dragging, nearDock, panelRef, windowProps, onHeaderPointerDown, onHeaderDoubleClick,
    onEdgePointerDown, toggle, toggleMinimized };
}

// The eight invisible resize handles of a floating window.
export function ResizeEdges({ float }) {
  if (!float.floating || float.minimized) return null;
  return ["n", "s", "e", "w", "ne", "nw", "se", "sw"].map((edge) => (
    <div key={edge} className={`ot-win-edge ot-win-edge-${edge}`} aria-hidden="true" onPointerDown={float.onEdgePointerDown(edge)} />
  ));
}

// While a floating window is dragged: a slim line at the right edge that lights up when releasing would dock.
export function DockGhost({ float }) {
  if (!float.floating || !float.dragging) return null;
  return <div className="ot-dock-ghost" data-near={float.nearDock || undefined} aria-hidden="true" />;
}

// The six-dot grip that marks a header as draggable.
export function Grip() {
  return (
    <svg className="ot-grip" width="10" height="16" viewBox="0 0 10 16" aria-hidden="true">
      {[3, 8, 13].flatMap((y) => [2.5, 7.5].map((x) => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.3" fill="currentColor" />))}
    </svg>
  );
}

export function FloatIcon({ floating }) {
  return floating
    ? <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="2" /><path d="M10 2.5v11" /></svg>
    : <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><rect x="1.5" y="4.5" width="10" height="9" rx="2" /><path d="M5 2.5h7.5a2 2 0 0 1 2 2V11" /></svg>;
}

export function MoreIcon() {
  return <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">{[3.5, 8, 12.5].map((x) => <circle key={x} cx={x} cy="8" r="1.4" fill="currentColor" />)}</svg>;
}

// A small ⋯ menu for a panel header: closes on outside click or Escape.
export function useMenu() {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !ref.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close); document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  return { open, setOpen, ref };
}
