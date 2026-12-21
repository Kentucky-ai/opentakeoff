// The suite screen every computer-vision model plugs into (owner 2026-12-01): the open-source Doors suite's side panel
// (Kentucky-ai/opentakeoff web/src/components/DoorsSuitePanel.jsx) made generic. What was found on the sheet and how
// many match the schedule or legend, "Add N to estimate", the schedule split below the plan ("Close the schedule"),
// To review / All / Types / Schedule tabs, Checked / Needs a look on each row, and every item's card. Stateless: the
// canvas owns the reads and answers; an adapter (lib/cvSuite.js) turns a model's reading into the SuiteView rendered
// here, and this reports clicks.
import React from "react";
import { pct, band } from "../lib/cvSuite.js";
import { tx } from "../i18n/index.js";
import { authedFetch } from "../authToken.js";
import "./cvSuitePanel.css";

// ── a picture of each find: the piece of the plan the model found it on, the find outlined (owner 2026-12-01: "I just
// don't know what this is" — numbers and words alone did not show what the model found) ───────────────────────────────
const THUMBS = new Map();          // url -> object URL, kept for the session (the plan does not change under a read)

/** The find's bounds as page fractions, from its plan shape (box, line, area or door), or null. */
export function itemBounds(it) {
  const p = it?.plan;
  if (!p) return null;
  if (p.kind === "box" && Array.isArray(p.box)) return p.box;
  if (p.kind === "door" && Array.isArray(p.bbox)) return p.bbox;
  const pts = p.outline || p.points;
  if (Array.isArray(pts) && pts.length) {
    const xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
  return null;
}

// the find drawn as the canvas draws it (CvSuite.jsx CvSuiteOverlay): a door's leaf and swing arc and its jamb, a wall's
// run or outline, an area's outline, in the crop's own 0..100 box
function ThumbShape({ plan, crop, color }) {
  const W = crop[2] - crop[0], H = crop[3] - crop[1];
  const X = (q) => ((q[0] - crop[0]) / W) * 100, Y = (q) => ((q[1] - crop[1]) / H) * 100;
  const stroke = { fill: "none", stroke: color, strokeWidth: 2.4, vectorEffect: "non-scaling-stroke", strokeLinecap: "round", strokeLinejoin: "round" };
  let body = null;
  if (plan.kind === "door") {
    const paths = (plan.leaves || []).map((l, j) => {
      const R = Math.hypot(X(l.tip) - X(l.hinge), Y(l.tip) - Y(l.hinge));
      const cross = (X(l.tip) - X(l.hinge)) * (Y(l.end) - Y(l.hinge)) - (Y(l.tip) - Y(l.hinge)) * (X(l.end) - X(l.hinge));
      return <path key={j} d={`M${X(l.hinge)},${Y(l.hinge)} L${X(l.tip)},${Y(l.tip)} A${R},${R} 0 0 ${cross > 0 ? 1 : 0} ${X(l.end)},${Y(l.end)}`} />;
    });
    if (plan.jamb) paths.push(<path key="j" d={`M${X(plan.jamb[0])},${Y(plan.jamb[0])} L${X(plan.jamb[1])},${Y(plan.jamb[1])}`} strokeWidth={3.4} />);
    if (plan.box) paths.push(<polygon key="b" points={plan.box.map((q) => `${X(q)},${Y(q)}`).join(" ")} />);
    body = <g style={stroke}>{paths}</g>;
  } else if (plan.outline || plan.kind === "area") {
    const pts = plan.outline || plan.points;
    body = <g>
      <polygon points={pts.map((q) => `${X(q)},${Y(q)}`).join(" ")} style={{ ...stroke, strokeWidth: 1.4, fill: color, fillOpacity: 0.25 }} />
      {plan.kind === "line" && (plan.branches || [plan.points]).map((b, j) => <polyline key={j} points={b.map((q) => `${X(q)},${Y(q)}`).join(" ")} style={{ ...stroke, strokeWidth: 3 }} />)}
    </g>;
  } else if (plan.points) {
    body = <polyline points={plan.points.map((q) => `${X(q)},${Y(q)}`).join(" ")} style={{ ...stroke, strokeWidth: 4, strokeOpacity: 0.85 }} />;
  }
  return <svg className="cv-thumb-svg" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">{body}</svg>;
}

function PlanThumb({ projectId, sheet, bounds, color, plan = null, size = 92 }) {
  const [src, setSrc] = React.useState(null);
  const [ratio, setRatio] = React.useState(null);   // the crop's own width / height: the picture is never stretched
  const ok = projectId && sheet && Array.isArray(bounds) && bounds.every((v) => Number.isFinite(v) && v >= -0.01 && v <= 1.01);
  // the crop: the find with room around it (at least 3% of the sheet, square-ish), so it reads as a piece of the plan
  const crop = React.useMemo(() => {
    if (!ok) return null;
    const [x0, y0, x1, y1] = bounds;
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const half = Math.max(0.018, (x1 - x0) * 0.75, (y1 - y0) * 1.1);
    const hx = half, hy = half * 1.5;   // the sheet is wider than tall: about square on screen
    const c = [Math.max(0, cx - hx), Math.max(0, cy - hy), Math.min(1, cx + hx), Math.min(1, cy + hy)];
    return c.map((v) => Math.round(v * 10000) / 10000);
  }, [ok, bounds]);  // eslint-disable-line react-hooks/exhaustive-deps
  const url = crop ? `/api/projects/${encodeURIComponent(projectId)}/canvas/sheet-image?sheet=${encodeURIComponent(sheet)}&x0=${crop[0]}&y0=${crop[1]}&x1=${crop[2]}&y1=${crop[3]}&px=240` : null;
  React.useEffect(() => {
    if (!url) return undefined;
    if (THUMBS.has(url)) { setSrc(THUMBS.get(url)); return undefined; }
    let live = true;
    authedFetch(url).then((r) => (r.ok ? r.blob() : null)).then((b) => {
      if (!b) return;
      const o = URL.createObjectURL(b);
      THUMBS.set(url, o);
      if (live) setSrc(o);
    }).catch(() => {});
    return () => { live = false; };
  }, [url]);
  if (!crop) return null;
  const w = crop[2] - crop[0], h = crop[3] - crop[1];
  const r = [(bounds[0] - crop[0]) / w, (bounds[1] - crop[1]) / h, (bounds[2] - crop[0]) / w, (bounds[3] - crop[1]) / h];
  return (
    <span className="cv-thumb" style={size === "fill" ? { width: "100%", aspectRatio: String(ratio || 1.6) }
      : { width: size, height: ratio ? Math.round(size / Math.max(0.6, Math.min(1.8, ratio))) : size }} aria-hidden="true">
      {src ? <img src={src} alt="" onLoad={(e) => { const t = e.currentTarget; if (t.naturalHeight) setRatio(t.naturalWidth / t.naturalHeight); }} />
        : <span className="cv-thumb-wait" />}
      {plan && plan.kind !== "box" ? <ThumbShape plan={plan} crop={crop} color={color || "var(--cobalt)"} />
        : <span className="cv-thumb-box" style={{ left: `${r[0] * 100}%`, top: `${r[1] * 100}%`, width: `${Math.max(4, (r[2] - r[0]) * 100)}%`,
          height: `${Math.max(4, (r[3] - r[1]) * 100)}%`, borderColor: color || "var(--cobalt)" }} />}
    </span>
  );
}

function Btn({ kind = "plain", children, ...rest }) {
  return <button type="button" className={`ds-btn ds-btn-${kind}`} {...rest}>{children}</button>;
}

// a door's size schematic from its schedule row (the open-source panel's Elevation), not the architect's elevation
function Elevation({ e, color }) {
  const W = 112, H = 196, pad = 10, gap = 2;
  const leaves = e.leaves;
  const lw = (W - pad * 2 - gap * (leaves - 1)) / leaves;
  return (
    <svg className="ds-elev" width={W} height={H + 16} viewBox={`0 0 ${W} ${H + 16}`} role="img"
      aria-label={tx("Door {{mark}} drawn from its schedule row. A size schematic, not the architect's elevation.", { mark: e.mark })}>
      <rect x={2} y={2} width={W - 4} height={H - 2} fill="none" stroke="currentColor" strokeWidth={2.5} opacity={0.7} />
      {Array.from({ length: leaves }, (_, k) => {
        const x = pad + k * (lw + gap);
        const knobX = leaves === 2 ? (k === 0 ? x + lw - 8 : x + 8) : x + lw - 8;
        return (
          <g key={k}>
            <rect x={x} y={pad} width={lw} height={H - pad} fill="var(--paper-bright)" stroke={color} strokeWidth={2} />
            {e.glass && <rect x={x + lw * 0.22} y={pad + 18} width={lw * 0.56} height={(H - pad) * 0.34} fill="none" stroke={color} strokeWidth={1.4} opacity={0.8} />}
            <circle cx={knobX} cy={pad + (H - pad) * 0.52} r={2.6} fill={color} />
          </g>
        );
      })}
      <text x={W / 2} y={H + 13} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.75}>{e.size}</text>
    </svg>
  );
}

