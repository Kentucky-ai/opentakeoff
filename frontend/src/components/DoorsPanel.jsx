// Door selection and hardware groups shared by the plan overlay and schedule workspace.
// Metadata comes from the cached project record; source elevations use the existing drawing crop viewer.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { isDoorsTrade } from "../lib/tradeSuites.js";
import { api } from "../api.js";
import { evidenceFocus } from "../lib/planEvidence.js";
import "./doorsPanel.css";
import { hardwareColor, hardwareKey } from "../lib/doorScheduleLinks.js";
import { cropImageUrl } from "../lib/decisionFocus.js";
import PaidFeatureLocked, { AddFeatureAction, paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { drawnDoorCountLine, drawnDoorCounts, drawnDoorLabel, freeDoorHeld, plural } from "../lib/drawnDoors.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export const setColor = set => hardwareColor(set);

// the Doors trade or the legacy combined Doors & windows (never the Windows trade, which shares the suite id)
export const isDoorsPackage = isDoorsTrade;

export function useDoorSuite(projectId, active) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(null);     // 402 paid_feature_locked: doors, windows and hardware sets come from the Plan Indexer
  const context = useRef({ projectId, active, seq: 0 });
  if (context.current.projectId !== projectId || context.current.active !== active) context.current = { projectId, active, seq: context.current.seq + 1 };
  const suite = result?.projectId === projectId && active ? result.suite : null;
  const [panel, setPanel] = useState(true);       // picking the suite opens its questions; closing leaves the doors on the plan
  const [hot, setHot] = useState(null);
  const [picked, setPicked] = useState(null);
  const [hardware, setHardware] = useState(null);
  const [selectionTick, setSelectionTick] = useState(0);
  const selectDoor = useCallback(mark => { setPicked(mark); setHardware(null); setPanel(true); setSelectionTick(n => n + 1); }, []);
  const selectHardware = useCallback(set => { setHardware(hardwareKey(set)); setPicked(null); setPanel(true); setSelectionTick(n => n + 1); }, []);
  // The open-source door reader (GET canvas/drawn-doors) still reads the doors DRAWN on each sheet for free (the
  // Assistant's door count, snapping). The door suite on the canvas (boxes on each door, the review list, and with the
  // Plan Indexer the schedule / hardware-set match) is a paid Kentucky AI feature (Michael 2026-12-04): it needs the
  // company's hosted models, as walls and windows do.
  const ka = usePaidFeatures();
  const indexer = !!ka.plan_indexer;
  const models = !!ka.features?.hosted_models;
  const free = active && (!indexer || !!locked);
  const [drawn, setDrawn] = useState({});         // sheet key -> {status:"loading"|"done"|"error", reply?, error?}
  const asked = useRef(new Set());
  const [freeSheet, setFreeSheet] = useState(null);
  const [more, setMore] = useState({});           // sheet key -> {status:"running"|"done"|"error", reply?, error?}: Find more doors
  useEffect(() => { asked.current = new Set(); setDrawn({}); setFreeSheet(null); setMore({}); }, [projectId]);
  // Find more doors: Kentucky AI's door model (v2, through the platform, billed per sheet) reads the sheet and answers the
  // doors the door reader did not find. Nothing is written: each find is a suggestion to check on the plan.
  const findMore = useCallback(async (key) => {
    if (!projectId || !key) return;
    const pid = projectId;
    setMore(m => ({ ...m, [key]: { status: "running" } }));
    try {
      const reply = await api.moreDoors(pid, key);
      if (context.current.projectId === pid) setMore(m => ({ ...m, [key]: { status: "done", reply } }));
    } catch (e) {
      if (context.current.projectId === pid) setMore(m => ({ ...m, [key]: { status: "error", error: e?.message || "The door model could not read this sheet." } }));
    }
  }, [projectId]);
  const readDrawn = useCallback(async (key, again = false) => {
    if (!projectId || !key || (asked.current.has(key) && !again)) return;
    asked.current.add(key);
    const pid = projectId;
    setDrawn(m => ({ ...m, [key]: { status: "loading" } }));
    setFreeSheet(k => k || key);
    try {
      const reply = await api.drawnDoors(pid, key);
      if (context.current.projectId === pid) setDrawn(m => ({ ...m, [key]: { status: "done", reply } }));
    } catch (e) {
      if (context.current.projectId === pid) setDrawn(m => ({ ...m, [key]: { status: "error", error: e?.message || tx("The door reader could not read this sheet.") } }));
    }
  }, [projectId]);
  const load = useCallback(async () => {
    if (!projectId || !active) return;
    if (!indexer) { setResult(null); setError(""); setLocked(null); return; }   // free: no paid door-suite call (it would only answer 402)
    const seq = ++context.current.seq;
    const current = () => context.current.projectId === projectId && context.current.active && context.current.seq === seq;
    try {
      const next = await api.doorSuite(projectId);
      if (current()) { setResult({ projectId, suite: next }); setError(""); setLocked(null); }
    } catch (e) {
      if (!current()) return;
      if (paidFeatureOf(e)) { setLocked(paidFeatureOf(e)); setError(""); }
      else setError(tx("Door review could not be loaded. Try again."));
    }
  }, [projectId, active, indexer]);
  useEffect(() => { setHot(null); setPicked(null); setHardware(null); setError(""); load(); }, [load]);
  useEffect(() => { if (active) setPanel(true); }, [active]);
  useEffect(() => {                                // the doors are read in the background after the index: they arrive on their own
    if (!active || !suite?.reading) return undefined;
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [active, suite?.reading, load]);
  const order = useMemo(() => {
    const all = [...new Set((suite?.openings || []).map(o => hardwareKey(o.hardware_set)).filter(Boolean))];
    return all.sort((a, b) => (parseFloat(a) - parseFloat(b)) || a.localeCompare(b));
  }, [suite]);
  const byMark = useMemo(() => Object.fromEntries((suite?.openings || []).map(o => [o.mark.toUpperCase(), o])), [suite]);
  const openQuestions = (suite?.questions || []).filter(q => !q.answer || q.pending).length;
  const answer = useCallback(async (question, text) => {
    try { await api.doorAnswer(projectId, question, text); if (context.current.projectId === projectId) await load(); }
    catch { if (context.current.projectId === projectId) setError(tx("Your answer was not saved. Try again.")); }
  }, [projectId, load]);
  return { projectId, suite, error, locked: active ? locked : null, free, models, drawn, readDrawn, more, findMore, freeSheet, setFreeSheet, reload: load, hardware, selectHardware, selectDoor, selectionTick, open: !!active, panel, setPanel, hot, setHot, picked, setPicked, order, byMark, openQuestions, answer };
}

function arcPath(leaf, w, h) {
  const [hx, hy] = [leaf.hinge[0] * w, leaf.hinge[1] * h];
  const [a, b] = leaf.ends.map(e => [e[0] * w, e[1] * h]);
  const r = Math.hypot(a[0] - hx, a[1] - hy);
  const cross = (a[0] - hx) * (b[1] - hy) - (a[1] - hy) * (b[0] - hx);
  return `M${a[0]} ${a[1]}A${r} ${r} 0 0 ${cross > 0 ? 1 : 0} ${b[0]} ${b[1]}`;
}

// The doors of one sheet, each its own swing and leaf in its hardware set's colour, and the schedule rows boxed in the same colours.
export function DoorOverlay(props) {
  if (props.doors?.free && !props.doors.models) return null;   // boxes on the doors are the paid door suite
  return props.doors?.free ? <DrawnDoorOverlay {...props} /> : <SuiteDoorOverlay {...props} />;
}

// The free door reader's doors as drawn (no schedule mark, no hardware set): each door's box and its jamb-to-jamb line.
// Doors the reader holds out of the count (a toilet-stall door, an unsure swing) are dashed and faint; dashed (existing
// or to be removed) swings are drawn dashed, as the open-source app's Doors suite draws them.
function DrawnDoorOverlay({ doors, panelKey, w, h, scale, interactive = true }) {
  const { open, drawn, readDrawn, picked, hot, setHot } = doors;
  useEffect(() => { if (open && panelKey) readDrawn(panelKey); }, [open, panelKey, readDrawn]);
  const read = drawn?.[panelKey];
  if (!open || !w || !h || read?.status !== "done") return null;
  const sw = 2.4 / (scale || 1);
  return (
    <g data-door-overlay="free" style={{ pointerEvents: interactive ? 'auto' : 'none' }}
      onPointerUp={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>
      {(read.reply?.doors || []).map((d, i) => {
        const id = `${panelKey}:${i}`, on = picked === id || hot === id, held = freeDoorHeld(d);
        const c = held ? "var(--c-warning, #e8a44f)" : "var(--accent-fill)";
        const b = d.bbox_norm, jl = d.jamb_line_norm;
        return (
          <g key={id} data-door-id={id} data-door-held={held ? "1" : ""} role="button" tabIndex={interactive ? 0 : -1} aria-label={tx("Open door {{v1}} as drawn", { v1: i + 1 })}
            opacity={held ? 0.55 : 1} style={{ cursor: "pointer" }} onMouseEnter={() => setHot(id)} onMouseLeave={() => setHot(null)}
            onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); doors.setFreeSheet(panelKey); doors.selectDoor(id); } }}
            onClick={e => { e.stopPropagation(); doors.setFreeSheet(panelKey); doors.selectDoor(id); }}>
            <rect x={b[0] * w} y={b[1] * h} width={(b[2] - b[0]) * w} height={(b[3] - b[1]) * h}
              style={{ fill: c, fillOpacity: on ? 0.28 : 0.08, stroke: c, strokeWidth: on ? sw * 1.6 : sw, strokeDasharray: held || d.dashed ? `${sw * 3} ${sw * 2}` : "none" }} />
            {jl && <line x1={jl[0][0] * w} y1={jl[0][1] * h} x2={jl[1][0] * w} y2={jl[1][1] * h} style={{ stroke: c, strokeWidth: sw * 1.5, strokeLinecap: "round" }} />}
          </g>
        );
      })}
      {(doors.more?.[panelKey]?.reply?.doors || []).map((d, i) => {
        const b = d.box_norm, id = `${panelKey}:m${i}`, on = picked === id || hot === id;
        return <rect key={id} data-door-found={id} x={b[0] * w} y={b[1] * h} width={(b[2] - b[0]) * w} height={(b[3] - b[1]) * h}
          onMouseEnter={() => setHot(id)} onMouseLeave={() => setHot(null)} onClick={e => { e.stopPropagation(); doors.setFreeSheet(panelKey); doors.selectDoor(id); }}
          style={{ cursor: "pointer", fill: "var(--c-warning, #e8a44f)", fillOpacity: on ? 0.3 : 0.1, stroke: "var(--c-warning, #e8a44f)", strokeWidth: on ? sw * 1.6 : sw, strokeDasharray: `${sw * 2} ${sw * 1.5}` }}>
          <title>{`Found by the door model (${d.kind}, ${Math.round(d.score * 100)}%): check it`}</title></rect>;
      })}
    </g>
  );
}

