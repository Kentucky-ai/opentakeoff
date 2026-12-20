// The canvas half of Decisions evidence (lib/decisionFocus.js holds the math):
// a panel overlay that dims the sheet outside the cited region and paints the
// question's highlights, and a bar to step through every cited spot of the
// question — the in-app version of the bid-decisions sheet viewer.
import { Link } from "react-router";
import { selectedArea } from "../lib/schedulePlan.js";
import { areaVal, areaUnit } from "../lib/units.js";
import { appLocale, tx } from "../i18n/index.js";
import { SCAN_MS } from "./IndexingStage.jsx";
import { scanMs } from "../lib/indexWalk.js";

const EDGE = "#e8590c";                 // crop_cite.py orange edge
const FILL = "rgba(255, 214, 10, .38)"; // crop_cite.py yellow fill

// Drawn inside a panel's own <g> (image-pixel space, the sourceFlash layer's
// convention), so it pans and zooms with the sheet. Other spots of the same
// question on this sheet are outlined dashed so the walk has context.
export function DecisionFocusOverlay({ shapes = [], preview = false, focus, activeTag, panelKey, w, h, scale }) {
  if (!focus || !w || !h) return null;
  const spot = focus.spots[focus.i];
  if (!spot || spot.sheet_id !== panelKey) return null;
  const [x0, y0, x1, y1] = spot.box.map((v, k) => v * (k % 2 ? h : w));
  const px = (b) => ({ x: b[0] * w, y: b[1] * h, width: (b[2] - b[0]) * w, height: (b[3] - b[1]) * h });
  const sw = 3 / (scale || 1);
  if (spot.plan) {
    const ids = new Set(spot.plan.ids), other = new Set(spot.plan.other);
    const color = preview ? "#2563eb" : EDGE;
    const ring = pts => "M" + pts.map(([x,y]) => (x*w) + " " + (y*h)).join("L") + "Z";
    const pad = sw * 1.6;
    return <g data-room-highlight={preview ? "hover" : spot.plan.mode} pointerEvents="none">
      {shapes.filter(s => s.sheet_id === panelKey && (ids.has(s.id) || (!preview && other.has(s.id)))).map(s => {
        const picked = ids.has(s.id);
        return <path key={s.id} data-room-area={picked ? "selected" : "same-material"}
          d={ring(s.verts_norm) + (s.verts_norm_holes || []).map(ring).join("")} fillRule="evenodd"
          fill={picked ? color : "#008b82"} fillOpacity={picked ? .33 : .16}
          stroke={picked ? color : "#008b82"} strokeWidth={sw * (picked ? 1.15 : .65)} strokeLinejoin="round"
          strokeDasharray={s.origin?.reviewed === false ? (sw * 3) + " " + sw : undefined} />;
      })}
      {spot.hl.map((b,j) => {
        const r = px(b);
        return <rect key={j} data-room-tag="" x={r.x-pad} y={r.y-pad} width={r.width+2*pad} height={r.height+2*pad}
          rx={sw} stroke={color} strokeWidth={sw*.82} fill={preview ? "#97c6ff" : "#ffdd4a"} fillOpacity=".30" />;
      })}
    </g>;
  }
  if (focus.kind === "Scope" || focus.kind === "Review") {
    // Scope: where the tag is defined, in cobalt. Review (the quantity review: a possible double count or a QA flag):
    // the spot boxed in the warning colour; the drawing stays readable around it.
    const tone = focus.kind === "Review" ? "var(--c-warning)" : "var(--cobalt)";
    // A Scope-tab citation: where the tag is defined, boxed in OpenTakeoff's cobalt
    // (the colour the tag reads in on its row), no dimming. Tokens go through
    // style, not the stroke/fill attributes, so var() resolves per look.
    const inside = (b) => b[0] >= spot.box[0] && b[1] >= spot.box[1] && b[2] <= spot.box[2] && b[3] <= spot.box[3];
    return (
      <g data-decision-focus="1" data-scope-focus="1" data-evidence-sheet={panelKey} style={{ pointerEvents: "none" }}>
        {spot.hl.filter((b) => !inside(b)).map((b, j) => <rect key={`h${j}`} {...px(b)} strokeWidth={sw * 0.5} strokeDasharray={`${6 / (scale || 1)} ${4 / (scale || 1)}`} style={{ fill: "none", stroke: tone }} />)}
        <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} strokeWidth={sw} strokeDasharray={focus.kind === "Review" ? `${10 / (scale || 1)} ${6 / (scale || 1)}` : undefined}
          style={{ fill: focus.kind === "Review" ? "none" : "color-mix(in srgb, var(--cobalt) 14%, transparent)", stroke: tone }} />
      </g>
    );
  }
  if (focus.kind === "Index") {
    // The indexing screen (components/IndexingStage.jsx): a scan runs down the sheet; what the Plan Indexer read pops up
    // in the schedule yellow as the scan passes it. While the indexer is still reading the set, the scan runs with
    // nothing to box. Keyed by sheet and walk step so the scan starts over on every page. A sheet the walk steps through
    // gets one pass inside its dwell (lib/indexWalk.js scanMs), so its boxes are all up before the next sheet.
    const pass = scanMs(spot, SCAN_MS);
    const scanH = Math.max(h * 0.012, 6 / (scale || 1));
    const run = `${panelKey}|${focus.i}|${spot.reading ? "r" : "x"}`;
    return (
      <g key={run} data-decision-focus="1" data-index-walk={spot.reading ? "reading" : "read"} data-evidence-sheet={panelKey} style={{ pointerEvents: "none" }}>
        {!spot.reading && spot.hl.map((b, j) => (
          <rect key={`${run}-${j}`} data-kind={spot.kinds?.[j] || ""} {...px(b)} fill="rgba(255, 214, 10, .28)" stroke={EDGE} strokeWidth={sw}
            style={{ animationDelay: `${Math.round(Math.min(1, Math.max(0, b[1])) * pass)}ms` }}>
            {spot.names?.[j] ? <title>{spot.names[j]}</title> : null}
          </rect>
        ))}
        <g className={spot.reading ? "ix-scan ix-scan-loop" : "ix-scan"} style={{ "--ix-h": `${h}px`, animationDuration: `${spot.reading ? SCAN_MS : pass}ms` }}>
          <rect x={0} y={-h * 0.08} width={w} height={h * 0.08} fill={`url(#ix-trail)`} />
          <rect x={0} y={-scanH / 2} width={w} height={scanH} fill="var(--cv-accent, #62d4dc)" />
        </g>
        <defs><linearGradient id="ix-trail" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#62d4dc" stopOpacity="0" /><stop offset="1" stopColor="#62d4dc" stopOpacity=".28" /></linearGradient></defs>
      </g>
    );
  }
  const source = focus.kind === 'Schedule' || focus.kind === 'Source';
  // Only a decision's other spots are context for this one. A schedule or source walk steps through separate
  // tables, so outlining the rest on the sheet buried the one picked (owner 2026-10-24).
  // A cell selection may also outline this condition's matches in its own column.
  // Keep the selected cell orange, and unrelated tables and other sheets clear.
  const tag = String(activeTag || "").trim().toUpperCase();
  const matches = focus.kind === "Schedule" && tag && spot.scheduleCell
    ? focus.spots.filter((s, j) => j !== focus.i && s.sheet_id === panelKey && s.scheduleCell?.tag === tag)
    : [];
  const others = source ? [] : focus.spots.filter((s, j) => j !== focus.i && s.sheet_id === panelKey);
  return (
    <g data-decision-focus="1" data-evidence-sheet={panelKey} style={{ pointerEvents: "none" }}>
      <path d={`M0 0H${w}V${h}H0Z M${x0} ${y0}V${y1}H${x1}V${y0}Z`} fill={source ? "none" : "rgba(13, 21, 38, .30)"} fillRule="evenodd" />
      {matches.map((s, j) => <rect key={`m${j}`} data-schedule-match="" {...px(s.hl[0])} fill="none" strokeWidth={sw * 0.65} style={{ stroke: "var(--cobalt)" }} />)}
      {others.map((s, j) => <rect key={`o${j}`} {...px(s.box)} fill="none" stroke={EDGE} strokeWidth={sw * 0.6} strokeDasharray={`${8 / (scale || 1)} ${6 / (scale || 1)}`} />)}
      {spot.hl.map((b, j) => <rect key={`h${j}`} {...px(b)} fill={source ? "rgba(255, 214, 10, .18)" : FILL} stroke={EDGE} strokeWidth={source ? sw : sw * 0.5} />)}
      {!source && <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill="none" stroke={EDGE} strokeWidth={sw} />}
    </g>
  );
}