const fi = (ft) => { if (ft == null) return ""; const t = Math.round(ft * 12 * 2) / 2; const f = Math.floor(t / 12), i = t - f * 12;
  return `${f}'-${Number.isInteger(i) ? i : i.toFixed(1)}"`; };

// a window drawn from its schedule row: the wall from the floor, the window at its sill and head, how it opens
function WindowElevation({ e, color }) {
  const W = 260, H = 210, pad = 30;
  if (/SKYLIGHT/.test(e.op)) {   // a skylight is seen from below: its opening in the ceiling
    const k = Math.min((W - 2 * pad) / e.w, (H - 2 * pad) / e.h), w = e.w * k, h = e.h * k, x = (W - w) / 2, y = (H - h) / 2;
    return (
      <svg className="ds-elev cv-elev" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={tx("Skylight {{mark}} from its schedule row", { mark: e.mark })}>
        <rect x={x} y={y} width={w} height={h} fill="var(--paper-bright)" stroke={color} strokeWidth={2.4} />
        <path d={`M${x},${y} L${x + w},${y + h} M${x + w},${y} L${x},${y + h}`} stroke={color} strokeWidth={1} opacity={0.6} />
        <text x={W / 2} y={y - 8} textAnchor="middle" fontSize={11} fill="currentColor">{fi(e.w)}</text>
        <text x={x + w + 6} y={y + h / 2} fontSize={11} fill="currentColor" dominantBaseline="middle">{fi(e.h)}</text>
        <text x={W / 2} y={H - 6} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.75}>{tx("skylight, seen from below")}</text>
      </svg>
    );
  }
  const top = Math.max((e.head ?? (e.sill ?? 3) + e.h) + 1.5, 8);
  const k = Math.min((H - pad - 18) / top, (W - 2 * pad - 40) / Math.max(e.w + 2, 4));
  const floorY = H - 18, wx = (W - e.w * k) / 2 - 10, ww = e.w * k, wh = e.h * k;
  const sill = e.sill ?? (top - e.h) / 2, wy = floorY - (sill + e.h) * k;
  const panes = /SLID/.test(e.op) ? 2 : /DOUBLE|SINGLE HUNG|HUNG/.test(e.op) ? 2 : 1;
  const vertical = /HUNG/.test(e.op);
  return (
    <svg className="ds-elev cv-elev" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={tx("Window {{mark}} drawn from its schedule row. A size schematic, not the architect's elevation.", { mark: e.mark })}>
      <rect x={wx - 26} y={floorY - top * k} width={ww + 52} height={top * k} fill="var(--tint-08)" stroke="currentColor" strokeOpacity={0.25} />
      <line x1={wx - 40} y1={floorY} x2={wx + ww + 40} y2={floorY} stroke="currentColor" strokeWidth={2} opacity={0.6} />
      <rect x={wx} y={wy} width={ww} height={wh} fill="var(--paper-bright)" stroke={color} strokeWidth={2.6} />
      {Array.from({ length: panes }, (_, j) => {
        const px = vertical ? wx : wx + (ww / panes) * j, py = vertical ? wy + (wh / panes) * j : wy;
        const pw = vertical ? ww : ww / panes, ph = vertical ? wh / panes : wh;
        return <g key={j}>
          <rect x={px + 4} y={py + 4} width={pw - 8} height={ph - 8} fill="color-mix(in srgb, #7cc4e8 22%, transparent)" stroke={color} strokeWidth={1.2} />
          <path d={`M${px + pw * 0.25},${py + ph * 0.7} L${px + pw * 0.45},${py + ph * 0.3} M${px + pw * 0.4},${py + ph * 0.75} L${px + pw * 0.55},${py + ph * 0.45}`} stroke="#fff" strokeWidth={1.6} opacity={0.8} />
        </g>;
      })}
      {/SLID/.test(e.op) && <path d={`M${wx + ww * 0.62},${wy + wh / 2} l${ww * 0.22},0 m-6,-4 l6,4 l-6,4`} stroke={color} strokeWidth={1.4} fill="none" />}
      <text x={wx + ww / 2} y={wy - 8} textAnchor="middle" fontSize={11} fill="currentColor">{fi(e.w)}</text>
      <text x={wx + ww + 8} y={wy + wh / 2} fontSize={11} fill="currentColor" dominantBaseline="middle">{fi(e.h)}</text>
      {e.sill != null && <g opacity={0.8}>
        <line x1={wx - 12} y1={wy + wh} x2={wx - 12} y2={floorY} stroke="currentColor" strokeDasharray="3 3" />
        <text x={wx - 16} y={(wy + wh + floorY) / 2} fontSize={10} fill="currentColor" textAnchor="end" dominantBaseline="middle">{tx("sill")} {fi(e.sill)}</text>
      </g>}
      <text x={W - 6} y={14} fontSize={10.5} fill="currentColor" textAnchor="end" opacity={0.75}>{(e.op || tx("operation not given")).toLowerCase()}</text>
    </svg>
  );
}

