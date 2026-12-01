// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Split-screen reference pane (OpenTakeoff components/ReferencePane.jsx + lib/splitView, ported in phase 5).
// A second, READ-ONLY surface beside the takeoff canvas: one reference sheet at its OWN pan/zoom (a local
// transform, never the canvas's tfRef), with a read-only mirror of that sheet's committed shapes and markups. It
// handles no tools, no selection and no keyboard — measuring always happens on the primary canvas.
//
// Rendering is its own pdf.js page render (Premium's tile compositor is owned by the primary stage): a base raster
// at the canvas's baseline frame (RENDER_SCALE px per point, capped for memory) rides the CSS transform, and after a
// gesture settles a detail raster of just the visible window is drawn at the pane's own zoom, so linework stays
// crisp at any zoom without a second tile pool.
//
// Tab strip: every sheet in the reference set (lib/splitView.js refSet), the framed one highlighted; a sheet picker
// adds one. Flip swaps left/right <-> top/bottom; × closes the split.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { parseSheetKey, RENDER_SCALE } from "../lib/sheets.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

const MIN_SCALE = 0.03, MAX_SCALE = 24, SETTLE_MS = 180, BASE_MAX_PX = 6000;

export default function ReferencePane({
  refKey, refSet = [], sheetKeys = [], tabLabel = (k) => k, getDoc,
  shapes = [], markups = [], condById = {}, orientation = "v",
  onSelectRef, onRemoveRef, onAddRef, onFlip, onClose, darkMode = false,
  // the suite screen (CvSuitePanel): its schedule / legend rows boxed in colour over the sheet, clickable
  // (overlay(img, scale) → SVG), and a row to fly to ({rect: [x0, y0, x1, y1] fractions, token, fill})
  overlay = null, focus = null,
}) {
  const viewportRef = useRef(null);
  const stageRef = useRef(null);
  const overlayRef = useRef(null);
  const baseRef = useRef(null);
  const detailRef = useRef(null);
  const tfRef = useRef({ x: 0, y: 0, scale: 1 });
  const pageRef = useRef(null);
  const [img, setImg] = useState(null);          // {w, h} in the canvas baseline frame (image px)
  const [err, setErr] = useState("");
  const [scale, setScale] = useState(1);         // throttled mirror for screen-constant strokes
  const settleRef = useRef(0);
  const detailTaskRef = useRef(null);

  const applyTf = useCallback(() => {
    const { x, y, scale: s } = tfRef.current;
    for (const el of [stageRef.current, overlayRef.current]) if (el) el.style.transform = `translate(${x}px,${y}px) scale(${s})`;
  }, []);
  useLayoutEffect(() => { applyTf(); });

  const paintDetail = useCallback(async () => {
    const page = pageRef.current, cv = detailRef.current, vp = viewportRef.current;
    if (!page || !cv || !vp || !img) return;
    detailTaskRef.current?.cancel?.();
    const r = vp.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const { x, y, scale: s } = tfRef.current;
    const pxPerPt = RENDER_SCALE * s * dpr;
    if (pxPerPt > 64 || r.width < 2) return;
    cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
    cv.style.width = `${r.width}px`; cv.style.height = `${r.height}px`;
    const viewport = page.getViewport({ scale: pxPerPt });
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, cv.width, cv.height);
    const task = page.render({ canvasContext: ctx, viewport, transform: [1, 0, 0, 1, x * dpr, y * dpr], background: "#ffffff" });
    detailTaskRef.current = task;
    try { await task.promise; cv.style.opacity = "1"; } catch { /* cancelled by a newer gesture */ }
  }, [img]);

  const scheduleDetail = useCallback(() => {
    if (detailRef.current) detailRef.current.style.opacity = "0";
    clearTimeout(settleRef.current);
    settleRef.current = setTimeout(() => { setScale(tfRef.current.scale); paintDetail(); }, SETTLE_MS);
  }, [paintDetail]);
  useEffect(() => () => { clearTimeout(settleRef.current); detailTaskRef.current?.cancel?.(); }, []);

  // load + base raster whenever the framed sheet changes
  useEffect(() => {
    let off = false;
    setErr(""); setImg(null); pageRef.current = null;
    if (!refKey || !getDoc) return undefined;
    const { file, page: pn } = parseSheetKey(refKey);
    (async () => {
      try {
        const pdf = await getDoc(file);
        const page = await pdf.getPage(Math.min(Math.max(1, pn), pdf.numPages || 1));
        if (off) return;
        const vp0 = page.getViewport({ scale: RENDER_SCALE });
        const dims = { w: vp0.width, h: vp0.height };
        const k = Math.min(1, BASE_MAX_PX / Math.max(dims.w, dims.h));
        const vp = page.getViewport({ scale: RENDER_SCALE * k });
        const cv = baseRef.current;
        if (!cv) return;
        cv.width = Math.round(vp.width); cv.height = Math.round(vp.height);
        cv.style.width = `${dims.w}px`; cv.style.height = `${dims.h}px`;
        await page.render({ canvasContext: cv.getContext("2d"), viewport: vp, background: "#ffffff" }).promise;
        if (off) return;
        pageRef.current = page;
        setImg(dims);
        const r = viewportRef.current?.getBoundingClientRect();
        if (r && r.width > 0) {
          const s = Math.min(r.width / dims.w, r.height / dims.h) * 0.95;
          tfRef.current = { scale: s, x: (r.width - dims.w * s) / 2, y: (r.height - dims.h * s) / 2 };
          applyTf(); setScale(s);
        }
      } catch (e) { if (!off) setErr(tx("Couldn't open {{refKey}}: {{v1}}", { refKey, v1: e?.message || e })); }
    })();
    return () => { off = true; };
  }, [refKey, getDoc, applyTf]);
  useEffect(() => { if (img) scheduleDetail(); }, [img, scheduleDetail]);
  // fly to a row the suite picked: centred, zoomed so the row fills `fill` of the pane's width
  useEffect(() => {
    const r = viewportRef.current?.getBoundingClientRect();
    if (!focus?.rect || !img || !r || r.width <= 0) return;
    const [x0, y0, x1, y1] = focus.rect;
    const w = Math.max(1, (x1 - x0) * img.w), h = Math.max(1, (y1 - y0) * img.h);
    const s = Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.min((r.width * (focus.fill || 0.9)) / w, (r.height * 0.6) / h)));
    tfRef.current = { scale: s, x: r.width / 2 - ((x0 + x1) / 2) * img.w * s, y: r.height / 2 - ((y0 + y1) / 2) * img.h * s };
    applyTf(); scheduleDetail();
  }, [focus?.token, img]); // eslint-disable-line react-hooks/exhaustive-deps

  // own wheel zoom (about the cursor) and drag pan — scoped to this element
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return undefined;
    const onWheel = (e) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const t = tfRef.current;
      if (e.ctrlKey || e.metaKey || Math.abs(e.deltaY) >= Math.abs(e.deltaX)) {
        const ns = Math.min(MAX_SCALE, Math.max(MIN_SCALE, t.scale * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
        tfRef.current = { scale: ns, x: mx - (mx - t.x) * (ns / t.scale), y: my - (my - t.y) * (ns / t.scale) };
      } else tfRef.current = { ...t, x: t.x - e.deltaX, y: t.y - e.deltaY };
      applyTf(); scheduleDetail();
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [applyTf, scheduleDetail]);
  const dragRef = useRef(null);
  const onPointerDown = (e) => {
    if (e.button !== 0 && e.button !== 1) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragRef.current = { x: e.clientX, y: e.clientY, t: { ...tfRef.current } };
  };
  const onPointerMove = (e) => {
    const d = dragRef.current;
    if (!d) return;
    tfRef.current = { ...d.t, x: d.t.x + e.clientX - d.x, y: d.t.y + e.clientY - d.y };
    applyTf(); scheduleDetail();
  };
  const onPointerUp = () => { dragRef.current = null; };

  const sw = 1.5 / Math.max(scale, 1e-3);
  const P = (p) => `${p[0] * (img?.w || 0)},${p[1] * (img?.h || 0)}`;
  const vertical = orientation === "v";
  return (
    <div data-reference-pane={refKey || ""} aria-label={tx("Reference sheet (read-only)")} role="region"
      style={{ position: "relative", width: "100%", height: "100%", display: "flex", flexDirection: "column",
        background: darkMode ? "#0b0e14" : "var(--paper-cream)", borderLeft: vertical ? "2px solid var(--ink-faint)" : undefined,
        borderTop: vertical ? undefined : "2px solid var(--ink-faint)", overflow: "hidden" }}>
      <div role="tablist" aria-label={tx("Reference sheets")} style={{ display: "flex", alignItems: "center", gap: 4, padding: "4px 6px", background: "var(--paper-bright)", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0, overflowX: "auto" }}>
        <span className="t-label" style={{ marginRight: 4 }}>{tx("Reference")}</span>
        {refSet.map((k) => (
          <span key={k} role="tab" aria-selected={k === refKey} data-ref-tab={k}
            style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "2px 6px", fontSize: 11.5, fontFamily: "var(--f-mono)",
              border: `1px solid ${k === refKey ? "var(--cobalt)" : "var(--ink-faint)"}`, background: k === refKey ? "var(--cobalt)" : "transparent",
              color: k === refKey ? "var(--paper-bright)" : "var(--ink)", cursor: "pointer", whiteSpace: "nowrap" }}
            onClick={() => onSelectRef?.(k)}>
            {tabLabel(k)}
            {refSet.length > 1 && <button type="button" aria-label={tx("Remove {{tabLabel}} from the reference pane", { tabLabel: tabLabel(k) })} onClick={(e) => { e.stopPropagation(); onRemoveRef?.(k); }}
              style={{ border: "none", background: "transparent", color: "inherit", cursor: "pointer", padding: 0, fontSize: 12 }}>×</button>}
          </span>
        ))}
        <select aria-label={tx("Show another sheet in the reference pane")} value="" onChange={(e) => e.target.value && onAddRef?.(e.target.value)}
          style={{ fontSize: 11.5, maxWidth: 160 }}>
          <option value="">{tx("+ sheet…")}</option>
          {sheetKeys.filter((k) => !refSet.includes(k)).map((k) => <option key={k} value={k}>{tabLabel(k)}</option>)}
        </select>
        <span style={{ flex: 1 }} />
        <button type="button" className="ssb-quiet" onClick={onFlip} title={vertical ? tx("Stack the panes top/bottom") : tx("Put the panes side by side")} aria-label={tx("Flip split orientation")}>
          <Icon name="sideBySide" size={13} />
        </button>
        <button type="button" className="ssb-quiet" onClick={onClose} aria-label={tx("Close the reference pane")} title={tx("Close the reference pane")}>×</button>
      </div>
      <div ref={viewportRef} data-reference-viewport onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}
        style={{ position: "relative", flex: 1, overflow: "hidden", cursor: dragRef.current ? "grabbing" : "grab", touchAction: "none" }}>
        {!refKey && <div style={{ padding: 16, color: "var(--ink-muted)", fontSize: 12 }}>{tx("Pick a sheet to keep beside the canvas.")}</div>}
        {err && <div role="alert" style={{ padding: 16, color: "var(--c-danger)", fontSize: 12 }}>{err}</div>}
        <div ref={stageRef} style={{ position: "absolute", left: 0, top: 0, transformOrigin: "0 0", willChange: "transform" }}>
          <canvas ref={baseRef} style={{ display: "block", filter: darkMode ? "invert(0.92) hue-rotate(180deg)" : undefined }} />
        </div>
        <canvas ref={detailRef} aria-hidden="true" style={{ position: "absolute", left: 0, top: 0, pointerEvents: "none", opacity: 0, zIndex: 1,
          filter: darkMode ? "invert(0.92) hue-rotate(180deg)" : undefined }} />
        <div ref={overlayRef} style={{ position: "absolute", left: 0, top: 0, transformOrigin: "0 0", willChange: "transform", zIndex: 2, pointerEvents: "none" }}>
          {img && (
            <svg width={img.w} height={img.h} style={{ position: "absolute", left: 0, top: 0, pointerEvents: "none" }} data-reference-overlay>
              {shapes.map((s) => {
                const c = condById[s.condition_id]?.color || "#2b6cb0";
                const v = s.verts_norm || [];
                if (v.length < 1) return null;
                if (v.length === 1) return <circle key={s.id} cx={v[0][0] * img.w} cy={v[0][1] * img.h} r={6 * sw} fill={c} />;
                const closed = !(s.kind === "linear" || s.measure_role === "linear" || s.open);
                const holes = (s.verts_norm_holes || []).map((h) => `M${h.map(P).join("L")}Z`).join("");
                return closed
                  ? <path key={s.id} d={`M${v.map(P).join("L")}Z${holes}`} fill={c} fillOpacity={0.18} fillRule="evenodd" stroke={c} strokeWidth={sw} />
                  : <polyline key={s.id} points={v.map(P).join(" ")} fill="none" stroke={c} strokeWidth={sw * 1.6} />;
              })}
              {markups.map((m) => {
                const stroke = m.color || "#c0392b";
                if (Array.isArray(m.pts) && m.pts.length > 1) return <polyline key={m.id} points={m.pts.map(P).join(" ")} fill="none" stroke={stroke} strokeWidth={sw} />;
                if (Array.isArray(m.rect) && m.rect.length === 2) {
                  const [[x0, y0], [x1, y1]] = m.rect;
                  return <rect key={m.id} x={x0 * img.w} y={y0 * img.h} width={(x1 - x0) * img.w} height={(y1 - y0) * img.h} fill="none" stroke={stroke} strokeWidth={sw} />;
                }
                if (Array.isArray(m.from) && Array.isArray(m.to)) return <line key={m.id} x1={m.from[0] * img.w} y1={m.from[1] * img.h} x2={m.to[0] * img.w} y2={m.to[1] * img.h} stroke={stroke} strokeWidth={sw} />;
                if (Array.isArray(m.at) && m.text) return <text key={m.id} x={m.at[0] * img.w} y={m.at[1] * img.h} fontSize={12 * sw / 1.5} fill={stroke}>{String(m.text).slice(0, 80)}</text>;
                return null;
              })}
              {overlay && <g data-reference-suite-rows style={{ pointerEvents: "auto" }}>{overlay(img, scale)}</g>}
            </svg>
          )}
        </div>
      </div>
    </div>
  );
}
