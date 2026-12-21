// The suite screen's canvas side (owner 2026-12-01: one screen every computer-vision model plugs into). For the
// active trade's suite this loads the reads and the answers, builds the SuiteView (lib/cvSuite.js adapters), draws the
// items on the plan in their type's colour, boxes the schedule / legend rows on their sheet (the plan, or the split
// pane below it) and renders the panel (CvSuitePanel). The canvas hands in how to fly to a spot, the split view, and how
// to add count / linear / area takeoff.
//
//   doors    the Doors suite (GET canvas/door-suite/docs + /sheet, the open-source readers on this computer;
//            lib/os/doorSuite.ts buildDoorSuite in the browser). The reading is open source, but the suite (boxes,
//            review, schedule match) is a paid Kentucky AI feature like the others (Michael 2026-12-04); the free path
//            is the Assistant's door finding and the drawn-door reader, not this screen.
//   windows, walls, floors   the company's Kentucky AI plan models (GET plan-models/<kind>; POST …/run reads a sheet,
//            billed per sheet by the platform). Linking needs the Plan Indexer; without Kentucky AI models no suite
//            shows here (Run models lists it locked with the add pointer).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { evidenceFocus } from "../lib/planEvidence.js";
import { useAddedModels, usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import PaidFeatureLocked, { modelLockOf as paidFeatureOf } from "./PaidFeatureLocked.jsx";
import CvSuitePanel from "./CvSuitePanel.jsx";
import { doorMarkBox } from "../lib/doorMarker.js";
import { doorsSuite, doorsView, doorReviewAnswers, modelReviewAnswers, modelView, MISSING, suiteTakeoff } from "../lib/cvSuite.js";
export { suiteTakeoff };
import { tx } from "../i18n/index.js";

import { isDoorsTrade, isWindowsTrade, isWallsTrade } from "../lib/tradeSuites.js";
import { track } from "../lib/track.js";
import { modelRuns } from "../lib/modelRunEvents.js";
import { SUITE_CLOSED, suitePanelNext, suiteReadsWanted } from "../lib/suitePanel.js";
export { isDoorsTrade, isWindowsTrade, isWallsTrade };
const bare = (k) => String(k || "").replace(/#1$/, "");

/** The suites a trade opens: Doors → doors, Windows → windows (the legacy Doors & windows → both); drywall / framing →
 *  walls. (No floors model yet, owner 2026-12-01: the floors adapter in lib/cvSuite.js is ready for one.) */
export function suitesFor(pkg) {
  return [...(isDoorsTrade(pkg) ? ["doors"] : []), ...(isWindowsTrade(pkg) ? ["windows"] : []), ...(isWallsTrade(pkg) ? ["walls"] : [])];
}

function useAnswers(projectId, kind, on) {
  const [answers, setAnswers] = useState({});
  useEffect(() => {
    setAnswers({});
    if (!projectId || !on) return undefined;
    let live = true;
    api.suiteAnswers(projectId, kind).then((r) => { if (live) setAnswers(r?.answers || {}); }).catch(() => {});
    return () => { live = false; };
  }, [projectId, kind, on]);
  const put = useCallback((id, value) => {
    setAnswers((prev) => { const n = { ...prev }; if (value) n[id] = value; else delete n[id]; return n; });
    api.planModelAnswer(projectId, kind, id, value || "").catch(() => {});
  }, [projectId, kind]);
  const putMany = useCallback((pairs) => {
    if (!Array.isArray(pairs) || !pairs.length) return;
    setAnswers((prev) => {
      const n = { ...prev };
      for (const [id, value] of pairs) { if (value) n[id] = value; else delete n[id]; }
      return n;
    });
    (async () => {
      const CHUNK = 8;
      for (let i = 0; i < pairs.length; i += CHUNK) {
        await Promise.all(pairs.slice(i, i + CHUNK).map(([id, value]) => api.planModelAnswer(projectId, kind, id, value || "").catch(() => {})));
      }
    })();
  }, [projectId, kind]);
  return [answers, put, putMany];
}

/** One suite on the canvas. `kind` doors | windows | walls | floors; `sheet` the sheet open on the canvas. */
export function useCvSuite({ projectId, kind, active, sheet, labelOf = (k) => k }) {
  const features = usePaidFeatures();
  const added = useAddedModels();
  // every suite is paid, and only a model the company added in the Marketplace is offered (owner 2026-12-05)
  const on = !!active && !!projectId && !!features.hosted_models && !!added[kind];
  const [answers, putAnswer, putAnswers] = useAnswers(projectId, kind, on);
  const [tab, setTab] = useState("review");
  const [sel, setSel] = useState(null);
  const [hover, setHover] = useState(null);
  // the suite turns on with the trade (a door row picked in the Conditions column picks the Doors trade): it turns on
  // CLOSED, and its panel and door reads wait for a deliberate open (lib/suitePanel.js)
  const [panelState, setPanelState] = useState(SUITE_CLOSED);
  const panel = panelState.panel;
  const setPanel = useCallback((v) => setPanelState((st) => suitePanelNext(st, typeof v === "function" ? v(st.panel) : v)), []);
  const reading = suiteReadsWanted(on, panelState);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(null);
  // walls: taken off as centreline or as faces (front and back), kept per project on this computer
  const modeKey = `otp.wallTakeoffMode:${projectId}`;
  const [wallMode, setWallModeState] = useState(() => { try { return localStorage.getItem(modeKey) === "faces" ? "faces" : "centreline"; } catch { return "centreline"; } });
  const setWallMode = (m) => { setWallModeState(m); try { localStorage.setItem(modeKey, m); } catch { /* private window */ } };
  useEffect(() => { setSel(null); setTab("review"); setPanelState(SUITE_CLOSED); setError(""); setLocked(null); }, [projectId, kind, on]);

  // doors: the set-wide read and each sheet's read
  const [docs, setDocs] = useState(null);
  const [reads, setReads] = useState({});
  const asked = useRef(new Set());
  useEffect(() => {
    setDocs(null); setReads({}); asked.current = new Set();
    if (!reading || kind !== "doors") return undefined;
    let live = true;
    setDocs({ status: "reading" });
    api.doorSuiteDocs(projectId).then((d) => { if (live) setDocs({ status: "done", ...d }); })
      .catch((e) => { if (live) setDocs({ status: "failed", error: e?.message || "" }); });
    return () => { live = false; };
  }, [projectId, kind, reading]);
  const explicitDoorSheet = useRef("");
  useEffect(() => {
    if (kind !== "doors") return undefined;
    const onExplicit = (e) => {
      if (e.detail?.kind === "doors" && e.detail?.sheetId) explicitDoorSheet.current = bare(e.detail.sheetId);
    };
    window.addEventListener("otp:open-suite", onExplicit);
    return () => window.removeEventListener("otp:open-suite", onExplicit);
  }, [kind]);
  const isNonArchSheet = (k) => {
    const label = `${labelOf(k) || ""} ${k || ""}`;
    if (/\b(?:HVAC|MECHANICAL|PLUMBING|ELECTRICAL|POWER|LIGHTING|FIRE\s*(?:ALARM|PROTECTION|SPRINKLER)|STRUCTURAL|CIVIL|SITE\s*PLAN|SCHEDULES?|DETAILS?|LEGEND)\b/i.test(label)) return true;
    const m = String(labelOf(k) || "").trim().match(/^([A-Z]{1,2})\s*[-.]?\s*\d/i);
    return !!(m && /^(?:H|M|E|P|FP|FA|S|C|L|G|T)$/i.test(m[1]));
  };
  useEffect(() => {
    const key = bare(sheet);
    // read in parallel with the set-wide read (owner 2026-12-04: a fresh project's Doors panel sat empty while the
    // sheet waited for the schedule read to finish first); the server shares the one schedule read between them.
    // Never auto-run the door reader passively when switching onto an MEP/HVAC/structural sheet (live QA 2026-12-20:
    // leaving Doors open and clicking H1.1 HVAC auto-ran Doors on the HVAC plan) unless Run models -> Doors asked for it.
    if (!reading || kind !== "doors" || !key || !docs || asked.current.has(key)) return;
    if (isNonArchSheet(key) && explicitDoorSheet.current !== key) return;
    asked.current.add(key);
    setReads((m) => ({ ...m, [key]: { status: "reading" } }));
    // analytics (lib/modelRuns.js): a run only when Run models -> Doors asked for one; the read each sheet gets as the panel opens
    // is otherwise passive. One started, one finished or failed.
    modelRuns.startIfIntended("doors");
    api.doorSuiteSheet(projectId, key).then((r) => { modelRuns.finish("doors", { items_found: Array.isArray(r?.doors) ? r.doors.length : 0 }); setReads((m) => ({ ...m, [key]: { status: "done", ...r } })); })
      .catch((e) => { modelRuns.fail("doors", e); if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); setReads((m) => ({ ...m, [key]: { status: "failed", error: e?.message || "" } })); });
  }, [projectId, kind, reading, sheet, !!docs]); // eslint-disable-line react-hooks/exhaustive-deps
  // the suite works on the PLAN sheet: a sheet with no doors (the schedule, opened beside it) keeps the last plan
  const [planKey, setPlanKey] = useState(null);
  const here = bare(sheet);
  const hereHas = reads[here]?.status === "done" && reads[here].doors?.length > 0;
  useEffect(() => { if (hereHas && planKey !== here) setPlanKey(here); }, [hereHas, here, planKey]);
  const doorKey = kind === "doors" ? (hereHas ? here : planKey && reads[planKey] ? planKey : here) : null;

  // models: the stored reads, counted and linked
  const [suite, setSuite] = useState(null);
  const [running, setRunning] = useState({});
  const load = useCallback(async () => {
    if (!on || kind === "doors") { setSuite(null); return; }
    try { setSuite(await api.planModelSuite(projectId, kind)); setError(""); }
    catch (e) { if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setError(tx("This suite could not be loaded. Try again.")); }
  }, [projectId, kind, on]);
  useEffect(() => { load(); }, [load]);
  const run = useCallback(async (key) => {
    if (!key) return;
    setRunning((m) => ({ ...m, [key]: { status: "running" } }));
    modelRuns.start(kind, {}, `${kind}:${key}`);   // analytics (lib/modelRuns.js): once per run, whatever started it
    try {
      const reply = await api.runPlanModel(projectId, kind, key);
      // analytics: the run's outcome, counts and a code only (lib/track.js)
      if (reply?.status === "ok") modelRuns.finish(kind, { items_found: Number(reply.found) || 0 }, `${kind}:${key}`);
      else modelRuns.fail(kind, String(reply?.status || "no_result"), `${kind}:${key}`);
      setRunning((m) => ({ ...m, [key]: { status: "done", reply } }));
      await load();
    } catch (e) {
      if (e?.detail?.code === "spend_limit" || e?.detail === "spend_limit") track("spend_limit_hit", { feature: "model" });
      modelRuns.fail(kind, e, `${kind}:${key}`);
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      setRunning((m) => ({ ...m, [key]: { status: "error", error: e?.message || tx("The model could not read this sheet.") } }));
    }
  }, [projectId, kind, load]);
  useEffect(() => { if (suite && Object.keys(answers).length) load(); }, [answers]); // eslint-disable-line react-hooks/exhaustive-deps

  const rowsSheetLabel = (k) => (k ? labelOf(k) : "");
  const hereLabel = labelOf(here);   // the sheet number arrives after the first read: the view follows it
  const view = useMemo(() => {
    if (!on) return null;
    if (kind === "doors") {
      const rd = doorKey ? reads[doorKey] : null;
      const docsBusy = !docs || docs.status === "reading";
      const status = docs?.status === "failed" ? { busy: true, text: tx("The door schedule could not be read: {{e}}", { e: docs.error }) }
        : rd?.status === "failed" ? { busy: true, text: tx("Couldn't read this sheet's doors: {{e}}", { e: rd.error }) }
          : (!rd || rd.status === "reading") && docsBusy ? { busy: true, text: tx("Finding doors… step 1 of 2: the door schedule and hardware sets (once per plan set)") }
          : !rd || rd.status === "reading" ? { busy: true, text: tx("Finding doors… step 2 of 2: the doors drawn on this sheet") }
            : docsBusy ? { docsBusy: true, note: tx("Reading the door schedule and the hardware spec in the loaded files…") }
              : {};
      const v = doorsSuite({ docs, read: rd ? { ...rd, sheet: doorKey } : null, answers, sheetLabel: labelOf(doorKey) });
      return { ...doorsView({ view: v, docs, read: rd ? { ...rd, sheet: doorKey } : null, answers, sheetLabel: labelOf(doorKey || here), scheduleLabel: rowsSheetLabel(docs?.schedule?.key), status }), sheet: doorKey };
    }
    const r = running[here];
    const status = r?.status === "running" ? { busy: true, text: kind === "walls" ? tx("Finding walls…") : kind === "floors" ? tx("Finding floors…") : tx("Finding windows…") } : {};
    return { ...modelView({ kind, suite, sheet: here, sheetLabel: labelOf(here), answers, status, labelOf, wallMode }), sheet: here };
  }, [on, kind, doorKey, reads, docs, answers, suite, running, here, hereLabel, wallMode]); // eslint-disable-line react-hooks/exhaustive-deps

  const answer = (id, a) => putAnswer(id, a);
  const undo = (id) => putAnswer(id, "");
  const check = (key, v) => {
    const id = `check:${key}`;
    if (!v || answers[id] === v) { putAnswer(id, ""); if (v === "Needs a look" || !v) putAnswer(`note:${key}`, ""); }
    else putAnswer(id, v);
  };
  const note = (key, text) => putAnswer(`note:${key}`, (text || "").slice(0, 500));
  const selRow = sel && view ? view.items.find((x) => x.id === sel)?.mark || null : null;
  return { kind, projectId, wallMode, setWallMode, open: on, view, answers, answer, answersMany: putAnswers, undo, check, note, tab, setTab, sel, setSel, hover, setHover, selRow,
    panel, setPanel, error, locked, run, running, reads, docs, doorKey, suite, reload: load, models: !!features.hosted_models && !!added[kind],
    indexer: !!features.plan_indexer };
}

// ── on the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────
/** The suite's items on one panel of the canvas, and its schedule / legend rows when that panel is their sheet. */
export function CvSuiteOverlay({ suite: s, panelKey, w, h, scale, darkMode = false, interactive = true, onPickRow }) {
  if (!s?.open || !s.view || !w || !h) return null;
  const k = 1 / (scale || 1);
  const key = bare(panelKey);
  const out = [];
  if (bare(s.view.sheet) === key) {
    for (const it of s.view.items) {
      const p = it.plan;
      if (!p) continue;
      const sel = s.sel === it.id || (!!it.mark && it.mark === s.hover);
      // doors wear ONE marker (owner 2026-12-03: three looks for one counted door): the opening boxed in its colour with its
      // swing traced, solid; a door that needs a check differs only by a small badge, never a dashed or different shape
      const dash = it.asked && p.kind !== "door" ? `${6 * k} ${4 * k}` : undefined;
      const stroke = { fill: "none", stroke: it.color, strokeWidth: (sel ? 4 : 2.6) * k, strokeOpacity: 0.9, strokeDasharray: dash, strokeLinecap: "round" };
      const X = (q) => q[0] * w, Y = (q) => q[1] * h;
      let shape = null, at = null, r = 10 * k;
      const wallHolePath = p.kind === "line" && p.outline && p.faces?.length > 1
        ? p.faces.map((ring) => `M${ring.map((q) => `${X(q)},${Y(q)}`).join(" L")} Z`).join(" ")
        : null;
      if (p.kind === "door") {
        const paths = p.leaves.map((l, j) => {
          const R = Math.hypot(X(l.tip) - X(l.hinge), Y(l.tip) - Y(l.hinge));
          const cross = (X(l.tip) - X(l.hinge)) * (Y(l.end) - Y(l.hinge)) - (Y(l.tip) - Y(l.hinge)) * (X(l.end) - X(l.hinge));
          return <path key={j} d={`M${X(l.hinge)},${Y(l.hinge)} L${X(l.tip)},${Y(l.tip)} A${R},${R} 0 0 ${cross > 0 ? 1 : 0} ${X(l.end)},${Y(l.end)}`} />;
        });
        if (p.jamb?.length >= 2) paths.push(<path key="jamb" d={`M${X(p.jamb[0])},${Y(p.jamb[0])} L${X(p.jamb[1])},${Y(p.jamb[1])}`} />);
        const m = doorMarkBox(p.bbox, w, h, 14 * k);
        const isEtr = it.review === "existing";
        shape = <g>
          <rect x={m[0]} y={m[1]} width={m[2] - m[0]} height={m[3] - m[1]} rx={2 * k}
            style={{ fill: it.color, fillOpacity: sel ? 0.3 : isEtr ? 0.14 : 0.12, stroke: it.color, strokeWidth: (sel ? 3 : 1.8) * k, strokeOpacity: 0.95,
              strokeDasharray: isEtr ? `${5 * k} ${3 * k}` : undefined }} />
          <g style={{ ...stroke, strokeDasharray: isEtr ? `${4 * k} ${3 * k}` : stroke.strokeDasharray }}>{paths}</g>
          {isEtr && <g style={{ pointerEvents: "none" }}>
            <rect x={m[2] - 11 * k} y={m[1] - 6 * k} width={22 * k} height={11 * k} rx={3 * k} fill="#475569" stroke={darkMode ? "#0b0e14" : "#ffffff"} strokeWidth={1 * k} />
            {/* i18n-ignore: "ETR" (existing to remain) is the abbreviation printed on drawings */}
            <text x={m[2]} y={m[1] + 2.2 * k} textAnchor="middle" fontSize={7.2 * k} fontWeight={800} fontFamily="JetBrains Mono, monospace" fill="#ffffff">ETR</text>
          </g>}
          {it.status === "question" && <g style={{ pointerEvents: "none" }}>
            <circle cx={m[2]} cy={m[1]} r={6 * k} fill="#fff" stroke="var(--c-warning, #d97706)" strokeWidth={1.4 * k} />
            <text x={m[2]} y={m[1] + 3.2 * k} textAnchor="middle" fontSize={9 * k} fontWeight={800} style={{ fill: "var(--c-warning, #d97706)" }}>?</text>
          </g>}
        </g>;
        at = [(m[0] + m[2]) / 2, (m[1] + m[3]) / 2];
        r = Math.max(Math.hypot(m[2] - m[0], m[3] - m[1]) / 2, 10 * k);
      } else if (p.kind === "box") {
        const [x0, y0, x1, y1] = p.box;
        shape = <rect x={x0 * w} y={y0 * h} width={(x1 - x0) * w} height={(y1 - y0) * h} style={{ ...stroke, fill: it.color, fillOpacity: sel ? 0.3 : 0.1 }} />;
        at = [((x0 + x1) / 2) * w, ((y0 + y1) / 2) * h];
        r = Math.max(Math.hypot((x1 - x0) * w, (y1 - y0) * h) / 2, 10 * k);
      } else if (p.kind === "line" || p.kind === "area") {
        const pts = p.points.map((q) => `${X(q)},${Y(q)}`).join(" ");
        // a wall the model outlined is drawn as its outline (with holes cut out via evenodd so room rings stay hollow)
        // with its whole centreline network on it (every branch), else as its centreline
        const fillStyle = { ...stroke, strokeWidth: (sel ? 3 : 1.4) * k, fill: it.color, fillOpacity: s.view.added ? 0.08 : sel ? 0.4 : 0.2, strokeOpacity: s.view.added ? 0.35 : 0.9 };
        shape = p.kind === "line" && p.outline ? <g>
          {wallHolePath
            ? <path d={wallHolePath} fillRule="evenodd" style={fillStyle} />
            : <polygon points={p.outline.map((q) => `${X(q)},${Y(q)}`).join(" ")} style={fillStyle} />}
          {!s.view.added && (p.branches || [p.points]).map((b, j) => <polyline key={j} points={b.map((q) => `${X(q)},${Y(q)}`).join(" ")} style={{ ...stroke, strokeDasharray: undefined, strokeLinejoin: "round", strokeWidth: (sel ? 3 : 2) * k, strokeOpacity: 0.95 }} />)}
        </g>
          : p.kind === "line" ? <polyline points={pts} style={{ ...stroke, strokeWidth: (sel ? 6 : 4) * k, strokeOpacity: 0.75 }} />
          : <polygon points={pts} style={{ ...stroke, fill: it.color, fillOpacity: sel ? 0.3 : 0.14 }} />;
        const xs = p.points.map(X), ys = p.points.map(Y);
        at = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
        r = 10 * k;
      }
      const pick = (e) => { e.stopPropagation(); s.setSel(it.id); s.setPanel(true); };
      const act = (verdict) => (e) => {
        e.stopPropagation();
        if (!s.view || !s.answer) return;
        const pairs = s.view.kind === "doors" ? doorReviewAnswers(s.view, it, verdict, s.answers) : modelReviewAnswers(s.view, it, verdict, s.answers);
        for (const [id, val] of pairs) s.answer(id, val);
        if (verdict === "dismiss") s.setSel(null);
      };
      // once a sheet's finds are added to the estimate, their editable takeoff shapes sit under this overlay: let
      // pointer events pass through for ALL kinds (doors, windows, walls, floors) so they can be selected, moved or deleted.
      const passThrough = !!s.view.added;
      const showInlineActions = !passThrough && s.sel === it.id && !!at;
      const btnY = at ? at[1] - r - 14 * k : 0;
      const btnR = 10 * k;
      out.push(
        <g key={it.id} data-cv-item={it.id} opacity={it.review === "existing" ? 0.88 : it.out ? 0.3 : 1} style={{ pointerEvents: interactive && !passThrough ? "auto" : "none" }}>
          {shape}
          {passThrough ? null : p.kind === "line" || p.kind === "area"
            ? <g style={{ cursor: "pointer" }} onPointerDown={(e) => e.stopPropagation()} onClick={pick}>{p.kind === "line" && !p.outline
              ? <polyline points={p.points.map((q) => `${X(q)},${Y(q)}`).join(" ")} fill="none" stroke="transparent" strokeWidth={14 * k} style={{ pointerEvents: "stroke" }} />
              : wallHolePath
                ? <path d={wallHolePath} fillRule="evenodd" fill="transparent" style={{ pointerEvents: "all" }} />
                : <polygon points={(p.outline || p.points).map((q) => `${X(q)},${Y(q)}`).join(" ")} fill="transparent" style={{ pointerEvents: "all" }} />}<title>{it.label}</title></g>
            : <circle cx={at[0]} cy={at[1]} r={r} fill="transparent" stroke="none" style={{ pointerEvents: "all", cursor: "pointer" }}
              onPointerDown={(e) => e.stopPropagation()} onClick={pick}><title>{it.label}</title></circle>}
          {it.mark && at && r * (scale || 1) > 16 && (
            <text x={at[0]} y={at[1] - r * 0.9} textAnchor="middle" fontSize={11 * k} fontWeight={700} fontFamily="JetBrains Mono, monospace"
              fill={it.color} stroke={darkMode ? "#0b0e14" : "#ffffff"} strokeWidth={3 * k} paintOrder="stroke" style={{ pointerEvents: "none" }}>{it.mark}</text>
          )}
          {showInlineActions && (
            <g data-cv-inline-actions={it.id} style={{ pointerEvents: "all" }} onPointerDown={(e) => e.stopPropagation()}>
              <g style={{ cursor: "pointer" }} onClick={act("keep")}>
                <circle cx={at[0] - 13 * k} cy={btnY} r={btnR} fill="#15803d" stroke={darkMode ? "#0b0e14" : "#ffffff"} strokeWidth={1.6 * k} />
                <text x={at[0] - 13 * k} y={btnY + 3.5 * k} textAnchor="middle" fontSize={11 * k} fontWeight={800} fill="#ffffff" style={{ pointerEvents: "none" }}>✓</text>
                <title>{tx("Keep")}</title>
              </g>
              <g style={{ cursor: "pointer" }} onClick={act("dismiss")}>
                <circle cx={at[0] + 13 * k} cy={btnY} r={btnR} fill="#b91c1c" stroke={darkMode ? "#0b0e14" : "#ffffff"} strokeWidth={1.6 * k} />
                <text x={at[0] + 13 * k} y={btnY + 3.5 * k} textAnchor="middle" fontSize={12 * k} fontWeight={800} fill="#ffffff" style={{ pointerEvents: "none" }}>×</text>
                <title>{tx("Dismiss")}</title>
              </g>
            </g>
          )}
        </g>,
      );
    }
  }
  if (s.view.rows?.sheet && bare(s.view.rows.sheet) === key) out.push(<g key="rows">{suiteRowBoxes(s, { w, h }, scale, onPickRow)}</g>);
  return out.length ? <g data-cv-overlay={s.kind}>{out}</g> : null;
}

/** The schedule / legend rows boxed in their type's colour (dashed amber: nothing found for the row). */
export function suiteRowBoxes(s, img, scale, onPickRow) {
  if (!s?.view?.rows || !img?.w) return null;
  const k = 1 / (scale || 1);
  return s.view.rows.list.filter((r) => r.box).map((r) => {
    const sel = r.key === s.selRow, hot = r.key === s.hover;
    const [x0, y0, x1, y1] = r.box;
    const x = x0 * img.w - 3 * k, y = y0 * img.h - 1.5 * k, w = (x1 - x0) * img.w + 6 * k, h = (y1 - y0) * img.h + 3 * k;
    return <rect key={`row-${r.key}`} data-cv-row={r.key} x={x} y={y} width={w} height={h} fill={r.color} fillOpacity={sel ? 0.28 : hot ? 0.2 : 0.1}
      stroke={r.placed ? r.color : MISSING} strokeWidth={(sel ? 3 : 1.6) * k} strokeOpacity={0.9} strokeDasharray={r.placed ? undefined : `${5 * k} ${3 * k}`}
      style={{ pointerEvents: "all", cursor: "pointer" }} onPointerDown={(e) => e.stopPropagation()}
      onClick={(e) => { e.stopPropagation(); onPickRow?.(r.key); }}
      onPointerEnter={() => s.setHover(r.key)} onPointerLeave={() => s.setHover(null)}><title>{r.label}</title></rect>;
  });
}

// ── the panel ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** The panel for one suite, wired to the canvas. `canvas`: {onFocus(focus), compare: {on, toggle, focusRow}, onAdd(view)}. */
export function CvSuiteDock({ suite: s, canvas, sheet, switcher = null }) {
  // every hook runs before any early return: closing the panel returned before useRef/useEffect below, so React saw
  // fewer hooks and blanked the page (React error #300, owner 2026-12-02 on closing the doors panel)
  const flying = useRef(false);
  // picking a find on the plan drops an earlier highlight (a decision's box stayed pinned while walls were clicked
  // through, Michael 2026-12-01); "Show on plan" frames its own find instead
  useEffect(() => { if (flying.current) { flying.current = false; return; } if (s.sel != null) canvas?.clearFocus?.(); }, [s.sel]); // eslint-disable-line react-hooks/exhaustive-deps
  // Backspace / Delete dismisses the selected find right on the canvas; Enter keeps it; Esc clears selection
  useEffect(() => {
    if (!s.open || !s.view || s.sel == null || s.view.added) return undefined;
    const onKey = (e) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target;
      if (t?.closest?.('input, textarea, select, [contenteditable=""], [contenteditable="true"]')) return;
      if (e.key === "Escape") { s.setSel(null); return; }
      if (e.key !== "Backspace" && e.key !== "Delete" && e.key !== "Enter") return;
      const it = s.view.items.find((x) => x.id === s.sel);
      if (!it) return;
      e.preventDefault();
      const verdict = e.key === "Enter" ? "keep" : "dismiss";
      const pairs = s.view.kind === "doors" ? doorReviewAnswers(s.view, it, verdict, s.answers) : modelReviewAnswers(s.view, it, verdict, s.answers);
      for (const [id, val] of pairs) s.answer(id, val);
      if (verdict === "dismiss") s.setSel(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [s.open, s.view, s.sel, s.answers, s.answer, s.setSel]);
  // closed, the results are reopened from Schedules (owner 2026-12-02): no chip left floating over the plan
  if (!s.open || !s.view || !s.panel) return null;
  const v = s.view;
  const flyTo = (box, title) => { const f = evidenceFocus([{ sheet_id: v.sheet, bbox_norm: box, text: title }], title, v.kind === "doors" ? "Door" : "Find"); if (f) canvas.onFocus(f); };
  const itemBox = (it) => {
    const p = it?.plan;
    if (!p) return null;
    if (p.kind === "door") return p.bbox;
    if (p.kind === "box") return p.box;
    // a wall: its whole outline (all its branches), not one centreline (Michael 2026-12-01: Show on plan boxed text
    // beside the wall, on a rotated sheet whose line sat 90 degrees off)
    const all = p.outline || (p.branches ? p.branches.flat() : p.points);
    const xs = all.map((q) => q[0]), ys = all.map((q) => q[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  };
  const showItem = (id) => { const it = v.items.find((x) => x.id === id); const b = itemBox(it); if (b) { flying.current = true; flyTo(b.map((n, i) => Math.min(1, Math.max(0, n + (i < 2 ? -0.01 : 0.01)))), it.label); } s.setSel(id); };
  const showRow = (key) => {
    const r = v.rows?.list.find((x) => x.key === key);
    if (!r?.box || !v.rows.sheet) return;
    if (canvas.compare?.on) { canvas.compare.focusRow(r.box); return; }
    const f = evidenceFocus([{ sheet_id: v.rows.sheet, bbox_norm: r.box, text: r.label }], r.label, "Schedule");
    if (f) canvas.onFocus(f);
  };
  const pickRow = (key) => {
    const it = v.items.find((x) => x.mark === key && !x.out) || v.items.find((x) => x.mark === key);
    if (it) showItem(it.id); else if (!canvas.compare?.on) showRow(key);
    const r = v.rows?.list.find((x) => x.key === key);
    if (canvas.compare?.on && r?.box) canvas.compare.focusRow(r.box);
  };
  const run = v.kind !== "doors" && s.running[bare(sheet)];
  const readHere = v.kind !== "doors" && (s.suite?.sheets || []).includes(bare(sheet));
  const model = s.suite?.model || {};
  const extra = v.kind === "doors" ? null : (
    <div className="ds-compare" data-testid="cv-run">
      {model.available === false && model.reason === "not_added" ? <span className="ds-muted">{model.message}</span>
        : run?.status !== "running" && <button type="button" className="ds-btn ds-btn-plain" onClick={() => s.run(bare(sheet))}
          title={tx("Runs your company's Kentucky AI model on this sheet. It is billed per sheet; reading the result again is free.")}>
          {readHere ? tx("Find again on this sheet") : v.kind === "walls" ? tx("Find walls on this sheet") : v.kind === "floors" ? tx("Find floors on this sheet") : tx("Find windows on this sheet")}</button>}
      {run?.status === "error" && <span className="ds-warn">{run.error}</span>}
      {run?.status === "done" && run.reply?.status !== "ok" && <span className="ds-muted">{run.reply?.message}</span>}
    </div>
  );
  return <CvSuitePanel view={v} projectId={s.projectId} tab={s.tab} onTab={(t) => { s.setTab(t); s.setSel(null); }} sel={s.sel}
    onSelect={(id) => { s.setSel(id); if (id == null) s.setTab("all"); }} answers={s.answers} onAnswer={s.answer} onUndo={s.undo}
    onShowItem={showItem} onFocusTile={(box, title) => { flying.current = true; flyTo(box, title); }} onShowRow={showRow} onShowType={v.kind === "doors" ? canvas.onShowDoorType : null}
    onAdd={() => canvas.onAdd(s)} onClose={() => s.setPanel(false)}
    compareOn={!!canvas.compare?.on} canCompare={!!(v.rows?.sheet && v.rows.list.length)} onCompare={canvas.compare?.toggle}
    selRow={s.selRow} hoverRow={s.hover} onHoverRow={s.setHover} onPickRow={pickRow} checks={s.answers} onCheck={s.check} onNote={s.note}
    extra={<>{s.error && <p className="ds-warn" role="alert">{s.error}</p>}{extra}</>}
    locked={s.locked ? <PaidFeatureLocked feature={s.locked.feature || "hosted_models"} detail={s.locked} compact /> : null}
    switcher={switcher}
    onWallMode={v.kind === "walls" ? s.setWallMode : null}
    onReview={(it, verdict) => {
      const pairs = v.kind === "doors" ? doorReviewAnswers(v, it, verdict, s.answers) : modelReviewAnswers(v, it, verdict, s.answers);
      for (const [id, val] of pairs) s.answer(id, val);
      s.setSel(it.id);
    }}
    onReviewBatch={(list, verdict) => {
      if (!Array.isArray(list) || !list.length) return;
      const all = [];
      for (const it of list) {
        const pairs = v.kind === "doors" ? doorReviewAnswers(v, it, verdict, s.answers) : modelReviewAnswers(v, it, verdict, s.answers);
        for (const pair of pairs) all.push(pair);
      }
      if (s.answersMany) s.answersMany(all);
      else for (const [id, val] of all) s.answer(id, val);
    }}
    coach={null} />;
}

// i18n: translate values
const SUITE_NAMES = { doors: "Doors", windows: "Windows", walls: "Walls" };

/** The suites a trade opens, one at a time: a row of buttons in the panel's header. */
export function SuiteSwitcher({ kinds, value, onChange }) {
  if (!kinds || kinds.length < 2) return null;
  return <div className="ds-tabs cv-switch" role="group" aria-label={tx("Suite")} style={{ padding: 0 }}>
    {kinds.map((k) => <button key={k} type="button" aria-pressed={k === value} className={k === value ? "on" : ""} onClick={() => onChange(k)}>{tx(SUITE_NAMES[k])}</button>)}
  </div>;
}

/** What a suite's review still waits on (the Run models badge and "Review doors (N left)"): doors not yet kept or
 *  dismissed, else the questions not yet answered. Answers are saved on the project, so reopening resumes here. */
export function reviewLeft(view) {
  if (!view) return 0;
  if (view.kind === "doors" || (view.items || []).some((i) => i && i.review)) {
    return (view.items || []).filter((i) => i && !i.hidden && !["kept", "dismissed", "out", "existing"].includes(i.review)).length;
  }
  return (view.open || []).length;
}