// a wall type cut through, from its legend: the board layers each side, the studs at their spacing, the thickness
function WallSection({ e, color }) {
  const W = 280, H = 150, lenIn = 48;
  const board = 0.625, layers = Math.max(1, e.layersEach || 1);
  const stud = e.studIn || (e.thickIn ? Math.max(1.5, e.thickIn - 2 * layers * board) : 3.625);
  const thick = e.thickIn || stud + 2 * layers * board;
  const k = Math.min((W - 40) / lenIn, (H - 60) / thick);
  const x0 = (W - lenIn * k) / 2, y0 = 28, h = thick * k, cav = stud * k, bt = board * k;
  const spacing = e.spacingIn || 16;
  const studs = []; for (let x = spacing / 2; x < lenIn; x += spacing) studs.push(x);
  return (
    <svg className="ds-elev cv-elev" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={tx("Wall type {{mark}} cut through, from the legend. A schematic.", { mark: e.mark })}>
      {Array.from({ length: layers }, (_, j) => <g key={j}>
        <rect x={x0} y={y0 + j * bt} width={lenIn * k} height={bt} fill="#f3eee2" stroke={color} strokeWidth={1} />
        <rect x={x0} y={y0 + h - (j + 1) * bt} width={lenIn * k} height={bt} fill="#f3eee2" stroke={color} strokeWidth={1} />
      </g>)}
      <rect x={x0} y={y0 + layers * bt} width={lenIn * k} height={cav} fill="var(--tint-08)" stroke="none" />
      {studs.map((sx, j) => {
        const x = x0 + sx * k, fw = 1.625 * k, yA = y0 + layers * bt, yB = yA + cav;
        return e.metal
          ? <path key={j} d={`M${x + fw},${yA} L${x},${yA} L${x},${yB} L${x + fw},${yB}`} fill="none" stroke={color} strokeWidth={2} />
          : <rect key={j} x={x} y={yA} width={1.5 * k} height={cav} fill={color} opacity={0.75} />;
      })}
      <line x1={x0 + lenIn * k + 8} y1={y0} x2={x0 + lenIn * k + 8} y2={y0 + h} stroke="currentColor" strokeWidth={1} />
      <text x={x0 + lenIn * k + 12} y={y0 + h / 2} fontSize={11} fill="currentColor" dominantBaseline="middle">{Math.round(thick * 8) / 8}"</text>
      {studs.length > 1 && <g>
        <line x1={x0 + studs[0] * k} y1={y0 + h + 12} x2={x0 + studs[1] * k} y2={y0 + h + 12} stroke="currentColor" strokeWidth={1} />
        <text x={x0 + (studs[0] + studs[1]) / 2 * k} y={y0 + h + 26} textAnchor="middle" fontSize={10.5} fill="currentColor">{spacing}" {tx("o.c.")}</text>
      </g>}
      <text x={W / 2} y={16} textAnchor="middle" fontSize={11} fill="currentColor" opacity={0.8}>
        {[e.studIn ? `${Math.round(e.studIn * 1000) / 1000}" ${e.metal ? tx("steel studs") : tx("studs")}` : (e.metal ? tx("steel studs") : null),
          e.board ? `${layers}× ${e.board} ${tx("each side")}` : null].filter(Boolean).join(" · ") || tx("from the legend")}</text>
    </svg>
  );
}

/** The model's confidence on an item: "94% · high" (doors, read from linework, have none). */
export function Confidence({ score }) {
  const p = pct(score);
  if (!p) return null;
  const b = band(score);
  return <span className={`ds-conf ds-conf-${b}`} title={tx("The model's confidence in this find")}>{p} · {tx(b)}</span>;
}