// The Doors suite without the Plan Indexer: the doors drawn on the sheet (read by the open-source door reader), boxed
// and reviewed here. The suite is paid: without the company's hosted models it says so and where to add them.
export function DrawnDoorsPanel({ doors, labelOf = k => k, onFocus, onClose }) {
  const { freeSheet, drawn, picked, selectDoor, readDrawn } = doors;
  if (!doors.open || !doors.free) return null;
  if (!doors.models) return <aside className="dw-review dw-free" aria-label={tx("Doors")} data-door-workspace="locked" data-testid="door-suite-locked">
    <header><strong>{tx("Doors")}</strong>
      {onClose && <button type="button" className="dw-free-x" aria-label={tx("Close the doors list")} onClick={onClose}>×</button>}</header>
    <p>{tx("The door suite (a box on each door, the review list and the door schedule match) is a Kentucky AI feature, billed to your company's account per use. The Assistant can still find and count drawn doors.")}</p>
    <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm ot-btn-primary" />
  </aside>;
  const read = freeSheet ? drawn[freeSheet] : null;
  const list = read?.reply?.doors || [];
  const c = drawnDoorCounts(list);
  const show = (d, i) => { selectDoor(`${freeSheet}:${i}`); const f = evidenceFocus([{ sheet_id: freeSheet, bbox_norm: d.bbox_norm, text: tx("Door {{v1}}", { v1: i + 1 }) }], tx("Door {{v1}} as drawn", { v1: i + 1 }), 'Door'); if (f && onFocus) onFocus(f); };
  return <aside className="dw-review dw-free" aria-label={tx("Doors drawn on this sheet")} data-door-workspace="free">
    <header><strong>{freeSheet ? tx("Doors on {{labelOf}}", { labelOf: labelOf(freeSheet) }) : tx("Doors")}</strong>
      {onClose && <button type="button" className="dw-free-x" aria-label={tx("Close the doors list")} onClick={onClose}>×</button>}</header>
    {!read && <p role="status">{tx("Open a sheet: its drawn doors are read from the linework.")}</p>}
    {read?.status === "loading" && <p role="status">{tx("Reading the doors drawn on this sheet…")}</p>}
    {read?.status === "error" && <p role="alert">{read.error} <button type="button" onClick={() => readDrawn(freeSheet, true)}>{tx("Try again")}</button></p>}
    {read?.status === "done" && <>
      <p className="ds-summary" data-testid="drawn-door-count"><strong>{drawnDoorCountLine(c)}</strong>{" "}{tx("drawn on this sheet")}
        {c.pairs ? ` · ${plural(c.pairs, "pair")}` : ""}{c.dashed ? " " + tx("· {{dashed}} dashed (existing or to be removed)", { dashed: c.dashed }) : ""}</p>
      {(c.stalls > 0 || c.unsure > 0) && <p className="ps-muted"><Tx k={"Held out of the count: <0/>. They are dashed on the plan."} c={[[c.stalls && plural(c.stalls, "toilet-stall door"), c.unsure && plural(c.unsure, "unsure swing")].filter(Boolean).join(", ")]} /></p>}
      {!read.reply?.ft_per_pdf_point && list.length > 0 && <p className="ps-muted">{tx("Set this sheet's scale to see each door's width as drawn.")}</p>}
      <ol className="dw-free-list">{list.map((d, i) => {
        const id = `${freeSheet}:${i}`;
        return <li key={id} aria-current={picked === id ? "true" : undefined}>
          <button type="button" onClick={() => show(d, i)} title={tx("Show on plan")}>{drawnDoorLabel(d, i)}</button>
          {picked === id && d.doubts?.length > 0 && <p className="ps-muted">{tx("Why it may not be a door:")}{" "}{d.doubts.join("; ")}.</p>}
        </li>;
      })}</ol>
    </>}
    {freeSheet && <MoreDoors doors={doors} sheet={freeSheet} onFocus={onFocus} />}
    <p className="ps-muted" data-testid="more-doors-locked">{tx("Matching doors to the door schedule and the hardware sets comes with the Plan Indexer.")}{" "}<AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" label={tx("Add Plan Indexer")} /></p>
  </aside>;
}