export function DecisionFocusBar({ shapes = [], units, focus, projectId, missing, onStep, onRecenter, onClose, onSearch, onPlay }) {
  if (!focus) return null;
  const search = focus.kind === "Search";   // a Find in drawings walk (lib/planSearch.js)
  const scope = focus.kind === "Scope";     // a Scope-tab citation (lib/docSources.js focusForScope)
  const review = focus.kind === "Review";   // the quantity review walk (components/CanvasQualityLayer.jsx)
  const index = focus.kind === "Index";     // the Plan Indexer walk over a set just dropped (lib/indexWalk.js)
  const edge = scope ? "var(--cobalt)" : review ? "var(--c-warning)" : EDGE;
  const spot = focus.spots[focus.i];
  const n = focus.spots.length;
  const btn = { border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)", cursor: "pointer", fontFamily: "var(--f-mono)", fontSize: 11, padding: "4px 9px", borderRadius: 0 };
  const sf = selectedArea(shapes,spot);
  if (spot?.plan) return (
    <div data-decision-bar="1" data-guide-yield="" className="cv-room-focus"
      onPointerDown={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>
      <div>
        <strong>{spot.plan.mode === "material" ? tx("All {{code}} on sheet", {code:spot.plan.code}) : spot.title}{sf != null && !missing && <span data-selection-area=""> · {areaVal(sf, units).toLocaleString(appLocale(), { maximumFractionDigits: 2 })} {areaUnit(units)}</span>}</strong>
        <small>{missing ? tx("Sheet unavailable") : spot.plan.ids.length
          ? (spot.plan.ids.length === 1 ? tx("1 takeoff") : tx("{{n}} takeoffs", {n:spot.plan.ids.length})) + (spot.plan.pending ? " · " + tx("Suggested") : "")
          : tx("Room tags only")}</small>
      </div>
      {n > 1 && <><button title={tx("Previous cited spot")} onClick={() => onStep(-1)}>◀</button>
        <span>{focus.i+1}/{n}</span>
        <button title={tx("Next cited spot")} onClick={() => onStep(1)}>▶</button></>}
      <button title={tx("Zoom back to the cited region")} onClick={onRecenter}>{tx("Recenter")}</button>
      <button title={tx("Close the evidence view")} onClick={onClose}>✕</button>
    </div>
  );
  return (
    <div data-decision-bar="1" data-guide-yield={focus.kind === "Schedule" ? "" : undefined}
      onPointerDown={(e) => { if (e.button === 0) e.stopPropagation(); }}
      onDoubleClick={(e) => e.stopPropagation()}
      style={{ position: "absolute", top: 12, left: "50%", transform: "translateX(-50%)", zIndex: 30, maxWidth: "min(760px, calc(100% - 32px))",
        background: "var(--paper-cream)", border: `2px solid ${edge}`, boxShadow: "var(--shadow-pop)", padding: "8px 10px", display: "flex", alignItems: "center", gap: 10 }}>
      <div style={{ minWidth: 0, flex: 1 }}>
        {review ? <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-secondary)" }}>{focus.title} · {focus.i + 1}{" "}{tx("of")}{" "}{n}</div>
        : <div style={{ fontFamily: "var(--f-mono)", fontSize: 10, letterSpacing: "0.1em", textTransform: "uppercase", color: edge }}>
          {index ? (focus.reading ? tx("Plan Indexer · {{step}} · the whole set, {{n}} sheets", { step: focus.step || tx("Reading sheets"), n })
            : tx("Plan Indexer · what it read · sheet {{v1}}/{{n}}", { v1: focus.i + 1, n }))
          : search ? tx("Find in drawings · match {{v1}}/{{n}}", { v1: focus.i + 1, n }) : scope ? tx("Scope · where the tag is defined") : <>{focus.kind === "Schedule" ? tx("Schedule") : focus.kind === "Source" ? tx("Source")
            // a find the Models panel showed on the plan (walls, windows, doors) is not a Decision (triage 2026-12-02:
            // "DECISION · S6B" over a wall picked in the Walls panel)
            : focus.kind === "Find" || focus.kind === "Door" ? tx("On the plan")
              : tx("Decision{{v1}}", { v1: focus.n ? ` Q${focus.n}` : "" })}{" "}{tx("· evidence")}{" "}{focus.i + 1}/{n}{spot?.opt ? " " + tx("· option {{opt}}", { opt: spot.opt }) : ""}</>}
        </div>}
        <div title={spot?.title || focus.title} style={{ fontSize: 13, fontWeight: 600, color: "var(--ink)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{spot?.title || focus.title}</div>
        <div style={{ fontSize: 11.5, color: "var(--ink-soft)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
          {missing ? <span style={{ color: "var(--c-danger)" }}>{tx("This sheet is not in the project’s source set (")}{spot?.sheet_id}).</span>
            : index && spot?.reading ? tx("Reading this set. What it read on each sheet is boxed here when it answers.")
            : index ? spot?.ref
            : [spot?.label, spot?.ref].filter(Boolean).join(" · ") || spot?.sheet_id}
        </div>
      </div>
      {n > 1 && <button style={btn} onClick={() => onStep(-1)} title={search ? tx("Previous match") : tx("Previous cited spot")}>◀</button>}
      {n > 1 && <button style={btn} onClick={() => onStep(1)} title={search ? tx("Next match") : tx("Next cited spot")}>▶</button>}
      {index ? (onPlay && <button style={btn} onClick={onPlay} aria-pressed={!!focus.auto} title={focus.auto ? tx("Stop on this sheet") : tx("Keep walking the set")}>{focus.auto ? tx("Pause") : tx("Play")}</button>)
        : <button style={btn} onClick={onRecenter} title={search ? tx("Zoom back to the match") : tx("Zoom back to the cited region")}>{search ? tx("Match") : tx("Region")}</button>}
      {search
        ? (onSearch && <button style={btn} onClick={onSearch} title={tx("Back to the search results")}>{tx("Results ↩")}</button>)
        : scope ? <Link to={`/projects/${encodeURIComponent(projectId)}#scope`} style={{ ...btn, textDecoration: "none" }} title={tx("Back to the Scope list")}>{tx("Scope ↩")}</Link>
        : (focus.kind !== "Source" && focus.kind !== "Schedule" && focus.kind !== "Find" && focus.kind !== "Door" && !review && !index && <Link to={`/projects/${encodeURIComponent(projectId)}#decisions`} style={{ ...btn, textDecoration: "none" }} title={tx("Back to the Decisions list")}>{tx("Decisions ↩")}</Link>)}
      <button style={btn} onClick={onClose} title={search ? tx("Close the search walk") : tx("Close the evidence view")}>✕</button>
    </div>
  );
}