export default function CvSuitePanel({
  view, projectId, tab, onTab, sel, onSelect, answers = {}, onAnswer, onUndo, onShowItem, onFocusTile, onShowRow, onShowType, onAdd, onClose,
  compareOn, canCompare, onCompare, selRow, hoverRow, onHoverRow, onPickRow, checks = {}, onCheck, onNote,
  extra = null, coach, onDismissCoach, locked = null, switcher = null, onWallMode = null, onReview = null, onReviewBatch = null,
}) {
  const rowRefs = React.useRef(new Map());
  const [listFilter, setListFilter] = React.useState("all");   // "all" | "new" | "existing" | "check"
  React.useEffect(() => { const el = selRow && rowRefs.current.get(selRow); if (el) el.scrollIntoView({ block: "nearest" }); }, [selRow, tab]);
  if (!view) return null;
  const rows = view.rows?.list || [];
  const checkedN = rows.filter((r) => checks[`check:${r.key}`] === "Checked").length;
  const status = view.status || {};
  const busy = status.busy;
  const s = view.summary;
  const open = view.open || [];
  const done = (view.questions || []).filter((q) => answers[q.id] || q.answer);
  const total = (view.questions || []).length;
  const pctDone = total ? Math.round(100 * (total - open.length) / total) : 100;
  const card = sel != null && tab !== "schedule" ? view.card(sel) : null;
  const visible = view.items.filter((i) => !i.hidden);
  const checkItems = visible.filter((i) => i.review === "check");
  const existingItems = visible.filter((i) => i.review === "existing");
  const newItems = visible.filter((i) => i.review === "counted" || i.review === "kept");
  const keepableItems = visible.filter((i) => i.review !== "kept" && i.review !== "dismissed" && i.review !== "existing");
  const reviewMany = (list, verdict) => {
    if (!list.length) return;
    if (onReviewBatch) onReviewBatch(list, verdict);
    else if (onReview) for (const o of list) onReview(o, verdict);
  };
  const needCount = onReview ? checkItems.length : open.length;
  const activeFilter = (listFilter === "check" && !checkItems.length) || (listFilter === "existing" && !existingItems.length) ? "all" : listFilter;
  const hasSecondary = onReview && view.kind !== "doors" && (view.types.list.length > 0 || rows.length > 0);
  const activeView = onReview ? (hasSecondary && (tab === "types" || tab === "schedule") ? tab : "list") : tab;
  const tabs = [
    { id: "review", label: tx("To review ({{n}})", { n: open.length }) },
    { id: "all", label: view.allTab },
    { id: "types", label: view.types.tab },
    ...(rows.length ? [{ id: "schedule", label: `${view.rows.tab} (${checkedN}/${rows.length})` }] : []),
  ];
  const answerOf = (q) => answers[q.id] || q.answer;
  return (
    <aside className="ds-panel cv-panel" aria-label={view.title} data-cv-suite={view.kind} data-guide-yield=""
      onPointerDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <header className="ds-head">
        <div className="ds-title-row">
          <h2>{view.title}</h2>
          <button type="button" className="ds-x" aria-label={tx("Close (back to All trades)")} title={tx("Close (back to All trades)")} onClick={onClose}>×</button>
        </div>
        {switcher}
        {locked}
        {busy && <p className="ds-status" role="status">{status.text}</p>}
        {s && (
          <div className={`cv-stats${existingItems.length > 0 ? " cv-stats-4" : ""}`} data-testid="cv-summary" aria-label={`${s.countText} ${tx("found on this sheet")}`}>
            <div className="cv-stat"><b>{visible.length}</b><span>{tx("found on this sheet")}</span></div>
            {s.matchedText && <div className="cv-stat"><b>{s.matched}</b><span>{s.matchedText}</span></div>}
            {existingItems.length > 0 && (
              <button type="button" className={`cv-stat cv-stat-etr cv-stat-btn${activeFilter === "existing" ? " on" : ""}`} aria-pressed={activeFilter === "existing"} data-testid="cv-existing-count"
                title={activeFilter === "existing" ? tx("Show every door") : tx("Show only existing-to-remain doors")}
                onClick={() => { setListFilter((f) => (f === "existing" ? "all" : "existing")); if (hasSecondary && activeView !== "list") onTab("review"); setTimeout(() => document.querySelector('.cv-doorlist [data-review="existing"]')?.scrollIntoView({ block: "nearest" }), 0); }}>
                <b>{existingItems.length}</b><span>{tx("existing to remain")}</span>
              </button>
            )}
            {onReview && needCount > 0 ? (
              <button type="button" className={`cv-stat cv-stat-warn cv-stat-btn${activeFilter === "check" ? " on" : ""}`} aria-pressed={activeFilter === "check"} data-testid="cv-need-answer"
                title={activeFilter === "check" ? tx("Show every item") : tx("Show only the finds that need your check")}
                onClick={() => { setListFilter((f) => (f === "check" ? "all" : "check")); if (hasSecondary && activeView !== "list") onTab("review"); setTimeout(() => document.querySelector('.cv-doorlist [data-review="check"]')?.scrollIntoView({ block: "nearest" }), 0); }}>
                <b>{status.docsBusy ? "…" : needCount}</b><span>{tx("need your answer")}</span>
              </button>
            ) : (
              <div className={`cv-stat ${needCount ? "cv-stat-warn" : "cv-stat-ok"}`}>
                <b>{status.docsBusy ? "…" : needCount}</b><span>{needCount ? tx("need your answer") : tx("nothing left to answer")}</span>
              </div>
            )}
          </div>
        )}
        {s && <p className="cv-what">{s.countText}</p>}
        {view.kind === "walls" && view.heightFrom && (
          <label className="cv-height">
            <span>{tx("Wall height")}</span>
            <input type="number" min="1" max="60" step="0.5" defaultValue={view.wallHeight || ""} key={`${view.wallHeight}`}
              onBlur={(e) => { const v = Number(e.target.value); if (v > 0 && v !== view.wallHeight) onAnswer("wall_height", String(v)); }}
              onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} aria-label={tx("Wall height in feet")} />
            <span>{tx("ft")}</span>
            <small className={view.heightFrom === "carried" || view.heightFrom === "none" ? "ds-warn" : "ds-muted"}>
              {view.heightFrom === "yours" ? tx("yours") : view.heightFrom === "legend" ? tx("from the wall types") : view.heightFrom === "carried"
                ? tx("carried: no wall height printed in the set, check the sections") : tx("no height yet: set one for wall area")}
              {view.wallSf ? ` · ${view.wallSf.toLocaleString()} ${tx("SF of wall")}` : ""}</small>
          </label>
        )}
        {view.wallMode && onWallMode && (
          <div className="cv-mode" role="group" aria-label={tx("Take off walls as")}>
            <span>{tx("Take off as")}</span>
            {[["centreline", tx("Centreline")], ["faces", tx("Faces")]].map(([m, label]) => (
              <button key={m} type="button" aria-pressed={view.wallMode === m} className={view.wallMode === m ? "on" : ""}
                title={m === "faces" ? tx("Both faces of every wall (front and back), as drawn") : tx("One line along the middle of every wall")}
                onClick={() => onWallMode(m)}>{label}</button>
            ))}
          </div>
        )}
        {s && total > 0 && <div className="cv-bar" aria-hidden="true"><div style={{ width: `${pctDone}%` }} /></div>}
        {status.note && <p className="ds-note">{status.note}</p>}
        {view.add && (
          <div className="cv-addrow">
            <Btn kind="primary" disabled={view.add.disabled || !onAdd} onClick={onAdd}>{view.add.label}</Btn>
            {onReview && keepableItems.length > 0 && (
              <Btn kind="plain" data-testid="cv-keep-all"
                title={tx("Keep every remaining find on this sheet in one click (dismiss any you don't want first, or edit after adding)")}
                onClick={() => reviewMany(keepableItems, "keep")}>
                {tx("Keep all ({{n}})", { n: keepableItems.length })}
              </Btn>
            )}
            <span className="ds-muted">{view.add.ready}{open.length ? ` · ${open.length === 1 ? tx("1 to check") : tx("{{n}} to check", { n: open.length })}` : ""}</span>
          </div>
        )}
        <div className="cv-tools">
          {extra}
          {canCompare && (
            <Btn kind={compareOn ? "ghost" : "plain"} aria-pressed={!!compareOn} onClick={() => { onCompare(); if (!compareOn) onTab("schedule"); }}
              title={rows.length ? tx("{{n}} of {{all}} rows checked", { n: checkedN, all: rows.length }) : undefined}>
              {compareOn ? tx("Hide the schedule") : tx("Show the schedule")}{rows.length > 0 ? ` · ${checkedN}/${rows.length}` : ""}
            </Btn>
          )}
        </div>
      </header>

      {coach && (
        <section className="ds-coach" aria-label={tx("How this works")}>
          <strong>{tx("How this works")}</strong>
          <ol>{coach.map((line, i) => <li key={i}>{line}</li>)}</ol>
          <Btn kind="ghost" onClick={onDismissCoach}>{tx("Got it")}</Btn>
        </section>
      )}

      {onReview && hasSecondary && (
        <nav className="ds-tabs" aria-label={tx("Views")}>
          <button type="button" aria-pressed={activeView === "list"} className={activeView === "list" ? "on" : ""} onClick={() => onTab("review")}>{view.allTab}</button>
          {view.types.list.length > 0 && <button type="button" aria-pressed={activeView === "types"} className={activeView === "types" ? "on" : ""} onClick={() => onTab("types")}>{view.types.tab}</button>}
          {rows.length > 0 && <button type="button" aria-pressed={activeView === "schedule"} className={activeView === "schedule" ? "on" : ""} onClick={() => onTab("schedule")}>{`${view.rows.tab} (${checkedN}/${rows.length})`}</button>}
        </nav>
      )}

      {onReview && activeView === "list" && <SuiteReviewList view={view} projectId={projectId} sel={sel} onShowItem={onShowItem} onFocusTile={onFocusTile} onShowRow={onShowRow} onReview={onReview} onReviewBatch={reviewMany} onAnswer={onAnswer} answers={answers} filter={activeFilter} onFilter={setListFilter} counts={{ all: visible.length, newCount: newItems.length, existing: existingItems.length, check: checkItems.length }} />}

      {onReview && activeView === "schedule" && (
        <div className="ds-body">
          <p className="ds-muted">{compareOn ? view.rows.note : view.rows.closedNote}</p>
          <ul className="ds-rows">
            {rows.map((r) => {
              const chk = checks[`check:${r.key}`] || null;
              const note = checks[`note:${r.key}`] || "";
              return (
                <li key={r.key} ref={(el) => { if (el) rowRefs.current.set(r.key, el); else rowRefs.current.delete(r.key); }}
                  className={`ds-srow${selRow === r.key ? " sel" : ""}${hoverRow === r.key ? " hot" : ""}`}
                  onPointerEnter={() => onHoverRow?.(r.key)} onPointerLeave={() => onHoverRow?.(null)}>
                  <button type="button" className="ds-srow-main" onClick={() => onPickRow?.(r.key)} aria-label={tx("Row {{key}}: show it on the plan and in the schedule", { key: r.key })}>
                    <span className="ds-dot" style={r.placed ? { background: r.color } : { background: "transparent", border: "2px dashed #d97706" }} />
                    <b>{r.label}</b>
                    <span className="ds-muted">{r.sub}</span>
                    {!r.placed && <span className="ds-warn ds-small">{tx("not on plan")}</span>}
                  </button>
                  <div className="ds-checks" role="group" aria-label={tx("Check row {{key}}", { key: r.key })}>
                    <button type="button" aria-pressed={chk === "Checked"} className={`ds-chk${chk === "Checked" ? " ok" : ""}`} onClick={() => onCheck(r.key, "Checked")}>{tx("Checked")}</button>
                    <button type="button" aria-pressed={chk === "Needs a look"} className={`ds-chk${chk === "Needs a look" ? " look" : ""}`} onClick={() => onCheck(r.key, "Needs a look")}>{tx("Needs a look")}</button>
                  </div>
                  {chk === "Needs a look" && (
                    <input className="ds-note-in" type="text" aria-label={tx("Note for row {{key}}", { key: r.key })} placeholder={tx("What needs a look? (optional)")} defaultValue={note}
                      onBlur={(e) => onNote(r.key, e.target.value.trim())} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {onReview && activeView === "types" && (
        <div className="ds-body">
          {view.types.note && <p className="ds-muted">{view.types.note}</p>}
          {view.types.list.map((t) => (
            <article key={t.key} className="ds-set" style={{ borderLeftColor: t.color }}>
              <div className="ds-set-head"><b>{t.title}</b>{t.sub ? <span className="ds-muted"> · {t.sub}</span> : null}<span className="ds-muted ds-right">{t.count}</span></div>
              {t.body ? <p>{t.body}</p> : t.missing ? <p className="ds-muted">{t.missing}</p> : null}
              {t.rows.length > 0 && <div className="ds-chips">{t.rows.map((m) => <button key={m} type="button" className="ds-chip" onClick={() => onPickRow?.(m)}>{m}</button>)}</div>}
            </article>
          ))}
        </div>
      )}

      {!onReview && <>
      <nav className="ds-tabs" aria-label={tx("Views")}>
        {tabs.map((t) => (
          <button key={t.id} type="button" aria-pressed={tab === t.id && !card} className={tab === t.id && !card ? "on" : ""} onClick={() => onTab(t.id)}>{t.label}</button>
        ))}
      </nav>

      <div className="ds-body">
        {card && (
          <section className="ds-card" aria-label={tx("Details")}>
            <Btn onClick={() => onSelect(null)}>← {view.allTab.replace(/\s*\(\d+\)$/, "")}</Btn>
            <div className="ds-card-title">
              <span className="ds-dot" style={{ background: card.color }} />
              <h3>{card.title}</h3>
              <span className="ds-muted">{card.state}</span>
            </div>
            {(() => { const it = view.items.find((x) => x.id === sel); const b = itemBounds(it);
              return b ? <button type="button" className="cv-thumb-btn cv-card-thumb" onClick={() => onShowItem(sel)} title={tx("Show on plan")}>
                <PlanThumb projectId={projectId} sheet={view.sheet} bounds={b} color={card.color} plan={it.plan} size="fill" /></button> : null; })()}
            <p className="ds-counts-as">{tx("Counts as:")} <b>{card.countsAs}</b> {card.confidence != null && <Confidence score={card.confidence} />}</p>
            {card.question && (
              <div className="ds-q ds-q-inline">
                <p>{card.question.text}</p>
                {card.question.why && <p className="ds-why">{card.question.why}</p>}
                <div className="ds-actions">
                  <Btn kind="primary" onClick={() => onAnswer(card.question.id, card.question.answers[0])}>{tx(card.question.answers[0])}</Btn>
                  <Btn onClick={() => onAnswer(card.question.id, card.question.answers[1])}>{tx(card.question.answers[1])}</Btn>
                </div>
              </div>
            )}
            <div className="ds-card-grid">
              {card.elevation && <Elevation e={card.elevation} color={card.color} />}
              {card.windowElevation && <WindowElevation e={card.windowElevation} color={card.color} />}
              {card.wallSection && <WallSection e={card.wallSection} color={card.color} />}
              <dl>{card.details.map(([dt, dd, mono], i) => <React.Fragment key={i}><dt>{dt}</dt><dd className={mono ? "ds-mono" : undefined}>{dd}</dd></React.Fragment>)}</dl>
            </div>
            {card.setLine && <p className="ds-set-line" style={{ borderLeftColor: card.color }}><b>{card.setLine.title}:</b> {card.setLine.body}</p>}
            <p className="ds-source">{card.source}</p>
            <div className="ds-actions">
              <Btn onClick={() => onShowItem(sel)}>{tx("Show on plan")}</Btn>
              {card.row && onShowRow && <Btn onClick={() => onShowRow(card.row)}>{view.kind === "walls" ? tx("Show it in the legend") : tx("Show schedule row")}</Btn>}
              {card.doorType && onShowType && <Btn onClick={() => onShowType(card.doorType)}>{tx("Show door type {{t}} elevation", { t: card.doorType.split(",")[0].trim() })}</Btn>}
            </div>
          </section>
        )}

        {!card && tab === "review" && (
          <>
            {!busy && !status.docsBusy && open.length === 0 && <p className="ds-done">{tx("Nothing left to review on this sheet. Add it to your estimate above.")}</p>}
            {open.map((q) => (
              <article key={q.id} className="ds-q" data-question={q.kind}>
                <div className="cv-q-main">
                  {(() => { const it = q.item && view.items.find((x) => x.id === q.item); const b = itemBounds(it);
                    return b ? <button type="button" className="cv-thumb-btn" onClick={() => onShowItem(q.item)} title={tx("Show me")}>
                      <PlanThumb projectId={projectId} sheet={view.sheet} bounds={b} color={it.color} plan={it.plan} /></button> : null; })()}
                  <div className="cv-q-text">
                    <span className={`ds-tag ds-tag-${q.kind}`}>{q.tag}</span>
                    <p>{q.text}</p>
                    {q.why && <p className="ds-why">{q.why}</p>}
                  </div>
                </div>
                <div className="ds-actions">
                  <Btn kind="primary" onClick={() => onAnswer(q.id, q.answers[0])}>{tx(q.answers[0])}</Btn>
                  <Btn onClick={() => onAnswer(q.id, q.answers[1])}>{tx(q.answers[1])}</Btn>
                  {(q.item || q.row) && <button type="button" className="ds-link" onClick={() => (q.item ? onShowItem(q.item) : onShowRow?.(q.row))}>{tx("Show me")}</button>}
                </div>
              </article>
            ))}
            {done.length > 0 && <>
              <h4 className="ds-sub">{tx("Answered")}</h4>
              {done.map((q) => (
                <div key={q.id} className="ds-answered">
                  <span>{view.answeredLabel(q)}: <b>{tx(answerOf(q))}</b></span>
                  <Btn onClick={() => onUndo(q.id)}>{tx("Undo")}</Btn>
                </div>
              ))}
            </>}
          </>
        )}

        {!card && tab === "all" && (
          <ul className="cv-list">
            {[...visible].sort((a, b) => (a.mark ? 0 : 1) - (b.mark ? 0 : 1) || String(a.mark || "").localeCompare(String(b.mark || ""), undefined, { numeric: true })).map((o) => (
              <li key={o.id} className={`cv-item${o.out ? " cv-item-out" : ""}`}>
                <button type="button" className="cv-item-btn" onClick={() => onSelect(o.id)}>
                  <PlanThumb projectId={projectId} sheet={view.sheet} bounds={itemBounds(o)} color={o.color} plan={o.plan} size={64} />
                  <span className="cv-item-text">
                    <span className="cv-item-title"><span className="ds-dot" style={{ background: o.color, opacity: o.dim ? 0.5 : 1 }} /><b>{o.label}</b>
                      {o.confidence != null && <Confidence score={o.confidence} />}</span>
                    <span className="cv-item-sub">{o.cells.filter((c) => c != null && String(c).trim() && c !== "—").join(" · ")}</span>
                  </span>
                  <span className={`cv-pill ${o.status === "question" ? "cv-pill-warn" : o.status === "out" ? "cv-pill-out" : "cv-pill-ok"}`}>
                    {o.status === "question" ? tx("Question") : o.status === "out" ? tx("Left out") : tx("Counted")}</span>
                </button>
              </li>
            ))}
            {view.unplaced.map((r) => (
              <li key={`u-${r.key}`} className="cv-item">
                <button type="button" className="cv-item-btn" onClick={() => onShowRow?.(r.key)}>
                  <span className="cv-thumb cv-thumb-missing" style={{ width: 64, height: 64 }} aria-hidden="true">?</span>
                  <span className="cv-item-text">
                    <span className="cv-item-title"><span className="ds-dot" style={{ background: "transparent", border: `2px solid ${r.color}` }} /><b>{r.label}</b></span>
                    <span className="cv-item-sub">{r.cells.filter((c) => c != null && String(c).trim()).join(" · ")}</span>
                  </span>
                  <span className="cv-pill cv-pill-warn">{tx("Not found on plan")}</span>
                </button>
              </li>
            ))}
          </ul>
        )}

        {!card && tab === "schedule" && (
          <>
            <p className="ds-muted">{compareOn ? view.rows.note : view.rows.closedNote}</p>
            <ul className="ds-rows">
              {rows.map((r) => {
                const chk = checks[`check:${r.key}`] || null;
                const note = checks[`note:${r.key}`] || "";
                return (
                  <li key={r.key} ref={(el) => { if (el) rowRefs.current.set(r.key, el); else rowRefs.current.delete(r.key); }}
                    className={`ds-srow${selRow === r.key ? " sel" : ""}${hoverRow === r.key ? " hot" : ""}`}
                    onPointerEnter={() => onHoverRow?.(r.key)} onPointerLeave={() => onHoverRow?.(null)}>
                    <button type="button" className="ds-srow-main" onClick={() => onPickRow?.(r.key)} aria-label={tx("Row {{key}}: show it on the plan and in the schedule", { key: r.key })}>
                      <span className="ds-dot" style={r.placed ? { background: r.color } : { background: "transparent", border: "2px dashed #d97706" }} />
                      <b>{r.label}</b>
                      <span className="ds-muted">{r.sub}</span>
                      {!r.placed && <span className="ds-warn ds-small">{tx("not on plan")}</span>}
                    </button>
                    <div className="ds-checks" role="group" aria-label={tx("Check row {{key}}", { key: r.key })}>
                      <button type="button" aria-pressed={chk === "Checked"} className={`ds-chk${chk === "Checked" ? " ok" : ""}`} onClick={() => onCheck(r.key, "Checked")}>{tx("Checked")}</button>
                      <button type="button" aria-pressed={chk === "Needs a look"} className={`ds-chk${chk === "Needs a look" ? " look" : ""}`} onClick={() => onCheck(r.key, "Needs a look")}>{tx("Needs a look")}</button>
                    </div>
                    {chk === "Needs a look" && (
                      <input className="ds-note-in" type="text" aria-label={tx("Note for row {{key}}", { key: r.key })} placeholder={tx("What needs a look? (optional)")} defaultValue={note}
                        onBlur={(e) => onNote(r.key, e.target.value.trim())} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                    )}
                  </li>
                );
              })}
            </ul>
          </>
        )}

        {!card && tab === "types" && (
          <>
            {view.types.note && <p className="ds-muted">{view.types.note}</p>}
            {view.types.list.map((t) => (
              <article key={t.key} className="ds-set" style={{ borderLeftColor: t.color }}>
                <div className="ds-set-head"><b>{t.title}</b>{t.sub ? <span className="ds-muted"> · {t.sub}</span> : null}<span className="ds-muted ds-right">{t.count}</span></div>
                {t.body ? <p>{t.body}</p> : t.missing ? <p className="ds-muted">{t.missing}</p> : null}
                {t.rows.length > 0 && <div className="ds-chips">{t.rows.map((m) => <button key={m} type="button" className="ds-chip" onClick={() => onPickRow?.(m)}>{m}</button>)}</div>}
              </article>
            ))}
          </>
        )}
      </div>
      </>}
    </aside>
  );
}

// ── doors: the ONE review list (owner 2026-12-03: "it makes you click around like 5 windows") ─────────────────────────
// Every door on the sheet in one list: the doors read off the plan (tagged and matched to the schedule, drawn with no
// tag, found by the door model), the ones held out with the reason, and the schedule rows with no door found. Each row
// says what the door is and its schedule row; Keep / Dismiss on the row; clicking the row zooms the plan to the door.
const REVIEW_PILL = { check: ["cv-pill-warn", "Needs a check"], kept: ["cv-pill-ok", "Kept"], counted: ["cv-pill-ok", "Counted"],
  existing: ["cv-pill-etr", "Existing (ETR)"], dismissed: ["cv-pill-out", "Dismissed"], out: ["cv-pill-out", "Left out"] };
const REVIEW_ORDER = { check: 0, counted: 1, kept: 1, existing: 2, out: 3, dismissed: 4 };

const TILE_GRID = 4;
const TILE_ROWS = ["A", "B", "C", "D"];

/** Group suite items into an even 4x4 grid (16 tiles per sheet: A1..D4) by centroid. */
export function groupItemsByTiles(items, grid = TILE_GRID) {
  const buckets = Array.from({ length: grid * grid }, (_, idx) => {
    const r = Math.floor(idx / grid), c = idx % grid;
    const x0 = c / grid, y0 = r / grid, x1 = (c + 1) / grid, y1 = (r + 1) / grid;
    return {
      id: `${TILE_ROWS[r] || r + 1}${c + 1}`,
      row: r,
      col: c,
      box: [x0, y0, x1, y1],
      items: [],
    };
  });
  for (const it of items) {
    const b = itemBounds(it);
    if (!b) { buckets[0].items.push(it); continue; }
    const cx = Math.max(0, Math.min(0.9999, (b[0] + b[2]) / 2));
    const cy = Math.max(0, Math.min(0.9999, (b[1] + b[3]) / 2));
    const col = Math.min(grid - 1, Math.floor(cx * grid));
    const row = Math.min(grid - 1, Math.floor(cy * grid));
    buckets[row * grid + col].items.push(it);
  }
  return buckets.map((t) => {
    const active = t.items.filter((i) => !i.out && i.review !== "dismissed" && i.review !== "existing");
    const check = t.items.filter((i) => i.review === "check").length;
    const kept = active.filter((i) => i.review === "kept").length;
    const done = t.items.length > 0 && active.length > 0 && kept === active.length && check === 0;
    return { ...t, activeCount: active.length, checkCount: check, keptCount: kept, done };
  });
}

function SuiteReviewList({ view, projectId, sel, onShowItem, onFocusTile, onShowRow, onReview, onReviewBatch, onAnswer, answers, filter = "all", onFilter, counts = {} }) {
  const isDoor = view.kind === "doors";
  const matchesFilter = (i) => {
    if (filter === "check") return i.review === "check";
    if (filter === "existing") return i.review === "existing";
    if (filter === "new") return i.review === "counted" || i.review === "kept";
    return true;
  };
  const items = view.items.filter((i) => !i.hidden && matchesFilter(i)).sort((a, b) => (REVIEW_ORDER[a.review] ?? 1) - (REVIEW_ORDER[b.review] ?? 1)
    || (a.mark ? 0 : 1) - (b.mark ? 0 : 1) || String(a.mark || "").localeCompare(String(b.mark || ""), undefined, { numeric: true }));
  const defaultTileMode = view.kind === "walls" && items.length >= 8;
  const [browseMode, setBrowseMode] = React.useState(() => (defaultTileMode ? "tiles" : "list"));
  const [activeTileId, setActiveTileId] = React.useState(null);
  React.useEffect(() => {
    setBrowseMode(view.kind === "walls" && view.items.filter((i) => !i.hidden).length >= 8 ? "tiles" : "list");
    setActiveTileId(null);
  }, [view.sheet, view.kind]);   // eslint-disable-line react-hooks/exhaustive-deps
  const tiles = React.useMemo(() => groupItemsByTiles(items), [items]);
  const populatedTiles = React.useMemo(() => tiles.filter((t) => t.items.length > 0), [tiles]);
  const activeTile = populatedTiles.find((t) => t.id === activeTileId) || populatedTiles[0] || null;
  const activeTileIdx = activeTile ? populatedTiles.findIndex((t) => t.id === activeTile.id) : -1;
  const focusTile = (tile) => {
    if (!tile) return;
    setActiveTileId(tile.id);
    if (onFocusTile) {
      const pad = 0.015;
      const padded = [
        Math.max(0, tile.box[0] - pad),
        Math.max(0, tile.box[1] - pad),
        Math.min(1, tile.box[2] + pad),
        Math.min(1, tile.box[3] + pad),
      ];
      onFocusTile(padded, `${tx("Tile")} ${tile.id} (${tile.items.length})`);
    }
  };
  const keepTileAndNext = (tile) => {
    if (!tile) return;
    const toKeep = tile.items.filter((o) => o.review !== "dismissed" && o.review !== "existing" && o.review !== "kept");
    if (onReviewBatch) onReviewBatch(toKeep, "keep");
    else for (const o of toKeep) onReview(o, "keep");
    const next = populatedTiles.find((t, idx) => idx > activeTileIdx && !t.done)
      || populatedTiles.find((t) => t.id !== tile.id && !t.done)
      || populatedTiles[activeTileIdx + 1]
      || null;
    if (next) focusTile(next);
  };
  const dismissTile = (tile) => {
    if (!tile) return;
    const toDismiss = tile.items.filter((o) => o.review !== "dismissed");
    if (onReviewBatch) onReviewBatch(toDismiss, "dismiss");
    else for (const o of toDismiss) onReview(o, "dismiss");
  };
  const leave = isDoor ? "Not in this scope, leave it out" : "Not in this phase, leave out";
  const showFilterPills = (counts.existing || 0) > 0;
  const showTileToggle = items.length >= 4 && !!onFocusTile;
  const shownItems = browseMode === "tiles" && showTileToggle && activeTile ? activeTile.items : items;
  return (
    <div className="ds-body cv-doorlist-body">
      {showTileToggle && (
        <div className="cv-tile-bar" data-testid="cv-tile-toggle">
          <div className="cv-mode" role="group" aria-label={tx("Review layout")}>
            <button type="button" className={browseMode === "tiles" ? "on" : ""} aria-pressed={browseMode === "tiles"} data-testid="cv-mode-tiles"
              onClick={() => { setBrowseMode("tiles"); if (activeTile) focusTile(activeTile); }}>
              {tx("16 tiles ({{n}})", { n: populatedTiles.length })}
            </button>
            <button type="button" className={browseMode === "list" ? "on" : ""} aria-pressed={browseMode === "list"} data-testid="cv-mode-list"
              onClick={() => setBrowseMode("list")}>
              {tx("All items ({{n}})", { n: items.length })}
            </button>
          </div>
        </div>
      )}
      {browseMode === "tiles" && showTileToggle && populatedTiles.length > 0 && (
        <section className="cv-tile-panel" data-testid="cv-tile-grid" aria-label={tx("Sheet tiles")}>
          <div className="cv-tile-map" role="grid" aria-label={tx("4 by 4 sheet tile map")}>
            {tiles.map((t) => {
              const empty = t.items.length === 0;
              const isSel = activeTile?.id === t.id;
              return (
                <button key={t.id} type="button" disabled={empty} data-testid={`cv-tile-${t.id}`}
                  aria-pressed={isSel}
                  className={`cv-tile-cell${empty ? " is-empty" : ""}${isSel ? " is-sel" : ""}${t.done ? " is-done" : t.checkCount > 0 ? " is-warn" : ""}`}
                  title={empty ? `${t.id}: 0` : `${t.id}: ${t.items.length}`}
                  onClick={() => focusTile(t)}>
                  <span className="cv-tile-id">{t.id}</span>
                  <span className="cv-tile-n">{empty ? "·" : t.done ? "✓" : t.items.length}</span>
                </button>
              );
            })}
          </div>
          {activeTile && (
            <div className="cv-tile-active" data-testid="cv-tile-active">
              <div className="cv-tile-active-head">
                <strong>{tx("Tile")} {activeTile.id}</strong>
                <span className="ds-muted">
                  {activeTile.items.length} {tx("on canvas")}{activeTile.checkCount > 0 ? ` · ${activeTile.checkCount} ${tx("to check")}` : ""}
                </span>
                <div className="cv-tile-nav">
                  <button type="button" className="ds-chk" disabled={activeTileIdx <= 0}
                    onClick={() => focusTile(populatedTiles[activeTileIdx - 1])}>←</button>
                  <button type="button" className="ds-chk" disabled={activeTileIdx < 0 || activeTileIdx >= populatedTiles.length - 1}
                    onClick={() => focusTile(populatedTiles[activeTileIdx + 1])}>→</button>
                </div>
              </div>
              <p className="cv-tile-tip">{tx("Zoomed on canvas: click any shape to Keep (✓) or Dismiss (× / Backspace), or edit directly after Add to estimate.")}</p>
              <div className="cv-tile-acts">
                <button type="button" className="ds-btn ds-btn-primary" data-testid="cv-tile-keep-next"
                  onClick={() => keepTileAndNext(activeTile)}>
                  {activeTileIdx < populatedTiles.length - 1 ? tx("Keep tile & next →") : tx("Keep tile")}
                </button>
                <button type="button" className="ds-chk look" data-testid="cv-tile-dismiss"
                  onClick={() => dismissTile(activeTile)}>
                  {tx("Dismiss tile")}
                </button>
              </div>
            </div>
          )}
        </section>
      )}
      {showFilterPills && (
        <div className="cv-filter-pills" role="group" aria-label={tx("Filter doors")}>
          <button type="button" className={filter === "all" ? "on" : ""} aria-pressed={filter === "all"} onClick={() => onFilter?.("all")}>{tx("All ({{n}})", { n: counts.all || 0 })}</button>
          <button type="button" className={filter === "new" ? "on" : ""} aria-pressed={filter === "new"} onClick={() => onFilter?.("new")}>{tx("New ({{n}})", { n: counts.newCount || 0 })}</button>
          <button type="button" className={`etr${filter === "existing" ? " on" : ""}`} aria-pressed={filter === "existing"} onClick={() => onFilter?.("existing")}>{tx("Existing ({{n}})", { n: counts.existing || 0 })}</button>
          {(counts.check || 0) > 0 && <button type="button" className={`warn${filter === "check" ? " on" : ""}`} aria-pressed={filter === "check"} onClick={() => onFilter?.("check")}>{tx("Check ({{n}})", { n: counts.check || 0 })}</button>}
        </div>
      )}
      {filter === "check" && items.length > 0 && (
        <div className="cv-filter-bar">
          <span>{tx("Showing {{n}} flagged", { n: items.length })}</span>
          <div className="cv-filter-acts">
            <button type="button" className="ds-chk look" onClick={() => { for (const o of items) onReview(o, "dismiss"); onFilter?.("all"); }}>{tx("Dismiss all {{n}}", { n: items.length })}</button>
            <button type="button" className="ds-chk" onClick={() => onFilter?.("all")}>{tx("Show all")}</button>
          </div>
        </div>
      )}
      {filter === "existing" && items.length > 0 && (
        <div className="cv-filter-bar cv-filter-bar-etr">
          <span>{tx("{{n}} existing to remain — excluded from new door count", { n: items.length })}</span>
          <button type="button" className="ds-chk" onClick={() => onFilter?.("all")}>{tx("Show all")}</button>
        </div>
      )}
      <ul className="cv-list cv-doorlist" data-testid={isDoor ? "door-review-list" : "suite-review-list"} aria-label={view.title}>
        {shownItems.map((o) => {
          const [pill, word] = REVIEW_PILL[o.review] || REVIEW_PILL.counted;
          const title = o.rowTitle || (o.mark ? tx("Door {{mark}}", { mark: o.mark }) : tx("No number"));
          const inlineSub = isDoor ? [o.cells[0], o.size].filter(Boolean).join(" · ") : (o.size || o.cells[1] || "");
          const detailSub = [o.rowText || (isDoor && view.summary?.matchedText ? tx("No schedule row") : null), o.source].filter(Boolean).join(" · ");
          return (
            <li key={o.id} className={`cv-item cv-door${sel === o.id ? " sel" : ""}${o.review === "existing" ? " cv-item-etr" : o.review === "dismissed" || o.review === "out" ? " cv-item-out" : ""}`} data-door-row={o.id} data-review={o.review}>
              <button type="button" className="cv-item-btn" onClick={() => onShowItem(o.id)} aria-label={title}>
                <PlanThumb projectId={projectId} sheet={view.sheet} bounds={itemBounds(o)} color={o.color} plan={o.plan} size={56} />
                <span className="cv-item-text">
                  <span className="cv-item-title"><span className="ds-dot" style={{ background: o.color }} /><b>{title}</b>
                    {inlineSub && <span className="cv-item-sub">{inlineSub}</span>}</span>
                  {detailSub && <span className="cv-item-sub">{detailSub}</span>}
                  {o.review === "check" && o.kindTag && <span className="cv-item-sub ds-warn">{o.kindTag}{o.held ? `: ${o.held}` : ""}</span>}
                  {(o.review === "out" || o.review === "existing") && o.held && <span className="cv-item-sub">{o.held}</span>}
                </span>
                <span className={`cv-pill ${pill}`}>{tx(word)}</span>
              </button>
              <div className="cv-door-acts" role="group" aria-label={tx("Keep or dismiss")}>
                <button type="button" className={`ds-chk${o.review === "kept" ? " ok" : ""}`} aria-pressed={o.review === "kept"} onClick={() => onReview(o, "keep")}>{tx("Keep")}</button>
                <button type="button" className={`ds-chk${o.review === "dismissed" ? " look" : ""}`} aria-pressed={o.review === "dismissed"} onClick={() => onReview(o, "dismiss")}>{tx("Dismiss")}</button>
              </div>
            </li>
          );
        })}
        {filter === "all" && view.unplaced.map((r) => (
          <li key={`u-${r.key}`} className={`cv-item cv-door${r.answer === leave ? " cv-item-out" : ""}`} data-door-row={`u-${r.key}`} data-review="unplaced">
            <button type="button" className="cv-item-btn" onClick={() => onShowRow?.(r.key)} title={tx("Show the schedule row")}>
              <span className="cv-thumb cv-thumb-missing" style={{ width: 56, height: 56 }} aria-hidden="true">?</span>
              <span className="cv-item-text">
                <span className="cv-item-title"><span className="ds-dot" style={{ background: "transparent", border: `2px solid ${r.color}` }} /><b>{isDoor ? tx("Door {{mark}}", { mark: r.label }) : tx("Window {{mark}}", { mark: r.label })}</b>
                  <span className="cv-item-sub">{r.cells.filter((c) => c != null && String(c).trim() && c !== "—").join(" · ")}</span></span>
                <span className="cv-item-sub">{isDoor ? tx("Schedule row {{mark}} · no door found on this sheet", { mark: r.key }) : tx("Schedule row {{mark}} · no window found on this sheet", { mark: r.key })}</span>
              </span>
              <span className={`cv-pill ${r.answer === leave ? "cv-pill-out" : "cv-pill-warn"}`}>{r.answer === leave ? tx("Dismissed") : tx("Not found")}</span>
            </button>
            <div className="cv-door-acts" role="group" aria-label={tx("Dismiss this schedule row")}>
              <button type="button" className={`ds-chk${r.answer === leave ? " look" : ""}`} aria-pressed={r.answer === leave}
                onClick={() => r.question && onAnswer(r.question, r.answer === leave ? "" : leave)}>{tx("Dismiss")}</button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