// Find more doors: Kentucky AI's door model (through the platform, billed per sheet) lists the doors the door reader did
// not find, each a suggestion shown dashed on the plan. Shown only to an account with Kentucky AI models (no upsell).
function MoreDoors({ doors, sheet, onFocus }) {
  const features = usePaidFeatures();
  const { more, findMore, selectDoor, picked } = doors;
  if (!features.hosted_models) return null;
  const run = more?.[sheet];
  const list = run?.reply?.doors || [];
  const show = (d, i) => { selectDoor(`${sheet}:m${i}`); const f = evidenceFocus([{ sheet_id: sheet, bbox_norm: d.box_norm, text: `Found door ${i + 1}` }], `Found door ${i + 1}`, 'Door'); if (f && onFocus) onFocus(f); };
  return <div className="dw-more" data-testid="find-more-doors">
    {(!run || run.status === "error" || run.status === "done") && <button type="button" className="ot-btn ot-btn-sm" onClick={() => findMore(sheet)}
      title={tx("Runs Kentucky AI's door model on this sheet for doors the reader missed (scanned, untagged or unusual swings). It is billed per sheet.")}>
      {run?.status === "done" ? "Find more doors again" : "Find more doors"}</button>}
    {run?.status === "running" && <><p role="status">{tx("Finding more doors with the door model…")}</p><ModelStartingNote /></>}
    {run?.status === "error" && <p role="alert">{run.error}</p>}
    {run?.status === "done" && run.reply?.status !== "ok" && <p role="status">{run.reply?.message || "The door model did not run on this sheet."}</p>}
    {run?.status === "done" && run.reply?.status === "ok" && <>
      <p className="ds-summary" data-testid="more-doors-count"><strong>{list.length ? plural(list.length, "more door") : "No more doors"}</strong> {tx("found by the door model")}</p>
      {/* what it saw, not only what it adds (triage 2026-12-02: "1 door on A100" was 48 seen, 47 already found) */}
      {run.reply.detector_boxes > 0 && <p className="ps-muted" data-testid="more-doors-seen">{tx("The door model saw {{n}} doors on this sheet; {{m}} of them were already found, so only the new ones are listed.", { n: run.reply.detector_boxes, m: run.reply.already_found ?? (run.reply.detector_boxes - list.length) })}</p>}
      {run.reply.note && list.length > 0 && <p className="ps-muted">{run.reply.note}</p>}
      {list.length > 0 && <ol className="dw-free-list">{list.map((d, i) => <li key={i} aria-current={picked === `${sheet}:m${i}` ? "true" : undefined}>
        <button type="button" onClick={() => show(d, i)} title={tx("Show on plan")}>{`Found door ${i + 1} · ${d.kind} · ${Math.round(d.score * 100)}%`}</button></li>)}</ol>}
    </>}
  </div>;
}

