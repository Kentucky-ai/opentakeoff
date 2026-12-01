// Drag a floating canvas control up or down — the open-source app's draggable side tabs and view controls
// (OpenTakeoff #647): a press that moves more than 4 px drags the control along the edge (a plain click still clicks),
// the place is kept per browser, clamped to the window (also on resize), double-click puts it back, and Alt+↑/↓ nudges
// it from the keyboard (Shift for bigger steps). The control's CSS reads the place from --drag-top when data-dragged is set.
import { useCallback, useEffect, useRef, useState } from "react";

export const MIN_TOP = 48;
export function clampTop(raw, height, viewport) {
  const max = Math.max(MIN_TOP, viewport - height - 16);
  return Math.max(MIN_TOP, Math.min(max, raw));
}

export default function useDragTop(storageKey) {
  const ref = useRef(null);
  const drag = useRef(null);
  const moved = useRef(false);
  const [dragging, setDragging] = useState(false);
  const [top, setTop] = useState(() => {
    try { const n = parseFloat(localStorage.getItem(storageKey)); return Number.isFinite(n) ? n : null; } catch { return null; }
  });
  const clamp = useCallback((raw) => clampTop(raw, ref.current?.offsetHeight || 132, typeof window !== "undefined" ? window.innerHeight : 800), []);
  const keep = (v) => { try { if (v == null) localStorage.removeItem(storageKey); else localStorage.setItem(storageKey, String(v)); } catch { /* private mode */ } };
  useEffect(() => {
    const fit = () => setTop((t) => (t == null ? null : clamp(t)));
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [clamp]);
  const handlers = {
    onPointerDown: (e) => {
      if (e.button !== 0) return;
      const rect = ref.current?.getBoundingClientRect();
      if (!rect) return;
      const host = ref.current.offsetParent?.getBoundingClientRect();
      drag.current = { y: e.clientY, top: rect.top - (host?.top || 0), id: e.pointerId };
      moved.current = false;
    },
    onPointerMove: (e) => {
      const d = drag.current;
      if (!d) return;
      const dy = e.clientY - d.y;
      if (!moved.current) {
        if (Math.abs(dy) <= 4) return;
        moved.current = true; setDragging(true);
        try { ref.current?.setPointerCapture(d.id); } catch { /* gone */ }
      }
      setTop(clamp(d.top + dy));
    },
    onPointerUp: () => {
      const d = drag.current;
      if (d) { try { ref.current?.releasePointerCapture(d.id); } catch { /* gone */ } }
      drag.current = null;
      if (moved.current) { setDragging(false); setTop((t) => { keep(t); return t; }); }
    },
    onPointerCancel: () => { drag.current = null; setDragging(false); },
    onClickCapture: (e) => { if (moved.current) { e.preventDefault(); e.stopPropagation(); moved.current = false; } },
    onDoubleClick: (e) => { if (e.target === e.currentTarget || top != null) { setTop(null); keep(null); } },
    onKeyDown: (e) => {
      if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
      e.preventDefault(); e.stopPropagation();
      const step = e.shiftKey ? 40 : 15;
      const rect = ref.current?.getBoundingClientRect();
      const host = ref.current?.offsetParent?.getBoundingClientRect();
      const next = clamp((top ?? ((rect?.top || 200) - (host?.top || 0))) + (e.key === "ArrowUp" ? -step : step));
      setTop(next); keep(next);
    },
  };
  const props = { ref, ...handlers, "data-dragged": top != null ? "" : undefined, "data-dragging": dragging ? "" : undefined,
    style: top != null ? { "--drag-top": `${top}px` } : undefined };
  return { props, top, dragging, reset: () => { setTop(null); keep(null); } };
}
