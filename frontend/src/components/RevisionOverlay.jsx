// RevisionOverlay — compare a sheet with the issue it re-issues (revisions P1, docs/design/REVISION_OVERLAY.md).
//
// Opened from the canvas dock's "Compare" on a sheet whose lineage names an earlier issue. The server compares the
// two pages (backend/revision_api.py): the PDF's own linework, or pixels for a scan. Here the estimator sees it:
//   Changes     removed linework red (--c-danger), added cobalt (--cobalt), unchanged grey (--ink-muted); every
//               changed region numbered, with the takeoffs it crosses;
//   Cross-fade  the earlier sheet and the new one stacked through the alignment, a slider between them;
//   Align       two points picked on each sheet (A, B) when the frame alignment is off — scale and a small rotation
//               included — and the compare re-runs;
//   Carry       the slip-sheet dialog: takeoffs move to the new sheet; those crossing changed linework wait as
//               suggestions in "Check after revision" (nothing is changed silently).
//   Ledger      which change moved which takeoff quantity (OpenTakeoff #677, built on the server with the compare):
//               before → after per takeoff, exposure until the new sheet is measured, per unit delta = attributed +
//               unattributed; the estimator approves an entry with an approval seal at the change (undoable), and
//               exports it as CSV. Read-only otherwise: nothing in the takeoff changes here.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { api } from "../api.js";
import { colourScanCompare, compareNote, earlierIssues, overlayMatrix, parseColor, regionKindWord, regionView, revisionMarkupChecks, revisionReviewItems, twoPointAlignment } from "../lib/revisionView.js";
import { approvalForEntry, entryApproval, entrySummary, ledgerCsv, ledgerQty, REASON_LABEL, signed, STATUS_LABEL } from "../lib/revisionLedger.js";
import { applyAlignment } from "../lib/revisionView.js";
import { downloadText } from "../lib/totals.js";
import SlipSheetDialog from "./SlipSheetDialog.jsx";
import "./revisionOverlay.css";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const IMG_PX = 2000;
const one = (k) => String(k || "").replace(/#1$/, "");
// "942Olive Arch Bid Set 09.25.2015.pdf#5" → "942Olive Arch Bid Set 09.25.2015 p.5"
const filePage = (k) => { const m = String(k || "").match(/^(.*?)(?:\.pdf)?(?:#(\d+))?$/i); return `${m[1]} p.${m[2] || 1}`; };
const imgUrl = (pid, sheet, px = IMG_PX) => `/api/projects/${encodeURIComponent(pid)}/canvas/sheet-image?${new URLSearchParams({ sheet, px: String(px) })}`;
const tokens = () => {
  const cs = typeof getComputedStyle === "function" ? getComputedStyle(document.documentElement) : null;
  const v = (n, f) => (cs && cs.getPropertyValue(n).trim()) || f;
  return { removed: v("--c-danger", "#b3321c"), added: v("--cobalt", "#0e636b"), unchanged: v("--ink-muted", "#59625f"), warn: v("--c-warning", "#8a5a00") };
};
const STEPS = [
  { sheet: "base", n: 0, text: tx("Click point A on the earlier sheet — a grid intersection or a title-block corner") },
  { sheet: "incoming", n: 0, text: tx("Click the same point A on the new sheet") },
  { sheet: "base", n: 1, text: tx("Click point B on the earlier sheet, far from A") },
  { sheet: "incoming", n: 1, text: tx("Click the same point B on the new sheet") },
];

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => reject(new Error(tx("the sheet image did not load")));
    im.src = src;
  });
}

export default function RevisionOverlay({ projectId, sheetKey, pageRevisions, labelOf = (k) => k, shapes = [], conditions = [],
  markups = [], readOnly = false, onClose, onCarried, onShowShape, onMarkupChecked,
  approvals = [], units = "imperial", onApproveEntry, onLiftApproval }) {
  const issues = useMemo(() => earlierIssues(pageRevisions, sheetKey), [pageRevisions, sheetKey]);
  const [base, setBase] = useState(issues[0]?.key || "");
  const incoming = sheetKey;
  const [mode, setMode] = useState("changes");
  const [fade, setFade] = useState(50);
  const [alignment, setAlignment] = useState(null);     // null = the server's frame alignment
  const [picking, setPicking] = useState(null);         // {step, base: [], incoming: []}
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState("");
  const [view, setView] = useState({ s: 1, x: 0, y: 0 });
  const [fit, setFit] = useState(1);                    // display px per base canvas px at view.s = 1
  const [slip, setSlip] = useState(false);
  const [tab, setTab] = useState("regions");            // side panel: changed regions, or the delta ledger
  const [showQuiet, setShowQuiet] = useState(false);    // ledger: list the changes that touch no takeoff too
  const viewRef = useRef(null);
  const lineRef = useRef(null);
  const drag = useRef(null);

  useEffect(() => { setBase(issues[0]?.key || ""); setAlignment(null); }, [issues]);

  const run = useCallback(async () => {
    if (!base || !incoming) return;
    setBusy(true); setErr("");
    try { setData(await api.sheetCompare(projectId, base, incoming, { alignment, segments: true })); setSel(""); }
    catch (e) { setErr(e.message || String(e)); }
    finally { setBusy(false); }
  }, [projectId, base, incoming, alignment]);
  useEffect(() => { run(); }, [run]);

  const bpx = data?.page_px?.base, ipx = data?.page_px?.incoming;
  // fit the base page to the viewport once its size is known (and again for the align picks)
  const fitView = useCallback(() => {
    if (!bpx || !viewRef.current) return;
    const r = viewRef.current.getBoundingClientRect();
    const f = Math.min((r.width - 40) / bpx[0], (r.height - 40) / bpx[1]);
    setFit(f > 0 ? f : 0.3);
    setView({ s: 1, x: Math.max(20, (r.width - bpx[0] * f) / 2), y: Math.max(20, (r.height - bpx[1] * f) / 2) });
  }, [bpx?.[0], bpx?.[1]]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { fitView(); }, [fitView]);

  const W = bpx ? bpx[0] * fit : 0, H = bpx ? bpx[1] * fit : 0;
  const al = data?.alignment;

  // draw the changes layer: vector segments, or the coloured pixel compare of a scan
  useEffect(() => {
    const cv = lineRef.current;
    if (!cv || !data || !W || mode !== "changes" || picking) return;
    let stop = false;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const scale = Math.min(view.s, 4) * dpr;           // re-rasterize when zoomed, capped for memory
    cv.width = Math.round(W * scale); cv.height = Math.round(H * scale);
    cv.style.width = `${W}px`; cv.style.height = `${H}px`;
    const ctx = cv.getContext("2d");
    const col = tokens();
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (data.method === "vector" && data.segments) {
      const draw = (flat, color, width, alpha) => {
        ctx.strokeStyle = color; ctx.globalAlpha = alpha; ctx.lineWidth = width; ctx.beginPath();
        for (let i = 0; i + 3 < flat.length; i += 4) {
          ctx.moveTo(flat[i] * cv.width, flat[i + 1] * cv.height); ctx.lineTo(flat[i + 2] * cv.width, flat[i + 3] * cv.height);
        }
        ctx.stroke();
      };
      draw(data.segments.unchanged, col.unchanged, Math.max(0.6, 0.7 * dpr), 0.55);
      draw(data.segments.removed, col.removed, Math.max(1.6, 1.8 * dpr), 1);
      draw(data.segments.added, col.added, Math.max(1.6, 1.8 * dpr), 1);
      ctx.globalAlpha = 1;
    } else if (data.method === "raster") {
      (async () => {
        try {
          const [bi, ii] = await Promise.all([loadImage(imgUrl(projectId, base)), loadImage(imgUrl(projectId, incoming))]);
          if (stop) return;
          const w = bi.naturalWidth, h = bi.naturalHeight;
          const mk = () => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };
          const cb = mk(), ci = mk();
          cb.getContext("2d").drawImage(bi, 0, 0);
          const k = bpx[0] / w;                                   // base canvas px per image px
          const ctxI = ci.getContext("2d");
          ctxI.fillStyle = "#fff"; ctxI.fillRect(0, 0, w, h);     // paper outside the warped page
          const s = al?.scale || 1, r = ((al?.rotation || 0) * Math.PI) / 180, kI = ipx[0] / ii.naturalWidth;
          // image px (incoming) → incoming canvas (×kI) → base canvas (alignment) → base image px (÷k)
          ctxI.setTransform(s * Math.cos(r) * kI / k, s * Math.sin(r) * kI / k, -s * Math.sin(r) * kI / k, s * Math.cos(r) * kI / k, (al?.dx || 0) / k, (al?.dy || 0) / k);
          ctxI.drawImage(ii, 0, 0);
          const out = colourScanCompare(cb.getContext("2d").getImageData(0, 0, w, h).data, ctxI.getImageData(0, 0, w, h).data,
            { removed: parseColor(col.removed), added: parseColor(col.added), unchanged: parseColor(col.unchanged) });
          const tmp = mk();
          tmp.getContext("2d").putImageData(new ImageData(out.pixels, w, h), 0, 0);
          if (!stop) { ctx.imageSmoothingEnabled = true; ctx.drawImage(tmp, 0, 0, cv.width, cv.height); }
        } catch (e) { if (!stop) setErr(e.message); }
      })();
    }
    return () => { stop = true; };
  }, [data, W, H, mode, picking, view.s, projectId, base, incoming]);   // eslint-disable-line react-hooks/exhaustive-deps

  // pan + zoom
  const onWheel = (e) => {
    if (!viewRef.current) return;
    const r = viewRef.current.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    setView((v) => {
      const s = Math.max(0.5, Math.min(16, v.s * (e.deltaY < 0 ? 1.2 : 1 / 1.2)));
      return { s, x: mx - ((mx - v.x) * s) / v.s, y: my - ((my - v.y) * s) / v.s };
    });
  };
  useEffect(() => {
    const el = viewRef.current;
    if (!el) return undefined;
    const h = (e) => { e.preventDefault(); onWheel(e); };
    el.addEventListener("wheel", h, { passive: false });
    return () => el.removeEventListener("wheel", h);
  });
  const onDown = (e) => { if (!picking) { drag.current = { x: e.clientX, y: e.clientY, v: view }; e.currentTarget.setPointerCapture?.(e.pointerId); } };
  const onMove = (e) => { const d = drag.current; if (d) setView({ ...d.v, x: d.v.x + e.clientX - d.x, y: d.v.y + e.clientY - d.y }); };
  const onUp = () => { drag.current = null; };
  const zoomTo = (bn) => {
    if (!viewRef.current || !W) return;
    const [x0, y0, x1, y1] = regionView(bn, 0.03);
    const r = viewRef.current.getBoundingClientRect();
    const s = Math.max(1, Math.min(16, Math.min(r.width / ((x1 - x0) * W), r.height / ((y1 - y0) * H)) * 0.9));
    setView({ s, x: r.width / 2 - ((x0 + x1) / 2) * W * s, y: r.height / 2 - ((y0 + y1) / 2) * H * s });
  };

  // two-point align: clicks land on the image of the sheet the step names
  const step = picking ? STEPS[picking.step] : null;
  const pickSheetPx = step?.sheet === "incoming" ? ipx : bpx;
  const pickW = step?.sheet === "incoming" && ipx ? ipx[0] * fit : W, pickH = step?.sheet === "incoming" && ipx ? ipx[1] * fit : H;
  const onPick = (e) => {
    if (!picking || !pickSheetPx) return;
    const r = e.currentTarget.getBoundingClientRect();
    const fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
    if (fx < 0 || fy < 0 || fx > 1 || fy > 1) return;
    const pt = [fx * pickSheetPx[0], fy * pickSheetPx[1]];
    const next = { ...picking, [step.sheet]: [...picking[step.sheet], pt], step: picking.step + 1 };
    if (next.step < STEPS.length) { setPicking(next); return; }
    try { setAlignment(twoPointAlignment(next.base, next.incoming)); setPicking(null); }
    catch (x) { setErr(x.message); setPicking({ step: 0, base: [], incoming: [] }); }
  };

  const hitIds = useMemo(() => new Set((data?.hits || []).map((h) => h.shape_id)), [data]);
  const baseShapes = useMemo(() => shapes.filter((s) => one(s.sheet_id) === one(base) && hitIds.has(s.id) && s.verts_norm?.length), [shapes, base, hitIds]);
  const review = useMemo(() => revisionReviewItems(shapes, conditions, { sheetId: incoming }), [shapes, conditions, incoming]);
  const markupChecks = useMemo(() => revisionMarkupChecks(markups, { sheetId: incoming }), [markups, incoming]);
  const regions = data?.regions || [];
  const col = tokens();
  const ledger = data?.ledger || null;
  const pair = { base, incoming };
  const entries = ledger?.entries || [];
  const busyEntries = entries.filter((e) => e.lines?.length || e.kind === "unattributed");
  const quietEntries = entries.filter((e) => !e.lines?.length && e.kind !== "unattributed");
  // the takeoffs of the selected ledger entry, drawn in the earlier sheet's frame (one on the new sheet through the alignment)
  const entryShapes = useMemo(() => {
    const e = tab === "ledger" ? entries.find((x) => x.id === sel) : null;
    if (!e || !bpx || !ipx || !W) return [];
    const ids = new Set(e.lines.flatMap((l) => [l.shape_id, l.key, l.pending_id].filter(Boolean)));
    return shapes.filter((s) => ids.has(s.id) && s.verts_norm?.length && (one(s.sheet_id) === one(base) || one(s.sheet_id) === one(incoming)))
      .map((s) => {
        const onNew = one(s.sheet_id) === one(incoming);
        const pts = s.verts_norm.map(([x, y]) => {
          if (!onNew) return [x * W, y * H];
          const [bx, by] = applyAlignment(al, x * ipx[0], y * ipx[1]);
          return [(bx / bpx[0]) * W, (by / bpx[1]) * H];
        });
        return { s, pts, color: onNew ? col.added : col.warn };
      });
  }, [tab, entries, sel, shapes, base, incoming, al, bpx?.[0], bpx?.[1], ipx?.[0], ipx?.[1], W, H]);   // eslint-disable-line react-hooks/exhaustive-deps
  const locale = appLocale();
  const qty = (v, unit) => { const q = ledgerQty(v, unit, units); return q.value == null ? "—" : `${q.value.toLocaleString(locale)} ${q.unit}`; };
  const exportLedger = () => {
    const name = `${filePage(incoming).replace(/[^\w.-]+/g, "_")}_revision_ledger.csv`;
    downloadText(name, ledgerCsv(ledger, { labelOf, approvals, units }), "text/csv");
  };
  const fileOf = (k) => String(k).split("#")[0];

  if (!issues.length) {
    return (
      <div className="rvo-root" role="dialog" aria-label={tx("Compare revisions")}>
        <div className="rvo-head"><Icon name="revisions" size={18} /><strong className="rvo-title">{tx("Compare revisions")}</strong><div style={{ flex: 1 }} />
          <button className="rvo-close" onClick={onClose}>{tx("✕ Close")}</button></div>
        <p style={{ padding: 24 }} className="rvo-muted">{labelOf(sheetKey)}{" "}{tx("re-issues no earlier sheet. Record the addendum (Addenda) so its pages are linked to the sheets they replace.")}</p>
      </div>
    );
  }

  return (
    <div className="rvo-root" role="dialog" aria-label={tx("Compare revisions")}>
      <div className="rvo-head">
        <Icon name="revisions" size={18} />
        <strong className="rvo-title">{tx("Compare revisions")}</strong>
        <label className="rvo-sub">{tx("earlier")}{" "} 
          <select value={base} onChange={(e) => { setBase(e.target.value); setAlignment(null); }} name="rv-base" aria-label={tx("Earlier issue")}>
            {issues.map((i) => <option key={i.key} value={i.key}>{i.label} · {filePage(i.key)}</option>)}
          </select>
        </label>
        <span className="rvo-sub" title={incoming}>{tx("→ new")}{" "}<strong style={{ color: "var(--ink)" }}>{labelOf(incoming)}</strong> · {filePage(incoming)}</span>
        <div className="rvo-seg" role="group" aria-label={tx("View")}>
          <button aria-pressed={mode === "changes"} onClick={() => setMode("changes")}>{tx("Changes")}</button>
          <button aria-pressed={mode === "fade"} onClick={() => setMode("fade")}>{tx("Cross-fade")}</button>
        </div>
        <div style={{ flex: 1 }} />
        <button className="rvo-close" onClick={onClose} title={tx("Back to the canvas")}>{tx("✕ Close")}</button>
      </div>
      <div className="rvo-body">
        <div ref={viewRef} className={`rvo-view${picking ? " rvo-picking" : ""}`} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
          {W > 0 && (
            <div className="rvo-paper" style={{ width: picking ? pickW : W, height: picking ? pickH : H, transform: `translate(${view.x}px, ${view.y}px) scale(${view.s})` }}
              onClick={picking ? onPick : undefined} data-testid="rv-paper">
              {picking ? (
                <>
                  <img src={imgUrl(projectId, step.sheet === "base" ? base : incoming)} alt={step.sheet === "base" ? tx("earlier sheet") : tx("new sheet")} style={{ width: pickW, height: pickH }} draggable="false" />
                  {picking[step.sheet].map((p, i) => (
                    <div key={i} className="rvo-pin" style={{ left: (p[0] / pickSheetPx[0]) * pickW, top: (p[1] / pickSheetPx[1]) * pickH }}><span>{"AB"[i]}</span></div>
                  ))}
                </>
              ) : mode === "fade" ? (
                <>
                  <img src={imgUrl(projectId, base)} alt={tx("earlier sheet")} style={{ width: W, height: H, opacity: 1 - fade / 100 }} draggable="false" />
                  {ipx && <img src={imgUrl(projectId, incoming)} alt={tx("new sheet")} draggable="false"
                    style={{ width: ipx[0] * fit, height: ipx[1] * fit, opacity: fade / 100, transformOrigin: "0 0", transform: overlayMatrix(al, fit) }} />}
                </>
              ) : (
                <>
                  <canvas ref={lineRef} aria-label={tx("Changed linework: removed red, added cobalt, unchanged grey")} />
                  <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
                    {[...baseShapes.map((s) => ({ s, pts: s.verts_norm.map(([x, y]) => [x * W, y * H]), color: col.warn })),
                      ...entryShapes].map(({ s, pts, color }) => {
                      // count marks (1-vertex marks too) as the disc the compare tests, runs (2-point runs too) as a line
                      const line = { stroke: color, strokeWidth: 1.5 / view.s, strokeDasharray: `${4 / view.s} ${3 / view.s}` };
                      if (s.measure_role === "count" || pts.length === 1) {
                        return <g key={`${color}-${s.id}`} data-shape-kind="count">{pts.map(([x, y], i) => (
                          <circle key={i} cx={x} cy={y} r={Math.max(3 / view.s, 16 * fit)} fill={color} fillOpacity={0.15} {...line} />))}</g>;
                      }
                      if (["linear", "surface_area", "wall"].includes(s.measure_role) || pts.length === 2 || s.open) {
                        return <polyline key={`${color}-${s.id}`} data-shape-kind="run" points={pts.map((p) => p.join(",")).join(" ")}
                          fill="none" {...line} strokeWidth={2.5 / view.s} />;
                      }
                      return <polygon key={`${color}-${s.id}`} points={pts.map((p) => p.join(",")).join(" ")} fill={color} fillOpacity={0.08} {...line} />;
                    })}
                  </svg>
                  {regions.map((r, i) => (
                    <div key={r.id} className={`rvo-region${sel === r.id ? " is-sel" : ""}`}
                      style={{ left: r.bounds_norm[0] * W - 4, top: r.bounds_norm[1] * H - 4, width: (r.bounds_norm[2] - r.bounds_norm[0]) * W + 8, height: (r.bounds_norm[3] - r.bounds_norm[1]) * H + 8 }}>
                      <span style={{ transform: `scale(${1 / view.s})`, transformOrigin: "0 100%" }}>{i + 1}</span>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}
          <div className="rvo-status">
            {busy && <div>{tx("Comparing the sheets…")}</div>}
            {step && <div className="rvo-step" role="status">{tx("Align ·")}{" "}{picking.step + 1}/4 · {step.text} <button className="ot-btn ot-btn-sm" style={{ marginLeft: 8 }} onClick={() => setPicking(null)}>{tx("Cancel")}</button></div>}
          </div>
          {mode === "fade" && !picking && (
            <div className="rvo-fade">
              <span>{tx("earlier")}</span>
              <input type="range" min={0} max={100} value={fade} onChange={(e) => setFade(+e.target.value)} aria-label={tx("Cross-fade between the earlier and the new sheet")} />
              <span>{tx("new")}</span>
            </div>
          )}
        </div>
        <aside className={`rvo-side${tab === "ledger" ? " rvo-side-wide" : ""}`}>
          {err && <p className="rvo-err" role="alert">{err}</p>}
          <div className="rvo-seg rvo-tabs" role="tablist" aria-label={tx("Side panel")}>
            <button role="tab" aria-selected={tab === "regions"} aria-pressed={tab === "regions"} onClick={() => setTab("regions")}>{tx("Changes")}</button>
            <button role="tab" aria-selected={tab === "ledger"} aria-pressed={tab === "ledger"} onClick={() => setTab("ledger")} data-testid="rv-ledger-tab">
              {tx("Delta ledger")}{" "}<span className="rvo-n">{busyEntries.filter((e) => e.kind !== "unattributed").length}</span></button>
          </div>
          {tab === "ledger" && (
            <section className="rvo-ledger" data-testid="rv-ledger">
              {!ledger && <p className="rvo-muted">{busy ? tx("Comparing the sheets…") : tx("No ledger for this pair.")}</p>}
              {ledger && !ledger.measured && <p className="rvo-note">{tx("Nothing is carried onto the new sheet yet: the quantities below are at risk, not changes. Carry the takeoffs forward (Changes → Slip-sheet…) to measure the difference.")}</p>}
              {ledger && ledger.pending > 0 && <p className="rvo-note">{tx("{{n}} takeoffs wait for your review in Check after revision; until you keep them, the originals keep counting and their change shows as 0.", { n: ledger.pending })}</p>}
              {ledger?.unmeasured?.length > 0 && <p className="rvo-note">{tx("{{n}} takeoffs have no quantity yet (no scale on their sheet): they are listed but left out of the totals.", { n: ledger.unmeasured.length })}</p>}
              {ledger && ledger.reconciliation.length > 0 && (
                <table className="rvo-recon" aria-label={tx("Reconciliation")}>
                  <thead><tr><th>{tx("Unit")}</th><th>{tx("Before")}</th><th>{tx("After")}</th><th>{tx("Change")}</th><th>{tx("From changes")}</th><th>{tx("Elsewhere")}</th><th aria-label={tx("Reconciles")} /></tr></thead>
                  <tbody>
                    {ledger.reconciliation.map((r) => {
                      const v = (x) => { const q = ledgerQty(x, r.unit, units); return q.value == null ? "—" : q.value.toLocaleString(locale); };
                      const d = (x) => { const q = ledgerQty(x, r.unit, units); return q.value == null ? "—" : signed(q.value, locale); };
                      return (
                        <tr key={r.unit} data-unit={r.unit}>
                          <td>{ledgerQty(0, r.unit, units).unit}</td><td>{v(r.before)}</td><td>{v(r.after)}</td><td><strong>{d(r.delta)}</strong></td>
                          <td>{d(r.attributed)}</td><td className={Math.abs(r.unattributed || 0) >= 0.01 ? "rvo-flag" : ""}>{d(r.unattributed)}</td>
                          <td title={r.reconciles ? tx("change = from changes + elsewhere") : tx("does not add up — check the takeoffs on this sheet")}>{r.reconciles ? "✓" : "⚠"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
              {ledger && (
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <button className="ot-btn ot-btn-sm" onClick={exportLedger} disabled={!ledger.entries.length}>{tx("Export CSV")}</button>
                  {quietEntries.length > 0 && <label className="rvo-muted"><input type="checkbox" checked={showQuiet} onChange={(e) => setShowQuiet(e.target.checked)} />{" "}{tx("show the {{n}} changes that touch no takeoff", { n: quietEntries.length })}</label>}
                </div>
              )}
              {ledger && !busyEntries.length && <p className="rvo-muted">{data?.shapes_on_base ? tx("No change touches a takeoff on these sheets.") : tx("The earlier sheet has no takeoffs.")}</p>}
              <ul className="rvo-entries">
                {(showQuiet ? entries : busyEntries).slice(0, 80).map((e) => {
                  const n = entries.indexOf(e) + 1;
                  const ap = entryApproval(approvals, pair, e);
                  const st = STATUS_LABEL(), rs = REASON_LABEL();
                  return (
                    <li key={e.id} className={`rvo-entry${sel === e.id ? " is-sel" : ""}`} data-status={e.status} data-entry={e.key}>
                      <button className="rvo-entry-head" aria-pressed={sel === e.id} onClick={() => { setSel(e.id); setMode("changes"); if (e.bounds_norm) zoomTo(e.bounds_norm); }}>
                        <span className="rvo-n">{e.kind === "unattributed" ? "Σ" : n}</span>
                        <span className="rvo-entry-sum">{entrySummary(e)}</span>
                        <span className={`rvo-chip rvo-st-${e.status}`}>{st[e.status] || e.status}</span>
                      </button>
                      {e.lines.length > 0 && (
                        <ul className="rvo-lines">
                          {e.lines.slice(0, 12).map((l) => (
                            <li key={l.key}>
                              <span className="rvo-line-name">{l.condition || l.shape_id}{l.label ? ` · ${l.label}` : ""}{l.shared ? <span className="rvo-muted">{" "}{tx("(also in another change)")}</span> : null}</span>
                              <span className="rvo-line-q">{qty(l.before, l.unit)}{" → "}{ledger.measured ? qty(l.after, l.unit) : "?"}
                                {l.delta != null && Math.abs(l.delta) >= 0.01 && <strong>{" "}{signed(ledgerQty(l.delta, l.unit, units).value, locale)}</strong>}</span>
                              {l.pending_id && <button className="rvo-link" onClick={() => onShowShape?.(l.pending_id)}>{tx("review the suggestion")}{l.proposed != null ? ` (${qty(l.proposed, l.unit)})` : ""}</button>}
                            </li>
                          ))}
                          {e.lines.length > 12 && <li className="rvo-muted">{tx("{{n}} more", { n: e.lines.length - 12 })}</li>}
                        </ul>
                      )}
                      <div className="rvo-entry-foot">
                        <span className="rvo-muted">{(e.reasons || []).map((r) => rs[r] || r).join(" · ")}</span>
                        {!readOnly && (ap
                          ? <button className="ot-btn ot-btn-sm rvo-approved" onClick={() => onLiftApproval?.(ap.id)} title={tx("Approved — click to take the approval back (⌘Z also undoes it)")}>{tx("✓ Approved")}</button>
                          : <button className="ot-btn ot-btn-sm" onClick={() => onApproveEntry?.(approvalForEntry(e, pair))} disabled={!onApproveEntry}
                              title={tx("Record that you checked this change: an approval seal goes on the new sheet at the change")}>{tx("Approve")}</button>)}
                        {readOnly && ap && <span className="rvo-approved">{tx("✓ Approved")}</span>}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          {tab === "regions" && <>
          <section>
            <div className="rvo-legend" aria-label={tx("Legend")}>
              <span><i style={{ background: col.removed }} />{tx("removed")}</span>
              <span><i style={{ background: col.added }} />{tx("added")}</span>
              <span><i style={{ background: col.unchanged }} />{tx("unchanged")}</span>
            </div>
            {data && <p className="rvo-muted" style={{ margin: "8px 0 0" }}>
              {data.method === "raster" ? tx("Scan: compared as pixels at {{dpi}} dpi.", { dpi: data.dpi }) : tx("{{removed_count}} {{v1}} removed, {{added_count}} added, {{unchanged_count}} unchanged.", { removed_count: data.stats.removed_count, v1: data.stats.removed_count === 1 ? tx("line") : tx("lines"), added_count: data.stats.added_count, unchanged_count: data.stats.unchanged_count })}
            </p>}
          </section>
          <section>
            <h3>{tx("Alignment")}</h3>
            <p className="rvo-muted" style={{ margin: "0 0 8px" }}>
              {!al ? "…" : al.method === "manual_two_point" ? tx("By your two points · scale {{scale22}} · {{rotation22}}°", { scale22: Number(al.scale).toFixed(4), rotation22: Number(al.rotation).toFixed(2) })
                : al.method === "manual" ? tx("By your points") : al.method === "identity" ? tx("No offset found — if the drawing looks doubled, align by two points")
                  : al.method === "auto_ink" ? tx("By matching the scans' ink · offset {{dx2}}, {{dy2}} px", { dx2: Math.round(al.dx), dy2: Math.round(al.dy) })
                    : al.method === "auto_linework" ? tx("By the sheet's border lines · offset {{dx2}}, {{dy2}} px", { dx2: Math.round(al.dx), dy2: Math.round(al.dy) })
                      : tx("By the drawing frame · offset {{dx2}}, {{dy2}} px", { dx2: Math.round(al.dx), dy2: Math.round(al.dy) })}
            </p>
            <button className="ot-btn ot-btn-sm" onClick={() => { setMode("changes"); setSel(""); fitView(); setPicking({ step: 0, base: [], incoming: [] }); }} disabled={!data || busy}>{tx("Align by 2 points")}</button>
            {alignment && <button className="ot-btn ot-btn-sm" style={{ marginLeft: 6 }} onClick={() => setAlignment(null)}>{tx("Use the frame")}</button>}
          </section>
          <section>
            <h3>{tx("Changed regions")}{" "}<span className="rvo-n">{regions.length}</span></h3>
            {!regions.length && data && <p className="rvo-muted">{tx("No linework changed")}{data.method === "raster" ? " " + tx("beyond the scan noise") : ""}.</p>}
            <ul className="rvo-list">
              {regions.slice(0, 60).map((r, i) => (
                <li key={r.id}><button aria-pressed={sel === r.id} onClick={() => { setSel(r.id); setMode("changes"); zoomTo(r.bounds_norm); }}>
                  <span className="rvo-n">{i + 1}</span><span className={`rvo-kind-${r.type}`}>{regionKindWord(r.type)}</span>
                  <span className="rvo-muted" data-ink-region={r.ink ? "true" : undefined}>{r.text_changes?.length ? entrySummary({ kind: r.text ? "text" : "ink", text_changes: r.text_changes }) : r.ink ? tx("text or shading") : r.cloud ? tx("Revision cloud") : data.method === "raster" ? `${r.segment_count} px` : `${r.segment_count} lines`}</span>
                  {r.shape_ids.length > 0 && <span className="rvo-flag" style={{ marginLeft: "auto" }}>{tx("{{count}} takeoff{{v1}}", { count: r.shape_ids.length, v1: r.shape_ids.length === 1 ? "" : "s" })}</span>}
                </button></li>
              ))}
            </ul>
            {regions.length > 60 && <p className="rvo-muted">{regions.length - 60}{" "}{tx("more — zoom in on the sheet.")}</p>}
          </section>
          <section>
            <h3>{tx("Takeoffs on changed linework")}{" "}<span className="rvo-n">{data?.hits?.length || 0}</span></h3>
            {data && !data.hits.length && <p className="rvo-muted">{data.shapes_on_base ? tx("None of the {{shapes_on_base}} takeoffs on the earlier sheet cross a change.", { shapes_on_base: data.shapes_on_base }) : tx("The earlier sheet has no takeoffs.")}</p>}
            <ul className="rvo-list">
              {(data?.hits || []).slice(0, 80).map((h) => (
                <li key={h.shape_id}><button onClick={() => { const r = regions.find((x) => x.id === h.regions[0]); if (r) { setSel(r.id); zoomTo(r.bounds_norm); } }}>
                  <span>{h.condition}</span>{h.label && <span className="rvo-muted">{h.label}</span>}
                  <span className="rvo-muted" style={{ marginLeft: "auto" }}>{h.qty != null ? `${h.qty.toLocaleString(appLocale())} ${h.unit}` : ""}</span>
                </button></li>
              ))}
            </ul>
          </section>
          {!readOnly && (
            <section>
              <h3>{tx("Carry takeoffs forward")}</h3>
              <p className="rvo-muted" style={{ margin: "0 0 8px" }}><Tx k={"Moves <0/> takeoffs from the earlier sheet onto this one. Those crossing changed linework wait for you below; until you keep them, the originals still count."} c={[data?.shapes_on_base ?? "the"]} /></p>
              <button className="ot-btn ot-btn-sm" onClick={() => setSlip(true)} disabled={!data || busy}>{tx("Slip-sheet…")}</button>
            </section>
          )}
          <section>
            <h3>{tx("Check after revision")}{" "}<span className="rvo-n">{review.length + markupChecks.length}</span></h3>
            {!review.length && !markupChecks.length && <p className="rvo-muted">{tx("Nothing waiting on this sheet.")}</p>}
            <ul className="rvo-list">
              {review.map((r) => (
                <li key={r.id}><button onClick={() => onShowShape?.(r.id)} title={r.reason}>
                  <span className="rvo-flag">⚑</span><span>{r.condition}</span>
                  <span className="rvo-muted" style={{ marginLeft: "auto" }}>{r.qty != null ? `${Math.round(r.qty).toLocaleString(appLocale())} ${r.unit}` : ""}</span>
                </button></li>
              ))}
              {markupChecks.map((m) => (
                <li key={`m-${m.id}`} style={{ display: "flex", gap: 4 }}>
                  <button onClick={() => { const r = regions.find((x) => m.regions.includes(x.id)); if (r) { setSel(r.id); setMode("changes"); zoomTo(r.bounds_norm); } }}
                    title={tx("A markup carried across changed linework — markups never count; check it still says the right thing")}>
                    <span className="rvo-flag">⚑</span><span>{m.type}</span><span className="rvo-muted" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{m.text}</span>
                  </button>
                  {!readOnly && <button className="ot-btn ot-btn-sm" style={{ width: "auto", flex: "none" }} onClick={() => onMarkupChecked?.(m.id)}>{tx("Checked")}</button>}
                </li>
              ))}
            </ul>
          </section>
          </>}
          {data?.notes?.length > 0 && <section className="rvo-muted">{data.notes.map((n, i) => <p key={i} style={{ margin: "0 0 4px" }}>{compareNote(n)}</p>)}</section>}
        </aside>
      </div>
      {slip && (
        <SlipSheetDialog projectId={projectId} files={[fileOf(incoming)]} labelOf={labelOf}
          prefer={{ incoming, base, alignment: alignment ? { ...alignment, method: alignment.method || "manual" } : null }}
          onClose={() => setSlip(false)}
          onApplied={(res) => { setSlip(false); onCarried?.(res); run(); }} />
      )}
    </div>
  );
}
