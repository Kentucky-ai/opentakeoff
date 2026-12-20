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
import { colourScanCompare, earlierIssues, invertAlignment, overlayMatrix, parseColor, regionView, revisionMarkupChecks, revisionReviewItems, twoPointAlignment } from "../lib/revisionView.js";
import { approvalForEntry, entryApproval, entrySummary, ledgerCsv, ledgerQty, possibleNewText, REASON_LABEL, reconMark, regionWords, signed, STATUS_LABEL } from "../lib/revisionLedger.js";
import { fitLabel, fitTone } from "../lib/carryFit.js";
import { alignmentLine, compareHeadline, sheetWithFile, visibleBox } from "../lib/revisionCompareView.js";
import { applyAlignment } from "../lib/revisionView.js";
import { downloadText } from "../lib/totals.js";
import SlipSheetDialog from "./SlipSheetDialog.jsx";
import "./revisionOverlay.css";
import { tx, appLocale } from "../i18n/index.js";
import { hintText, noteText, regionCountText, takeoffs } from "../lib/revisionText.js";

const IMG_PX = 2000;
const one = (k) => String(k || "").replace(/#1$/, "");
// "942Olive Arch Bid Set 09.25.2015.pdf#5" → "942Olive Arch Bid Set 09.25.2015 p.5"
const filePage = (k) => { const m = String(k || "").match(/^(.*?)(?:\.pdf)?(?:#(\d+))?$/i); return `${m[1]} p.${m[2] || 1}`; };
const imgUrl = (pid, sheet, px = IMG_PX, crop = null) => `/api/projects/${encodeURIComponent(pid)}/canvas/sheet-image?${new URLSearchParams({ sheet, px: String(px),
  ...(crop ? { x0: crop[0].toFixed(4), y0: crop[1].toFixed(4), x1: crop[2].toFixed(4), y1: crop[3].toFixed(4) } : {}) })}`;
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

export default function RevisionOverlay({ projectId, sheetKey, pageRevisions, labelOf = (k) => k, numberOf = null, shapes = [], conditions = [],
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
  const [view, setViewState] = useState({ s: 1, x: 0, y: 0 });
  // The view as shown right now. A wheel zoom or a drag moves the paper by writing its CSS transform directly (no React
  // render per step) and commits the view once the gesture stops (B36, plan 2.7: 50 fps at 1920).
  const liveRef = useRef(view);
  const paperRef = useRef(null);
  const gesture = useRef(null);
  const setView = useCallback((v) => {
    const next = typeof v === "function" ? v(liveRef.current) : v;
    liveRef.current = next;
    setViewState(next);
  }, []);
  const [fit, setFit] = useState(1);                    // display px per base canvas px at view.s = 1
  const [slip, setSlip] = useState(false);
  const [tab, setTab] = useState("regions");            // side panel: changed regions, or the delta ledger
  const [showQuiet, setShowQuiet] = useState(false);    // ledger: list the changes that touch no takeoff too
  const [settled, setSettled] = useState({ s: 1, x: 0, y: 0 });   // the view once a zoom or pan has stopped (B36)
  const [showMinor, setShowMinor] = useState(false);
  const rasterRef = useRef(null);                       // the scan pair's coloured compare, made once per result (B36)
  const viewRef = useRef(null);
  const lineRef = useRef(null);
  const drag = useRef(null);

  useEffect(() => { setBase(issues[0]?.key || ""); setAlignment(null); }, [issues]);
  // zoom and pan move the paper with a CSS transform only; the layers are drawn again once the gesture stops (B36)
  useEffect(() => { const t = setTimeout(() => setSettled(view), 160); return () => clearTimeout(t); }, [view]);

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

  // draw the changes layer: vector segments, or the coloured pixel compare of a scan. It is rasterised at the settled
  // zoom (a wheel step only scales it with CSS), and a scan's compare is coloured once per result, never per zoom (B36).
  const renderS = settled.s;
  useEffect(() => {
    const cv = lineRef.current;
    if (!cv || !data || !W || mode !== "changes" || picking) return;
    let stop = false;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    // Zoomed past 2x, a vector layer is drawn for the part on screen only, at full sharpness (a whole sheet at 8x would
    // be tens of megapixels); otherwise the whole sheet, capped at 4x for memory.
    const vr = viewRef.current?.getBoundingClientRect();
    const tile = data.method === "vector" && renderS > 2 && vr ? visibleBox(settled, vr.width, vr.height, W, H, 0.35) : null;
    const bx = tile || [0, 0, 1, 1];
    let scale = (tile ? Math.min(renderS, 24) : Math.min(Math.max(renderS, 1), 4)) * dpr;
    // a scan's coloured compare is a 2000 px image: drawing it larger only upsamples it, and a 4x layer (24 MP at 1920)
    // made every zoomed-out wheel step slow (plan 2.7)
    if (data.method === "raster") scale = Math.min(scale, Math.max(1, IMG_PX / W));
    const paint = (fn) => {
      const cw = (bx[2] - bx[0]) * W, ch = (bx[3] - bx[1]) * H;
      cv.width = Math.max(1, Math.round(cw * scale)); cv.height = Math.max(1, Math.round(ch * scale));
      cv.style.width = `${cw}px`; cv.style.height = `${ch}px`;
      cv.style.left = `${bx[0] * W}px`; cv.style.top = `${bx[1] * H}px`;
      const ctx = cv.getContext("2d");
      ctx.clearRect(0, 0, cv.width, cv.height);
      fn(ctx);
    };
    // sheet fraction → canvas px of the drawn part
    const fx = (v) => (v - bx[0]) * W * scale, fy = (v) => (v - bx[1]) * H * scale;
    const col = tokens();
    if (data.method === "vector" && data.segments) {
      paint((ctx) => {
        const draw = (flat, color, width, alpha, dash) => {
          if (!flat?.length) return;
          ctx.strokeStyle = color; ctx.globalAlpha = alpha; ctx.lineWidth = width; ctx.setLineDash(dash || []); ctx.beginPath();
          for (let i = 0; i + 3 < flat.length; i += 4) {
            ctx.moveTo(fx(flat[i]), fy(flat[i + 1])); ctx.lineTo(fx(flat[i + 2]), fy(flat[i + 3]));
          }
          ctx.stroke();
        };
        draw(data.segments.unchanged, col.unchanged, Math.max(0.6, 0.7 * dpr), 0.55);
        // revision clouds and delta tags: annotation, drawn quietly (they are hints, not changes)
        draw(data.segments.annotation, col.warn, Math.max(0.8, 0.9 * dpr), 0.45);
        draw(data.segments.removed, col.removed, Math.max(1.6, 1.8 * dpr), 1);
        draw(data.segments.added, col.added, Math.max(1.6, 1.8 * dpr), 1);
        ctx.globalAlpha = 1; ctx.setLineDash([]);
      });
    } else if (data.method === "raster") {
      const key = [projectId, base, incoming, al?.dx, al?.dy, al?.scale, al?.rotation, col.removed, col.added].join("|");
      const blit = (img) => paint((ctx) => { ctx.imageSmoothingEnabled = true; ctx.drawImage(img, 0, 0, cv.width, cv.height); });
      if (rasterRef.current?.key === key) blit(rasterRef.current.img);
      else (async () => {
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
          rasterRef.current = { key, img: tmp };
          if (!stop) blit(tmp);
        } catch (e) { if (!stop) setErr(e.message); }
      })();
    }
    return () => { stop = true; };
  }, [data, W, H, mode, picking, renderS, data?.method === "vector" && renderS > 2 ? settled : null, projectId, base, incoming]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Cross-fade, zoomed in: a sharp tile of each sheet over the visible part (the whole-sheet image is 2000 px; B55)
  const fadeTile = useMemo(() => {
    if (mode !== "fade" || picking || !W || !bpx || !ipx || settled.s < 1.6 || !viewRef.current) return null;
    const r = viewRef.current.getBoundingClientRect();
    const box = visibleBox(settled, r.width, r.height, W, H);
    if (!box) return null;
    const corners = [[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]]
      .map(([x, y]) => invertAlignment(al, x * bpx[0], y * bpx[1])).map(([x, y]) => [x / ipx[0], y / ipx[1]]);
    const cl = (v) => Math.max(0, Math.min(1, v));
    const ib = [cl(Math.min(...corners.map((c) => c[0]))), cl(Math.min(...corners.map((c) => c[1]))),
      cl(Math.max(...corners.map((c) => c[0]))), cl(Math.max(...corners.map((c) => c[1])))];
    if (ib[2] - ib[0] < 0.002 || ib[3] - ib[1] < 0.002) return { base: box, incoming: null };
    return { base: box, incoming: ib };
  }, [mode, picking, W, H, settled, al, bpx?.[0], bpx?.[1], ipx?.[0], ipx?.[1]]);   // eslint-disable-line react-hooks/exhaustive-deps

  // pan + zoom
  // during a gesture: the transform only, on a composited layer; once it stops, one render at the new view
  const moveLive = (v) => {
    liveRef.current = v;
    const el = paperRef.current;
    // its own composited layer only while the gesture runs: a layer kept with will-change: transform is rastered at
    // the scale it started at, so a zoomed cross-fade (and its sharp tile) stayed blurry once settled (H01-18)
    if (el) { el.classList.add("is-moving"); el.style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.s})`; }
    clearTimeout(gesture.current);
    gesture.current = setTimeout(() => {
      gesture.current = null;
      paperRef.current?.classList.remove("is-moving");
      setViewState(liveRef.current); setSettled(liveRef.current);
    }, 160);
  };
  useEffect(() => () => clearTimeout(gesture.current), []);
  const onWheel = (e) => {
    if (!viewRef.current) return;
    const r = viewRef.current.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    const v = liveRef.current;
    const s = Math.max(0.5, Math.min(16, v.s * (e.deltaY < 0 ? 1.2 : 1 / 1.2)));
    moveLive({ s, x: mx - ((mx - v.x) * s) / v.s, y: my - ((my - v.y) * s) / v.s });
  };
  useEffect(() => {
    const el = viewRef.current;
    if (!el) return undefined;
    const h = (e) => { e.preventDefault(); onWheel(e); };
    el.addEventListener("wheel", h, { passive: false });
    return () => el.removeEventListener("wheel", h);
  });
  const onDown = (e) => { if (!picking && e.button === 0) { drag.current = { x: e.clientX, y: e.clientY, v: liveRef.current }; e.currentTarget.setPointerCapture?.(e.pointerId); } };
  const onMove = (e) => { const d = drag.current; if (d) moveLive({ ...d.v, x: d.v.x + e.clientX - d.x, y: d.v.y + e.clientY - d.y }); };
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
    let a;
    try { a = twoPointAlignment(next.base, next.incoming); }
    catch (x) { setErr(x.message); setPicking({ step: 0, base: [], incoming: [] }); return; }
    setAlignment(a); setPicking(null);
    // kept with the project: reopening Compare, the ledger and the carry use it (plan 1.4, B13)
    api.savePairAlignment(projectId, { base, incoming, dx: a.dx, dy: a.dy, scale: a.scale, rotation: a.rotation,
      method: a.method || "manual_two_point", points: { base: next.base, incoming: next.incoming } })
      .catch((x) => setErr(tx("Your alignment was used here but not kept: {{why}}", { why: x.message || String(x) })));
  };

  // a modal dialog: focus moves in, Tab stays inside, Escape cancels the align picks or closes (plan 1.7)
  const rootRef = useRef(null);
  const keysRef = useRef({});
  keysRef.current = { picking, slip, onClose };
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return undefined;
    const before = document.activeElement;
    if (!root.contains(document.activeElement)) root.querySelector("[data-autofocus]")?.focus();
    const onKey = (e) => {
      const k = keysRef.current;
      if (k.slip) return;                                         // the slip-sheet dialog on top takes its own keys
      if (e.key === "Escape") {
        e.stopPropagation();
        if (k.picking) setPicking(null); else k.onClose?.();
        return;
      }
      if (e.key !== "Tab") return;
      const f = [...root.querySelectorAll('button:not([disabled]), select:not([disabled]), input:not([disabled]), [tabindex="0"]')]
        .filter((el) => el.getClientRects().length);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!root.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey, true);
    return () => { window.removeEventListener("keydown", onKey, true); if (before?.focus && document.contains(before)) before.focus(); };
  }, []);
  const forgetAlignment = () => {
    setAlignment(null);
    if (data?.alignment?.saved) api.forgetPairAlignment(projectId, base, incoming).then(() => run()).catch((x) => setErr(x.message || String(x)));
  };

  const hitIds = useMemo(() => new Set((data?.hits || []).map((h) => h.shape_id)), [data]);
  const baseShapes = useMemo(() => shapes.filter((s) => one(s.sheet_id) === one(base) && hitIds.has(s.id) && s.verts_norm?.length), [shapes, base, hitIds]);
  const review = useMemo(() => revisionReviewItems(shapes, conditions, { sheetId: incoming }), [shapes, conditions, incoming]);
  const markupChecks = useMemo(() => revisionMarkupChecks(markups, { sheetId: incoming }), [markups, incoming]);
  const regions = data?.regions || [];
  const hints = data?.hints || [];
  const issueChanges = data?.sheet_issue_changes || [];
  const minorText = data?.minor_text || [];
  const quality = data?.alignment?.quality || null;
  const warning = data?.alignment?.warning || null;
  const col = tokens();
  const ledger = data?.ledger || null;
  const pair = { base, incoming };
  const entries = ledger?.entries || [];
  // a change with possible new items (counted symbols the new sheet adds, no count on them) is never hidden (B15)
  const busyEntries = entries.filter((e) => e.lines?.length || e.kind === "unattributed" || e.possible_new?.length);
  const quietEntries = entries.filter((e) => !e.lines?.length && e.kind !== "unattributed" && !e.possible_new?.length);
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
  const issueText = (it) => {
    if (it.kind === "revision_row") {
      if (it.type === "row_added") return tx("revision {{key}} added: {{text}}", { key: it.key, text: it.after || "" });
      if (it.type === "row_removed") return tx("revision {{key}} removed: {{text}}", { key: it.key, text: it.before || "" });
      if (it.type === "cell") return tx("revision {{key}} {{column}}: {{before}} → {{after}}", { key: it.key, column: it.column || "", before: it.before || "—", after: it.after || "—" });
      return it.summary || "";
    }
    if (it.kind === "linework") return tx("title block linework changed ({{n}} lines)", { n: it.count });
    if (it.kind === "pixels") return tx("title block changed ({{n}} changed pixels)", { n: (it.count || 0).toLocaleString(appLocale()) });
    const lab = it.label ? `${it.label} ` : "";
    if (it.type === "modified") return `${lab}${it.before} → ${it.after}`;
    if (it.type === "added") return tx("{{label}}added: {{text}}", { label: lab, text: it.after });
    if (it.type === "removed") return tx("{{label}}removed: {{text}}", { label: lab, text: it.before });
    return it.summary || "";
  };

  if (!issues.length) {
    return (
      <div className="rvo-root" role="dialog" aria-modal="true" aria-label={tx("Compare revisions")} ref={rootRef}>
        <div className="rvo-head"><Icon name="revisions" size={18} /><strong className="rvo-title">{tx("Compare revisions")}</strong><div style={{ flex: 1 }} />
          <button className="rvo-close" onClick={onClose} data-autofocus>{tx("✕ Close")}</button></div>
        <p style={{ padding: 24 }} className="rvo-muted">{labelOf(sheetKey)}{" "}{tx("re-issues no earlier sheet. Record the addendum (Addenda) so its pages are linked to the sheets they replace.")}</p>
      </div>
    );
  }

  return (
    <div className="rvo-root" role="dialog" aria-modal="true" aria-label={tx("Compare revisions")} ref={rootRef}>
      <div className="rvo-head">
        <Icon name="revisions" size={18} />
        <strong className="rvo-title">{tx("Compare revisions")}</strong>
        <label className="rvo-sub">{tx("earlier")}{" "} 
          <select value={base} onChange={(e) => { setBase(e.target.value); setAlignment(null); }} name="rv-base" aria-label={tx("Earlier issue")}>
            {issues.map((i) => <option key={i.key} value={i.key}>{i.label} · {sheetWithFile(labelOf, i.key)}</option>)}
          </select>
        </label>
        <span className="rvo-sub" title={incoming}>{tx("→ new")}{" "}<strong style={{ color: "var(--ink)" }}>{sheetWithFile(labelOf, incoming)}</strong></span>
        <div className="rvo-seg" role="group" aria-label={tx("View")}>
          <button aria-pressed={mode === "changes"} onClick={() => setMode("changes")}>{tx("Changes")}</button>
          <button aria-pressed={mode === "fade"} onClick={() => setMode("fade")}>{tx("Cross-fade")}</button>
        </div>
        <div style={{ flex: 1 }} />
        <button className="rvo-close" onClick={onClose} title={tx("Back to the canvas")} data-autofocus>{tx("✕ Close")}</button>
      </div>
      <div className="rvo-body">
        <div ref={viewRef} className={`rvo-view${picking ? " rvo-picking" : ""}`} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp}>
          {W > 0 && (
            <div ref={paperRef} className="rvo-paper" style={{ width: picking ? pickW : W, height: picking ? pickH : H, transform: `translate(${liveRef.current.x}px, ${liveRef.current.y}px) scale(${liveRef.current.s})` }}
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
                  <div className="rvo-layer" style={{ width: W, height: H, opacity: 1 - fade / 100 }}>
                    <img src={imgUrl(projectId, base)} alt={tx("earlier sheet")} style={{ width: W, height: H }} draggable="false" />
                    {fadeTile?.base && <img src={imgUrl(projectId, base, IMG_PX, fadeTile.base)} alt="" aria-hidden="true" draggable="false" data-testid="rv-fade-tile"
                      style={{ left: fadeTile.base[0] * W, top: fadeTile.base[1] * H, width: (fadeTile.base[2] - fadeTile.base[0]) * W, height: (fadeTile.base[3] - fadeTile.base[1]) * H }} />}
                  </div>
                  {ipx && <div className="rvo-layer" style={{ width: ipx[0] * fit, height: ipx[1] * fit, opacity: fade / 100, transformOrigin: "0 0", transform: overlayMatrix(al, fit) }}>
                    <img src={imgUrl(projectId, incoming)} alt={tx("new sheet")} draggable="false" style={{ width: ipx[0] * fit, height: ipx[1] * fit }} />
                    {fadeTile?.incoming && <img src={imgUrl(projectId, incoming, IMG_PX, fadeTile.incoming)} alt="" aria-hidden="true" draggable="false"
                      style={{ left: fadeTile.incoming[0] * ipx[0] * fit, top: fadeTile.incoming[1] * ipx[1] * fit,
                        width: (fadeTile.incoming[2] - fadeTile.incoming[0]) * ipx[0] * fit, height: (fadeTile.incoming[3] - fadeTile.incoming[1]) * ipx[1] * fit }} />}
                  </div>}
                </>
              ) : (
                <>
                  <canvas ref={lineRef} aria-label={tx("Changed linework: removed red, added cobalt, unchanged grey")} />
                  <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`}>
                    {hints.filter((h) => h.polygon_norm?.length >= 3).map((h) => {
                      const pts = h.polygon_norm.map(([x, y]) => [x * W, y * H]);
                      const top = pts.reduce((a, p) => (p[1] < a[1] || (p[1] === a[1] && p[0] > a[0]) ? p : a), pts[0]);
                      return (
                        <g key={h.id} data-hint={h.id} data-hint-empty={h.empty ? "true" : undefined}>
                          <polygon points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke={col.warn}
                            strokeWidth={1.4 / view.s} strokeDasharray={`${5 / view.s} ${4 / view.s}`} opacity={sel === h.id ? 1 : 0.8} />
                          <text x={top[0]} y={top[1] - 6 / view.s} fontSize={12 / view.s} fill={col.warn} fontWeight="700"
                            textAnchor="end">{h.rev ? `Δ${h.rev}` : tx("cloud")}</text>
                        </g>
                      );
                    })}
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
                    <div key={r.id} className={`rvo-region${sel === r.id ? " is-sel" : ""}${r.outside_cloud ? " is-unclouded" : ""}`} data-region={r.id}
                      tabIndex={0} role="button" aria-pressed={sel === r.id} aria-label={tx("Change {{n}}: {{what}}", { n: i + 1, what: regionWords(r) || regionCountText(r, data?.method) })}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSel(r.id); zoomTo(r.bounds_norm); } }}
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
            <button role="tab" id="rvo-tab-regions" aria-controls="rvo-panel-regions" aria-selected={tab === "regions"} aria-pressed={tab === "regions"} tabIndex={tab === "regions" ? 0 : -1} onClick={() => setTab("regions")}
              onKeyDown={(e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { setTab("ledger"); document.getElementById("rvo-tab-ledger")?.focus(); } }}>{tx("Changes")}</button>
            <button role="tab" id="rvo-tab-ledger" aria-controls="rvo-panel-ledger" aria-selected={tab === "ledger"} aria-pressed={tab === "ledger"} tabIndex={tab === "ledger" ? 0 : -1} onClick={() => setTab("ledger")} data-testid="rv-ledger-tab"
              onKeyDown={(e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { setTab("regions"); document.getElementById("rvo-tab-regions")?.focus(); } }}>
              {tx("Delta ledger")}{" "}<span className="rvo-n">{busyEntries.filter((e) => e.kind !== "unattributed").length}</span></button>
          </div>
          {tab === "ledger" && (
            <section className="rvo-ledger" data-testid="rv-ledger" role="tabpanel" id="rvo-panel-ledger" aria-labelledby="rvo-tab-ledger">
              {!ledger && <p className="rvo-muted">{busy ? tx("Comparing the sheets…") : tx("No ledger for this pair.")}</p>}
              {ledger && !ledger.measured && <p className="rvo-note">{tx("Nothing is carried onto the new sheet yet: the quantities below are at risk, not changes. Carry the takeoffs forward (Changes → Slip-sheet…) to measure the difference.")}</p>}
              {ledger && ledger.pending > 0 && <p className="rvo-note">{ledger.pending === 1 ? tx("1 takeoff waits for your review in Check after revision; until you keep it, the original keeps counting and its change shows as 0.") : tx("{{n}} takeoffs wait for your review in Check after revision; until you keep them, the originals keep counting and their change shows as 0.", { n: ledger.pending })}</p>}
              {ledger?.unmeasured?.length > 0 && <p className="rvo-note">{ledger.unmeasured.length === 1 ? tx("1 takeoff has no quantity yet (no scale on its sheet): it is listed but left out of the totals.") : tx("{{n}} takeoffs have no quantity yet (no scale on their sheet): they are listed but left out of the totals.", { n: ledger.unmeasured.length })}</p>}
              {ledger && ledger.reconciliation.length > 0 && (
                <table className="rvo-recon" aria-label={tx("Reconciliation")}>
                  <thead><tr><th>{tx("Condition")}</th><th>{tx("Before")}</th><th>{tx("After")}</th><th>{tx("Net change")}</th><th>{tx("From changes")}</th><th>{tx("Elsewhere")}</th><th aria-label={tx("Reconciles")} /></tr></thead>
                  <tbody>
                    {ledger.reconciliation.map((r) => {
                      const v = (x) => { const q = ledgerQty(x, r.unit, units); return q.value == null ? "—" : q.value.toLocaleString(locale); };
                      const d = (x) => { const q = ledgerQty(x, r.unit, units); return q.value == null ? "—" : signed(q.value, locale); };
                      return (
                        <tr key={`${r.condition_id || ""}:${r.unit}`} data-unit={r.unit} data-condition={r.condition || ""}>
                          <td>{r.condition ? <>{r.condition} <span className="rvo-muted">{ledgerQty(0, r.unit, units).unit}</span></> : ledgerQty(0, r.unit, units).unit}</td>
                          <td>{v(r.before)}</td><td>{v(r.after)}</td><td><strong>{d(r.delta)}</strong></td>
                          <td>{d(r.attributed)}</td><td className={Math.abs(r.unattributed || 0) >= 0.01 ? "rvo-flag" : ""}>{d(r.unattributed)}</td>
                          <td title={reconMark(r).why} className={reconMark(r).mark === "⚠" ? "rvo-flag" : ""}>{reconMark(r).mark}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
              {ledger && (
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <button className="ot-btn ot-btn-sm" onClick={exportLedger} disabled={!ledger.entries.length}>{tx("Export CSV")}</button>
                  {quietEntries.length > 0 && <label className="rvo-muted"><input type="checkbox" checked={showQuiet} onChange={(e) => setShowQuiet(e.target.checked)} />{" "}{quietEntries.length === 1 ? tx("show the 1 change that touches no takeoff") : tx("show the {{n}} changes that touch no takeoff", { n: quietEntries.length })}</label>}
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
                              {l.state === "review"
                                // waiting for review: the original still counts; never "320 → 320" (B04, B40): the proposal, or "?" to re-measure
                                ? <span className="rvo-line-q">{l.fit === "new" ? tx("new") : tx("{{q}} (old)", { q: qty(l.before, l.unit) })}{" → "}
                                    {l.proposed != null && !["lost", "remeasure", "removed"].includes(l.fit) ? <strong>{tx("{{q}} proposed", { q: qty(l.proposed, l.unit) })}</strong>
                                      : l.fit === "removed" ? <strong>{tx("0 (symbol gone)")}</strong> : <strong>{tx("? (re-measure)")}</strong>}</span>
                                : <span className="rvo-line-q">{qty(l.before, l.unit)}{" → "}{ledger.measured ? qty(l.after, l.unit) : "?"}
                                  {l.delta != null && Math.abs(l.delta) >= 0.01 && <strong>{" "}{signed(ledgerQty(l.delta, l.unit, units).value, locale)}</strong>}</span>}
                              {l.fit && <span className={`rvo-chip rvo-fit rvo-fit-${fitTone(l.fit)}`} data-fit={l.fit}>{fitLabel(l.fit)}</span>}
                              {l.pending_id && <button className="rvo-link" onClick={() => onShowShape?.(l.pending_id)}>{tx("review the suggestion")}{l.proposed != null ? ` (${l.fit === "lost" || l.fit === "remeasure" ? "?" : qty(l.proposed, l.unit)})` : ""}</button>}
                            </li>
                          ))}
                          {e.lines.length > 12 && <li className="rvo-muted">{tx("{{n}} more", { n: e.lines.length - 12 })}</li>}
                        </ul>
                      )}
                      {e.possible_new?.length > 0 && <p className="rvo-note rvo-possible-new" data-testid="rv-possible-new">{possibleNewText(e.possible_new)}</p>}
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
          {tab === "regions" && <div role="tabpanel" id="rvo-panel-regions" aria-labelledby="rvo-tab-regions" className="rvo-panel">
          <section>
            <div className="rvo-legend" aria-label={tx("Legend")}>
              <span><i style={{ background: col.removed }} />{tx("removed")}</span>
              <span><i style={{ background: col.added }} />{tx("added")}</span>
              <span><i style={{ background: col.unchanged }} />{tx("unchanged")}</span>
            </div>
            {data && <p className="rvo-muted" style={{ margin: "8px 0 0" }} data-testid="rv-headline">{compareHeadline(data)}</p>}
          </section>
          <section data-testid="rv-alignment">
            <h3>{tx("Alignment")}</h3>
            <p className="rvo-muted" style={{ margin: "0 0 4px" }}>{!al ? "…" : alignmentLine(al)}</p>
            {al?.saved && !alignment && <p className="rvo-muted" style={{ margin: "0 0 4px" }} data-testid="rv-saved-alignment">
              {tx("Your two-point alignment, kept with the project{{by}} — Compare, the ledger and the carry use it.", { by: al.saved.by ? " " + tx("by {{name}}", { name: al.saved.by }) : "" })}</p>}
            {quality && <p className="rvo-muted" style={{ margin: "0 0 8px" }} data-testid="rv-confidence">
              {tx("Confidence {{pct}}%", { pct: Math.round((al?.confidence ?? quality.confidence ?? 0) * 100) })}
              {quality.matched_length_fraction != null ? " · " + tx("{{pct}}% of the linework lines up", { pct: Math.round(quality.matched_length_fraction * 100) }) : ""}
              {quality.ink_overlap != null ? " · " + tx("{{pct}}% of the earlier sheet's ink found", { pct: Math.round(quality.ink_overlap * 100) }) : ""}
            </p>}
            {warning === "misaligned" && <p className="rvo-note" role="alert" data-testid="rv-misaligned">
              {tx("Most of the sheet differs: the sheets may be misaligned. Align them by two points.")}{" "}
              <button className="ot-btn ot-btn-sm" onClick={() => { setMode("changes"); setSel(""); fitView(); setPicking({ step: 0, base: [], incoming: [] }); }} disabled={!data || busy}>{tx("Align by 2 points")}</button></p>}
            {warning === "redrawn" && <p className="rvo-note" data-testid="rv-redrawn">{tx("Most of this sheet was redrawn: little of the earlier linework is on the new sheet, but the frame lines up.")}</p>}
            {warning !== "misaligned" && <button className="ot-btn ot-btn-sm" onClick={() => { setMode("changes"); setSel(""); fitView(); setPicking({ step: 0, base: [], incoming: [] }); }} disabled={!data || busy}>{tx("Align by 2 points")}</button>}
            {(alignment || al?.saved) && <button className="ot-btn ot-btn-sm" style={{ marginLeft: 6 }} onClick={forgetAlignment} data-testid="rv-use-frame"
              title={tx("Forget your two points: the sheets are aligned by their drawing frame again")}>{tx("Use the frame")}</button>}
          </section>
          <section>
            <h3>{tx("Changed regions")}{" "}<span className="rvo-n">{regions.length}</span></h3>
            {!regions.length && data && <p className="rvo-muted">{tx("No linework changed")}{data.method === "raster" ? " " + tx("beyond the scan noise") : ""}.</p>}
            <ul className="rvo-list" data-guide="compare-regions">
              {regions.slice(0, 60).map((r, i) => {
                const words = Array.isArray(r.words) ? r.words.filter((p) => p.kind !== "in_cloud" && p.kind !== "outside_cloud") : [];
                const label = words.length ? regionWords({ words }) : r.text_changes?.length ? entrySummary({ kind: r.text ? "text" : "lines", segment_count: r.segment_count, text_changes: r.text_changes })
                  : r.ink ? tx("text or shading") : r.cloud ? tx("Revision cloud") : regionCountText(r, data.method);
                return (
                  <li key={r.id}><button aria-pressed={sel === r.id} onClick={() => { setSel(r.id); setMode("changes"); zoomTo(r.bounds_norm); }} data-region-row={r.id}>
                    <span className="rvo-n">{i + 1}</span>
                    <span className={`rvo-kind-${r.type} rvo-kind-dot`} aria-hidden="true">●</span>
                    <span className="rvo-region-words" data-ink-region={r.ink ? "true" : undefined}>{label}
                      {r.in_cloud ? <span className="rvo-chip rvo-chip-cloud">{r.in_cloud.rev ? tx("inside cloud Δ{{rev}}", { rev: r.in_cloud.rev }) : tx("inside a revision cloud")}</span>
                        : r.outside_cloud ? <span className="rvo-chip rvo-chip-out" data-outside-cloud="true">{tx("outside any cloud")}</span> : null}</span>
                    {r.shape_ids.length > 0 && <span className="rvo-flag" style={{ marginLeft: "auto" }}>{takeoffs(r.shape_ids.length)}</span>}
                  </button></li>
                );
              })}
            </ul>
            {regions.length > 60 && <p className="rvo-muted">{tx("{{n}} more — zoom in on the sheet.", { n: regions.length - 60 })}</p>}
          </section>
          {hints.length > 0 && (
            <section data-testid="rv-hints">
              <h3>{tx("Revision clouds")}{" "}<span className="rvo-n">{hints.length}</span></h3>
              <ul className="rvo-list">
                {hints.map((h) => (
                  <li key={h.id}><button aria-pressed={sel === h.id} onClick={() => { setSel(h.id); setMode("changes"); zoomTo(h.bounds_norm); }} data-hint-row={h.id}>
                    <span className="rvo-n rvo-n-hint">{h.rev ? `Δ${h.rev}` : "☁"}</span>
                    <span className="rvo-muted" data-hint-text>{hintText(h, warning)}</span>
                    {h.shape_ids?.length > 0 && <span className="rvo-flag" style={{ marginLeft: "auto" }}>{takeoffs(h.shape_ids.length)}</span>}
                  </button></li>
                ))}
              </ul>
            </section>
          )}
          {issueChanges.length > 0 && (
            <section data-testid="rv-issue">
              <h3>{tx("Title block")}{" "}<span className="rvo-n">{issueChanges.length}</span></h3>
              <ul className="rvo-list">
                {issueChanges.slice(0, 20).map((it) => (
                  <li key={it.id}><button onClick={() => { if (it.bounds_norm) { setSel(""); setMode("changes"); zoomTo(it.bounds_norm); } }} data-issue-row={it.id}>
                    <span className="rvo-muted">{issueText(it)}</span></button></li>
                ))}
              </ul>
            </section>
          )}
          {minorText.length > 0 && (
            <section data-testid="rv-minor">
              <button className="rvo-link" onClick={() => setShowMinor(!showMinor)} aria-expanded={showMinor}>
                {tx("Minor text ({{n}})", { n: minorText.length })}{" "}{showMinor ? "▾" : "▸"}</button>
              {showMinor && <ul className="rvo-list">
                {minorText.slice(0, 40).map((m, i) => (
                  <li key={i}><button onClick={() => { setSel(""); setMode("changes"); zoomTo(m.bounds_norm); }}>
                    <span className="rvo-muted">{m.reflow ? tx("“{{text}}” moved with the text around it", { text: m.text }) : m.type === "added" ? tx("“{{text}}” added", { text: m.text }) : tx("“{{text}}” removed", { text: m.text })}</span>
                  </button></li>
                ))}
              </ul>}
            </section>
          )}
          <section>
            <h3>{tx("Takeoffs on changed linework")}{" "}<span className="rvo-n">{data?.hits?.length || 0}</span></h3>
            {data && !data.hits.length && <p className="rvo-muted">{data.shapes_on_base === 1 ? tx("The 1 takeoff on the earlier sheet crosses no change.") : data.shapes_on_base ? tx("None of the {{shapes_on_base}} takeoffs on the earlier sheet cross a change.", { shapes_on_base: data.shapes_on_base })
              // takeoff still counting on an older issue of this sheet is carried with it: say so, not "no takeoffs" beside
              // "Moves 3 takeoffs" (verify-a H02 replay)
              : data.shapes_to_carry > 0 ? tx("No takeoff on the earlier sheet itself: the takeoff below still counts on an older issue of this sheet and is carried with it.")
              : tx("The earlier sheet has no takeoffs.")}</p>}
            <ul className="rvo-list">
              {(data?.hits || []).slice(0, 80).map((h) => (
                <li key={h.shape_id}><button onClick={() => { const r = regions.find((x) => x.id === h.regions[0]); if (r) { setSel(r.id); zoomTo(r.bounds_norm); } }}>
                  <span>{h.condition}</span>{h.label && <span className="rvo-muted">{h.label}</span>}
                  <span className="rvo-muted" style={{ marginLeft: "auto" }}>{h.qty != null ? qty(h.qty, h.unit) : ""}
                    {/* what waits on the new sheet (B40): its re-fitted quantity, or "?" for an outline to re-measure */}
                    {h.after_shape_id ? ` → ${h.after != null && !["lost", "remeasure"].includes(h.state) ? qty(h.after, h.after_unit || h.unit) : "?"}` : ""}
                    {/* before any carry: what the re-fit would make of it (H08-B8), never "320 → 320" */}
                    {!h.after_shape_id && h.proposed_state && h.proposed_state !== "moved"
                      ? ` → ${h.proposed != null ? tx("{{q}} proposed", { q: qty(h.proposed, h.proposed_unit || h.unit) }) : "?"}` : ""}</span>
                </button></li>
              ))}
            </ul>
          </section>
          {!readOnly && (
            <section>
              <h3>{tx("Carry takeoffs forward")}</h3>
              <p className="rvo-muted" style={{ margin: "0 0 8px" }}>{(() => { const n = data?.shapes_to_carry ?? data?.shapes_on_base; return n === 0
                ? tx("The earlier sheet has no takeoff to carry onto this one.") : n === 1
                ? tx("Moves 1 takeoff from the earlier sheet onto this one. If it crosses changed linework it waits for you below; until you keep it, the original still counts.")
                : n != null ? tx("Moves {{n}} takeoffs from the earlier sheet onto this one. Those crossing changed linework wait for you below; until you keep them, the originals still count.", { n })
                : tx("Moves the takeoffs from the earlier sheet onto this one. Those crossing changed linework wait for you below; until you keep them, the originals still count."); })()}</p>
              <button className="ot-btn ot-btn-sm" onClick={() => setSlip(true)} disabled={!data || busy}>{tx("Slip-sheet…")}</button>
            </section>
          )}
          <section>
            <h3>{tx("Check after revision")}{" "}<span className="rvo-n">{review.length + markupChecks.length}</span></h3>
            {!review.length && !markupChecks.length && <p className="rvo-muted">{tx("Nothing waiting on this sheet.")}</p>}
            <ul className="rvo-list">
              {review.map((r) => (
                <li key={r.id} data-fit={r.fit || ""}><button onClick={() => onShowShape?.(r.id)} title={[r.reason, r.fitWhy].filter(Boolean).join(" — ")}>
                  <span className="rvo-flag">⚑</span><span>{r.condition}{r.label ? <span className="rvo-muted">{" "}{r.label}</span> : null}</span>
                  {r.fit && <span className={`rvo-chip rvo-fit rvo-fit-${r.fitTone}`}>{r.fitLabel}</span>}
                  <span className="rvo-muted" style={{ marginLeft: "auto" }}>{r.qtyLine || (r.qty != null ? `${Math.round(r.qty).toLocaleString(appLocale())} ${r.unit}` : "")}</span>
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
          </div>}
          {data?.notes?.length > 0 && <section className="rvo-muted" data-testid="rv-notes">{data.notes.map((n, i) => <p key={i} style={{ margin: "0 0 4px" }}>{noteText(n)}</p>)}</section>}
        </aside>
      </div>
      {slip && (
        <SlipSheetDialog projectId={projectId} files={[fileOf(incoming)]} labelOf={labelOf} numberOf={numberOf}
          prefer={{ incoming, base, alignment: alignment ? { ...alignment, method: alignment.method || "manual" } : null }}
          onClose={() => setSlip(false)}
          onApplied={(res) => { setSlip(false); onCarried?.(res); run(); }} />
      )}
    </div>
  );
}