// The door model's service sleeps when unused; the first run after a quiet spell waits minutes for it to start.
// After 20 s of running, say so rather than leave a spinner that reads as a hang.
function ModelStartingNote() {
  const [slow, setSlow] = useState(false);
  useEffect(() => { const t = setTimeout(() => setSlow(true), 20000); return () => clearTimeout(t); }, []);
  return slow ? <p className="ps-muted" role="status" data-testid="model-starting">{tx("The model is starting up. The first run after a quiet spell can take 2 to 4 minutes; runs after that take seconds.")}</p> : null;
}

function SuiteDoorOverlay({ doors, panelKey, w, h, scale, interactive = true }) {
  const { suite, open, hot, setHot, picked, order, byMark } = doors;
  if (!open || !suite?.enabled || !w || !h) return null;
  const sw = 2.4 / (scale || 1), font = 11 / (scale || 1);
  const here = suite.doors.filter(d => d.sheet === panelKey);
  const rows = suite.openings.filter(o => o.row_sheet === panelKey && o.row_box);
  return (
    <g data-door-overlay="1" style={{ pointerEvents: interactive ? 'auto' : 'none' }}
      onPointerUp={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}>
      {rows.map(o => {
        const c = setColor(o.hardware_set, order), b = o.row_box, on = hot === o.mark;
        return <rect key={"r" + o.mark} x={b[0] * w} y={b[1] * h} width={(b[2] - b[0]) * w} height={(b[3] - b[1]) * h} style={{ fill: c, fillOpacity: on ? 0.34 : 0.13, stroke: c, strokeWidth: sw, cursor: "pointer" }}
          onMouseEnter={() => setHot(o.mark)} onMouseLeave={() => setHot(null)} onClick={() => doors.selectDoor(o.mark)}><title>{tx("{{mark}}: hardware set {{hardware_set}}", { mark: o.mark, hardware_set: o.hardware_set })}</title></rect>;
      })}
      {here.map(d => {
        const o = d.mark ? byMark[d.mark.toUpperCase()] : null, c = o ? setColor(o.hardware_set, order) : "var(--c-warning, #e8a44f)", on = (hot && hot === d.mark) || picked === d.mark || (doors.hardware && hardwareKey(o?.hardware_set) === doors.hardware);
        return (
          <g key={d.id} data-door-id={d.id} data-door-mark={d.mark || ''} role="button" tabIndex={interactive ? 0 : -1} aria-label={d.mark ? tx("Open door {{mark}}", { mark: d.mark }) : tx("Open unnumbered door")}
            onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); doors.selectDoor(d.mark || d.id); } }} opacity={d.left_out ? 0.25 : 1} style={{ cursor: "pointer" }} onMouseEnter={() => d.mark && setHot(d.mark)} onMouseLeave={() => setHot(null)} onClick={e => { e.stopPropagation(); doors.selectDoor(d.mark || d.id); }}>
            <rect x={d.box[0] * w} y={d.box[1] * h} width={(d.box[2] - d.box[0]) * w} height={(d.box[3] - d.box[1]) * h} style={{ fill: c, fillOpacity: on ? 0.28 : 0.06, stroke: "none" }} />
            {d.leaves.map((l, i) => <g key={i} style={{ fill: "none", stroke: c, strokeWidth: on ? sw * 1.6 : sw, strokeLinecap: "round", strokeDasharray: o ? "none" : `${sw * 3} ${sw * 2}` }}>
              <path d={arcPath(l, w, h)} /><line x1={l.hinge[0] * w} y1={l.hinge[1] * h} x2={l.tip[0] * w} y2={l.tip[1] * h} strokeWidth={(on ? sw * 1.6 : sw) * 1.5} />
            </g>)}
            {(on || (d.box[3] - d.box[1]) * h * (scale || 1) >= 24 || (d.box[2] - d.box[0]) * w * (scale || 1) >= 24) && <text x={d.box[0] * w} y={d.box[1] * h - font * 0.4} style={{ font: `700 ${font}px var(--f-mono, monospace)`, fill: c, paintOrder: "stroke", stroke: "var(--paper-bright, #0c0e0f)", strokeWidth: font * 0.3 }}>{d.mark ? `${d.mark} · ${o?.hardware_set || "?"}` : "?"}</text>}
          </g>
        );
      })}
    </g>
  );
}

const ft = s => { const m = /(\d+)'\s*-?\s*(\d+)?/.exec(s || ""); return m ? +m[1] + (+m[2] || 0) / 12 : null; };

function Elevation({ o, color }) {
  const w = ft(o.width), h = ft(o.height);
  if (!w || !h) return <p className="ps-muted">{tx("No linked elevation. Size is not fully stated.")}</p>;
  return <svg className="ds-elev" viewBox={`-8 -8 ${w * 22 + 16} ${h * 22 + 32}`} role="img" aria-label={tx("Size schematic of door {{mark}}, not a source elevation", { mark: o.mark })}>
    <rect x="0" y="0" width={w * 22} height={h * 22} fill="none" stroke={color} strokeWidth="2" />
    <text x={w * 11} y={h * 22 + 18} textAnchor="middle" fontSize="10" fill="currentColor">{o.width} × {o.height}</text>
  </svg>;
}

const ANSWERS = {
  plan_only: ["Existing, leave out", "Count it as a new door"],
  plan_only_many: ["Count them", "Leave them out"],
  schedule_only: ["Not in this phase, leave out", "It is there, I'll mark it"],
  hardware_set: q => [tx("Carry set {{set}}, as scheduled", { set: q.set }), tx("Ask the architect")],
};

export function DoorWorkspace({ doors, onFocus, onSchedule, numberOf }) {
  const { suite, picked, byMark, order, hardware, selectDoor, selectHardware, answer } = doors;
  const indexed = usePaidFeatures().plan_indexer;    // finding the doors not located yet reads the indexed set
  const o = picked ? byMark[String(picked).toUpperCase()] : null;
  const drawn = picked && (suite?.doors || []).find(d => d.id === picked);
  const activeSet = hardware || hardwareKey(o?.hardware_set);
  const group = (suite?.openings || []).filter(x => activeSet && hardwareKey(x.hardware_set) === activeSet);
  const spec = Object.values(suite?.sets || {}).find(x => hardwareKey(x.set) === activeSet);
  const source = (sheet, box, title) => { const f = evidenceFocus([{ sheet_id: sheet, bbox_norm: box, text: title }], title, 'Door'); if (f) onFocus(f); };
  if (doors.locked) return <section className="dw-review" data-door-workspace><PaidFeatureLocked feature="plan_indexer" detail={doors.locked} compact /></section>;
  if (!suite?.enabled) return <section className="dw-review" role="status">{doors.error || (suite?.reading ? tx("Reading doors…") : tx("Door review is not available yet."))}</section>;
  const waiting = suite.questions.filter(q => !q.answer || q.pending);
  return <section className="dw-review" aria-label={tx("Door suite viewer")} data-door-workspace>
    <header><strong>{o ? tx("Door {{mark}}", { mark: o.mark }) : hardware ? tx("Hardware set {{hardware}}", { hardware }) : drawn ? tx("Unnumbered door") : tx("Doors")}</strong>
      <span>{suite.found} {" "}<Tx k={"of <0/> scheduled doors located"} c={[suite.openings.length]} />{suite.reading ? " " + tx("· reading sheets…") : ''}</span></header>
    <label className="dw-picker">{tx("Door")}{" "}<select aria-label={tx("Select door")} value={o?.mark || ''} onChange={e => selectDoor(e.target.value || null)}>
      <option value="">{tx("Pick a door on the plan or schedule")}</option>{suite.openings.map(x => <option key={x.mark} value={x.mark}>{x.mark} · {x.door_type || tx("type not stated")}</option>)}
    </select></label>
    {doors.error && <p role="alert">{doors.error}</p>}
    {!indexed && suite.found < suite.openings.length && <p className="ps-muted" data-testid="more-doors-locked">
      {suite.openings.length - suite.found} {" "}<Tx k={"scheduled door<0/> not located on the plans yet."} c={[suite.openings.length - suite.found === 1 ? " is" : "s are"]} />{" "} <AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" label={tx("Find more doors: add Plan Indexer")} /></p>}
    {(suite.coverage?.waiting > 0 || suite.coverage?.unread?.length > 0 || suite.coverage?.failed) && <p role="status" className="ds-warn">{tx("Door reading is incomplete. Review unread sheets before using the totals.")}</p>}
    {o && <div className="dw-opening">
      <div className="dw-elevation" data-door-elevation>
        {o.elevations?.length ? o.elevations.map((v, i) => <figure key={`${v.sheet}:${i}`}>
          <img src={cropImageUrl(doors.projectId, v.sheet, v.box, 900)} alt={tx("Source door-type elevation {{type}}", { type: v.type })} />
          <figcaption>{tx("Source drawing · type")}{" "}{v.type} · {numberOf(v.sheet)} <button type="button" onClick={() => source(v.sheet, v.box, tx("Door type {{type}}", { type: v.type }))}>{tx("View sheet")}</button></figcaption>
        </figure>) : <><Elevation o={o} color={setColor(o.hardware_set)} /><p className="ps-muted">{tx("Size schematic only. No source elevation linked; appearance and hardware are not inferred.")}</p></>}
      </div>
      <dl><dt>{tx("Type / frame")}</dt><dd>{o.door_type || tx("Not stated")} / {o.frame_type || tx("Not stated")}</dd>
        <dt>{tx("Size")}</dt><dd>{o.width || '?'} × {o.height || '?'}</dd><dt>{tx("Rating")}</dt><dd>{o.rating || tx("Not stated")}</dd>
        <dt>{tx("Material / glazing")}</dt><dd>{o.material || tx("Not stated")} / {o.glass || tx("Not stated")}</dd>
        <dt>{tx("Scope")}</dt><dd>{o.left_out ? tx("Left out by review") : tx("Scheduled; review before accepting quantities")}</dd></dl>
      <div className="dw-actions"><button type="button" onClick={() => onSchedule(o)}>{tx("Door schedule row")}</button>
        <button type="button" disabled={!o.door_id} onClick={() => { const d = suite.doors.find(x => x.id === o.door_id); if(d) source(d.sheet,d.box,tx("Door {{mark}}", { mark: o.mark })); }}>{tx("Show on plan")}</button>
        {o.hardware_set && <button type="button" style={{ borderColor: setColor(o.hardware_set) }} onClick={() => selectHardware(o.hardware_set)}>{tx("Hardware set")}{" "}{o.hardware_set}</button>}
      </div>
    </div>}
    {drawn && <p>{tx("No door-schedule row is linked to this swing.")}{" "}<button type="button" onClick={() => source(drawn.sheet,drawn.box,tx("Unnumbered door"))}>{tx("Show on plan")}</button></p>}
    <div className="dw-sets" aria-label={tx("Hardware set colours")}>{order.map(set => <button type="button" key={set} aria-pressed={activeSet === set} onClick={() => selectHardware(set)} style={{ '--door-color': setColor(set) }}>{tx("HW")}{" "}{set}</button>)}</div>
    {activeSet && <div className="dw-hardware" data-hardware-view>
      <h4 style={{ color: setColor(activeSet) }}>{tx("Hardware set")}{" "}{activeSet}</h4>
      {spec ? <><p>{spec.label}</p><ul>{spec.items.map((item,i) => <li key={i}>{item}</li>)}</ul>
        {spec.file && <button type="button" onClick={() => source(spec.page > 1 ? `${spec.file}#${spec.page}` : spec.file,[0,0,1,1],tx("Hardware set {{activeSet}} · {{ref}}", { activeSet, ref: spec.ref }))}><Tx k={"View specification · <0/>, page"} c={[spec.ref]} />{" "} {spec.page}</button>}</>
        : <p className="ps-muted">{tx("No specification match read. Check the hardware schedule and source.")}</p>}
      <div className="dw-actions">{group.map(x => <button type="button" key={x.mark} onClick={() => selectDoor(x.mark)}>{tx("Door")}{" "}{x.mark}</button>)}</div>
    </div>}
    <details className="dw-questions"><summary>{waiting.length}{" "}{tx("door questions need a look")}</summary>{suite.questions.map(q => <div className="ds-ask" key={q.id}>
      <p>{q.text}</p>{q.answer ? <div className="ds-acts"><span>{q.answer}{q.pending ? " " + tx("· awaiting confirmation") : ''}</span><button type="button" onClick={() => answer(q.id,'')}>{tx("Change")}</button></div>
        : <div className="ds-acts">{(typeof ANSWERS[q.kind] === 'function' ? ANSWERS[q.kind](q) : ANSWERS[q.kind] || []).map(a => <button type="button" key={a} onClick={() => answer(q.id,a)}>{a}</button>)}</div>}
    </div>)}</details>
  </section>;
}
